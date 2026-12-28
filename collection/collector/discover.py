import argparse, json, re, time
from urllib.parse import urlencode, urljoin
from bs4 import BeautifulSoup
from .storage import DATA, add_candidate, connect, init, now, atomic_json
from .net import fetch, get_json
from .rules import domain

EP='https://www.ebi.ac.uk/europepmc/webservices/rest/search'
TOPIC='(transcriptom* OR "single cell" OR "single-cell" OR enrichment OR bioinformatics OR "gene expression" OR "principal component" OR UMAP OR "heat map" OR volcano OR RNA-seq OR proteomic*)'

def epmc(language=None, maximum=2000, broad=False,topic=None):
    topic=topic or ('gene' if broad else TOPIC)
    q=f'OPEN_ACCESS:Y AND IN_PMC:Y AND ({topic}) AND (cohort OR patient* OR human OR 队列 OR 患者) NOT (PUB_TYPE:review OR PUB_TYPE:preprint) sort_cited:y'
    if language:
        q=f'LANG:{language} AND {q}'
    cursor='*'; count=0
    while count<maximum:
        url=EP+'?'+urlencode({'query':q,'format':'json','resultType':'core','pageSize':min(1000,maximum-count),'cursorMark':cursor})
        j=get_json(url)
        for x in j.get('resultList',{}).get('result',[]):
            if not x.get('pmcid'): continue
            types=x.get('pubTypeList',{}).get('pubType',[])
            if any(re.search(r'review|preprint|retract|correction|editorial|comment|letter',t,re.I) for t in types): continue
            abstract=BeautifulSoup(x.get('abstractText',''),'lxml').get_text(' ',strip=True)
            d,rank=domain(x.get('title','')+' '+abstract)
            journal=x.get('journalInfo',{}).get('journal',{}).get('title','')
            meta={k:x.get(k) for k in ['pmcid','id','doi','title','language','citedByCount','firstPublicationDate','pubYear','isOpenAccess']}
            meta.update(abstract=abstract,journal=journal,publication_types=types,domain_hint=d,discovery_query=q,citation_count_source='Europe PMC',citation_checked=now())
            priority=rank*1000-min(900,x.get('citedByCount') or 0)
            add_candidate('pmc',f'https://pmc.ncbi.nlm.nih.gov/articles/{x["pmcid"]}/',meta,priority)
            count+=1
        with connect() as c:
            c.execute('INSERT OR REPLACE INTO discoveries VALUES(?,?,?)',(q,json.dumps({'cursor':j.get('nextCursorMark'),'hit_count':j.get('hitCount'),'seen':count}),now()))
        print(json.dumps({'discovery':language,'hit_count':j.get('hitCount'),'added_seen':count},ensure_ascii=False),flush=True)
        nxt=j.get('nextCursorMark')
        if not nxt or nxt==cursor or not j.get('resultList',{}).get('result'): break
        cursor=nxt

def html_links(s,base,source):
    count=0
    for a in s.select('a[onclick]'):
        args=re.findall(r"'([^']*)'",a.get('onclick',''))
        if len(args)<5 or args[0]!='RICH_HTML': continue
        rich=args[4]
        if not rich.endswith(('.shtml','.html','.htm')): continue
        url=urljoin(args[2]+'/',rich)
        # The indexed abstract is a ranking hint, never the final eligibility check.
        container=a.find_parent('li') or a.find_parent('td') or a.parent
        text=container.get_text(' ',strip=True)
        d,rank=domain(text)
        title=''
        for link in container.select('a[href]'):
            if '/abstract/' in link.get('href','') or '/10.' in link.get('href',''):
                title=link.get_text(' ',strip=True);break
        add_candidate(source,url,{'title':title,'abstract':text[:5000],'domain_hint':d,'source_article_id':args[1],'discovery_url':base},rank*1000+500)
        count+=1
    return count

def gene(pages=41):
    for page in range(1,pages+1):
        url=f'https://www.chinagene.cn/CN/article/showChannelArticle.do?pager={page}&id=5&year=0'
        s=BeautifulSoup(fetch(url).read_bytes(),'lxml')
        n=html_links(s,url,'chinagene')
        print(json.dumps({'discovery':'chinagene','page':page,'articles':n}),flush=True)

def shsmu(start=2020,end=2026):
    for year in range(end,start-1,-1):
        for month in range(12,0,-1):
            if year==2026 and month>9: continue
            url=f'https://xuebao.shsmu.edu.cn/CN/Y{year}/V{year-1980}/I{month}'
            try:
                s=BeautifulSoup(fetch(url).read_bytes(),'lxml');n=html_links(s,url,'shsmu')
                print(json.dumps({'discovery':'shsmu','year':year,'month':month,'articles':n}),flush=True)
            except Exception as e: print(json.dumps({'discovery_error':url,'error':str(e)[:180]}),flush=True)

def source_docs():
    docs={
      'pmc_cloud_readme':'https://pmc-oa-opendata.s3.amazonaws.com/README.txt',
      'pmc_usage':'https://pmc.ncbi.nlm.nih.gov/tools/textmining/',
      'chinagene_robots':'https://www.chinagene.cn/robots.txt',
      'shsmu_robots':'https://xuebao.shsmu.edu.cn/robots.txt',
      'mmsci_card':'https://raw.githubusercontent.com/Leezekun/MMSci/main/mmsci-data/DATACARD.md',
      'biomedica_readme':'https://raw.githubusercontent.com/minwoosun/biomedica-etl/main/README.md',
    }
    rows=[]
    for name,url in docs.items():
        try:
            p=fetch(url,DATA/'sources'/(name+'.txt'));rows.append({'name':name,'url':url,'path':str(p),'retrieved':now()})
        except Exception as e: rows.append({'name':name,'url':url,'error':str(e),'retrieved':now()})
    atomic_json(DATA/'sources'/'manifest.json',rows)

if __name__=='__main__':
    init();p=argparse.ArgumentParser();p.add_argument('source',nargs='?',default='all',choices=['all','zh','en','gene','shsmu','docs']);p.add_argument('--limit',type=int,default=2000);p.add_argument('--broad',action='store_true');p.add_argument('--topic');a=p.parse_args()
    if a.source=='all':epmc(None,a.limit,a.broad,a.topic)
    elif a.source=='zh':epmc('chi',a.limit,a.broad,a.topic)
    elif a.source=='en':epmc('eng',a.limit,topic=a.topic)
    elif a.source=='gene':gene(min(41,a.limit))
    elif a.source=='shsmu':shsmu()
    else:source_docs()

import json,re
from urllib.parse import urljoin,urlsplit
from bs4 import BeautifulSoup
from lxml import etree
from .net import fetch,get_json,https_url
from .storage import DATA,uid,now,CONFIG
from .rules import domain
from .content import xml_body,xml_tables,html_body,html_tables

def clean(t): return re.sub(r'\s+',' ',t or '').strip()
def xt(e): return clean(''.join(e.itertext())) if e is not None else ''
def bt(e): return clean(e.get_text(' ',strip=True)) if e else ''

def base(row,meta):
    return {'id':row['id'],'source':row['source'],'url':row['url'],'title':meta.get('title') or '',
      'doi':(meta.get('doi') or '').lower().strip(),'pmcid':meta.get('pmcid') or '',
      'discovery_metadata':meta,'language':'unknown','domain':'other','figures':[],'paragraphs':[],
      'attachments':[],'tables':[],'quality':{},'source_files':[],'created':now(),'version':CONFIG['version'],
      'license':{'code':'unknown','text':'','source':row['url']},'dataset_ids':[],
      'benchmark_split':None,'generated_annotations':True}

def paper_language(paragraphs):
    text=' '.join(p['text'] for p in paragraphs)
    cjk=len(re.findall(r'[\u4e00-\u9fff]',text))
    # Body, never title/abstract. Chinese paragraphs routinely contain English gene names.
    return 'zh' if cjk>150 and cjk/max(1,len(text))>0.15 else 'en'

def finalize(p):
    p['language']=paper_language(p['paragraphs'])
    p['domain'],_=domain(p['title']+' '+' '.join(x['text'] for x in p['paragraphs'][:25]))
    # An explicit model organism in the title outweighs human disease in the introduction.
    if not re.search(r'患者|人类|人群|临床|patients?|human|cohort',p['title'],re.I):
        if re.search(r'小鼠|大鼠|斑马鱼|线虫|果蝇|麝鼠|mice|mouse|zebrafish|drosophila|Caenorhabditis',p['title'],re.I):p['domain']='animal'
        elif re.search(r'水稻|玉米|小麦|棉花|拟南芥|植物|arabidopsis|maize|rice|plant',p['title'],re.I):p['domain']='plant'
    text=' '.join(x['text'] for x in p['paragraphs'])
    p['dataset_ids']=sorted(set(re.findall(r'\b(?:GSE\d+|GSM\d+|PRJNA\d+|PRJEB\d+|PRJCA\d+|PRJDB\d+|SRP\d+|SRR\d+|EGAS\d+|EGAD\d+|HRA\d+|DRA\d+|phs\d+(?:\.v\d+\.p\d+)?|E-MTAB-\d+|TCGA-[A-Z0-9]+)\b',text,re.I)))
    p['cohort_name_candidates']=sorted(set(re.findall(r'UK Biobank|1000 Genomes|TCGA|GTEx|ICGC|中国慢性病前瞻性研究|China Kadoorie Biobank',text,re.I)))
    return p

def parse_magtech(row,meta):
    p=base(row,meta);path=fetch(row['url'],DATA/'papers'/row['id']/'source.html')
    p['source_files']=[str(path.relative_to(DATA.parent))]
    s=BeautifulSoup(path.read_bytes(),'lxml')
    metas={}
    for m in s.select('meta[name][content]'): metas.setdefault(m['name'].lower(),m['content'])
    p['title']=metas.get('citation_title') or metas.get('dc.title') or bt(s.select_one('.title-cn-1')) or p['title']
    p['doi']=(metas.get('citation_doi') or metas.get('dc.identifier') or '').lower().strip()
    p['journal']=metas.get('citation_journal_title','')
    p['abstracts']=[{'language':lang,'text':bt(el),'location':sel} for lang,sel in [('zh','.zhaiyao-cn-content'),('en','.zhaiyao-en-content')] if (el:=s.select_one(sel))]
    p['year']=metas.get('citation_date','') or next(iter(re.findall(r'/article/(\d{4})/',row['url'])),'')
    p['article_type']=' '.join(bt(t) for t in s.select('.top-1'))
    if re.search(r'综述|述评|研究进展|撤稿|勘误|专家共识|指南|review|retraction',p['article_type'],re.I):
        p['excluded_reason']='excluded_publication_type';return p
    root=s.select_one('#art_content')
    if not root: p['excluded_reason']='unsupported_html_structure';return p
    p['paragraphs']=html_body(root,p['id'],p['source'])
    p['tables']=html_tables(root,p['id'],p['source_files'][0],p['url'])
    seen=set()
    for el in root.select('div.content-zw-img[id]'):
        sid=el['id']
        if sid in seen:continue
        seen.add(sid)
        cap=el.select_one('.content-zw-img-shuoming');img=el.select_one('img')
        if not cap or not img:continue
        caption=bt(cap)
        n=re.search(r'(?:图|Fig(?:ure)?\.?)[\s\u00a0]*(S?\d+)',caption,re.I)
        if not n:continue
        number=n.group(1)
        high=None
        for a in el.select('a[href]'):
            href=a['href']
            if re.search(r'\.(jpg|png|tif|jpeg)\.html$',href,re.I):high=urljoin(row['url'],href[:-5]);break
        thumb=urljoin(row['url'],img.get('src',''))
        if not high: high=thumb.replace('/thumbnail/','/')
        p['figures'].append({'id':p['id']+'_'+sid,'source_id':sid,'number':number,'label':'图'+number,
          'caption':caption,'location':'#'+sid,'image_url':high,'thumbnail_url':thumb,'supplementary':bool(re.search(r'附图|补充图|Supplementary|^S',caption,re.I)),
          'status':'unclassified','source_format':'publisher_html'})
    pdf=metas.get('citation_pdf_url')
    if pdf:p['attachments'].append({'url':urljoin(row['url'],pdf),'kind':'article_pdf','status':'available'})
    for a in root.select('a[href]'):
        href=a['href']
        if re.search(r'\.(?:xlsx?|csv|docx?|zip|pdf)(?:\?|$)',href,re.I) and '.jpg.' not in href and '.png.' not in href:
            url=urljoin(row['url'],href)
            if not any(z['url']==url for z in p['attachments']): p['attachments'].append({'url':url,'kind':'supplement','status':'available','label':bt(a)})
    p['license']={'code':'unspecified','text':'Publisher publicly accessible full text; license not machine-readable in this template.','source':row['url']}
    return finalize(p)

def pmc_metadata(pmcid,bibliography=None):
    url='https://pmc-oa-opendata.s3.amazonaws.com/?list-type=2&'+__import__('urllib.parse',fromlist=['urlencode']).urlencode({'prefix':pmcid+'.','delimiter':'/'})
    root=etree.fromstring(fetch(url).read_bytes())
    prefixes=root.xpath('//*[local-name()="CommonPrefixes"]/*[local-name()="Prefix"]/text()')
    if not prefixes:raise ValueError('PMC_no_cloud_version')
    versions=[]
    for prefix in prefixes:
        m=get_json('https://pmc-oa-opendata.s3.amazonaws.com/'+prefix+prefix.rstrip('/')+'.json')
        versions.append(m)
    if any(m.get('is_retracted') for m in versions):raise ValueError('retracted_article_all_versions_excluded')
    b=bibliography or {};types=b.get('publication_types',[])
    published=bool(CONFIG.get('allow_accepted_manuscripts_of_published_articles',True) and b.get('doi') and b.get('journal') and b.get('firstPublicationDate') and b['firstPublicationDate']<=now()[:10]
      and any(t.lower() in ['journal article','research-article'] for t in types)
      and not any(re.search(r'preprint|review|retract',t,re.I) for t in types)
      and not re.search(r'biorxiv|medrxiv|arxiv',b['journal'],re.I))
    allowed=[m for m in versions if (not m.get('is_manuscript') or published) and not m.get('is_retracted') and m.get('is_pmc_openaccess')]
    if not allowed:raise ValueError('PMC_no_nonretracted_published_OA_version')
    # Prefer publisher version. AAM is eligible only with independent publication evidence.
    m=max(allowed,key=lambda m:(not m.get('is_manuscript'),int(m['version'])))
    m['available_versions']=[{'version':x['version'],'is_manuscript':x.get('is_manuscript'),'is_retracted':x.get('is_retracted')} for x in versions]
    return m

def parse_pmc(row,meta):
    p=base(row,meta);m=pmc_metadata(meta['pmcid'],meta);p['cloud_metadata']=m
    p['source_version_type']='author_accepted_manuscript' if m.get('is_manuscript') else 'publisher_version'
    p['publication_evidence']={k:meta.get(k) for k in ['doi','journal','firstPublicationDate','publication_types']}
    p['doi']=(m.get('doi') or p['doi']).lower();p['pmcid']=m['pmcid'];p['source_version']=m['version']
    path=fetch(m['xml_url'],DATA/'papers'/row['id']/'source.xml')
    p['source_files']=[str(path.relative_to(DATA.parent))]
    root=etree.fromstring(path.read_bytes(),etree.XMLParser(resolve_entities=False,no_network=True))
    p['article_type']=root.get('article-type','unknown')
    if p['article_type'] not in ['research-article','brief-report','case-report','methods','data-paper']:
        p['excluded_reason']='excluded_publication_type:'+p['article_type'];return p
    articlemeta=root.find('./front/article-meta')
    p['title']=xt(articlemeta.find('./title-group/article-title')) or p['title']
    p['abstracts']=[{'language':a.get('{http://www.w3.org/XML/1998/namespace}lang','unknown'),'text':xt(a),'location':root.getroottree().getpath(a)} for a in articlemeta.findall('abstract')+articlemeta.findall('trans-abstract')]
    p['journal']=xt(root.find('./front/journal-meta/journal-title-group/journal-title')) or meta.get('journal','')
    p['year']=meta.get('pubYear','')
    p['license']={'code':m.get('license_code','unknown'),'text':xt(articlemeta.find('./permissions')),'source':https_url(m['xml_url'])}
    body=root.find('body')
    if body is None:p['excluded_reason']='missing_body';return p
    p['paragraphs']=xml_body(root,p['id'])
    p['tables']=xml_tables(root,p['id'],p['source_files'][0],p['url'])
    media={urlsplit(u).path.rsplit('/',1)[-1]:u for u in m.get('media_urls',[])}
    for i,el in enumerate(root.iter('fig')):
        sid=el.get('id') or 'fig_'+str(i)
        cap=el.find('caption');label=xt(el.find('label'));caption=clean(label+' '+xt(cap))
        number=re.search(r'(S?\d+)',label,re.I)
        if cap is None or not number:continue
        candidates=[]
        graphic_stems=set()
        for g in el.iter('graphic'):
            href=g.get('{http://www.w3.org/1999/xlink}href','')
            basename=href.rsplit('/',1)[-1]
            graphic_stems.add(re.sub(r'\.(?:jpg|jpeg|png|gif|tiff?|svg)$','',basename,flags=re.I))
            for name,u in media.items():
                if name==basename or name.rsplit('.',1)[0]==basename or (re.search(r'\.(?:jpg|jpeg|png|gif|tiff?|svg)$',basename,re.I) and name.rsplit('.',1)[0]==basename.rsplit('.',1)[0]): candidates.append(u)
        if not candidates:continue
        # Native high resolution file; no reconstruction from web thumbnails.
        candidates.sort(key=lambda u:0 if re.search(r'\.(jpg|png|tif|tiff)(\?|$)',u,re.I) else 1)
        p['figures'].append({'id':p['id']+'_'+sid,'source_id':sid,'number':number.group(1),'label':label,
          'caption':caption,'location':root.getroottree().getpath(el),'image_url':https_url(candidates[0]),
          'whole_figure_media_uncertain':len(graphic_stems)>1,
          'supplementary':bool(re.search(r'supp|extended\s+data|补充|附图|^S',label,re.I)),'status':'unclassified','source_format':'JATS_XML'})
    for u in m.get('media_urls',[]):
        if not re.search(r'\.(jpg|jpeg|png|gif|tif|tiff|svg)(\?|$)',u,re.I):p['attachments'].append({'url':https_url(u),'kind':'supplement','status':'available'})
    if m.get('pdf_url'):p['attachments'].append({'url':https_url(m['pdf_url']),'kind':'article_pdf','status':'available'})
    return finalize(p)

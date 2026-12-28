"""Public Chinese Journal of Bioinformatics archive and structured HTML adapter."""
import json,re
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from .net import fetch
from .storage import DATA,add_candidate,init
from .parsers import base,bt,finalize
from .rules import domain
from .content import html_body,html_tables

BASE='http://swxxx.alljournals.cn'

def discover():
    init();archive=BASE+'/ch/reader/issue_browser.aspx'
    s=BeautifulSoup(fetch(archive).read_bytes(),'lxml')
    issues=list(dict.fromkeys(urljoin(archive,a['href']) for a in s.select('a[href]') if 'issue_list.aspx' in a['href']))
    for url in issues:
        try:
            s=BeautifulSoup(fetch(url).read_bytes(),'lxml');n=0
            for a in s.select('a[href]'):
                if not re.search(r'/swxxx/article/html/\d+',a['href']):continue
                container=a.find_parent('table') or a.parent
                titlelink=container.select_one('a[href*="view_abstract"]')
                title=bt(titlelink);_,rank=domain(title)
                add_candidate('bioinfo',urljoin(url,a['href']),{'title':title,'discovery_url':url},rank*1000+500);n+=1
            print(json.dumps({'issue':url,'candidates':n}),flush=True)
        except Exception as e:print(json.dumps({'issue':url,'error':str(e)[:200]}),flush=True)

def parse(row,meta):
    p=base(row,meta);path=fetch(row['url'],DATA/'papers'/row['id']/'source.html')
    p['source_files']=[str(path.relative_to(DATA.parent))]
    s=BeautifulSoup(path.read_bytes(),'lxml');root=s.select_one('#et_article_right')
    p['title']=bt(s.select_one('.et_cn_title')) or p['title']
    p['doi']=re.sub(r'^doi:\s*','',bt(s.select_one('.et_doi')),flags=re.I).lower()
    p['journal']='生物信息学';p['year']=row['url'].rsplit('/',1)[-1][:4]
    p['abstracts']=[{'language':'zh+en','text':bt(s.select_one('#et_abstract_body_container')),'location':'#et_abstract_body_container'}]
    if not root:p['excluded_reason']='unsupported_html_structure';return p
    sections=[bt(x) for x in root.select('[class*="et-level-title-"]')]
    # Original research needs its own methods/results; review-like articles stay outside core.
    if re.search(r'综述|研究进展|述评|撤稿|勘误',p['title']) or not any(re.search(r'结果|实验|验证',x) for x in sections):
        p['excluded_reason']='original_research_not_confirmed';return p
    p['article_type']='research_inferred_from_results_sections'
    p['quality']['article_type_basis']='Published journal issue, original-results sections, no review title; generated inference.'
    section='引言';main=''
    for i,el in enumerate(root.find_all(recursive=False)):
        classes=el.get('class',[])
        if any('et-level-title-' in x for x in classes):
            if 'et-level-title-1' in classes:main=bt(el);section=main
            else:section=main+' / '+bt(el)
        if 'et_pic_image' in classes:
            img=el.select_one('img');caps=[]
            for nxt in el.find_next_siblings():
                nc=nxt.get('class',[])
                if any(x in nc for x in ['et_cn_image_figure','et_en_image_figure','et_image_note']):caps.append(bt(nxt))
                else:break
            caption=' '.join(caps);number=re.search(r'图\s*(\d+)',caption)
            if not img or not number:continue
            num=number.group(1);sid='F'+num
            p['figures'].append({'id':p['id']+'_'+sid,'source_id':sid,'number':num,'label':'图'+num,'caption':caption,
              'location':'.et_pic_image index '+str(i),'image_url':urljoin(row['url'],img.get('data-src') or img.get('src','')),
              'supplementary':False,'status':'unclassified','source_format':'publisher_html'})
    p['paragraphs']=html_body(root,p['id'],p['source'])
    p['tables']=html_tables(root,p['id'],p['source_files'][0],p['url'])
    pdf=re.search(r'var\s+_pdf\s*=\s*"([^"]+)"',str(s))
    if pdf:p['attachments'].append({'url':urljoin(row['url'],pdf.group(1)),'kind':'article_pdf','status':'available'})
    p['license']={'code':'unspecified','text':'Public journal HTML; copyright retained by publisher.','source':row['url']}
    return finalize(p)

if __name__=='__main__':discover()

"""Preserve nonempty source paragraphs and structured tables without semantic filtering."""
import re,json,html
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from lxml import etree
from .storage import uid

def clean(text):return re.sub(r'\s+',' ',text or '').strip()
def bt(node):return clean(node.get_text(' ',strip=True)) if node is not None else ''
def xt(node):return clean(''.join(node.itertext())) if node is not None else ''
def tag(node):return etree.QName(node).localname if isinstance(node.tag,str) else ''

def html_media(markup,url):
    # Some publisher pages put unescaped inline XML inside a broken img src.
    # Extract bounded attribute values; retain the original markup separately.
    refs=re.findall(r'''(?:\bsrc|\bdata-src|\bxlink:href)\s*=\s*['"]([^'"<>\s]+)''',html.unescape(str(markup)))
    return list(dict.fromkeys(urljoin(url,r) for r in refs if r))

def html_section(el):
    h=el.find_previous(['h2','h3','h4'])
    while h and not any('title-biaoti' in c for c in h.get('class',[])):h=h.find_previous(['h2','h3','h4'])
    if h is None:return ''
    main=h if h.name=='h2' else h.find_previous('h2',class_='title-biaoti')
    return bt(main)+' / '+bt(h) if main and main is not h else bt(h)

def xml_section(el):return ' / '.join(reversed([xt(a.find('title')) for a in el.iterancestors('sec')]))

def para(pid,index,text,section,location,refs):
    return {'id':pid+'_p'+str(index),'text':text,'section':section,'location':location,'refs':refs,
            'content_kind':'body_paragraph','short_text':len(text)<25}

def xml_body(root,pid):
    body=root.find('body');out=[]
    if body is None:return out
    for i,el in enumerate(body.iter('p')):
        if any(a.tag in ['fig','table-wrap','caption','ref-list','supplementary-material'] for a in el.iterancestors()):continue
        text=xt(el)
        if not text:continue
        refs=[{'target':rid,'text':xt(r)} for r in el.iter('xref') if r.get('ref-type')=='fig' for rid in r.get('rid','').split()]
        out.append(para(pid,i,text,xml_section(el),root.getroottree().getpath(el),refs))
    return out

def html_body(root,pid,source):
    out=[]
    if source=='bioinfo':
        section='引言';main=''
        for i,el in enumerate(root.find_all(recursive=False)):
            classes=el.get('class',[])
            if any('et-level-title-' in x for x in classes):
                if 'et-level-title-1' in classes:main=bt(el);section=main
                else:section=main+' / '+bt(el)
            if 'et-content' in classes and bt(el):
                out.append(para(pid,i,bt(el),section,'[data-uuid="'+el.get('data-uuid','')+'"]',[]))
        return out
    for i,el in enumerate(root.select('p')):
        if el.find_parent(class_='content-zw-img') or el.find_parent(class_='content-zw-biao'):continue
        ancestors=' '.join(' '.join(x.get('class',[])) for x in el.parents if x.name!='[document]')
        if not (re.match(r'p\d+',el.get('id','')) or 'content-zw-1' in ancestors):continue
        if any(x in ancestors for x in ['abstract','zhaiyao','reference','content-zw-img-shuoming']):continue
        text=bt(el)
        if not text:continue
        refs=[{'target':a['href'][1:],'text':bt(a)} for a in el.select('a[href^="#"]')]
        out.append(para(pid,i,text,html_section(el),'#'+el.get('id','paragraph-'+str(i)),refs))
    return out

def xml_cells(table):
    rows=[]
    for row in table.iter():
        if tag(row) not in ['tr','row']:continue
        cells=[]
        for cell in row:
            if tag(cell) not in ['td','th','entry']:continue
            cells.append({'text':xt(cell),'header':tag(cell)=='th','rowspan':cell.get('rowspan','1'),
                'colspan':cell.get('colspan','1'),'attributes':dict(cell.attrib),
                'raw_markup':etree.tostring(cell,encoding='unicode',with_tail=False)})
        if cells:rows.append(cells)
    return rows

def xml_tables(root,pid,source_file,url):
    out=[]
    for index,el in enumerate(root.iter('table-wrap')):
        if any(tag(a)=='table-wrap' for a in el.iterancestors()):continue
        location=root.getroottree().getpath(el);rows=xml_cells(el)
        graphics=[x.get('{http://www.w3.org/1999/xlink}href','') for x in el.iter('graphic')]
        out.append({'id':pid+'_table_'+uid(location),'label':xt(el.find('label')) or f'Table {index+1}',
            'caption':xt(el.find('caption')),'notes':xt(el.find('table-wrap-foot')),'text':xt(el),
            'rows':rows,'section':xml_section(el),'location':location,'source_file':source_file,
            'source_url':url,'format':'JATS_XML','raw_markup':etree.tostring(el,encoding='unicode',with_tail=False),
            'media_references':graphics,'representation':'cells' if rows else 'source_markup_only',
            'semantic_relation_to_figures':'not_assigned'})
    return out

def html_tables(root,pid,source_file,url):
    out=[];seen={};wrappers=root.select('.zw-zsbg,.content-zw-biao')
    standalone=[t for t in root.find_all('table') if not t.find_parent('table') and not any(w in t.parents for w in wrappers)]
    for index,el in enumerate(wrappers+standalone):
        rows=[]
        for row in el.find_all('tr'):
            cells=[{'text':bt(c),'header':c.name=='th','rowspan':c.get('rowspan','1'),'colspan':c.get('colspan','1'),
                    'attributes':dict(c.attrs),'raw_markup':str(c)} for c in row.find_all(['td','th'],recursive=False)]
            if cells:rows.append(cells)
        identity=el.get('id') or (el.select_one('.table-responsive[id]') or {}).get('id')
        location='#'+identity if identity else f'body table container {index}'
        content_key=location+'|'+json.dumps(rows,sort_keys=True,ensure_ascii=False)
        if content_key in seen:
            seen[content_key].setdefault('duplicate_source_occurrences',[]).append(index)
            continue
        captions=el.select('.shitibiao,caption,.content-zw-biao-shuoming')
        notes=el.select('.table-foot,.table_foot,.table-note,.table_note,.biaozhu')
        residual=BeautifulSoup(str(el),'lxml')
        for node in list(residual.select('table,.shitibiao,.caption_title,.table_anchor,.biaotishi1,.content-zw-biao-shuoming,script,style')):
            if node.parent is not None:node.decompose()
        out.append({'id':pid+'_table_'+uid(content_key),'label':bt(el.select_one('.caption_title')) or identity or f'Table {index+1}',
            'caption':' '.join(bt(c) for c in captions),'notes':' '.join(bt(n) for n in notes) or bt(residual),'text':bt(el),
            'rows':rows,'section':html_section(el),'location':location,'source_file':source_file,'source_url':url,
            'format':'publisher_html','raw_markup':str(el),'media_references':html_media(el,url),
            'representation':'cells' if rows else 'source_markup_only','semantic_relation_to_figures':'not_assigned'})
        seen[content_key]=out[-1]
    return out

def extract_local(p,path):
    source_file=str(path).replace('\\','/')
    from .storage import ROOT
    source_file=str(path.relative_to(ROOT)).replace('\\','/')
    if p['source']=='pmc':
        root=etree.fromstring(path.read_bytes(),etree.XMLParser(resolve_entities=False,no_network=True))
        return xml_body(root,p['id']),xml_tables(root,p['id'],source_file,p['url'])
    soup=BeautifulSoup(path.read_bytes(),'lxml');root=soup.select_one('#et_article_right' if p['source']=='bioinfo' else '#art_content')
    if root is None:raise ValueError('body_root_not_found')
    return html_body(root,p['id'],p['source']),html_tables(root,p['id'],source_file,p['url'])

import json,re,zipfile,io
from collections import defaultdict,deque
from pathlib import Path
from lxml import etree
import pymupdf
from .storage import ROOT,DATA,atomic_json,connect,uid
from .rules import background

def attachment_text(p):
    """Parse downloaded supplementary text locally. It cannot satisfy direct main-figure evidence."""
    additional=[];supp_tables=[]
    old_ids=defaultdict(deque)
    for x in p['paragraphs']:
        if x.get('attachment_url'):old_ids[(x['attachment_url'],x['location'],x.get('text',''))].append(x['id'])
    occurrences=defaultdict(int)
    for i,a in enumerate(p['attachments']):
        if a['kind']!='supplement' or a.get('status')!='downloaded' or not a.get('path'):continue
        path=ROOT/a['path'];chunks=[]
        try:
            with path.open('rb') as stream:head=stream.read(5)
            if head==b'%PDF-':
                with pymupdf.open(path) as doc:
                    for page_no,page in enumerate(doc):
                        for block in page.get_text('blocks'):
                            text=re.sub(r'\s+',' ',block[4]).strip()
                            if text:chunks.append((f'page {page_no+1}, bbox {tuple(round(v,1) for v in block[:4])}',text))
            elif path.suffix.lower()=='.docx':
                with zipfile.ZipFile(path) as z:
                    root=etree.fromstring(z.read('word/document.xml'),etree.XMLParser(resolve_entities=False,no_network=True))
                    for j,node in enumerate(root.xpath('//*[local-name()="p"]')):
                        text=''.join(node.xpath('.//*[local-name()="t"]/text()'))
                        if text.strip():chunks.append((f'paragraph {j}',text))
                    for j,table in enumerate(root.xpath('//*[local-name()="tbl"]')):
                        rows=[]
                        for row in table.xpath('./*[local-name()="tr"]'):
                            cells=[]
                            for cell in row.xpath('./*[local-name()="tc"]'):
                                texts=[''.join(x.xpath('.//*[local-name()="t"]/text()')) for x in cell.xpath('./*[local-name()="p"]')]
                                span=cell.xpath('./*[local-name()="tcPr"]/*[local-name()="gridSpan"]/@*[local-name()="val"]')
                                cells.append({'text':'\n'.join(texts),'colspan':span[0] if span else '1','rowspan':'1','header':False,
                                    'raw_markup':etree.tostring(cell,encoding='unicode')})
                            rows.append(cells)
                        loc=a['path']+f'#table {j}'
                        supp_tables.append({'id':p['id']+'_table_'+uid(loc),'label':f'附件 {i+1} 表 {j+1}',
                            'caption':'','notes':'','text':'\n'.join(' | '.join(c['text'] for c in row) for row in rows),
                            'rows':rows,'section':'补充材料 / Supplementary material','location':loc,'source_file':a['path'],
                            'source_url':a['url'],'attachment_url':a['url'],'format':'DOCX','raw_markup':etree.tostring(table,encoding='unicode'),
                            'representation':'cells','layout_note':'原始 Word XML 保留合并设置；显示未重建纵向合并。','semantic_relation_to_figures':'not_assigned'})
            else:a['text_extraction']='not_applicable_or_unstructured';continue
            for j,(loc,text) in enumerate(chunks):
                location=a['path']+'#'+loc
                key=(a['url'],location,text);occurrences[key]+=1
                ident=old_ids[key].popleft() if old_ids[key] else p['id']+f'_supp{i}_'+uid(location+'\0'+text+'\0'+str(occurrences[key]))
                additional.append({'id':ident,
                  'text':text,'section':'补充材料 / Supplementary material','location':location,'refs':[],
                  'attachment_url':a['url'],'content_kind':'supplement_text','short_text':len(text)<30})
            a['text_extraction']='success';a['paragraphs_extracted']=len(chunks)
        except Exception as e:a['text_extraction']='failed';a['text_error']=str(e)[:250]
    p['paragraphs']=[x for x in p['paragraphs'] if not x.get('attachment_url')]+additional
    p['tables']=[t for t in p.get('tables',[]) if not t.get('attachment_url')]+supp_tables
    for f in p['figures']:
        if f['status']=='qualified':
            f['links']=[l for l in f['links'] if l['kind']=='explicit']+background(f,p['paragraphs'])
    return p

def enrich_all():
    from .storage import save_paper
    with connect() as c:papers=[json.loads(r[0]) for r in c.execute("SELECT data FROM papers WHERE status='qualified'")]
    count=0
    for p in papers:
        if any(a.get('kind')=='supplement' and a.get('status')=='downloaded' for a in p['attachments']):
            attachment_text(p);save_paper(p);count+=1
    print(json.dumps({'papers_supplement_text_processed':count}))

if __name__=='__main__':enrich_all()

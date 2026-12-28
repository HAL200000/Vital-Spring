from bs4 import BeautifulSoup
from lxml import etree
from collector.content import xml_body,xml_tables,html_body,html_tables
from collector.enrich import attachment_text

def test_xml_short_sentence_and_table_are_separate():
    root=etree.fromstring('<article><body><sec><title>Methods</title><p>P &lt; 0.05.</p><p> </p><table-wrap id="t1"><label>Table 1</label><caption><p>Samples</p></caption><table><tr><th colspan="2">Group</th></tr><tr><td>A</td><td>3</td></tr></table><table-wrap-foot><p>Paired.</p></table-wrap-foot></table-wrap><p>See <xref ref-type="fig" rid="f1 f2">Fig. 1</xref>.</p></sec></body></article>')
    paragraphs=xml_body(root,'p')
    assert [p['text'] for p in paragraphs]==['P < 0.05.','See Fig. 1.']
    assert paragraphs[-1]['id']=='p_p4'
    assert [r['target'] for r in paragraphs[-1]['refs']]==['f1','f2']
    tables=xml_tables(root,'p','source.xml','https://example.org')
    assert len(tables)==1 and tables[0]['notes']=='Paired.'
    assert tables[0]['rows'][0][0]['colspan']=='2'
    assert tables[0]['rows'][1][1]['text']=='3'

def test_html_no_heading_and_short_text_preserved():
    root=BeautifulSoup('<div id="art_content"><div class="content-zw-1"><p id="p0">Short.</p><h2 class="title-biaoti">方法</h2><p id="p1">第3天采样。</p></div><div class="zw-zsbg"><div class="caption_title">表1</div><div class="shitibiao">Sample counts</div><div class="table-responsive" id="T1"><table><tr><td rowspan="2">A</td><td>0</td></tr><tr><td></td></tr></table></div></div></div>','lxml').select_one('#art_content')
    assert [p['text'] for p in html_body(root,'p','chinagene')]==['Short.','第3天采样。']
    tables=html_tables(root,'p','source.html','https://example.org')
    assert len(tables)==1 and tables[0]['label']=='表1'
    assert tables[0]['rows'][0][0]['rowspan']=='2'
    assert tables[0]['rows'][1][0]['text']==''

def test_supplement_short_text_keeps_previous_ids(tmp_path,monkeypatch):
    import zipfile
    from collector import enrich
    monkeypatch.setattr(enrich,'ROOT',tmp_path)
    path=tmp_path/'s.docx'
    xml='<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Short.</w:t></w:r></w:p><w:p><w:r><w:t>A previously retained paragraph longer than thirty characters.</w:t></w:r></w:p></w:body></w:document>'
    with zipfile.ZipFile(path,'w') as z:z.writestr('word/document.xml',xml)
    p={'id':'p','paragraphs':[{'id':'old','text':'A previously retained paragraph longer than thirty characters.','attachment_url':'https://example.org/s.docx','location':'s.docx#paragraph 1'}],
       'attachments':[{'url':'https://example.org/s.docx','path':'s.docx','kind':'supplement','status':'downloaded'}],'figures':[]}
    attachment_text(p)
    assert len(p['paragraphs'])==2 and p['paragraphs'][1]['id']=='old'
    assert p['paragraphs'][0]['short_text']
    ids=[x['id'] for x in p['paragraphs']];attachment_text(p)
    assert ids==[x['id'] for x in p['paragraphs']]

def test_repeated_html_table_id_and_content_is_not_duplicated():
    markup='<div id="art_content">'+('<table id="T1"><tr><td>0</td></tr></table>'*2)+'</div>'
    root=BeautifulSoup(markup,'lxml').select_one('#art_content')
    tables=html_tables(root,'p','source.html','https://example.org')
    assert len(tables)==1 and tables[0]['duplicate_source_occurrences']==[1]

def test_broken_publisher_image_attribute_recovers_bounded_urls():
    from collector.content import html_media
    markup='''<img src='first.jpg&quot;&gt;&lt;inline-graphic xlink:href=&quot;second.jpg&quot;&gt;broken'/>'''
    assert html_media(markup,'https://example.org/paper/')==['https://example.org/paper/first.jpg','https://example.org/paper/second.jpg']

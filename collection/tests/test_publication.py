import pytest
from collector import parsers

def test_accepted_manuscript_needs_published_bibliography(tmp_path,monkeypatch):
    f=tmp_path/'list.xml';f.write_text('<r><CommonPrefixes><Prefix>PMC1.1/</Prefix></CommonPrefixes></r>')
    monkeypatch.setattr(parsers,'fetch',lambda url:f)
    record={'pmcid':'PMC1','version':1,'is_manuscript':True,'is_retracted':False,'is_pmc_openaccess':True}
    monkeypatch.setattr(parsers,'get_json',lambda url:dict(record))
    with pytest.raises(ValueError):parsers.pmc_metadata('PMC1')
    evidence={'doi':'10.1/test','journal':'Nature','firstPublicationDate':'2020-01-01','publication_types':['Journal Article','research-article']}
    assert parsers.pmc_metadata('PMC1',evidence)['is_manuscript'] is True
    evidence['publication_types']=['preprint']
    with pytest.raises(ValueError):parsers.pmc_metadata('PMC1',evidence)

def test_any_retracted_version_excludes_study(tmp_path,monkeypatch):
    f=tmp_path/'list.xml';f.write_text('<r><CommonPrefixes><Prefix>PMC1.1/</Prefix></CommonPrefixes><CommonPrefixes><Prefix>PMC1.2/</Prefix></CommonPrefixes></r>')
    monkeypatch.setattr(parsers,'fetch',lambda url:f)
    monkeypatch.setattr(parsers,'get_json',lambda url:{'version':1,'is_manuscript':False,'is_pmc_openaccess':True,'is_retracted':'PMC1.2' in url})
    with pytest.raises(ValueError,match='retracted'):parsers.pmc_metadata('PMC1')

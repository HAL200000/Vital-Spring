import json
from collector import storage

def paper(ident,n):
    return {'id':ident,'doi':'10.123/example','pmcid':'','title':'same study','source':'test',
      'url':'https://example.org/'+ident,'source_files':[],'language':'zh','domain':'human',
      'status':'qualified','paragraphs':[], 'figures':[
        {'id':ident+str(i),'label':str(i),'status':'qualified','caption':'caption','location':'test'}
        for i in range(n)]}

def test_duplicate_prefers_more_complete_source(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'DATA',tmp_path)
    monkeypatch.setattr(storage,'DB',tmp_path/'test.sqlite3')
    storage.init()
    assert storage.save_paper(paper('first',1))
    assert storage.save_paper(paper('second',2))
    with storage.connect() as c:
        assert c.execute("SELECT count(*) FROM papers WHERE status='qualified'").fetchone()[0]==1
        row=c.execute("SELECT status,data FROM figures WHERE paper_id='first'").fetchone()
        assert row['status']==json.loads(row['data'])['status']=='duplicate_source'
        assert c.execute("SELECT doi FROM papers WHERE id='first'").fetchone()[0]==''
    third=paper('third',1);third['doi']='https://doi.org/10.123/EXAMPLE'
    assert storage.save_paper(third) is False
    with storage.connect() as c:
        assert c.execute("SELECT count(*) FROM papers WHERE doi='10.123/example'").fetchone()[0]==1

def test_resave_preserves_foreign_keys(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'DATA',tmp_path)
    monkeypatch.setattr(storage,'DB',tmp_path/'test.sqlite3')
    storage.init()
    storage.save_paper(paper('first',1))
    storage.save_paper(paper('first',2))
    with storage.connect() as c:
        assert not c.execute('PRAGMA foreign_key_check').fetchall()
        assert c.execute('SELECT count(*) FROM figures').fetchone()[0]==2

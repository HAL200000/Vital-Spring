import contextlib, hashlib, json, os, re, sqlite3, threading
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
CONFIG = json.loads((ROOT / 'config.json').read_text('utf-8'))
DB = DATA / 'collection.sqlite3'

def now():
    return datetime.now(timezone.utc).isoformat()

def uid(value):
    return hashlib.sha256(value.encode()).hexdigest()[:20]

def atomic_json(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), 'utf-8')
    os.replace(temp, path)

def connect():
    DATA.mkdir(exist_ok=True)
    c = sqlite3.connect(DB, timeout=60)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA journal_mode=WAL')
    c.execute('PRAGMA foreign_keys=ON')
    return c

def init():
    with connect() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS candidates(id TEXT PRIMARY KEY, source TEXT, url TEXT, metadata TEXT,
          priority REAL, status TEXT DEFAULT 'pending', reason TEXT, updated TEXT);
        CREATE TABLE IF NOT EXISTS papers(id TEXT PRIMARY KEY, doi TEXT, pmcid TEXT, title TEXT,
          language TEXT, source TEXT, domain TEXT, status TEXT, data TEXT, updated TEXT);
        CREATE INDEX IF NOT EXISTS paper_doi ON papers(doi);
        CREATE UNIQUE INDEX IF NOT EXISTS unique_paper_doi ON papers(doi) WHERE doi<>'';
        CREATE UNIQUE INDEX IF NOT EXISTS unique_paper_pmcid ON papers(pmcid) WHERE pmcid<>'';
        CREATE TABLE IF NOT EXISTS figures(id TEXT PRIMARY KEY, paper_id TEXT, label TEXT,
          status TEXT, data TEXT, FOREIGN KEY(paper_id) REFERENCES papers(id));
        CREATE TABLE IF NOT EXISTS captions(figure_id TEXT PRIMARY KEY, text TEXT, location TEXT);
        CREATE TABLE IF NOT EXISTS paragraphs(id TEXT PRIMARY KEY, paper_id TEXT, section TEXT, text TEXT, location TEXT);
        CREATE TABLE IF NOT EXISTS links(figure_id TEXT, paragraph_id TEXT, kind TEXT, evidence TEXT,
          PRIMARY KEY(figure_id,paragraph_id,kind));
        CREATE TABLE IF NOT EXISTS attachments(id TEXT PRIMARY KEY, paper_id TEXT, data TEXT);
        CREATE TABLE IF NOT EXISTS article_tables(id TEXT PRIMARY KEY, paper_id TEXT, data TEXT);
        CREATE TABLE IF NOT EXISTS quality(id TEXT PRIMARY KEY, paper_id TEXT, data TEXT);
        CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, candidate_id TEXT, step TEXT, status TEXT, detail TEXT, time TEXT, version TEXT);
        CREATE TABLE IF NOT EXISTS downloads(url TEXT PRIMARY KEY, path TEXT, bytes INTEGER, sha256 TEXT, content_type TEXT, fetched TEXT);
        CREATE TABLE IF NOT EXISTS decisions(id TEXT PRIMARY KEY, decision TEXT, note TEXT, updated TEXT);
        CREATE TABLE IF NOT EXISTS discoveries(query TEXT PRIMARY KEY, state TEXT, updated TEXT);
        ''')

def add_candidate(source, url, meta, priority):
    ident = uid(meta.get('pmcid') or meta.get('doi') or url)
    with connect() as c:
        c.execute('INSERT OR IGNORE INTO candidates(id,source,url,metadata,priority,updated) VALUES(?,?,?,?,?,?)',
                  (ident, source, url, json.dumps(meta, ensure_ascii=False), priority, now()))
    return ident

def task(ident, step, status, detail=''):
    with connect() as c:
        c.execute('INSERT INTO tasks(candidate_id,step,status,detail,time,version) VALUES(?,?,?,?,?,?)',
                  (ident, step, status, str(detail)[:2000], now(), CONFIG['version']))

def finish_candidate(ident, status, reason=''):
    with connect() as c:
        c.execute('UPDATE candidates SET status=?,reason=?,updated=? WHERE id=?', (status,reason,now(),ident))

def save_paper(p):
    p['doi']=re.sub(r'^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)','',(p.get('doi') or '').strip(),flags=re.I).lower()
    p['pmcid']=(p.get('pmcid') or '').upper().strip()
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        # A shared DOI/PMCID is the identity, never a perceptual image hash.
        other = c.execute('SELECT id,status,data FROM papers WHERE id<>? AND ((doi<>\'\' AND doi=?) OR (pmcid<>\'\' AND pmcid=?))',
                          (p['id'],p.get('doi',''),p.get('pmcid',''))).fetchone()
        if other:
            old=json.loads(other['data'])
            score=lambda x:(x['status']=='qualified',sum(f['status']=='qualified' for f in x['figures']),len(x['paragraphs']))
            if score(p)>score(old):
                old['status']='duplicate';old['duplicate_of']=p['id']
                for f in old['figures']:
                    if f['status']=='qualified':f['status']='duplicate_source'
                c.execute("UPDATE papers SET doi='',pmcid='',status='duplicate',data=?,updated=? WHERE id=?",(json.dumps(old,ensure_ascii=False),now(),old['id']))
                for f in old['figures']:
                    c.execute('UPDATE figures SET status=?,data=? WHERE id=?',(f['status'],json.dumps(f,ensure_ascii=False),f['id']))
                c.execute("UPDATE candidates SET status='duplicate',reason=?,updated=? WHERE id=?",('better source: '+p['id'],now(),old['id']))
                p.setdefault('alternate_sources',[]).append({'id':old['id'],'source':old['source'],'url':old['url'],'files':old['source_files']})
                atomic_json(DATA/'papers'/old['id']/'record.json',old)
            else:
                p['status']='duplicate';p['duplicate_of']=other['id']
                old.setdefault('alternate_sources',[]).append({'id':p['id'],'source':p['source'],'url':p['url'],'files':p['source_files']})
                c.execute('UPDATE papers SET data=?,updated=? WHERE id=?',(json.dumps(old,ensure_ascii=False),now(),old['id']))
                c.execute("UPDATE candidates SET status='duplicate',reason=?,updated=? WHERE id=?",('same study identifier: '+other['id'],now(),p['id']))
                atomic_json(DATA/'papers'/p['id']/'record.json',p)
                atomic_json(DATA/'papers'/old['id']/'record.json',old)
                return False
        c.execute('INSERT OR REPLACE INTO papers VALUES(?,?,?,?,?,?,?,?,?,?)',
                  (p['id'],p.get('doi',''),p.get('pmcid',''),p['title'],p['language'],p['source'],p['domain'],p['status'],json.dumps(p,ensure_ascii=False),now()))
        old = [r[0] for r in c.execute('SELECT id FROM figures WHERE paper_id=?',(p['id'],))]
        for fid in old:
            c.execute('DELETE FROM links WHERE figure_id=?',(fid,)); c.execute('DELETE FROM captions WHERE figure_id=?',(fid,))
        c.execute('DELETE FROM figures WHERE paper_id=?',(p['id'],))
        c.execute('DELETE FROM paragraphs WHERE paper_id=?',(p['id'],))
        for para in p['paragraphs']:
            c.execute('INSERT INTO paragraphs VALUES(?,?,?,?,?)',(para['id'],p['id'],para['section'],para['text'],para['location']))
        for fig in p['figures']:
            c.execute('INSERT INTO figures VALUES(?,?,?,?,?)',(fig['id'],p['id'],fig['label'],fig['status'],json.dumps(fig,ensure_ascii=False)))
            c.execute('INSERT OR REPLACE INTO captions VALUES(?,?,?)',(fig['id'],fig['caption'],fig['location']))
            for link in fig.get('links',[]):
                c.execute('INSERT OR REPLACE INTO links VALUES(?,?,?,?)',(fig['id'],link['paragraph_id'],link['kind'],json.dumps(link,ensure_ascii=False)))
        c.execute('DELETE FROM attachments WHERE paper_id=?',(p['id'],))
        for a in p.get('attachments',[]):
            c.execute('INSERT OR REPLACE INTO attachments VALUES(?,?,?)',(uid(p['id']+a['url']),p['id'],json.dumps(a,ensure_ascii=False)))
        c.execute('DELETE FROM article_tables WHERE paper_id=?',(p['id'],))
        for table in p.get('tables',[]):
            c.execute('INSERT INTO article_tables VALUES(?,?,?)',(table['id'],p['id'],json.dumps(table,ensure_ascii=False)))
        c.execute('INSERT OR REPLACE INTO quality VALUES(?,?,?)',(p['id'],p['id'],json.dumps(p.get('quality',{}),ensure_ascii=False)))
    atomic_json(DATA/'papers'/p['id']/'record.json',p)
    finish_candidate(p['id'],p['status'])
    return True

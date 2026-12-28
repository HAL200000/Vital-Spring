import argparse,json,mimetypes,re
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit,unquote
from .storage import ROOT,DATA,connect,init,now
from .pipeline import statistics

def summaries():
    with connect() as c:
        papers=[json.loads(r[0]) for r in c.execute('SELECT data FROM papers')]
        decisions={r['id']:dict(r) for r in c.execute('SELECT * FROM decisions')}
    rows=[]
    for p in papers:
        figs=[f for f in p['figures'] if f['status']=='qualified']
        issues=[]
        if p.get('source_version_type')=='author_accepted_manuscript':issues.append('作者接受稿版本')
        if any(a['status']=='failed' for a in p['attachments']):issues.append('附件缺失')
        if not any(re.search(r'method|方法|材料与|实验设计|实验过程',x['section'],re.I) for x in p['paragraphs']):issues.append('方法章节未识别')
        if p.get('quality',{}).get('duplicate_figures'):issues.append('疑似重复')
        if p['status']!='qualified':issues.append(p.get('quality',{}).get('reason','未满足核心要求'))
        rows.append({'id':p['id'],'title':p['title'],'language':p['language'],'source':p['source'],'domain':p['domain'],
          'journal':p.get('journal',''),'year':p.get('year',''),'status':p['status'],'doi':p.get('doi',''),'pmcid':p.get('pmcid',''),
          'count':len(figs),'types':sorted(set(t for f in figs for t in f['types'])),
          'complexity':max((f['complexity']['score'] for f in figs),default=0),
          'levels':sorted(set(f['complexity']['level'] for f in figs)),
          'thumbnail':figs[0].get('thumbnail') if figs else None,'issues':issues,
          'citations':p['discovery_metadata'].get('citedByCount'), 'decision':decisions.get(p['id']),
          'core_selected':p.get('core_selected',p['status']=='qualified')})
    rows.sort(key=lambda p:(not any(x!='作者接受稿版本' for x in p['issues']),not bool(p['issues']),p['status']!='qualified',-p['complexity'],p['title']))
    return rows

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def allowed(self):
        return self.headers.get('Host','').split(':')[0] in ['127.0.0.1','localhost']
    def send_data(self,data,content='application/json; charset=utf-8',status=200,download=None):
        raw=json.dumps(data,ensure_ascii=False).encode() if not isinstance(data,bytes) else data
        self.send_response(status);self.send_header('Content-Type',content);self.send_header('Content-Length',str(len(raw)))
        self.send_header('X-Content-Type-Options','nosniff')
        if download:self.send_header('Content-Disposition','attachment; filename="'+download+'"')
        self.end_headers();self.wfile.write(raw)
    def do_GET(self):
        if not self.allowed():self.send_error(403);return
        path=unquote(urlsplit(self.path).path)
        if path=='/api/summary':self.send_data(statistics());return
        if path=='/api/papers':self.send_data(summaries());return
        if path=='/api/decisions':
            with connect() as c:rows=[dict(r) for r in c.execute('SELECT * FROM decisions')]
            self.send_data(rows,download='review_decisions.json');return
        if path.startswith('/api/paper/'):
            ident=path.rsplit('/',1)[-1]
            with connect() as c:r=c.execute('SELECT data FROM papers WHERE id=?',(ident,)).fetchone();d=c.execute('SELECT * FROM decisions WHERE id=?',(ident,)).fetchone()
            if r:
                p=json.loads(r[0]);p['decision']=dict(d) if d else None;self.send_data(p)
            else:self.send_error(404)
            return
        if path.startswith('/files/'):
            target=(ROOT/path[7:]).resolve()
            if not any(target.is_relative_to((DATA/name).resolve()) for name in ['papers','cache']) or not target.is_file():self.send_error(404);return
            mime=mimetypes.guess_type(str(target))[0] or 'application/octet-stream'
            download=target.name if target.suffix.lower() in ['.html','.htm','.shtml','.xhtml','.xml','.json','.svg'] or mime in ['text/html','application/xhtml+xml','application/xml','text/xml'] else None
            self.send_data(target.read_bytes(),mime,download=download);return
        if path in ['/','/app.js','/tables.js','/style.css']:
            target=ROOT/'review'/('index.html' if path=='/' else path[1:])
            self.send_data(target.read_bytes(),mimetypes.guess_type(str(target))[0]+'; charset=utf-8');return
        self.send_error(404)
    def do_POST(self):
        if not self.allowed() or self.path!='/api/decision' or self.headers.get('Content-Type')!='application/json':self.send_error(403);return
        origin=self.headers.get('Origin')
        if origin and urlsplit(origin).netloc!=self.headers.get('Host'):self.send_error(403);return
        n=int(self.headers.get('Content-Length',0))
        if n>20000:self.send_error(413);return
        try:
            d=json.loads(self.rfile.read(n));ident=d['id'];decision=d['decision'];note=str(d.get('note',''))[:10000]
            if decision not in ['keep','exclude','revise','unreviewed']:raise ValueError('invalid decision')
            with connect() as c:
                if not c.execute('SELECT 1 FROM papers WHERE id=?',(ident,)).fetchone():raise ValueError('unknown paper')
                c.execute('INSERT OR REPLACE INTO decisions VALUES(?,?,?,?)',(ident,decision,note,now()))
            self.send_data({'saved':True,'id':ident})
        except (ValueError,KeyError):self.send_error(400)

if __name__=='__main__':
    init();p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=8765);a=p.parse_args()
    print(f'Review: http://127.0.0.1:{a.port}',flush=True)
    ThreadingHTTPServer(('127.0.0.1',a.port),Handler).serve_forever()

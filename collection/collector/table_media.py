"""Preserve source images referenced by core article tables, without OCR."""
import hashlib,json
from pathlib import Path
from urllib.parse import urlsplit
from PIL import Image
from .storage import ROOT,DATA,connect,save_paper,atomic_json,now,uid
from .net import fetch,begin_paper,https_url
from .content import html_media

def acquire():
    with connect() as c:papers=[json.loads(r[0]) for r in c.execute("SELECT data FROM papers WHERE status='qualified'")]
    results=[]
    for p in papers:
        changed=False
        urls={Path(urlsplit(u).path).name:https_url(u) for u in p.get('cloud_metadata',{}).get('media_urls',[])}
        for t in p.get('tables',[]):
            if t.get('format')=='publisher_html':
                refs=html_media(t['raw_markup'],t['source_url'])
                if refs!=t.get('media_references',[]):t['media_references']=refs;changed=True
            if not t.get('media_references'):continue
            t['media']=[];changed=True
            for ref in t['media_references']:
                url=ref if ref.startswith(('http://','https://')) else urls.get(Path(ref).name)
                record={'reference':ref,'url':url,'status':'failed'}
                try:
                    if not url:raise ValueError('source_media_url_not_found')
                    begin_paper()
                    path=fetch(url,DATA/'papers'/p['id']/'tables'/(uid(url)+Path(urlsplit(url).path).suffix))
                    with Image.open(path) as im:im.verify()
                    record.update(status='downloaded',path=str(path.relative_to(ROOT)).replace('\\','/'),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),bytes=path.stat().st_size)
                except Exception as e:record['error']=str(e)[:400]
                t['media'].append(record);results.append({'paper_id':p['id'],'table_id':t['id'],**record})
                print(json.dumps({'table':t['id'],'status':record['status'],'error':record.get('error')},ensure_ascii=True),flush=True)
        if changed:save_paper(p)
    report={'generated':now(),'media_count':len(results),'downloaded':sum(r['status']=='downloaded' for r in results),'results':results}
    atomic_json(ROOT/'reports/content_restoration/table_media.json',report)
    if report['downloaded']!=len(results):raise SystemExit(1)

if __name__=='__main__':acquire()

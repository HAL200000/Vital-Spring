"""Download supplementary materials after core collection, without blocking paper discovery."""
import argparse,concurrent.futures,hashlib,json
from pathlib import Path
from urllib.parse import urlsplit
from .storage import ROOT,DATA,CONFIG,connect,save_paper,task
from .net import fetch,begin_paper

def acquire(pid,a):
    begin_paper();a=dict(a)
    try:
        ext=Path(urlsplit(a['url']).path).suffix
        if not ext or len(ext)>8:ext='.pdf' if a['kind']=='article_pdf' else '.bin'
        name=hashlib.sha256(a['url'].encode()).hexdigest()[:12]+ext
        path=fetch(a['url'],DATA/'papers'/pid/'attachments'/name)
        with path.open('rb') as stream:head=stream.read(2000)
        if a['kind']=='article_pdf' and not head.startswith(b'%PDF-'):
            raise ValueError('publisher_verification_required; skipped' if b'_guard/' in head or b'captcha' in head else 'not_a_PDF')
        a.update(status='downloaded',path=str(path.relative_to(ROOT)),bytes=path.stat().st_size)
        a.pop('error',None)
    except Exception as e:a.update(status='failed',error=str(e)[:400])
    task(pid,'attachment',a['status'],a['url']+' '+a.get('error',''))
    return a

def download_all(retry_failed=False):
    with connect() as c:papers={r['id']:json.loads(r['data']) for r in c.execute("SELECT id,data FROM papers WHERE status='qualified'")}
    jobs=[];remaining={}
    for pid,p in papers.items():
        for index,a in enumerate(p['attachments']):
            if a.get('status')=='failed' and not retry_failed:continue
            if a.get('status')=='downloaded' and a.get('path') and (ROOT/a['path']).is_file():continue
            jobs.append((pid,index,a));remaining[pid]=remaining.get(pid,0)+1
    done=0;failed=0
    with concurrent.futures.ThreadPoolExecutor(max_workers=CONFIG['workers']) as pool:
        futures={pool.submit(acquire,pid,a):(pid,index) for pid,index,a in jobs}
        for future in concurrent.futures.as_completed(futures):
            pid,index=futures[future];a=future.result();papers[pid]['attachments'][index]=a
            done+=1;failed+=a['status']=='failed';remaining[pid]-=1
            if remaining[pid]==0:save_paper(papers[pid])
            if done%25==0:print(json.dumps({'attachment_tasks_done':done,'total':len(jobs),'failed':failed}),flush=True)
    print(json.dumps({'attachment_phase_complete':done,'failed':failed}),flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--retry-failed',action='store_true');args=parser.parse_args();download_all(args.retry_failed)

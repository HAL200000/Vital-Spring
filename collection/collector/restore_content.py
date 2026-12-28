"""Offline, resumable content preservation migration. Does not change figure eligibility."""
import argparse,json,sqlite3,time,os
from collections import Counter
from .storage import ROOT,DATA,DB,CONFIG,connect,init,save_paper,atomic_json,now
from .content import extract_local
from .enrich import attachment_text

def restore(limit=0,refresh_tables=False):
    init();started=time.monotonic();stamp=now();report_dir=ROOT/'reports'/'content_restoration';report_dir.mkdir(exist_ok=True)
    backup=report_dir/'before_restoration.sqlite3'
    if not backup.exists():
        with connect() as source,sqlite3.connect(backup) as dest:source.backup(dest)
    with connect() as c:papers=[json.loads(r[0]) for r in c.execute('SELECT data FROM papers ORDER BY id')]
    if limit:papers=papers[:limit]
    counts=Counter();errors=[];unchanged=[];table_issues=[]
    for p in papers:
        if p.get('content_retention_version')==CONFIG['version'] and not refresh_tables:counts['already_restored']+=1;continue
        counts['examined']+=1
        try:
            if not p.get('source_files'):counts['no_source_files']+=1;continue
            if refresh_tables:
                if p['source']=='pmc':continue
                _,tables=extract_local(p,ROOT/p['source_files'][0])
                tables += [t for t in p.get('tables',[]) if t.get('attachment_url')]
                if tables!=p.get('tables',[]):
                    p['tables']=tables
                    p['quality'].setdefault('content_retention',{})['tables']=len(tables)
                    save_paper(p);counts['tables_refreshed_papers']+=1
                continue
            oldmain={x['id']:x for x in p['paragraphs'] if not x.get('attachment_url')}
            oldsupp={x['id']:x for x in p['paragraphs'] if x.get('attachment_url')}
            old_direct={f['id']:[l for l in f.get('links',[]) if l['kind'] in ['explicit','supporting_co_reference']] for f in p['figures']}
            try:main,tables=extract_local(p,ROOT/p['source_files'][0])
            except ValueError as e:
                if str(e)=='body_root_not_found' and not oldmain:counts['no_supported_body']+=1;continue
                raise
            newmain={x['id']:x for x in main}
            if any(newmain[k]['text']!=x['text'] for k,x in oldmain.items() if k in newmain):raise ValueError('existing_paragraph_text_changed')
            preserved=[x for k,x in oldmain.items() if k not in newmain]
            if preserved:unchanged.append({'paper_id':p['id'],'legacy_paragraphs_retained':len(preserved)})
            p['paragraphs']=main+preserved+list(oldsupp.values())
            p['tables']=tables+[t for t in p.get('tables',[]) if t.get('attachment_url')]
            if p['status']=='qualified' and any(a.get('kind')=='supplement' and a.get('status')=='downloaded' for a in p['attachments']):
                attachment_text(p)
                byid={x['id']:x for x in p['paragraphs']}
                # A transient extraction failure must not erase previously preserved content.
                p['paragraphs'].extend(x for k,x in oldsupp.items() if k not in byid)
                if any(byid[k]['text']!=x['text'] for k,x in oldsupp.items() if k in byid):raise ValueError('existing_supplement_text_changed')
            for f in p['figures']:
                assert old_direct[f['id']]==[l for l in f.get('links',[]) if l['kind'] in ['explicit','supporting_co_reference']]
            ids={x['id'] for x in p['paragraphs']}
            if len(ids)!=len(p['paragraphs']):raise ValueError('duplicate_paragraph_ids')
            if any(l['paragraph_id'] not in ids for f in p['figures'] for l in f.get('links',[])):raise ValueError('orphan_link')
            if len({t['id'] for t in p['tables']})!=len(p['tables']):raise ValueError('duplicate_table_ids')
            for t in p['tables']:
                if t['representation']!='cells':table_issues.append({'paper_id':p['id'],'table_id':t['id'],'media_references':t.get('media_references',[])})
            restored=len(set(newmain)-set(oldmain));supp_added=sum(bool(x.get('attachment_url')) and x['id'] not in oldsupp for x in p['paragraphs'])
            p['content_retention_version']=CONFIG['version']
            p['quality']['content_retention']={'updated':stamp,'main_added':restored,'supplement_added':supp_added,
                'tables':len(p['tables']),'length_filter_disabled':True,'figure_eligibility_unchanged':True,
                'scope':'body paragraph nodes and source table containers; source files remain authoritative'}
            save_paper(p)
            counts['updated']+=1;counts['main_paragraphs_added']+=restored;counts['supplement_blocks_added']+=supp_added
            counts['tables_saved']+=len(p['tables']);counts['papers_with_tables']+=bool(p['tables'])
            if p['status']=='qualified':
                counts['core_updated']+=1;counts['core_main_added']+=restored;counts['core_supplement_added']+=supp_added;counts['core_tables']+=len(p['tables'])
        except Exception as e:errors.append({'paper_id':p['id'],'error':str(e)[:300]})
        if counts['examined']%100==0:print(json.dumps({'progress':dict(counts),'errors':len(errors)}),flush=True)
    result={'generated':now(),'counts':dict(counts),'errors':errors,'legacy_preserved':unchanged,
        'tables_without_cells':table_issues,'backup':str(backup.relative_to(ROOT)), 'elapsed_seconds':round(time.monotonic()-started,1)}
    atomic_json(report_dir/('table_refresh.json' if refresh_tables else 'restoration.json'),result)
    print(json.dumps({'completed':dict(counts),'errors':len(errors),'tables_without_cells':len(table_issues)}),flush=True)
    if errors:raise SystemExit(1)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--limit',type=int,default=0);parser.add_argument('--refresh-tables',action='store_true');args=parser.parse_args()
    with (DATA/'pipeline.lock').open('a+b') as lock:
        lock.seek(0);lock.write(b'0');lock.flush();lock.seek(0)
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        restore(args.limit,args.refresh_tables)

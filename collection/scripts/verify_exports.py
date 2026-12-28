"""Validate delivered records, normalized tables and local paths against SQLite."""
import csv,json,re
from datetime import date
from collector.storage import ROOT,connect,atomic_json,now
from collector.export import portable

dest=ROOT/'exports';errors=[];counts={}
def check(ok,detail):
    if not ok:errors.append(detail)
with connect() as c:
    check(not list(c.execute('PRAGMA foreign_key_check')),'sqlite_foreign_keys')
    check(c.execute('PRAGMA integrity_check').fetchone()[0]=='ok','sqlite_integrity')
    db={r['id']:portable(json.loads(r['data'])) for r in c.execute("SELECT id,data FROM papers WHERE status='qualified'")}
    for name in ['candidates','papers','figures','captions','paragraphs','links','attachments','article_tables','quality','tasks','downloads','decisions']:
        count=0
        with (dest/(name+'.jsonl')).open(encoding='utf-8') as stream:
            for line in stream:json.loads(line);count+=1
        counts[name]=count
        check(count==c.execute('SELECT count(*) FROM '+name).fetchone()[0],name+'_row_count')
core=[json.loads(line) for line in (dest/'core_records.jsonl').open(encoding='utf-8')]
check({p['id'] for p in core}==set(db),'core_ids')
check(len(core)==len(db),'core_duplicate_ids')
qualified_figures=0;paths=set()
for p in core:
    check(p==db.get(p['id']),p['id']+':export_db_mismatch')
    if p['source']=='pmc':
        check(p['article_type'] in ['research-article','brief-report','case-report','methods','data-paper'],p['id']+':nonoriginal_publication_type')
        cloud=p['cloud_metadata']
        check(not cloud.get('is_retracted') and not any(v.get('is_retracted') for v in cloud.get('available_versions',[])),p['id']+':retracted_version')
        if cloud.get('is_manuscript'):
            e=p.get('publication_evidence',{});types=e.get('publication_types') or []
            check(bool(e.get('doi') and e.get('journal') and e.get('firstPublicationDate') and e['firstPublicationDate']<=date.today().isoformat()),p['id']+':missing_published_AAM_evidence')
            check(any(t.lower() in ['journal article','research-article'] for t in types) and not any(re.search(r'review|preprint|retract',t,re.I) for t in types),p['id']+':nonoriginal_AAM')
    paras={x['id']:x for x in p['paragraphs']}
    qualified=[f for f in p['figures'] if f['status']=='qualified']
    check(bool(qualified),p['id']+':no_target_figure')
    check(any(set(f['directions']) & {'expression','enrichment','cell_state'} for f in qualified),p['id']+':no_core_direction')
    qualified_figures+=len(qualified)
    paths.update(p['source_files'])
    for f in p['figures']:
        if f['status'] not in ['qualified','supporting']:continue
        paths.add(f['path'])
        if f.get('thumbnail'):paths.add(f['thumbnail'])
        check(bool(f['caption'].strip()),f['id']+':empty_caption')
        check(all(l['paragraph_id'] in paras for l in f['links']),f['id']+':orphan_link')
        if f['status']=='qualified':
            direct=[l for l in f['links'] if l['kind']=='explicit']
            check(bool(direct),f['id']+':no_explicit_link')
            check(all(not paras[l['paragraph_id']].get('attachment_url') for l in direct if l['paragraph_id'] in paras),f['id']+':supplement_as_direct_body')
    for a in p['attachments']:
        check(a['status'] in ['downloaded','failed'],p['id']+':unfinished_attachment')
        if a['status']=='downloaded':paths.add(a['path'])
    for t in p.get('tables',[]):
        paths.add(t['source_file'])
        for m in t.get('media',[]):
            if m.get('status')=='downloaded':paths.add(m['path'])
for path in paths:check((ROOT/path).is_file(),'missing_path:'+path)
with (dest/'review_index.csv').open(encoding='utf-8-sig',newline='') as stream:csv_rows=list(csv.DictReader(stream))
check({r['id'] for r in csv_rows}==set(db),'csv_ids')
stats=json.loads((ROOT/'reports'/'final_statistics.json').read_text('utf-8'))
manifest=json.loads((dest/'manifest.json').read_text('utf-8'))
check(manifest['core_articles']==len(core)==stats['qualified_articles'],'manifest_statistics_core_count')
check(stats['qualified_figures']==qualified_figures,'statistics_figure_count')
groups=json.loads((dest/'figure_groups.json').read_text('utf-8'))
for g in groups:
    p=db[g['paper_id']];figs={f['id']:f for f in p['figures']}
    check(len(set(g['figure_ids']))>=2,'group_size:'+g['paragraph_id'])
    check(all(fid in figs and any(l['paragraph_id']==g['paragraph_id'] and l['kind'] in ['explicit','supporting_co_reference'] for l in figs[fid]['links']) for fid in g['figure_ids']),'group_reference:'+g['paragraph_id'])
result={'generated':now(),'core_articles':len(core),'qualified_figures':qualified_figures,'local_paths_checked':len(paths),'normalized_table_rows':counts,'figure_groups':len(groups),'failures':errors}
atomic_json(ROOT/'reports'/'export_integrity.json',result)
print(json.dumps(result,ensure_ascii=True)[:5000])
raise SystemExit(bool(errors))

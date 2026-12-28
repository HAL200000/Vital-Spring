import csv,json,hashlib,re
from collections import Counter,defaultdict
from .storage import ROOT,DATA,connect,atomic_json,now
from .pipeline import statistics

def portable(value,key=''):
    if isinstance(value,dict):return {k:portable(v,k) for k,v in value.items()}
    if isinstance(value,list):return [portable(v,key) for v in value]
    if isinstance(value,str) and key in ['path','thumbnail','source_files','source_file','files','original_lowres_path','source','location'] and value.startswith('data\\'):
        return value.replace('\\','/')
    return value

def export():
    dest=ROOT/'exports';dest.mkdir(exist_ok=True)
    with connect() as c:
        papers=[json.loads(r[0]) for r in c.execute('SELECT data FROM papers')]
        for table in ['candidates','papers','figures','captions','paragraphs','links','attachments','article_tables','quality','tasks','downloads','decisions']:
            with (dest/(table+'.jsonl')).open('w',encoding='utf-8') as f:
                for r in c.execute('SELECT * FROM '+table):
                    row=dict(r)
                    for k in ['data','metadata','evidence']:
                        if k in row and row[k]:
                            try:row[k]=json.loads(row[k])
                            except ValueError:pass
                    f.write(json.dumps(portable(row),ensure_ascii=False)+'\n')
        candidates=[dict(r) for r in c.execute("SELECT id,source,url,status,reason FROM candidates WHERE status IN ('failed','auxiliary','excluded','duplicate')")]
        first=c.execute('SELECT min(time) FROM tasks').fetchone()[0]
    core=[p for p in papers if p['status']=='qualified' and p.get('core_selected',True)]
    with (dest/'core_records.jsonl').open('w',encoding='utf-8') as f:
        for p in core:f.write(json.dumps(portable(p),ensure_ascii=False)+'\n')
    with (dest/'review_index.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['id','title','language','journal','year','domain','doi','pmcid','figures','types','complexity','url'])
        writer.writeheader()
        for p in core:
            figs=[x for x in p['figures'] if x['status']=='qualified']
            r={k:p.get(k,'') for k in writer.fieldnames};r['figures']=len(figs);r['types']=';'.join(sorted(set(t for x in figs for t in x['types'])))
            r['complexity']=max((x['complexity']['score'] for x in figs),default=0);writer.writerow(r)
    atomic_json(dest/'noncore_manifest.json',candidates)
    groups=[]
    for p in core:
        co=defaultdict(list)
        for fig in p['figures']:
            if fig['status'] in ['qualified','supporting']:
                for l in fig['links']:
                    if l['kind'] in ['explicit','supporting_co_reference']:co[l['paragraph_id']].append(fig['id'])
        for pid,figs in co.items():
            if len(figs)>=2:groups.append({'paper_id':p['id'],'paragraph_id':pid,'figure_ids':figs,'roles':{f['id']:f['status'] for f in p['figures'] if f['id'] in figs},'basis':'shared_explicit_paragraph','biological_relationship_validated':False})
    atomic_json(dest/'figure_groups.json',groups)
    stats=statistics();stats['selected_core_articles']=len(core);stats['first_task_time']=first
    stats['manually_reviewed']=0
    with connect() as c:stats['manually_reviewed']=c.execute("SELECT count(*) FROM decisions WHERE decision<>'unreviewed'").fetchone()[0]
    atomic_json(ROOT/'reports'/'final_statistics.json',stats)
    atomic_json(dest/'manifest.json',{'created':now(),'core_records':'core_records.jsonl','normalized_tables':'*.jsonl',
      'implementation_sha256':hashlib.sha256(b''.join(p.name.encode()+p.read_bytes() for p in sorted((ROOT/'collector').glob('*.py')))).hexdigest(),
      'images':'../data/papers/<paper_id>/images/','original_fulltexts':'../data/papers/<paper_id>/source.xml or source.html',
      'core_articles':len(core),'study_split_created':False,'paid_model_calls':0,
      'warning':'自动通过不等于人工科学验证；candidate_* 关联只是同篇检索候选；感知哈希不用于自动删除。'})
    atomic_json(dest/'config_snapshot.json',json.loads((ROOT/'config.json').read_text('utf-8')))
    print(json.dumps({'exported_core':len(core),'directory':str(dest)},ensure_ascii=True))
    return stats

if __name__=='__main__':export()

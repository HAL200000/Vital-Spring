import argparse,concurrent.futures,hashlib,json,os,re,time,traceback
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit
from PIL import Image,ImageOps,ImageStat
from .storage import CONFIG,DATA,ROOT,connect,init,now,atomic_json,task,finish_candidate,save_paper
from .net import fetch,begin_paper
from .parsers import parse_magtech,parse_pmc
from .rules import classify,directions,direct_link,complexity,background
from .journals import journal_evidence

def image_check(fig,pid,existing_path=None):
    ext=Path(urlsplit(fig['image_url']).path).suffix.lower()
    if ext not in ['.jpg','.jpeg','.png','.gif','.tif','.tiff','.webp']:ext='.img'
    path=existing_path or fetch(fig['image_url'],DATA/'papers'/pid/'images'/(re.sub(r'[^a-zA-Z0-9_-]','_',fig['source_id'])+ext))
    with Image.open(path) as im:im.verify()
    with Image.open(path) as im:
        im.load();w,h=im.size
        if max(w,h)<CONFIG['min_image_long_side'] or min(w,h)<CONFIG['min_image_short_side']:
            raise ValueError(f'image_too_small:{w}x{h}')
        rgb=im.convert('RGB')
        if sum(ImageStat.Stat(rgb.resize((64,64))).stddev)<3:raise ValueError('image_nearly_blank')
        thumb=DATA/'papers'/pid/'thumbnails'/(re.sub(r'[^a-zA-Z0-9_-]','_',fig['source_id'])+'.jpg')
        thumb.parent.mkdir(exist_ok=True);rgb.thumbnail((1000,1000));rgb.save(thumb,quality=88)
        gray=ImageOps.grayscale(im).resize((9,8));px=list(gray.get_flattened_data())
        dhash=sum((px[y*9+x]>px[y*9+x+1])<<(y*8+x) for y in range(8) for x in range(8))
    fig.update(path=str(path.relative_to(ROOT)),thumbnail=str(thumb.relative_to(ROOT)),width=w,height=h,
      sha256=hashlib.sha256(path.read_bytes()).hexdigest(),perceptual_hash=f'{dhash:016x}')
    fig['quality']={'decode':True,'size_check':True,'native_complete_figure':True,
       'caption_mapping':'publisher_structure','visual_content_verified':False,
       'limitation':'自动检查不保证图内文字可读性及所有边缘完整；整图取自出版方原始媒体，未裁切。'}

def process(row):
    begin_paper()
    ident=row['id'];meta=json.loads(row['metadata']);finish_candidate(ident,'running');task(ident,'parse','started')
    try:
        if row['source']=='bioinfo':
            from .bioinfo import parse
            p=parse(row,meta)
        else:p=parse_pmc(row,meta) if row['source']=='pmc' else parse_magtech(row,meta)
        task(ident,'parse','success',f'{len(p["paragraphs"])} paragraphs, {len(p["figures"])} figures')
        if p.get('excluded_reason'):
            p['status']='excluded';p['quality']['reason']=p['excluded_reason'];save_paper(p);return ident,p['status'],p['excluded_reason']
        evidence=journal_evidence(p.get('journal'))
        p['quality']['journal_selection']=evidence
        if evidence['status']!='eligible':
            reason='journal_'+evidence['status']
            p['status']='auxiliary';p['quality']['reason']=reason
            save_paper(p);return ident,p['status'],reason
        if not p['paragraphs']:
            p['status']='auxiliary';p['quality']['reason']='no_body_paragraphs';save_paper(p);return ident,p['status'],'no_body_paragraphs'
        context=p['title']+' '+' '.join(z['text'] for z in p['paragraphs'][:8])
        for fig in p['figures']:
            hits=classify(fig['caption'],context);fig['type_evidence']=hits;fig['types']=[h['type'] for h in hits]
            fig['directions']=directions(fig['types']);fig['links']=[]
            if fig.get('whole_figure_media_uncertain'):
                fig['status']='skipped';fig['skip_reason']='multiple_distinct_media_no_verified_complete_figure';continue
            if not hits:fig['status']='non_target';continue
            if len(fig['caption'])<20:fig['status']='skipped';fig['skip_reason']='caption_too_short';continue
            linked=[]
            for para in p['paragraphs']:
                link=direct_link(fig,para)
                if link:fig['links'].append(link);linked.append(para)
            fig['complexity']=complexity(fig,linked)
            if not linked:
                fig['status']='skipped';fig['skip_reason']='no_reliable_target_panel_body_link';continue
            fig['links'].extend(background(fig,p['paragraphs'],CONFIG['background_per_category']))
            try:
                image_check(fig,ident);fig['status']='qualified'
            except Exception as e:
                original_error=str(e)
                if original_error.startswith('image_too_small'):
                    try:
                        from .pdf_fallback import recover
                        recovered=recover(p,fig);image_check(fig,ident,recovered);fig['status']='qualified'
                        task(ident,'pdf_image_fallback','success',fig['label']);continue
                    except Exception as fallback_error:original_error+='; PDF fallback: '+str(fallback_error)
                fig['status']='skipped';fig['skip_reason']=original_error[:400];task(ident,'image','failed',fig['skip_reason'])
        qualified=[f for f in p['figures'] if f['status']=='qualified' and set(f['directions'])-{'supplement'}]
        p['status']='qualified' if qualified else 'auxiliary'
        p['quality'].update(target_figures=sum(bool(f.get('types')) for f in p['figures']),qualified_figures=len(qualified),
          generated_check=True,manual_review='not_reviewed',content_matches_not_guaranteed=True)
        if p['status']=='qualified':
            # Companion figures share an exact source paragraph with a core figure.
            # They remain references, never evidence for satisfying core eligibility.
            para_targets={}
            for target in qualified:
                for link in target['links']:
                    if link['kind']=='explicit':para_targets.setdefault(link['paragraph_id'],[]).append(target['id'])
            for fig in p['figures']:
                if fig['status']=='qualified':continue
                if fig.get('whole_figure_media_uncertain'):continue
                shared=[para for para in p['paragraphs'] if para['id'] in para_targets and any(r['target']==fig['source_id'] for r in para['refs'])]
                if not shared:continue
                try:
                    image_check(fig,ident)
                    fig['prior_status']=fig['status'];fig['status']='supporting'
                    fig['supporting_target_ids']=sorted({fid for para in shared for fid in para_targets[para['id']]})
                    fig['links']=[{'paragraph_id':para['id'],'kind':'supporting_co_reference','basis':'shared_paragraph_with_qualified_target_figure','generated':True} for para in shared]
                    fig['quality']['not_counted_as_core']=True
                except Exception as e:fig['supporting_download_error']=str(e)[:300]
            for attachment in ([] if CONFIG.get('defer_attachment_downloads') else p['attachments']):
                try:
                    ext=Path(urlsplit(attachment['url']).path).suffix
                    if not ext or len(ext)>8:ext='.pdf' if attachment['kind']=='article_pdf' else '.bin'
                    name=hashlib.sha256(attachment['url'].encode()).hexdigest()[:12]+ext
                    ap=fetch(attachment['url'],DATA/'papers'/ident/'attachments'/name)
                    with ap.open('rb') as stream:head=stream.read(2000)
                    if attachment['kind']=='article_pdf' and not head.startswith(b'%PDF-'):
                        if b'_guard/' in head or b'captcha' in head:raise ValueError('publisher_verification_required; skipped')
                        raise ValueError('not_a_PDF')
                    attachment.update(status='downloaded',path=str(ap.relative_to(ROOT)),bytes=ap.stat().st_size)
                except Exception as e:attachment.update(status='failed',error=str(e)[:250])
        p['study_group']=p['doi'] or p['pmcid'] or ident
        p['fulltext']={'path':p['source_files'][0],'format':'XML' if row['source']=='pmc' else 'HTML'}
        saved=save_paper(p);task(ident,'quality','success',p['status'])
        return ident,p['status'] if saved else 'duplicate',f'{len(qualified)} qualified figures'
    except Exception as e:
        reason=str(e)[:800]
        with connect() as c:old=c.execute('SELECT data FROM papers WHERE id=?',(ident,)).fetchone()
        if old:
            previous=json.loads(old[0])
            if previous['status']=='qualified':
                previous['status']='failed';previous['quality']['reason']='revalidation_failed: '+reason
                save_paper(previous)
        finish_candidate(ident,'failed',reason);task(ident,'pipeline','failed',traceback.format_exc()[-1800:])
        return ident,'failed',reason

def statistics():
    with connect() as c:
        papers=[json.loads(x['data']) for x in c.execute('SELECT data FROM papers')]
        candidates=dict(c.execute('SELECT status,count(*) FROM candidates GROUP BY status').fetchall())
        downloads=c.execute('SELECT count(*),coalesce(sum(bytes),0) FROM downloads').fetchone()
        error_rows=c.execute("SELECT reason FROM candidates WHERE status='failed'").fetchall()
    error_counts=Counter()
    for row in error_rows:
        reason=row['reason'] or 'unknown';code=re.search(r'HTTP(?:Error:)?\s*(\d{3})',reason)
        if code:category='HTTP '+code.group(1)
        elif 'SSLError' in reason:category='TLS certificate failure' if 'CERTIFICATE' in reason else 'TLS connection failure'
        else:category=reason.split(':',1)[0][:90]
        error_counts[category]+=1
    q=[p for p in papers if p['status']=='qualified']
    figures=[f for p in q for f in p['figures'] if f['status']=='qualified']
    # Figure co-reference groups are recorded per paragraph, not invented biological groups.
    groups=0
    for p in q:
        refs=Counter(l['paragraph_id'] for f in p['figures'] if f['status'] in ['qualified','supporting'] for l in f['links'] if l['kind'] in ['explicit','supporting_co_reference'])
        groups+=sum(n>=2 for n in refs.values())
    return {'generated':now(),'candidates':candidates,'downloaded_fulltexts':len(papers),'qualified_articles':len(q),
      'qualified_figures':len(figures),'co_reference_groups':groups,
      'supporting_figures':sum(f['status']=='supporting' for p in q for f in p['figures']),
      'languages':dict(Counter(p['language'] for p in q)), 'sources':dict(Counter(p['source'] for p in q)),
      'domains':dict(Counter(p['domain'] for p in q)),
      'figure_types':dict(Counter(t for f in figures for t in f['types'])),
      'directions_articles':dict(Counter(d for p in q for d in set(d for f in p['figures'] if f['status']=='qualified' for d in f['directions']))),
      'complexity_figures':dict(Counter(f['complexity']['level'] for f in figures)),
      'download_files':downloads[0],'download_bytes':downloads[1], 'paid_api_calls':0,'paid_api_cost':0,
      'errors':[{'reason':k,'n':v} for k,v in error_counts.most_common()],
      'notes':['合格表示自动检查通过，并非人工科学验证。','不明确的目标面板正文关联已跳过。','图型可多标签计数，不应相加当作独立图数。']}

def report(label='latest'):
    stats=statistics();atomic_json(ROOT/'reports'/f'{label}.json',stats)
    atomic_json(ROOT/'reports'/'latest.json',stats)
    return stats

def run(target=500,limit=0,source=None,reprocess=False,include_paused=False,qualified_only=False,focus=None):
    init();started=time.monotonic()
    if not reprocess and statistics()['qualified_articles']>=target:
        print(json.dumps({'target_already_reached':target,'qualified':statistics()['qualified_articles']}),flush=True)
        if CONFIG.get('defer_attachment_downloads'):
            from .attachments import download_all
            download_all()
        report();return
    with connect() as c:
        c.execute("UPDATE candidates SET status='pending' WHERE status='running'")
        conditions="""(status='pending' OR id IN (
            SELECT id FROM papers
            WHERE status='auxiliary' AND json_extract(data,'$.quality.reason')='journal_needs_verification'
              AND journal_verified(json_extract(data,'$.journal'))
        ))"""
        if reprocess:conditions="status NOT IN ('duplicate','pending')"
        c.create_function('journal_verified',1,lambda title: journal_evidence(title)['status']=='eligible',deterministic=True)
        if qualified_only:conditions="status='qualified'"
        args=[]
        if source:conditions+=' AND source=?';args.append(source)
        if focus:conditions+=" AND json_extract(metadata,'$.discovery_focus')=?";args.append(focus)
        rows=[dict(r) for r in c.execute('SELECT * FROM candidates WHERE '+conditions+' ORDER BY priority,id',args)]
    if not reprocess:
        counts=statistics()['directions_articles']
        weak=min(['expression','enrichment','cell_state'],key=lambda d:counts.get(d,0))
        hints={'cell_state':r'single.cell|single.nucleus|scRNA|snRNA|cell(?:ular)? atlas|UMAP|t.SNE|\bPCA\b|principal.component|主成分|单细胞|细胞图谱',
          'expression':r'transcriptom|differential expression|转录组|差异表达',
          'enrichment':r'pathway|enrichment|通路|富集'}
        def rank(row):
            meta=json.loads(row['metadata']);text=(meta.get('title') or '')+' '+(meta.get('abstract') or '')
            verified=journal_evidence(meta.get('journal'))['status']=='eligible'
            domain_rank={'human_cohort':0,'human_disease':1,'human':2,'animal':3,'plant':4,'other':5}.get(meta.get('domain_hint'),5)
            return (not verified,domain_rank,not bool(re.search(hints[weak],text,re.I)),-(meta.get('citedByCount') or 0),row['id'])
        rows.sort(key=rank)
        # Five old-archive failures establish this endpoint's outage; preserve the queue.
        with connect() as c:
            bad=c.execute("SELECT count(*) FROM candidates WHERE source='bioinfo' AND status='failed' AND reason LIKE '%502%'").fetchone()[0]
        if bad>=5 and not include_paused:
            deferred=[r for r in rows if r['source']=='bioinfo' and int(r['url'].rsplit('/',1)[-1][:4])<2026]
            rows=[r for r in rows if r not in deferred]
            print(json.dumps({'paused_endpoint':'bioinfo old HTML archive','deferred_candidates':len(deferred),'reason':'repeated HTTP 502; queue retained'}),flush=True)
        print(json.dumps({'prioritized_underrepresented_direction':weak,'pending_candidates':len(rows)}),flush=True)
    if limit:rows=rows[:limit]
    stages={n for n in CONFIG['stages'] if not (ROOT/'reports'/f'stage_{n}.json').exists()};done=0
    executor=concurrent.futures.ThreadPoolExecutor(max_workers=CONFIG['workers'])
    pending={};it=iter(rows);stop=False
    try:
        while True:
            if (DATA/'stop_after_current').exists():stop=True
            while not stop and len(pending)<CONFIG['workers']:
                row=next(it,None)
                if row is None:break
                pending[executor.submit(process,row)]=row['id']
            if not pending:break
            finished,_=concurrent.futures.wait(pending,return_when=concurrent.futures.FIRST_COMPLETED)
            for future in finished:
                pending.pop(future);result=future.result();done+=1
                print(json.dumps({'processed':done,'id':result[0],'status':result[1],'detail':result[2]},ensure_ascii=True),flush=True)
            if done%10==0 or any(f.result()[1]=='qualified' for f in finished):
                s=report()
                for stage in sorted(stages):
                    if s['qualified_articles']>=stage:
                        report(f'stage_{stage}');stages.remove(stage)
                        print(json.dumps({'stage':stage,'qualified':s['qualified_articles'],'languages':s['languages']}),flush=True)
                if not reprocess and s['qualified_articles']>=target:stop=True
                if CONFIG['max_runtime_hours'] and time.monotonic()-started>CONFIG['max_runtime_hours']*3600:stop=True
                if CONFIG['max_download_gb'] and s['download_bytes']>CONFIG['max_download_gb']*1024**3:stop=True
    finally:
        executor.shutdown(wait=True)
        if not reprocess and CONFIG.get('defer_attachment_downloads') and statistics()['qualified_articles']>=target:
            from .attachments import download_all
            download_all()
        s=report();s['run_elapsed_seconds']=round(time.monotonic()-started);atomic_json(ROOT/'reports'/'latest.json',s)
        print(json.dumps({'completed_run':s},ensure_ascii=True),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--target',type=int,default=500);p.add_argument('--limit',type=int,default=0);p.add_argument('--source');p.add_argument('--reprocess',action='store_true');p.add_argument('--include-paused',action='store_true');p.add_argument('--qualified-only',action='store_true');p.add_argument('--focus');a=p.parse_args()
    # Hold a process-scoped lock so a second resume cannot reset active tasks.
    DATA.mkdir(exist_ok=True)
    with (DATA/'pipeline.lock').open('a+b') as lock:
        lock.seek(0);lock.write(b'0');lock.flush();lock.seek(0)
        if os.name=='nt':
            import msvcrt
            try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:raise SystemExit('Another collection pipeline is already running.')
        else:
            import fcntl
            fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        run(a.target,a.limit,a.source,a.reprocess or a.qualified_only,a.include_paused,a.qualified_only,a.focus)

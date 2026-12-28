import argparse,json,hashlib,re,unicodedata
from collections import Counter,defaultdict
from PIL import Image
from .storage import ROOT,connect,atomic_json,now

def audit(label='audit',mark=False):
    with connect() as c:papers=[json.loads(r[0]) for r in c.execute('SELECT data FROM papers')]
    failures=[];hashes=defaultdict(list);captionhashes=defaultdict(list);reasons=Counter();examples=defaultdict(list)
    q=[p for p in papers if p['status']=='qualified']
    doi=defaultdict(list);pmc=defaultdict(list);title=defaultdict(list);perceptual=[]
    for p in q:
        text=' '.join(x['text'] for x in p['paragraphs'])
        if text.count('\ufffd')/max(1,len(text))>.001:failures.append([p['id'],'body','excess_replacement_characters'])
        if p.get('doi'):doi[p['doi']].append(p['id'])
        if p.get('pmcid'):pmc[p['pmcid']].append(p['id'])
        title[re.sub(r'[^\w]','',unicodedata.normalize('NFKC',p['title']).casefold())].append(p['id'])
        paras={x['id']:x for x in p['paragraphs']}
        for f in p['figures']:
            if f['status']=='skipped':
                reason=f.get('skip_reason','unknown').split(':')[0];reasons[reason]+=1
                if len(examples[reason])<2:examples[reason].append({'paper':p['id'],'figure':f['label'],'caption_excerpt':f['caption'][:180]})
            if f['status']!='qualified':continue
            if '\ufffd' in f['caption']:failures.append([p['id'],f['id'],'caption_replacement_character'])
            path=ROOT/f['path'];direct=[l for l in f['links'] if l['kind']=='explicit']
            if not direct:failures.append([p['id'],f['id'],'no_direct_evidence'])
            for l in direct:
                if l['paragraph_id'] not in paras:failures.append([p['id'],f['id'],'orphan_link'])
                elif paras[l['paragraph_id']]['refs'] and f['source_id'] not in [r['target'] for r in paras[l['paragraph_id']]['refs']]:
                    failures.append([p['id'],f['id'],'wrong_figure_xref'])
            try:
                with Image.open(path) as im:im.verify()
                if hashlib.sha256(path.read_bytes()).hexdigest()!=f['sha256']:failures.append([p['id'],f['id'],'sha256_mismatch'])
            except Exception as e:failures.append([p['id'],f['id'],str(e)])
            hashes[f['sha256']].append({'paper':p['id'],'figure':f['id']})
            if f.get('perceptual_hash'):
                perceptual.append((p['id'],f['id'],int(f['perceptual_hash'],16),f['width']/f['height']))
            captionhashes[f['caption']].append({'paper':p['id'],'figure':f['id']})
    duplicates=[v for v in hashes.values() if len(v)>1]
    similar=[]
    for i,a in enumerate(perceptual):
        for b in perceptual[i+1:]:
            distance=(a[2]^b[2]).bit_count()
            if distance<=3 and abs(a[3]-b[3])/a[3]<.03:
                similar.append({'figures':[a[1],b[1]],'papers':[a[0],b[0]],'distance':distance,'basis':'dHash+aspect_ratio; manual review required'})
    if mark:
        from .storage import save_paper
        flagged=defaultdict(list)
        for pair in similar:
            for pid in pair['papers']:flagged[pid].append(pair)
        for pair in duplicates:
            for item in pair:flagged[item['paper']].append({'exact_sha256_match':pair})
        for p in q:
            p['quality']['duplicate_figures']=flagged[p['id']]
            save_paper(p)
    summary={'time':now(),'articles_checked':len(q),'figures_checked':sum(len(v) for v in hashes.values()),
      'integrity_failures':failures,'duplicate_doi':[v for v in doi.values() if len(v)>1],
      'duplicate_pmcid':[v for v in pmc.values() if len(v)>1],
      'duplicate_titles':[v for v in title.values() if len(v)>1],
      'identical_images':duplicates,'identical_captions':[v for v in captionhashes.values() if len(v)>1],
      'perceptually_similar_pairs':similar,
      'skipped_figure_reasons':dict(reasons),'skip_examples':dict(examples),
      'visual_audit_scope':'少量代表图片另行检查；全量只验证文件、哈希、图注和显式关联结构。'}
    atomic_json(ROOT/'reports'/(label+'.json'),summary)
    print(json.dumps(summary,ensure_ascii=True)[:8000],flush=True)
    return summary

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--label',default='audit');p.add_argument('--mark',action='store_true');a=p.parse_args();audit(a.label,a.mark)

"""Refresh deterministic labels and evidence over local records, with no network calls."""
import json
from .storage import connect,save_paper,CONFIG
from .rules import classify,directions,direct_link,complexity,background
from .parsers import finalize

def refine():
    with connect() as c:papers=[json.loads(r[0]) for r in c.execute("SELECT data FROM papers WHERE status='qualified'")]
    removed=0
    for p in papers:
        finalize(p)
        context=p['title']+' '+' '.join(x['text'] for x in p['paragraphs'][:8])
        for f in p['figures']:
            if f['status']!='qualified':continue
            f['type_evidence']=classify(f['caption'],context);f['types']=[x['type'] for x in f['type_evidence']];f['directions']=directions(f['types'])
            f['links']=[];direct=[]
            for para in p['paragraphs']:
                if para.get('attachment_url'):continue
                link=direct_link(f,para)
                if link:f['links'].append(link);direct.append(para)
            if not f['types'] or not direct:
                f['status']='skipped';f['skip_reason']='refined_scope_or_body_link_not_confirmed';removed+=1;continue
            f['complexity']=complexity(f,direct)
            f['links'].extend(background(f,p['paragraphs'],CONFIG['background_per_category']))
        q=[f for f in p['figures'] if f['status']=='qualified' and set(f['directions'])-{'supplement'}]
        p['status']='qualified' if q else 'auxiliary';p['quality']['qualified_figures']=len(q)
        p['version']=CONFIG['version'];save_paper(p)
    print(json.dumps({'refined_papers':len(papers),'removed_qualified_figures':removed}))

if __name__=='__main__':refine()

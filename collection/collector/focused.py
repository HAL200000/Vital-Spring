"""Small metadata-driven supplement for rare MA plots in published methods papers."""
import json
from lxml import etree
from .parsers import pmc_metadata,xt
from .net import fetch
from .storage import add_candidate,init,now
from .rules import domain

def discover():
    init()
    for pmcid in ['PMC4302049','PMC4402510','PMC2796818']:
        try:
            m=pmc_metadata(pmcid)
            root=etree.fromstring(fetch(m['xml_url']).read_bytes(),etree.XMLParser(resolve_entities=False,no_network=True))
            am=root.find('./front/article-meta');title=xt(am.find('./title-group/article-title'))
            journal=xt(root.find('./front/journal-meta/journal-title-group/journal-title'))
            date=am.find('pub-date');year=xt(date.find('year')) if date is not None else ''
            abstract=xt(am.find('abstract'));d,r=domain(title+' '+abstract)
            meta={'pmcid':pmcid,'doi':m.get('doi',''),'title':title,'language':'eng','journal':journal,
              'abstract':abstract,'pubYear':year,'publication_types':[root.get('article-type','unknown')],
              'domain_hint':d,'discovery_focus':'ma_methods','discovery_query':'Published DESeq2, limma and edgeR methods papers; rare MA plot coverage',
              'citation_count_source':None,'citation_checked':now()}
            ident=add_candidate('pmc',f'https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/',meta,10000+r*1000)
            print(json.dumps({'focus_candidate':ident,'pmcid':pmcid,'title':title}),flush=True)
        except Exception as e:print(json.dumps({'pmcid':pmcid,'error':str(e)[:250]}),flush=True)

if __name__=='__main__':discover()

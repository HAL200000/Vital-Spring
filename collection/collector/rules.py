import re

PATTERNS={
 'volcano':r'火山图|volcano\s*(?:plot|map)',
 'ma_plot':r'\bMA[ -]plots?\b|MA图',
 'expression_heatmap':r'(?:表达|基因|转录|差异|聚类).{0,22}热图|热图.{0,30}(?:表达|基因|转录)|heat\s*map|热图',
 'boxplot':r'箱[线形式]图|盒[须形]图|box[ -]?(?:plot|and.whisker)',
 'violin':r'小提琴图|violin\s*plot',
 'enrichment_bar':r'(?:富集|GO|KEGG|通路).{0,40}(?:条形图|柱状图)|(?:bar\s*(?:plot|chart)).{0,60}(?:enrich|pathway|GO\b)|enrich\w*.{0,30}bar\s*(?:plot|chart)',
 'enrichment_bubble':r'(?:富集|GO|KEGG|通路).{0,40}(?:气泡图|点图)|(?:bubble|dot)\s*plot.{0,60}(?:enrich|pathway|GO\b)|enrich\w*.{0,30}(?:bubble|dot)\s*plot',
 'gsea':r'(?<![A-Za-z])GSEA(?![A-Za-z])|基因集富集分析|gene.set enrichment analysis',
 'enrichment_unspecified':r'(?:GO|KEGG|通路|功能).{0,12}富集|(?:pathway|GO|KEGG|functional).{0,25}enrichment|enrichment.{0,25}(?:pathway|GO\b|KEGG)',
 'pca':r'主成分分析|principal component(?:s)? analysis|(?<![A-Za-z])PCA(?![A-Za-z])',
 'umap':r'(?<![A-Za-z])UMAP(?![A-Za-z])|uniform manifold approximation',
 'tsne':r'(?<![A-Za-z])t[ -]?SNE(?![A-Za-z])|t.distributed stochastic neighbo',
 'marker_dot':r'(?:marker|标志|标记).{0,45}(?:dot\s*plot|点图|气泡图)|(?:dot\s*plot|点图|气泡图).{0,45}(?:marker|标志|标记)',
 'correlation_heatmap':r'(?:相关性|相关系数|相关矩阵|correlation).{0,35}(?:热图|heat\s*map)|(?:相关|关联)热图|(?:热图|heat\s*map).{0,35}(?:相关性|相关系数|correlation)',
 'trajectory':r'拟时序|pseudotime|RNA velocity|轨迹分析',
}
DIRECTIONS={
 'expression':{'volcano','ma_plot','expression_heatmap','boxplot','violin'},
 'enrichment':{'enrichment_bar','enrichment_bubble','gsea','enrichment_unspecified'},
 'cell_state':{'pca','umap','tsne','marker_dot','correlation_heatmap'},
 'supplement':{'trajectory'},
}
BIO=re.compile(r'基因|表达|转录|细胞|组学|蛋白|gene|expression|transcript|cell|omics|protein',re.I)
MOLECULAR=re.compile(r'基因|表达|转录|蛋白|代谢|染色质|免疫浸润|gene|expression|transcript|protein|metabol|chromatin|[rm]RNA|lncRNA|miRNA|DNA|GSE\d|cell.type',re.I)

def classify(text, context=''):
    hits=[]
    for kind,pat in PATTERNS.items():
        m=re.search(pat,text,re.I)
        if not m: continue
        if kind in ['expression_heatmap','boxplot','violin','pca'] and not BIO.search(text+' '+context): continue
        if kind in ['expression_heatmap','correlation_heatmap','boxplot','violin']:
            if not MOLECULAR.search(text+' '+context):continue
            # Radiomic feature matrices are not gene-expression/cell-state plots.
            if re.search(r'radiomic|影像组学|ADC|PD-value',text,re.I) and not MOLECULAR.search(text):continue
        if kind=='pca' and not re.search(r'主成分|principal component',text,re.I):
            if re.search(r'prostate cancer|patient.controlled|前列腺癌',text,re.I) and not re.search(r'PC1|PC2|principal|主成分|PCA\s*(?:plot|analysis|图|分析)',text,re.I): continue
        hits.append({'type':kind,'match':m.group(),'start':m.start(),'end':m.end()})
    types={h['type'] for h in hits}
    if 'correlation_heatmap' in types and not re.search(r'(?:表达|聚类|差异表达).{0,20}热图|热图.{0,20}(?:表达|差异)|heat\s*map.{0,30}(?:expression|differential)|expression.{0,30}heat\s*map',text,re.I):
        hits=[h for h in hits if h['type']!='expression_heatmap']
    if types & {'enrichment_bar','enrichment_bubble','gsea'}: hits=[h for h in hits if h['type']!='enrichment_unspecified']
    return hits

def directions(types):
    return [d for d,s in DIRECTIONS.items() if s & set(types)]

def domain(text):
    if re.search(r'队列|cohort|TCGA|UK Biobank|患者.{0,20}(?:例|名)|patients?\s*\(n',text,re.I): return 'human_cohort',0
    if re.search(r'患者|病人|人类疾病|肿瘤|癌症|cancer|patients?|human disease',text,re.I): return 'human_disease',1
    if re.search(r'人类|人体|human|健康人|志愿者',text,re.I): return 'human',2
    if re.search(r'小鼠|大鼠|鼠|猪|牛|羊|鸡|斑马鱼|mice|mouse|rat\b|zebrafish|animal',text,re.I): return 'animal',3
    if re.search(r'植物|水稻|玉米|小麦|棉|拟南芥|plant|arabidopsis|rice|maize',text,re.I): return 'plant',4
    return 'other',5

def panel_segments(caption):
    # Only unambiguous delimiters; ordinary English article 'a' is not a panel.
    matches=list(re.finditer(r'(?<![A-Za-z0-9])([A-Pa-p])\s*[：:]|[（(]([A-Pa-p](?:\s*[-–—~～至]\s*[A-Pa-p])?)[）)]\s*|(?<![A-Za-z0-9])([A-P])\.\s+',caption))
    # Nature-style captions use "a, ... b, ...". Require multiple distinct labels.
    comma=list(re.finditer(r'(?<![A-Za-z0-9])([a-p]),\s+',caption))
    if not matches and len({m.group(1) for m in comma})>=2:matches=comma
    result={}
    for i,m in enumerate(matches):
        k=next(g for g in m.groups() if g).lower()
        end=matches[i+1].start() if i+1<len(matches) else len(caption)
        letters=re.findall('[a-p]',k)
        keys=[chr(x) for x in range(ord(letters[0]),ord(letters[-1])+1)]
        for key in keys:result.setdefault(key,[]).append(caption[m.end():end])
    return {k:' '.join(v) for k,v in result.items()}

def reference_panels(text, number):
    # Ranges are expanded; supplementary prefixes stay separate.
    pat=r'(?:图|Fig(?:ure)?s?\.?)[\s\u00a0]*'+re.escape(number)+r'\s*([A-Pa-p](?:\s*[-–—~至]\s*[A-Pa-p])?(?:\s*[,，、和及&]\s*[A-Pa-p])*(?![A-Za-z0-9]))?(?!\d)'
    found=False; panels=set()
    for m in re.finditer(pat,text,re.I):
        found=True
        raw=m.group(1) or ''
        for a,b in re.findall(r'([a-p])\s*[-–—~至]\s*([a-p])',raw.lower()):
            panels.update(chr(x) for x in range(ord(a),ord(b)+1))
        panels.update(re.findall('[a-p]',raw.lower()))
    return found,panels

def direct_link(fig,para):
    refs=[x for x in para.get('refs',[]) if x['target']==fig['source_id']]
    number=fig['number']
    matched,panels=reference_panels(para['text'],number)
    if para.get('refs') and not refs: return None
    if not refs and not matched: return None
    if fig.get('supplementary') and not refs and not re.search(r'附图|补充|supplement|extended\s+data|\bS'+re.escape(number.lstrip('Ss')),para['text'],re.I): return None
    for ref in refs:
        _,p=reference_panels(ref['text'],number); panels|=p
        # Some publishers split '图2' and 'A' into separate anchors.
        if re.fullmatch(r'[a-pA-P]',ref['text'].strip()): panels.add(ref['text'].lower())
    segments=panel_segments(fig['caption'])
    target_panels={k for k,v in segments.items() if classify(v,fig['caption'])}
    if panels:
        if target_panels & panels:
            return {'paragraph_id':para['id'],'kind':'explicit','basis':'target_panel_cross_reference','panels':sorted(target_panels & panels),'reference_text':[r['text'] for r in refs]}
        if segments: return None
    # Whole figure references require a matching plot type in the body paragraph.
    # This deliberately sacrifices recall for mixed figures with uncertain attribution.
    body_types={h['type'] for h in classify(para['text'],fig['caption'])}
    common=set(fig['types']) & body_types
    if 'enrichment_unspecified' in body_types:
        common|=set(fig['types']) & {'enrichment_bar','enrichment_bubble'}
    if common:
        return {'paragraph_id':para['id'],'kind':'explicit','basis':'figure_reference_and_matching_plot_type','types':sorted(common),'reference_text':[r['text'] for r in refs]}
    if segments and target_panels and set(segments)==target_panels and refs:
        return {'paragraph_id':para['id'],'kind':'explicit','basis':'all_identified_panels_are_target_plots','reference_text':[r['text'] for r in refs]}
    return None

def complexity(fig,paras):
    text=fig['caption']+' '+' '.join(p['text'] for p in paras)
    signals={
      'multi_panel':r'(?:[A-P][：:])|[（(][a-p](?:[~～–—-][a-p])?[）)]|(?<![A-Za-z])[A-P]\.\s|(?<![A-Za-z])[a-p],\s',
      'multiple_conditions':r'对照|处理组|时间点|不同.{0,10}(?:组|细胞)|control|treated|time.point|cell.types',
      'visual_encodings':r'颜色|大小|形状|色阶|color|colour|size|shape|scale',
      'statistics':r'FDR|adjusted|z.score|归一化|标准化|校正|log2|log.?rank|\bP\s*[<=>]|多重比较',
      'cross_figure':r'(?:图|Fig(?:ure)?\.?)[ ]*\d+.{0,100}(?:图|Fig(?:ure)?\.?)[ ]*\d+',
      'supporting_evidence':r'marker|标志基因|标记基因|富集|enrichment',
    }
    reasons=[]
    for name,pat in signals.items():
        location='caption+linked_paragraphs'
        m=re.search(pat,text,re.I)
        if name=='multi_panel' and len(panel_segments(fig['caption']))<2:continue
        if name=='cross_figure':
            # Count distinct figure identifiers within one evidence paragraph.
            matching=[p for p in paras if len(set(r['target'] for r in p.get('refs',[]) if re.search(r'图|Fig',r['text'],re.I)))>=2 or len(set(re.findall(r'(?:图|Fig(?:ure)?\.?)\s*(\d+)',p['text'],re.I)))>=2]
            if not matching:continue
            m=re.search(pat,matching[0]['text'],re.I)
            location=matching[0]['id']
        if name=='supporting_evidence' and len(set(fig.get('directions',[]))-{'supplement'})<2 and not re.search(r'marker|标志基因|标记基因',text,re.I):continue
        if m: reasons.append({'signal':name,'score':1,'match':m.group(),'location':location,'offset':m.start()})
    return {'score':len(reasons),'level':'high' if len(reasons)>=4 else 'medium' if len(reasons)>=2 else 'low','signals':reasons,'generated':True}

def background(fig,paragraphs,limit=3):
    categories={
      'study_context':r'队列|患者|样本|组织|物种|cohort|patients|samples|tissue|species',
      'methods_statistics':r'归一化|标准化|阈值|FDR|adjusted|normalize|normaliz|方法|method|基因集|gene.set',
      'limitations_discussion':r'局限|不足|可能|推测|limitation|suggest|hypothesi|讨论|discussion',
    }
    tokens=set(re.findall(r'[A-Za-z][A-Za-z0-9_-]{2,}|[\u4e00-\u9fff]{2,5}',fig['caption']))
    links=[]
    for category,pat in categories.items():
        scores=[]
        for p in paragraphs:
            if not re.search(pat,p['section']+' '+p['text'],re.I): continue
            overlap=sum(t.lower() in p['text'].lower() for t in tokens)
            scores.append((overlap,p))
        for score,p in sorted(scores,key=lambda v:v[0],reverse=True)[:limit]:
            links.append({'paragraph_id':p['id'],'kind':'candidate_'+category,'basis':'same_article_keyword_retrieval','score':score,'generated':True})
    return links

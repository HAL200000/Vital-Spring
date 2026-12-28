from collector.rules import classify,reference_panels,direct_link
from collector.rules import panel_segments

def test_panel_range():
    assert reference_panels('见图2A—D及图3。','2')==(True,set('abcd'))
    assert not reference_panels('图20','2')[0]
    assert reference_panels('Fig. 2 and Figure 3 show cells','2')==(True,set())

def test_mixed_panel_mismatch():
    f={'source_id':'F2','number':'2','caption':'图2 A：UMAP图；B：Western blot结果','types':['umap']}
    p={'id':'p1','text':'蛋白增加（图2B）。','refs':[{'target':'F2','text':'图2B'}]}
    assert direct_link(f,p) is None
    p['text']='细胞分成三个群（图2A）。';p['refs'][0]['text']='图2A'
    assert direct_link(f,p)['basis']=='target_panel_cross_reference'

def test_pca_ambiguity():
    assert not classify('PCA (prostate cancer) patients and gene expression')
    assert any(x['type']=='pca' for x in classify('PCA plot of gene expression'))

def test_generic_boxplot_needs_biology():
    assert not classify('boxplot of hospital costs')
    assert classify('boxplot of gene expression')

def test_whole_mixed_reference_uncertain():
    f={'source_id':'F1','number':'1','caption':'图1 A：UMAP图；B：实验流程','types':['umap']}
    p={'id':'p1','text':'实验方法见图1。','refs':[{'target':'F1','text':'图1'}]}
    assert direct_link(f,p) is None

def test_related_genes_not_correlation_heatmap():
    hits=classify('相关基因的表达热图')
    assert {h['type'] for h in hits}=={'expression_heatmap'}
    hits=classify('A：基因表达热图；B：相关性热图')
    assert {h['type'] for h in hits}=={'expression_heatmap','correlation_heatmap'}

def test_nature_panel_delimiters_and_radiomics():
    assert set(panel_segments('a, UMAP of immune cells. b, Western blot.'))=={'a','b'}
    assert not panel_segments('The signal a, which was detected.')
    assert not classify('Heatmap of ADC and PD-value intrinsic radiomic features','cancer cells')
    assert set(panel_segments('（a~b）箱线图；（c~d）UMAP图；（e）蛋白验证。'))==set('abcde')

def test_enrichment_subtype_does_not_require_body_to_repeat_chart_shape():
    f={'source_id':'F1','number':'1','caption':'图1 KEGG通路富集气泡图','types':['enrichment_bubble']}
    p={'id':'p1','text':'基因的KEGG通路富集分析结果见图1。','refs':[{'target':'F1','text':'图1'}]}
    assert direct_link(f,p)['basis']=='figure_reference_and_matching_plot_type'

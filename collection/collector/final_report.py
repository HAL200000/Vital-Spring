"""Generate the human-readable delivery report from persisted evidence."""
import json,re
from collections import Counter
from datetime import datetime
from .storage import ROOT,DATA,connect,now,atomic_json
from .pipeline import statistics
from .review import summaries

def report():
    stats=statistics();rows=summaries();q=[p for p in rows if p['status']=='qualified']
    with connect() as c:
        papers=[json.loads(r[0]) for r in c.execute("SELECT data FROM papers WHERE status='qualified'")]
        times=c.execute('SELECT min(time),max(time) FROM tasks').fetchone()
        failures=[dict(r) for r in c.execute("SELECT id,source,url,reason FROM candidates WHERE status='failed'")]
        deferred=[dict(r) for r in c.execute("SELECT id,source,url FROM candidates WHERE status='pending'")]
    figures=[f for p in papers for f in p['figures'] if f['status']=='qualified']
    attachments=Counter(a['status'] for p in papers for a in p['attachments'])
    issues=Counter(x for p in q for x in p['issues'])
    audits=json.loads((ROOT/'reports'/'audit_final.json').read_text('utf-8'))
    downloads=json.loads((ROOT/'reports'/'download_integrity.json').read_text('utf-8'))
    journals=Counter(p.get('journal','unknown') for p in papers)
    versions=Counter(p.get('source_version_type','publisher_version') for p in papers)
    retention_path=ROOT/'reports/content_restoration/verification.json'
    retention=json.loads(retention_path.read_text('utf-8')) if retention_path.exists() else None
    retention_note=''
    if retention:
        rc=retention['counts']
        retention_note=f"短文本与表格已从本地原始资料补回：核心新增正文 {rc['core_main_added']} 段、补充文字 {rc['core_supplement_added']} 块，保存 {rc['core_tables']} 个表格记录；此前审计发现的 {rc['audited_short_texts_checked']} 个短段落已逐项核对。对照修正前数据库检查旧段落、原图及直接关联，异常 {len(retention['errors'])} 项。详见 [内容保留修正报告](reports/content_restoration/内容保留修正报告.md)。PDF 表格未重建行列，图片式表格未做 OCR，原文件继续保留。\n"
    total_size=sum(p.stat().st_size for p in DATA.rglob('*') if p.is_file())
    elapsed=(datetime.fromisoformat(times[1])-datetime.fromisoformat(times[0])).total_seconds()/3600
    atomic_json(ROOT/'exports'/'failure_list.json',failures)
    atomic_json(ROOT/'exports'/'pending_candidates.json',deferred)
    atomic_json(ROOT/'exports'/'review_required.json',[p for p in q if p['issues']])
    zh=stats['languages'].get('zh',0);en=stats['languages'].get('en',0)
    names={'expression':'表达模式','enrichment':'功能与通路','cell_state':'样本和细胞状态','supplement':'轨迹等补充',
      'zh':'中文','en':'英文','pmc':'PMC 官方开放云','chinagene':'《遗传》','shsmu':'上海交大医学版','bioinfo':'《生物信息学》',
      'human_cohort':'人群 / 患者队列','human_disease':'人类疾病','human':'其他人类研究','animal':'动物','plant':'植物','other':'其他',
      'high':'较高','medium':'中等','low':'较低',
      'volcano':'火山图','ma_plot':'MA 图','expression_heatmap':'表达热图','boxplot':'箱线图','violin':'小提琴图',
      'enrichment_bar':'富集条形图','enrichment_bubble':'富集气泡图','enrichment_unspecified':'富集图（子型未定）',
      'gsea':'GSEA','pca':'PCA','umap':'UMAP','tsne':'t-SNE','marker_dot':'marker 点图','correlation_heatmap':'相关热图','trajectory':'轨迹 / 拟时序'}
    def table(d):return '\n'.join('| '+names.get(k,k)+' | '+str(v)+' |' for k,v in d.items())
    title='采集交付报告' if len(q)>=500 else '采集进度报告（尚未达到 500 篇）'
    text=f'''# {title}

生成时间：{now()}。当前核心资料为 **{len(q)} 篇去重论文、{len(figures)} 张完整目标图**；中文 {zh} 篇（{zh/max(1,len(q)):.1%}），英文 {en} 篇。所有核心图片均有完整图注和保存了匹配依据的直接正文关联。核心仅计正式发表研究文章；综述、预印本和已识别撤稿未进入核心资料。

双击根目录 `启动审核.cmd`，打开 http://127.0.0.1:8765 。审核页可查看全部核心论文，默认优先显示缺失项 / 可疑项；支持筛选、查看整图和正文、保存“保留 / 排除 / 待修改”及导出审核决定。采集状态和人工决定分开保存。

## 数量与覆盖

| 指标 | 数量 |
|---|---:|
| 累计候选 | {sum(stats['candidates'].values())} |
| 已解析并保存全文记录 | {stats['downloaded_fulltexts']} |
| 核心自动通过论文 | {len(q)} |
| 完整目标图 | {len(figures)} |
| 配套参考图（不计核心） | {stats.get('supporting_figures',0)} |
| 共享直接正文段落的图组 | {stats['co_reference_groups']} |
| 有需关注标签的核心论文（含资料版本） | {sum(bool(p['issues']) for p in q)} |
| 待人工科学审核 | {sum(not p['decision'] or p['decision']['decision']=='unreviewed' for p in q)} |
| 失败候选 | {len(failures)} |
| 保留的未处理候选 | {len(deferred)} |

图型和方向允许多标签，一个整图可能同时含 UMAP、表达热图和富集图，因此下面各项不能相加当作独立图片或论文数。

| 方向（论文数） | 数量 |
|---|---:|
{table(stats['directions_articles'])}

| 图型（图片命中数） | 数量 |
|---|---:|
{table(stats['figure_types'])}

| 来源（论文数） | 数量 |
|---|---:|
{table(stats['sources'])}

| 研究对象（自动标签） | 数量 |
|---|---:|
{table(stats['domains'])}

| 复杂度（图片数） | 数量 |
|---|---:|
{table(stats['complexity_figures'])}

## 检查结果与限制

{retention_note}
- 全量文件 / SHA256 / 图文关联结构检查：{len(audits['integrity_failures'])} 项异常；DOI 重复组 {len(audits['duplicate_doi'])}，PMCID 重复组 {len(audits['duplicate_pmcid'])}，完全相同图片组 {len(audits['identical_images'])}。
- 登记下载文件逐一核对大小与 SHA256：共 {downloads['files_checked']} 个文件，{len(downloads['failures'])} 项异常；详见 `reports/download_integrity.json`。
- 感知哈希疑似相似图：{len(audits['perceptually_similar_pairs'])} 对，仅供人工核查，不自动删除。已写入审核页的可疑项。
- 核心附件获取状态：{dict(attachments)}。可疑项统计：{dict(issues)}。正文已保存但附件下载失败，不等于目标图文缺失；原始失败原因均保留。
- 自动检查通过不是逐篇人工科学验证。只抽看了少量用于定位问题的图和段落；规则仍可能漏筛、误判研究对象或图型。未逐图验证所有细小文字的可读性。
- `candidate_*` 关联是同篇背景 / 方法 / 讨论的检索候选，不作为核心资格；作者机制推测未转换为图片已证明的结论。
- 复杂度由 6 项可解释文本信号评分。保留实际分布，未人为提高评分来达到“高复杂度占主导、中等约 20%–30%”的暂定比例；当前分布与暂定偏好仍有差距。
- 三类方向已按缺口调整候选顺序，仍不完全均衡；MA 图、marker 点图等细分图型较稀少，不能用不明确的图注强行补齐。
- 首批 504 篇采用历史采集规则。新选论文须同时有 NCS 系列归属证据和同年度 JIF > 10 的记录，各语言共用期刊与图文要求。逐篇期刊依据见 quality.journal_selection。
- 资料版本：{dict(versions)}。作者接受稿只有在独立的 DOI、期刊、正式发表日期和原创 Journal Article 元数据齐备时才计入；它对应已正式发表论文，不作为预印本处理。有出版方版本时优先使用出版方版本，审核页可筛选“作者接受稿版本”。这一版本区分依据 [PMC 官方作者稿说明](https://pmc.ncbi.nlm.nih.gov/about/authorms/)。

## 来源与替代方案

PMC 使用官方开放云的版本元数据、JATS XML、原始媒体及校验值。历史中文来源包括《遗传》、上海交通大学学报医学版和《生物信息学》。图片与正文保留原文。

《生物信息学》旧全文端点多次返回 HTTP 502，已保留候选并暂停旧端点；2026 年可用模板独立尝试。该来源 PDF 下载返回验证脚本页面，按附件失败处理，未绕过验证；公开 HTML 和合格原图仍保留。热带作物学报连接失败，Europe PMC 后续扩展关键词请求返回 503。MMSci 旧原始包地址不可用，保留来源卡片；BIOMEDICA 用于参考 XML 和图文关联方法，未下载整个图像库。详见 `data/sources/` 和 `reports/` 的探测记录。

尺寸不足的图尝试从 PDF 匹配更高分辨率的原生完整位图；找不到可靠匹配就跳过，未插值放大充数。PDF / DOCX 补充文字在本机提取，仅作为背景候选。

## 文件、资源与恢复

- `exports/core_records.jsonl`：每行一篇，包含全文段落、表格、图片、完整图注、直接关联及背景候选；`exports/article_tables.jsonl` 为规范化表格记录。
- `exports/review_index.csv`：可用 Excel 打开的索引；`exports/*.jsonl`：规范化数据表。
- `exports/figure_groups.json`：共享正文图组；`exports/noncore_manifest.json`：辅助 / 排除 / 失败清单。
- `exports/failure_list.json`、`pending_candidates.json`、`review_required.json`：失败、待处理和可疑资料。
- `data/collection.sqlite3`：可恢复状态和审核决定；`data/papers/`：原始全文、原图、附件和逐篇记录。
- `使用说明.md`：环境、启动、继续、离线重筛及导出命令；`requirements.txt`、`config.json`：依赖与规则配置。

累计登记下载 {stats['download_files']} 个文件，{stats['download_bytes']/1024**3:.2f} GiB；数据目录当前占用 {total_size/1024**3:.2f} GiB（含派生缩略图、数据库和缓存）。首个任务到最近任务跨越 {elapsed:.2f} 小时，包含中间停止和跨夜间隔，**不是连续计算时长**。运行日志保存各完整批次的用时。

付费模型 API 调用 **0 次，费用 0**；全文由本地脚本处理，未批量提交给模型。此处不包含本次 Codex 会话本身的服务计费。

恢复采集：`.conda-env/python.exe -u -m collector.pipeline --target 500`。更新规则后可运行 `collector.refine`（离线更新已合格资料）或 `collector.pipeline --reprocess`（重新处理已有候选，复用缓存）。所有完整性检查和导出应在采集停止后执行。

本轮未生成训练问答、未训练模型、未划分训练 / 验证 / 测试集。DOI/PMCID、同篇分组及可识别的数据集编号已保留。
'''
    (ROOT/'最终报告.md').write_text(text,'utf-8')
    atomic_json(ROOT/'reports'/'delivery_summary.json',{'generated':now(),'qualified':len(q),'figures':len(figures),'storage_bytes':total_size,'issues':dict(issues),'journals':dict(journals),'attachments':dict(attachments)})
    print(json.dumps({'report':'最终报告.md','qualified':len(q),'figures':len(figures)},ensure_ascii=True))

if __name__=='__main__':report()

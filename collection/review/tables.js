// Source content is escaped; original HTML/XML is never executed in the page.
function renderFulltext(paragraphs){
  const count=Math.min(100,paragraphs.length);
  return `<details class="fulltext"><summary>全部正文与补充文字（${paragraphs.length} 段）</summary><div class="fulltext-items">${paragraphs.slice(0,count).map(p=>paragraph(p)).join('')}</div><button type="button" data-more-text="${count}" ${count===paragraphs.length?'hidden':''}>继续显示 100 段（已显示 ${count} / ${paragraphs.length}）</button></details>`;
}
document.addEventListener('click',e=>{
  const button=e.target.closest('[data-more-text]');
  if(!button||!current)return;
  const start=Number(button.dataset.moreText),end=Math.min(start+100,current.paragraphs.length);
  button.previousElementSibling.insertAdjacentHTML('beforeend',current.paragraphs.slice(start,end).map(p=>paragraph(p)).join(''));
  button.dataset.moreText=end;
  button.textContent=`继续显示 100 段（已显示 ${end} / ${current.paragraphs.length}）`;
  button.hidden=end===current.paragraphs.length;
});
function renderTables(tables){
  if(!tables.length)return '<details><summary>论文表格（0）</summary><p>当前来源未提取到表格节点；可查看原始全文和附件。</p></details>';
  const span=v=>Math.max(1,Math.min(1000,parseInt(v,10)||1));
  return `<details class="article-tables"><summary>论文表格（${tables.length}）</summary><p class="small muted">保留表题、单元格和来源。这些是论文级资料，未自动判定与某张图的关系。附件 PDF 表格仍可从原文件及补充文字查看。</p>`+tables.map(t=>
    `<section class="source-table"><h3>${esc(t.label)}</h3><p>${esc(t.caption)}</p><p class="location">${esc(t.section)} · ${esc(t.location)}</p>`+
    (t.rows?.length?`<div class="table-scroll"><table>${t.rows.map(row=>'<tr>'+row.map(c=>{const tag=c.header?'th':'td';return `<${tag} rowspan="${span(c.rowspan)}" colspan="${span(c.colspan)}">${esc(c.text)}</${tag}>`}).join('')+'</tr>').join('')}</table></div>`:'<p>来源未提供可解析的单元格，保留原始表格标记和媒体引用供核查。</p>')+
    (t.notes?`<p><b>表注：</b>${esc(t.notes)}</p>`:'')+
    (t.media||[]).map(m=>m.status==='downloaded'?`<p><a href="${file(m.path)}" target="_blank"><img src="${file(m.path)}" loading="lazy" style="max-width:100%;height:auto" alt="${esc(t.label)} 原始表格图片"></a></p>`:`<p>表格图片未保存：${esc(m.error||m.reference)}</p>`).join('')+
    (t.layout_note?`<p class="small muted">${esc(t.layout_note)}</p>`:'')+
    `<p><a href="${file(t.source_file)}">下载来源文件</a></p><details><summary>完整表格文字与原始标记</summary><p>${esc(t.text)}</p><pre>${esc(t.raw_markup)}</pre></details></section>`).join('')+'</details>';
}

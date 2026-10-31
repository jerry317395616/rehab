/* NHC public-list observation and unreviewed PDF extraction. */
(() => {
 const C=window.rehab_clinical,{el,button,panel,notice,pairs,table}=C;
 const national=(method,args)=>C.api('rehab.quality_national_watch_api.'+method,args);
 const auto=(method,args)=>C.api('rehab.quality_auto_api.'+method,args);
 const section=x=>({Regulations:'规范性文件', 'Medical Policy':'医政司政策文件',Baseline:'观察基线'})[x]||x;
 const failure=x=>({'HTTP 412':'来源返回 HTTP 412，访问未完成',HTTPError:'来源返回错误',URLError:'网络连接失败',TimeoutError:'网络超时',ValueError:'页面格式或范围未识别'})[x]||'检查未完成';
 async function render(app,host,source){
  const box=panel('国家卫健委公开来源观察','每日检查规范性文件前 3 页与医政司政策文件第 1 页，并单独提取已登记的2022年国家参考附件；不代表全部来源或最新版。'),history=el('div'),detail=el('div');
  const show=async(name)=>{
   const d=await national('get_run',{company:app.company,name}),x=d.content;
   detail.replaceChildren(notice(d.scope),pairs([['完成时间',d.finished_at],['状态',d.status==='Completed'?'检查完成':'部分未完成'],['已完成页',x.completed_pages.map(p=>section(p.section)+' 第 '+p.page+' 页').join('；')||'无'],['异常页',x.failed_pages.map(p=>section(p.section)+' 第 '+p.page+' 页：'+failure(p.reason)).join('；')||'无']]));
   if(d.stale)detail.append(notice('该检查已超过 30 小时，请核对网络及调度状态。',true));
   if(d.status!=='Completed')detail.append(notice('检查范围不完整，不能判断是否存在更新。已成功读取的页面及登记参考附件可以继续提取，失败页需要重新检查。',true));
   else if(!x.changes)detail.append(notice('首次完整检查建立观察基线，不代表最新版。'));
   else detail.append(notice(`与上次完整检查比较：新进入 ${x.changes.added.length} 条、标题变化 ${x.changes.retitled.length} 条、离开观察范围 ${x.changes.outside.length} 条；离开范围不代表文件删除。`));
   const files=el('div');detail.append(table(['候选通知','来源栏目','操作'],x.notices,r=>[r.title,r.origins.map(p=>section(p.section)+' 第 '+p.page+' 页').join('、'),button('查看国家通知附件',()=>app.perform(async()=>{const v=await national('notice_attachments',{company:app.company,notice:r.url}),link=el('a','','打开国家卫健委通知');link.href=v.notice_url;link.target='_blank';link.rel='noopener noreferrer';files.replaceChildren(notice(v.scope),link,table(['附件','操作'],v.attachments,a=>[a.title,button('选择国家附件',()=>{source.input.value=a.url;source.input.dispatchEvent(new Event('input',{bubbles:true}));source.wrap.scrollIntoView({block:'nearest'});})]));}))]),files);
   const batch=await auto('get_national_batch',{company:app.company,watch_run:name}),area=el('div');area.append(el('h4','','国家附件自动提取'),notice(batch.note));
   if(batch.available){const read=el('div');area.append(pairs([['状态',({Queued:'等待',Processing:'处理中',Completed:'完成',Partial:'部分未完成'})[batch.status]||batch.status],['来源范围不完整',batch.state.source_incomplete?'是':'否'],['超过上限',batch.state.omitted],['最后处理',batch.last_step_at||'尚未处理']]));
    if(batch.state.source_incomplete||batch.state.omitted||batch.state.tasks.some(t=>t.status==='Failed'))area.append(notice('来源或附件处理不完整；不能把缺失项视为无更新。',true));
    area.append(table(['类型','标题','状态','尝试','说明','操作'],batch.state.tasks,t=>{const actions=el('div');if(t.kind==='PDF'&&t.status==='Done'&&t.evidence){actions.append(button('查看国家附件线索',()=>app.perform(async()=>{const v=await auto('get_evidence',{company:app.company,name:t.evidence}),same=await auto('same_content_sources',{company:app.company,name:t.evidence});read.replaceChildren(notice(v.note),pairs([['来源',v.source_url],['SHA-256',v.sha256],['页数',v.extraction.total_pages],['指标代码',v.extraction.codes.map(r=>r.code).join('、')||'未识别'],['年度目标',v.extraction.annual_goals.map(r=>r.code).join('、')||'未识别']]),notice(same.note+(same.has_more?' 仅显示前 50 项。':'')),table(['相同文件摘要来源','观察时间'],same.sources,r=>[r.source_url,r.observed_at]));for(const p of v.extraction.pages){const fold=el('details'),summary=el('summary','','第 '+p.page+' 页'),pre=el('pre');pre.style.whiteSpace='pre-wrap';pre.textContent=p.text||'未提取到文字，请核对原文。';fold.append(summary,pre);read.append(fold);}})),button('选择此国家附件',()=>{source.input.value=t.url;source.input.dispatchEvent(new Event('input',{bubbles:true}));source.wrap.scrollIntoView({block:'nearest'});}));}return [t.kind==='Notice'?'通知':t.origin==='Registered Reference'?'登记参考附件':'PDF 附件',t.title,({Pending:'待处理',Done:'已处理',Failed:'失败'})[t.status]||t.status,t.attempts,t.error?failure(t.error):'—',actions];}),read);
   }
   area.append(button('请求处理国家附件',()=>app.perform(async()=>{const v=await auto('request',{company:app.company});app.message.append(notice(v.note));})));detail.append(area);
  };
  const refresh=async()=>{const rows=await national('list_runs',{company:app.company});history.replaceChildren(rows.length?table(['检查时间','结果','操作'],rows,r=>[r.finished_at,r.status==='Completed'?'完成':'部分未完成',button('查看国家检查',()=>app.perform(()=>show(r.name)))]):notice('尚无国家来源检查记录。'));detail.replaceChildren();if(rows.length)await show(rows[0].name);};
  box.body.append(button('请求国家栏目检查',()=>app.perform(async()=>{const v=await national('request_scan',{company:app.company});app.message.append(notice(v.note));})),button('刷新国家检查',()=>app.perform(refresh)),history,detail);host.append(box.root);await refresh();
 }
 window.RehabNationalWatch={render};
})();

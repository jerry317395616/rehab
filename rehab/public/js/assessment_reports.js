(() => {
  const C=window.rehab_clinical,R=window.RehabAssessmentCharts,api=(m,a)=>C.api('rehab.assessment_report_api.'+m,a);
  const stages={Initial:'初期',Interim:'中期',Final:'末期'};
  class Reports {
    constructor(owner){this.owner=owner;this.dialogs=new Set();}
    closeAll(){for(const dialog of [...this.dialogs])dialog.hide();this.dialogs.clear();}
    current(name){return this.owner.task_data?.task.name===name&&frappe.get_route()[0]==='rehab-assessments';}
    async open(args){
      this.closeAll();
      const anchor=this.owner.task_data.task.name;let loaded=null,digestSeen=null,busy=false,request=crypto.randomUUID(),generation=0;
      const dialog=new frappe.ui.Dialog({title:args.kind==='single'?'评估报告预览':'同版本评估对比报告预览',size:'extra-large',fields:[{fieldname:'content',fieldtype:'HTML'}],primary_action_label:'核对后准备打印',primary_action:async()=>{
        if(busy||!loaded||!this.current(anchor))return;const popup=window.open('about:blank','_blank');if(!popup){message.replaceChildren(C.notice('浏览器阻止了打印窗口，请允许弹窗后重试。',true));return;}
        busy=true;dialog.get_primary_btn().prop('disabled',true);
        try{const data=await api('prepare',{...args,expected_digest:loaded.report_digest,request_id:request});if(!this.current(anchor)||!dialog.is_visible){popup.close();return;}if(data.report_digest!==loaded.report_digest)throw Error('准备结果与已核对的报告版本不一致，请重新预览。');this.render(popup.document,data.report);const foot=popup.document.createElement('p');foot.className='ar-footer';foot.textContent=`准备人账号：${data.prepared_by}　准备时间：${data.prepared_at}（${data.report.timezone}）　准备记录：${data.event}\n内容摘要：${data.report_digest}。此摘要不是CA签章；此记录不证明已实际打印、保存PDF或对外发送。`;popup.document.body.append(foot);popup.focus();popup.print();message.replaceChildren(C.notice('报告已准备并打开打印窗口。是否实际打印或保存PDF由浏览器操作决定。'));}
        catch(e){popup.close();loaded=null;body.replaceChildren();message.replaceChildren(C.notice(C.errorMessage(e),true));}
        finally{busy=false;if(dialog.is_visible)dialog.get_primary_btn().prop('disabled',!loaded);}
      }});
      const root=C.el('div','rehab-clinical ar-preview'),message=C.el('div'),body=C.el('div');dialog.fields_dict.content.$wrapper[0].append(root);root.append(C.button('重新预览当前报告',()=>load()),message,body);
      const load=async()=>{if(busy)return;const token=++generation;loaded=null;dialog.get_primary_btn().prop('disabled',true);message.replaceChildren(C.notice('正在核对评估版本、实际时间及报告打印权限…'));body.replaceChildren();try{const data=await api('get_preview',args);if(token!==generation||!this.current(anchor)||!dialog.is_visible)return;if(data.report.patient.id!==this.owner.task_data.task.patient||data.report.company!==this.owner.task_data.task.company||data.report.anchor.name!==args.name)throw Error('患者、机构或评估上下文已切换，请重新打开报告。');loaded=data;if(digestSeen!==data.report_digest){request=crypto.randomUUID();digestSeen=data.report_digest;}message.replaceChildren(C.notice(data.report.notice));this.renderBody(body,data.report);dialog.get_primary_btn().prop('disabled',false);}catch(e){if(token===generation&&dialog.is_visible)message.replaceChildren(C.notice(C.errorMessage(e),true));}};
      this.dialogs.add(dialog);dialog.$wrapper.on('hidden.bs.modal',()=>{generation++;loaded=null;root.replaceChildren();this.dialogs.delete(dialog);});dialog.show();await load();
    }
    renderBody(root,data){
      const doc=root.ownerDocument,el=(tag,text,cls)=>{const n=doc.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=String(text);return n;},table=(head,rows)=>{const t=el('table'),thead=el('thead'),tr=el('tr');for(const h of head)tr.append(el('th',h));thead.append(tr);t.append(thead);const body=el('tbody');for(const values of rows){const row=el('tr');for(const v of values)row.append(el('td',v??'—'));body.append(row);}t.append(body);return t;};
      root.replaceChildren(el('h1',data.report_kind==='single'?'康复评估记录':'康复评估对比记录'),el('p',data.notice,'ar-notice'),el('p',`患者：${data.patient.name}　患者编号：${data.patient.id}`));
      if(data.patient.name_at_assignment&&data.patient.name_at_assignment!==data.patient.name)root.append(el('p','派工时登记姓名：'+data.patient.name_at_assignment+'。当前姓名与派工快照不同，原记录未改写。','ar-notice'));
      root.append(el('p',`机构：${data.company}　科室：${data.department}　医院时区：${data.timezone}`),el('p',`量表：${data.template.name}　冻结版本：${data.template.digest}`));
      if(data.template.scoring_rule)root.append(el('p',`逐项评分规则：${data.template.scoring_rule.title}　版本：${data.template.scoring_rule.version}`));
      if(data.template.description)root.append(el('p',data.template.description,'ar-text'));
      const a=data.anchor;root.append(el('p',`所选记录：${a.name}　阶段：${stages[a.stage]}　总分：${a.total_score}`),el('p',`实际评估：${a.assessed_at||'未登记'}　系统归档：${a.submitted_at}　归档账号：${a.submitted_by}`),el('p','就诊关联：'+(a.episode.inpatient_record||a.episode.patient_encounter||'未关联就诊，不能推定为某次住院或门诊')));
      if(a.rule_result){
        const result=a.rule_result, titles={total:'总分',standard:'标准分',...Object.fromEntries(result.dimensions.map(d=>['dimension:'+d.id,d.label]))};
        root.append(el('h2','量表规则结果'),el('p',`舍入前总分：${result.exact_total}　适用条件：${result.applicability||'按默认规则'}`));
        if(result.dimensions.length)root.append(table(['维度','得分'],result.dimensions.map(d=>[d.label,d.score])));
        if(result.norm){const n=result.norm;root.append(el('p',n.status==='Matched'?`标准分：${n.value}　常模：${n.label} ${n.version}　依据：${n.reference}`:'标准分：未匹配常模或换算区间'));}
        if(Object.keys(result.grades).length)root.append(table(['指标','等级','解释'],Object.entries(result.grades).map(([metric,grade])=>[titles[metric]||metric,grade?.label||'未匹配',grade?.interpretation||'—'])));
      }
      if(data.report_kind==='comparison'){
        root.append(el('h2','同版本历史对比 · '+data.metric.parameter),el('p',data.scope==='patient'?'已主动选择本机构全部已授权就诊；跨就诊结果不作为同次疗程变化。':'所选评估同一次明确就诊；未关联就诊时仅本条。','ar-notice'));
        const chart=el('div',undefined,'ar-chart-host');root.append(chart);R.plot(chart,data.records,data.metric.idx,data.metric.parameter);
        root.append(table(['记录 / 阶段','实际评估','系统归档','本项目分值','同次前次分差'],data.records.map(r=>[r.name+' / '+stages[r.stage],r.assessed_at||'未登记',r.submitted_at,R.value(r,data.metric.idx),data.differences[r.name]?String(data.differences[r.name].difference):'不计算'])));
      }
      const headings=a.rule_result?['项目 / 说明','有效分值','实际分值','换算 / 加权','作答或选项说明']:['项目 / 说明','有效分值','实际分值','选项说明'];
      root.append(el('h2','所选评估逐项评分'),table(headings,a.responses.map(r=>[
        r.parameter+(r.description!==r.parameter?'\n'+r.description:''),r.score_kind==='Choices'?'指定选项：'+r.allowed_values.join('、'):r.minimum_score+'～'+r.maximum_score+'整数',r.score,
        ...(a.rule_result?[r.transformed_score==null?'—':r.transformed_score+' / '+r.weighted_score]:[]),
        r.answer_state==='Skipped'?'按规则跳过':r.answer_state==='Unanswered'?'未作答':r.selected_label||'明确整数区间'
      ])),el('h2','评估结论'),el('p',a.conclusion||'未填写','ar-text'),el('h2','后续建议'),el('p',a.recommendations||'未填写','ar-text'));
    }
    render(doc,data){doc.open();doc.write('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"></head><body></body></html>');doc.close();doc.title=data.report_kind==='single'?'康复评估记录':'康复评估对比记录';const style=doc.createElement('style');style.textContent='body{font-family:Arial,"Microsoft YaHei",sans-serif;color:#162f29;margin:20px;font-size:12px}h1{text-align:center;font-size:22px}h2{font-size:15px;margin:20px 0 8px}p{line-height:1.7;overflow-wrap:anywhere}.ar-text{white-space:pre-wrap}.ar-notice{padding:10px;border:1px solid #839a90;background:#f7faf8}table{width:100%;border-collapse:collapse;table-layout:fixed}th,td{border:1px solid #b5c4bd;padding:7px;text-align:left;vertical-align:top;overflow-wrap:anywhere;white-space:pre-line}thead{display:table-header-group;break-inside:avoid}tr{break-inside:avoid}h2{break-after:avoid}.ah-chart{width:100%;height:auto;display:block}.ah-chart-note,.ar-footer{font-size:10px;white-space:pre-line}.ar-chart-host{break-inside:avoid}@page{size:A4;margin:12mm;@bottom-center{content:counter(page) " / " counter(pages);font-size:9px;color:#56645e}}@media print{body{margin:0}.ar-notice{background:none}}';doc.head.append(style);const root=doc.createElement('main');doc.body.replaceChildren(root);this.renderBody(root,data);}
    async history(){
      this.closeAll();
      const anchor=this.owner.task_data.task.name,dialog=new frappe.ui.Dialog({title:'报告输出记录',size:'large',fields:[{fieldname:'content',fieldtype:'HTML'}]}),root=C.el('div','rehab-clinical');dialog.fields_dict.content.$wrapper[0].append(root);let page=1,seq=0;
      const load=async()=>{const token=++seq;root.replaceChildren(C.notice('正在核对报告准备记录…'));try{const d=await api('get_history',{name:anchor,page_number:page});if(token!==seq||!this.current(anchor)||!dialog.is_visible)return;root.replaceChildren(C.notice(d.notice),C.table(['准备时间','账号','类型 / 范围','来源状态','内容摘要'],d.events,r=>[r.prepared_at,r.actor,(r.report_kind==='single'?'单份':'同版对比')+' / '+(r.scope==='episode'?'同次就诊':'本机构全部已授权就诊'),r.source_changed?'来源已变化，保留原准备摘要':'当前来源可核对',r.report_digest]));if(!d.events.length)root.append(C.notice('尚无报告准备记录。'));const prev=C.button('上一页输出记录',()=>{page--;load();}),next=C.button('下一页输出记录',()=>{page++;load();});prev.disabled=page===1;next.disabled=!d.has_more;root.append(prev,next);}catch(e){if(token===seq&&dialog.is_visible)root.replaceChildren(C.notice(C.errorMessage(e),true));}};this.dialogs.add(dialog);dialog.$wrapper.on('hidden.bs.modal',()=>{seq++;root.replaceChildren();this.dialogs.delete(dialog);});dialog.show();await load();
    }
  }
  window.RehabAssessmentReports=Reports;
})();

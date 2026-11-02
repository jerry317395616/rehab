/* Source-scoped diagnosis and recorded order risks. */
(()=>{
 class PatientRisk{
  constructor(pc){this.pc=pc;this.C=pc.C;this.patient=pc.selected_patient;this.encounter=pc.encounter;this.episode=pc.episode_name||null;this.page=pc.section_pages.risk||1;}
  alive(){return this.pc.tab==='risk'&&this.pc.selected_patient===this.patient&&this.pc.encounter===this.encounter&&(this.pc.episode_name||null)===this.episode;}
  async render(){const p=this.pc,C=this.C;p.content.replaceChildren(C.notice('正在核对本次就诊的诊断和风险来源…'));
   try{const data=await C.api('rehab.patient_risk_api.get_risk',{patient:this.patient,encounter:this.encounter,episode:this.episode,page:this.page});if(!this.alive())return;p.content.replaceChildren();
    const head=p.card('诊断与风险信息',data.scope);head.body.append(C.notice(data.notice));
    head.body.append(p.el('h4','','过敏信息'),p.el('p','pc-case-text',data.allergy.available?(data.allergy.value||'未记录，需核实'):'当前账号无权读取过敏信息。'));
    head.body.append(p.el('h4','','本次就诊诊断'));if(!data.diagnosis.available)head.body.append(C.notice(data.diagnosis.reason));else if(!data.diagnosis.rows.length)head.body.append(p.el('p','pc-muted','本次就诊尚无可见诊断记录。'));else for(const d of data.diagnosis.rows)head.body.append(p.el('p','pc-record-meta',d.diagnosis));p.content.append(head.root);
    const risks=p.card('医嘱中记录的风险核对','按所选就诊及当前账号权限显示；每条医嘱分别核对');
    if(!data.orders_available)risks.body.append(C.notice('当前账号无权读取医嘱风险来源或所需字段。'));else if(!data.orders.length)risks.body.append(p.el('p','pc-muted','当前范围内没有可见医嘱。'));
    const state={Clear:'已核对',Precautions:'有注意事项','Do Not Treat':'暂不治疗'},checks={Clear:'已核对',Precaution:'需注意',Contraindicated:'存在禁忌',Unknown:'尚未核实'};
    for(const o of data.orders){const row=p.el('article','pc-record');row.append(p.button(`${o.therapy_type||'康复医嘱'} · ${o.name}`,()=>C.open('Rehab Order',o.name)),p.el('p','pc-record-meta',`医嘱状态 ${C.label(o.status)} · ${o.signature_verified?'记录显示已验签（未重新核验）':'未完成 CA 验签'}`));
     if(o.state!=='recorded')row.append(C.notice(o.state==='invalid'?'风险内容格式待核对。':'该医嘱未记录结构化风险，请核实。',true));else{row.append(p.el('strong','',state[o.risk.disposition]||'待核对'),p.el('p','pc-record-meta',`核对时间 ${o.risk.assessed_at}`));for(const x of o.risk.checks)row.append(p.el('p','pc-case-text',`${x.label}：${checks[x.result]||'待核对'}${x.finding?' · '+x.finding:''}`));if(o.risk.precautions)row.append(p.el('p','pc-case-text','注意与处置：'+o.risk.precautions));}risks.body.append(row);}
    const nav=p.el('div','pc-record-pager'),prev=p.button('上一页',()=>{p.section_pages.risk=this.page-1;p.renderTab();}),next=p.button('下一页',()=>{p.section_pages.risk=this.page+1;p.renderTab();});prev.disabled=this.page<=1;next.disabled=!data.has_more;nav.append(p.el('span','',`第 ${this.page} 页`),prev,next);risks.body.append(nav);p.content.append(risks.root);
   }catch(e){if(this.alive())p.content.replaceChildren(C.notice(C.errorMessage(e),true));}}
 }
 window.RehabPatientRisk=PatientRisk;
})();

/* Canonical history is evidence, never a policy or clinical authorization. */
(() => {
  if(window.RehabInsuranceHistory)return;
  const C=window.rehab_clinical,{el,field,button,panel,pairs,table,notice}=C;
  const call=async(method,args)=>{const r=await fetch('/api/method/rehab.insurance_history_api.'+method,{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json','X-Frappe-CSRF-Token':frappe.csrf_token},body:JSON.stringify(args)}),d=await r.json();C.registerUserNames(d._rehab_user_names);if(!r.ok||d.exc_type||d.message===undefined)throw d;return d.message;};
  class RehabInsuranceHistory{
    static panel(parent,sourceKind,sourceName,seq){
      const box=panel('完整临床与收费历史来源','按本系统同患者同机构的全部现有原生记录采集，分别保留已提交治疗、有效排程及收费退费，不把退费当作治疗未发生。'),result=el('div'),yes=field('确认采集当前有权限的完整原生历史，不以采集结果替代政策审核或治疗授权',{type:'checkbox'});yes.input.checked=false;yes.wrap.classList.add('rc-report-choice');let page=1;
      const load=()=>parent.perform(async()=>{result.replaceChildren(notice('正在完整核对原始来源权限。'));const r=await call('get_records',{source_kind:sourceKind,source_name:sourceName,page_number:page});if(!parent.current(seq)||!box.root.isConnected)return;result.replaceChildren(table(['实际采集时间','采集人','来源关联结构','操作'],r.records,x=>[x.captured_at,C.userName(x.captured_by),x.source_complete?'完整':'有未解决问题',button('查看本次历史封存',()=>parent.go('history-record',x.name))]));if(!r.records.length)result.append(notice('尚无此实际来源的历史封存。'));if(page>1)result.append(button('较近的历史封存',()=>{if(parent.busy)return;page--;load();}));if(r.has_more)result.append(button('较早的历史封存',()=>{if(parent.busy)return;page++;load();}));});
      box.body.append(yes.wrap,button('采集完整临床与收费历史',()=>parent.perform(async()=>{const r=await call('capture',{source_kind:sourceKind,source_name:sourceName,request_id:crypto.randomUUID().replaceAll('-',''),confirmed:yes.input.checked});yes.input.checked=false;if(parent.current(seq))parent.go('history-record',r.document.name);}),true),button('查询此来源的历史封存',()=>{page=1;load();}),result);return box.root;
    }
    constructor(parent){this.p=parent;}
    async show(name,seq){
      const r=await call('get_record',{name});if(!this.p.current(seq))return;const d=r.document,n=r.counts,box=panel('临床与收费历史封存',d.name);this.p.company=d.company;this.p.patient=d.patient;this.p.companyPicker.set(d.company);this.p.patientPicker.set(d.patient);
      box.body.append(notice('本次是原生来源采集和关联结构核对，尚未执行完整医保政策判定，不授权治疗、计费或可支用额度。'),pairs([['机构',d.company],['患者',d.patient],['实际来源',({task:'实际治疗任务',session:'原生治疗记录',invoice:'原生发票'}[d.source_kind]||d.source_kind)+' · '+d.source_name],['实际采集时间',d.captured_at],['原生时区',r.time_zone+(r.timezone_configured?'':'（原生默认，尚未明确配置）')],['实际采集人',C.userName(d.captured_by)],['来源覆盖范围',r.scope],['封存时来源关联结构',d.source_complete?'结构核对完整':'存在未解决的来源问题'],['当前来源',r.source_current?'与本次封存一致':'已变化；历史封存保留，须重新采集'],['已提交治疗记录数',n.actual_services],['未形成已提交治疗的有效排程数',n.active_plans],['原始收费及退费明细数',n.financial_rows],['未提交治疗记录数',n.draft_sessions],['已取消治疗记录数',n.cancelled_sessions],['来源问题数',n.issues]]));
      if(!r.source_current)box.body.append(notice('此封存仅证明原采集时刻的原始来源，当前依据已变化，不能沿用为当前结论。',true));
      if(r.financial_totals===null)box.body.append(notice('来源关联结构不一致，暂不出具金额合计；请核对下方问题及原始记录。',true));
      else box.body.append(el('h4','','按项目、币种及原计量单位的已提交流水算术汇总'),table(['原生项目','币种/单位','正向数量','退费数量','净数量','未税正向金额','未税退费金额','未税净额','医保净额'],r.financial_totals,x=>[x.item_code,x.currency+' / '+x.uom,x.submitted_charge_qty,x.submitted_credit_qty,x.submitted_net_qty,x.submitted_charge_net_amount,x.submitted_credit_net_amount,x.submitted_net_amount,x.submitted_net_insurance_amount]));
      if(r.financial_totals_has_more)box.body.append(notice('当前显示前20项财务汇总，可用下方分项目完整汇总入口逐页核对全部项目。'));
      let section='services',page=1;const rows=el('div'),labels={services:'已提交实际治疗来源',plans:'尚未完成的有效排程',charges:'原生收费与退费流水',clinical_documents:'未提交或取消的临床记录',clinical_records:'专项与护理原始表单',financial_totals:'分项目完整财务汇总',issues:'未解决的来源问题'};
      const load=()=>this.p.perform(async()=>{rows.replaceChildren(notice('正在核对原始权限并读取封存明细。'));const data=await call('get_rows',{name,section,page_number:page});if(!this.p.current(seq))return;rows.replaceChildren(el('h4','',labels[section]+' · '+data.total+'条'));
        if(section==='services')rows.append(table(['原生治疗','任务','医嘱','项目/科室','实际开始','实际结束','分钟'],data.rows,x=>[x.source_name,x.task,x.rehab_order,x.therapy_type+' / '+(x.department||'未关联'),x.starts_at,x.ends_at,x.minutes]));
        if(section==='plans')rows.append(table(['实际任务','医嘱','项目','状态','开始','结束','分钟'],data.rows,x=>[x.source_name,x.rehab_order,x.therapy_type,x.status,x.starts_at,x.ends_at,x.minutes]));
        if(section==='charges')rows.append(table(['发票/明细','实际治疗','过账日','提交状态','方向','项目','数量/单位','币种','未税净额','医保金额','原发票/明细'],data.rows,x=>[x.invoice+' / '+x.source_name,x.session,x.posting_date,{'0':'草稿','1':'已提交','2':'已取消'}[x.docstatus],x.direction==='Credit'?'退费':'收费',x.item_code,x.qty+' / '+x.uom,x.currency,x.net_amount,x.insurance_coverage_amount,x.original_invoice?x.original_invoice+' / '+x.original_item:'—']));
        if(section==='clinical_documents')rows.append(table(['原生治疗','原状态','医嘱','任务','项目','原开始日期','原开始时间','原分钟数'],data.rows,x=>[x.name,x.docstatus==='0'?'未提交':'已取消',x.rehab_order,x.rehab_treatment_task,x.therapy_type,x.start_date,x.start_time,x.duration]));
        if(section==='clinical_records'){if(data.not_captured)rows.append(notice('原封存尚未采集此类表单，不能把空列表当作无记录，请重新采集完整来源。',true));else rows.append(table(['原始表单','治疗任务','表单类别','状态','实际记录人','开始','结束'],data.rows,x=>[x.name,x.treatment_task,x.kind==='TCM'?'中医专项':'护理',x.status,C.userName(x.recorded_by),x.actual_start,x.actual_end]));}
        if(section==='financial_totals'){if(data.unavailable)rows.append(notice('来源结构不一致，暂不出具金额合计。',true));else rows.append(table(['原生项目','币种/单位','正向数量','退费数量','净数量','未税正向金额','未税退费金额','未税净额','医保净额'],data.rows,x=>[x.item_code,x.currency+' / '+x.uom,x.submitted_charge_qty,x.submitted_credit_qty,x.submitted_net_qty,x.submitted_charge_net_amount,x.submitted_credit_net_amount,x.submitted_net_amount,x.submitted_net_insurance_amount]));}
        if(section==='issues')rows.append(table(['来源类型','原始记录','问题标识','原始问题'],data.rows,x=>[x.source_type,x.source_name,x.code,x.message]));
        if(page>1)rows.append(button('上一页封存明细',()=>{if(this.p.busy)return;page--;load();}));if(data.has_more)rows.append(button('下一页封存明细',()=>{if(this.p.busy)return;page++;load();}));
      });
      for(const [key,label] of Object.entries(labels))box.body.append(button(label,()=>{if(this.p.busy)return;section=key;page=1;load();}));box.body.append(rows,window.RehabInsuranceChecks.panel(this.p,d.name,seq),RehabInsuranceHistory.panel(this.p,d.source_kind,d.source_name,seq),button('返回本次资费分类',()=>this.p.go()));this.p.body.replaceChildren(box.root);await load();
    }
  }
  window.RehabInsuranceHistory=RehabInsuranceHistory;
})();

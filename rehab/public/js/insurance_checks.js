/* Current native policy preflight receipts. Acknowledgement grants no action. */
(() => {
  if(window.RehabInsuranceChecks)return;
  const C=window.rehab_clinical,{el,field,button,panel,pairs,table,notice}=C;
  const labels={Pass:'本版已配置条件未触发风险',Risk:'提示级风险，须核对',Blocked:'阻断或来源未知',NotAssessed:'本环节没有适用规则',Unknown:'来源未知',Block:'阻断',Warn:'提示',Schedule:'排程核验',Execution:'已提交治疗核验',Billing:'实际计费核验'};
  const label=x=>labels[x]||x||'—';
  const call=async(method,args)=>{const r=await fetch('/api/method/rehab.insurance_check_api.'+method,{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json','X-Frappe-CSRF-Token':frappe.csrf_token},body:JSON.stringify(args)}),d=await r.json();C.registerUserNames(d._rehab_user_names);if(!r.ok||d.exc_type||d.message===undefined)throw d;return d.message;};
  class RehabInsuranceChecks{
    static panel(parent,name,seq){
      const box=panel('实际来源医保规则核验','按实际服务日的已审核医保关联自动选择规则版本。本次核验使用二版明确统计口径，未接入HIS的外部历史不在覆盖范围。'),yes=field('确认按当前完整原生来源执行本版已配置规则核验',{type:'checkbox'}),rows=el('div');yes.input.checked=false;yes.wrap.classList.add('rc-report-choice');let page=1;
      const load=()=>parent.perform(async()=>{const r=await call('get_records',{history_record:name,page_number:page});if(!parent.current(seq)||!box.root.isConnected)return;rows.replaceChildren(table(['核验时间','核验人','环节','原结果','操作'],r.records,x=>[x.checked_at,C.userName(x.checked_by),label(x.stage),label(x.status),button('查看逐条核验回执',()=>parent.go('check-record',x.name))]));if(!r.records.length)rows.append(notice('此历史封存尚无规则核验回执。'));if(page>1)rows.append(button('较近的核验回执',()=>{page--;load();}));if(r.has_more)rows.append(button('较早的核验回执',()=>{page++;load();}));});
      box.body.append(yes.wrap,button('执行本版规则核验并封存结果',()=>parent.perform(async()=>{const r=await call('run',{history_record:name,request_id:crypto.randomUUID().replaceAll('-',''),confirmed:yes.input.checked});yes.input.checked=false;if(parent.current(seq))parent.go('check-record',r.document.name);}),true),button('查询规则核验回执',load),rows);return box.root;
    }
    constructor(parent){this.p=parent;}
    async show(name,seq){
      const r=await call('get_record',{name});if(!this.p.current(seq))return;const d=r.document,box=panel('医保规则核验回执 · '+label(d.status),d.name);this.p.company=d.company;this.p.patient=d.patient;this.p.companyPicker.set(d.company);this.p.patientPicker.set(d.patient);
      box.body.append(notice('回执仅说明本版已配置条件的核验结果。风险确认保留阅读说明，原风险仍存在；本入口不授予治疗、收费、外部医保结算或CA签章权限。'),pairs([['机构',d.company],['患者',d.patient],['实际来源',d.source_name],['环节',label(d.stage)],['实际核验时间',d.checked_at],['实际核验人',C.userName(d.checked_by)],['适用规则版本',r.policy.title+' · '+r.policy.name],['统筹地区',r.policy.jurisdiction],['当前来源及适用规则',r.source_current?'与本回执一致':'已变化或不再适用，不能沿用'],['覆盖范围',r.scope],['已执行条件数',r.result.applied_checks],['逐条结果数',r.finding_count],['明确排除的非康复费用来源数',r.resolved_exclusion_count],['未解决来源问题数',r.unresolved_issue_count]]));
      if(!r.source_current)box.body.append(notice('这是历史回执。请重新采集并核验当前来源，原风险确认也不能沿用于后续业务。',true));
      let page=1;const findings=el('div');
      const draw=(rows,total,hasMore)=>{findings.replaceChildren(el('h4','','逐条核验结果 · '+total+'条'),table(['条件','来源','结果','级别','观测值','配置上限','明确说明'],rows,x=>[x.rule,x.entry,label(x.status),label(x.severity),x.observed??x.nearest_minutes??'—',x.maximum??'—',x.message]));if(page>1)findings.append(button('上一页核验结果',()=>{page--;load();}));if(hasMore)findings.append(button('下一页核验结果',()=>{page++;load();}));};
      const load=()=>this.p.perform(async()=>{const f=await call('get_findings',{name,page_number:page});if(this.p.current(seq))draw(f.rows,f.total,f.has_more);});draw(r.result.findings,r.finding_count,r.finding_count>20);box.body.append(findings);
      let ackPage=1;const acks=el('div'),drawAcks=(rows,more)=>{acks.replaceChildren(el('h4','','风险阅读确认记录'),table(['确认时间','真实确认人','原始说明'],rows,x=>[x.confirmed_at,C.userName(x.confirmed_by),x.reason]));if(ackPage>1)acks.append(button('上一页风险确认',()=>{ackPage--;loadAcks();}));if(more)acks.append(button('下一页风险确认',()=>{ackPage++;loadAcks();}));};
      const loadAcks=()=>this.p.perform(async()=>{const a=await call('get_acknowledgements',{name,page_number:ackPage});if(this.p.current(seq))drawAcks(a.rows,a.has_more);});drawAcks(r.acknowledgements,r.acknowledgements_has_more);box.body.append(acks);
      if(r.can_acknowledge){const reason=field('已核对提示级风险的实际说明',{type:'textarea'}),yes=field('已核对本次全部提示；确认仅留存说明，不消除风险或授权业务',{type:'checkbox'});yes.wrap.classList.add('rc-report-choice');yes.input.checked=false;const request=crypto.randomUUID().replaceAll('-','');box.body.append(reason.wrap,yes.wrap,button('保存本人风险阅读确认',()=>this.p.perform(async()=>{await call('acknowledge',{name,reason:reason.input.value,request_id:request,confirmed:yes.input.checked});yes.input.checked=false;this.p.go('check-record',name);}),true));}
      box.body.append(button('查看关联的完整历史封存',()=>this.p.go('history-record',d.history_record)));this.p.body.replaceChildren(box.root);
    }
  }
  window.RehabInsuranceChecks=RehabInsuranceChecks;
})();

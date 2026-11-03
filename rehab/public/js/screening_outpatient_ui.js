/* Outpatient screening uses explicit encounter links and separately retained evidence. */
(()=>{
 if(!window.RehabScreening)return;
 const C=window.rehab_clinical,{el,button,field,linkField,panel,notice,pairs,table,errorMessage}=C;
 const api=(m,args={})=>C.api('rehab.screening_outpatient_api.'+m,args),id=()=>crypto.randomUUID().replaceAll('-','');
 const labels={'Rehab Physician':'康复医生','Rehab Therapist':'治疗师','Rehab Nurse':'护士',New:'待复核',Confirmed:'已确认介入',Dismissed:'本次不介入',Assigned:'已派评估',Matched:'规则匹配',Unknown:'数据待核对',NotMatched:'未匹配',Unconfigured:'无门诊规则',Closed:'门诊已关闭',High:'高风险',Moderate:'中风险',Review:'需复核',Initial:'初期',Interim:'中期',Final:'末期'};
 const label=v=>labels[v]||v||'—';
 const P=window.RehabScreening.prototype;
 P.outpatientRadar=async function(seq){
  if(!this.company){this.body.replaceChildren(notice('请选择机构。'));return;}
  const data=await api('radar',{company:this.company,department:this.department||null,page:this.pageNo});if(seq!==this.seq)return;
  if(data.available===false){this.body.replaceChildren(notice(data.scope,true));return;}
  const box=panel('当日门诊筛查',data.scope),dept=linkField('门诊科室筛选','Medical Department',this.department||'');
  box.body.append(dept.wrap,button('筛选门诊患者',()=>this.perform(async()=>{await dept.ready;this.department=dept.get();this.pageNo=1;this.go('outpatient');})),this.radarMetrics(data,'接诊'),el('p','rs-scope-line',`筛查时间：${data.as_of||'—'}  ·  可用门诊规则：${data.rules??'—'}  ·  因权限不可用：${data.unavailable_rules??'—'}`),notice('仅使用当日明确关联的门诊诊断和体征；缺失、未匹配或无规则不能视为没有风险。'));
  const title=el('div','rs-list-heading');title.append(el('h4','','门诊筛查列表'),el('span','','下方筛选仅作用于当前页'));box.body.append(title);const list=el('div','rs-patient-list'),filter=this.radarFilter(data.rows,list);box.body.append(filter.filters,list);
  for(const row of data.rows){const item=el('article','rs-item'),head=el('div','rs-patient-head'),identity=el('div');identity.append(el('h4','',row.patient_name+' · '+row.patient),el('p','rs-patient-meta',row.encounter+' · '+(row.department||'科室未记录')));head.append(identity,el('span','rs-state rs-state-'+row.state,label(row.state)));item.append(head);
   for(const m of row.matches){const line=el('div','rs-match'),details=el('div','rs-match-info');details.append(el('strong','',m.title+' v'+m.version+' · '+label(m.state)+(m.state==='Matched'?' · '+label(m.risk):'')),el('p','rs-match-reason',[...m.reasons,...m.missing,...m.unmatched].join('；')||'无补充说明'));line.append(details);
    if(m.state==='Matched'&&this.options.can_screen){const actions=el('div','rs-match-actions');actions.append(button('建立或查看筛查通知',()=>this.perform(async()=>{const r=await api('screen_encounter',{encounter:row.encounter,rule:m.rule});this.go('outpatient-case',r.case.name);})));line.append(actions);}item.append(line);}if(!row.matches.length)item.append(el('p','rs-empty-match','当前无可展示的规则结果。'));list.append(item);}
  filter.apply();if(!data.rows.length)box.body.append(notice('当前范围暂无可见当日门诊接诊；请核对机构、科室及来源权限。'));this.paging(data,box.body);const distribution=el('details','rs-distribution');distribution.append(el('summary','','查看本页风险分布'),this.visuals(data.rows));box.body.append(distribution);this.body.replaceChildren(box.root);
 };
 P.outpatientInbox=async function(seq){
  const data=await api('inbox',{company:this.company||null,mine:this.mine===false?0:1,page:this.pageNo});if(seq!==this.seq)return;
  const box=panel('门诊筛查收件箱','仅显示当前账号有权读取的门诊及规则来源。'),mine=field('仅显示发给我的记录',{type:'checkbox'});mine.input.checked=this.mine!==false;mine.input.addEventListener('change',()=>{this.mine=mine.input.checked;this.pageNo=1;this.go('outpatient-inbox');});
  box.body.append(mine.wrap,table(['患者编号','门诊接诊','状态','收件人','操作'],data.cases,r=>[r.patient,r.patient_encounter,label(r.status),C.userName(r.recipient),button('复核详情',()=>this.go('outpatient-case',r.name))]));this.paging(data,box.body);this.body.replaceChildren(box.root);
 };
 P.outpatientCase=async function(name,seq){
  const d=await api('get_case',{name});if(seq!==this.seq)return;const c=d.case,source=d.current.source,box=panel('门诊康复介入复核',source.patient_name+' · '+c.patient);
  box.body.append(pairs([['接诊号',c.patient_encounter],['科室',source.department],['状态',label(c.status)],['规则',d.rule.title+' v'+d.rule.version],['风险',label(d.content.risk)],['门诊诊断',source.diagnoses.join('、')||'未记录'],['接诊时间',source.encounter_at||'时间未记录'],['当前匹配',label(d.current.match.state)],['复核人',C.userName(c.reviewed_by)],['复核意见',c.review_note]]),el('h4','','规则建议（须医师核对）'),el('p','',d.content.suggestion),el('p','',[...d.current.match.reasons,...d.current.match.missing,...d.current.match.unmatched].join('；')));
  if(d.department_notices)box.body.append(notice(`临床科室通知历史：已建立 ${d.department_notices.ready} 条，因权限不足未建立 ${d.department_notices.blocked} 条；当前权限仍须核对。`));
  if(d.can_review){const reason=field('临床复核意见',{type:'textarea'}),doReview=decision=>this.perform(async()=>{await api('review_case',{name:c.name,expected_modified:c.modified,source_digest:d.current.source_digest,decision,reason:reason.input.value});this.go('outpatient-case',c.name);});box.body.append(reason.wrap,button('确认需要介入',()=>doReview('confirm')),button('记录本次不介入原因',()=>doReview('dismiss')));}
  if(d.can_assign)box.body.append(button('创建评估任务',()=>this.perform(()=>this.outpatientAssignment(d)),true));if(d.tasks.length)box.body.append(table(['任务','状态','操作'],d.tasks,r=>[r.name,label(r.status),button('打开评估',()=>{frappe.route_options={patient:c.patient,task:r.name};frappe.set_route('rehab-assessments');})]));
  const events=await api('events',{name:c.name});if(seq!==this.seq)return;box.body.append(el('h4','','筛查来源与处理历史'),table(['时间','操作人','操作','诊断来源','摘要'],events,r=>[r.event_time,C.userName(r.actor),r.action,(r.source.diagnoses||[]).join('、'),r.source_digest]));this.body.replaceChildren(box.root);
 };
 P.outpatientAssignment=async function(d){
  try{const options=await C.api('rehab.assessment_api.get_assignment_options',{patient:d.case.patient}),box=panel('分派门诊康复评估','按本次门诊和已复核筛查创建实际评估任务。'),stage=field('评估阶段',{value:'Initial',options:[{value:'Initial',label:'初期'},{value:'Interim',label:'中期'},{value:'Final',label:'末期'}]}),due=field('评估到期日期',{type:'date'}),template=field('评估量表',{options:[{value:'',label:'请选择'},...options.templates.map(x=>({value:x.name,label:x.name}))]}),assignee=field('评估执行人及角色',{options:[{value:'',label:'请选择'},...options.assignees.map((x,i)=>({value:String(i),label:(x.full_name||x.name)+' · '+label(x.role)}))]}),remarks=field('派工备注',{type:'textarea'}),request=id();
   box.body.append(stage.wrap,due.wrap,template.wrap,assignee.wrap,remarks.wrap,button('确认分派评估',()=>this.perform(async()=>{const person=options.assignees[Number(assignee.input.value)];if(!assignee.input.value||!person)throw Error('请选择实际评估执行人。');await api('assign',{name:d.case.name,expected_modified:d.case.modified,source_digest:d.current.source_digest,assignments:[{template:template.input.value,assignee:person.name,role:person.role}],stage:stage.input.value,due_date:due.input.value,remarks:remarks.input.value,request_id:request});this.go('outpatient-case',d.case.name);}),true),button('返回',()=>this.go('outpatient-case',d.case.name)));this.body.replaceChildren(box.root);
  }catch(e){this.message.replaceChildren(notice(errorMessage(e),true));}
 };
})();

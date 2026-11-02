/* Explicit, audited grouping of care records. No clinical source is rewritten. */
(() => {
 if(window.RehabPatientEpisodes)return;
 const KINDS={orders:'康复医嘱',assessments:'康复评估',followups:'康复随访',cases:'病例沟通与小结'};
 const STATES={Active:'已关联',Pending:'待独立复核',Rejected:'已退回',Withdrawn:'已撤销'};
 const uid=()=>`episode_${crypto.randomUUID().replaceAll('-','')}`;
 class PatientEpisodes{
  constructor(pc){this.pc=pc;this.C=pc.C;this.patient=pc.selected_patient;this.encounter=pc.encounter;}
  alive(){return this.pc.selected_patient===this.patient&&this.pc.encounter===this.encounter&&this.pc.tab==='episodes';}
  api(name,args){return this.C.api('rehab.patient_episode_api.'+name,args);}
  async render(){
   const pc=this.pc,C=this.C;pc.content.replaceChildren(C.notice('正在读取康复诊疗过程…'));
   try{
    const data=await this.api('list_episodes',{patient:this.patient,encounter:this.encounter});if(!this.alive())return;
    pc.content.replaceChildren();const visits=pc.card('就诊记录','切换具体门诊或住院，关联记录不会按日期猜测归属');
    if(!pc.data.encounters.length)visits.body.append(pc.el('p','pc-muted','当前账号没有可见的门诊或住院记录。'));
    for(const visit of pc.data.encounters){const row=pc.el('article','pc-record');const btn=pc.button(`${visit.kind==='Inpatient Record'?'住院／床旁':'门诊'} · ${visit.starts_at?visit.starts_at.slice(0,10):'时间待核对'} · ${visit.name}`,()=>{pc.encounter=visit.key;pc.episode_name=null;pc.section_pages={};pc.selectPatient(this.patient);});btn.setAttribute('aria-pressed',String(pc.encounter===visit.key));row.append(btn,pc.el('span','pc-record-meta',visit.status==='Discharged'?' · 已出院':''));visits.body.append(row);}pc.content.append(visits.root);
    if(pc.data.encounter&&pc.data.encounter.source_access!==false&&pc.data.encounter.department)await this.departmentEntry(visits.body);
    if(!this.alive())return;
    const box=pc.card('康复诊疗过程','按当前就诊及患者权限显示');
    box.body.append(pc.el('p','pc-scope-note','同一患者可有多次诊疗过程。关联用于组织资料，不会替代医嘱临床确认、签章、治疗或计费校验。'));
    const actions=pc.el('div','pc-case-actions');
    actions.append(pc.button('查询已结束过程',()=>{pc.view='ended';pc.care_setting='';pc.focus.input.value='ended';pc.page_number=1;pc.loadList();}));
    actions.append(pc.button('创建或管理中医专项疗程',()=>{frappe.route_options={...(frappe.route_options||{}),rehab_course_patient:this.patient};frappe.set_route('rehab-courses');}));
    if(data.can_manage&&pc.data.encounter&&pc.data.encounter.source_access!==false)actions.append(pc.button('＋ 新建诊疗过程',()=>this.create(),true));
    else if(data.can_manage&&!pc.data.encounter)actions.append(pc.el('span','pc-muted','请选择具体门诊或住院后新建。'));
    box.body.append(actions);
    if(!data.episodes.length)box.body.append(pc.el('p','pc-no-tasks','当前范围没有可见的康复诊疗过程。'));
    for(const episode of data.episodes){
     const row=pc.el('article','pc-record'),top=pc.el('div','pc-record-top');
     const open=pc.button(episode.title,()=>{pc.episode_name=episode.name;pc.section_pages={};pc.selectPatient(this.patient);});
     open.setAttribute('aria-pressed',String(pc.episode_name===episode.name));
     top.append(open,pc.tag(episode.status==='Active'?'进行中':'已结束',episode.status==='Active'?'teal':'amber'));
     row.append(top,pc.el('div','pc-record-meta',[episode.encounter_key.startsWith('ip:')?'住院／床旁':'门诊',pc.datetime(episode.opened_at),C.userName(episode.opened_by,'未记录')].join(' · ')));
     box.body.append(row);
    }
    pc.content.append(box.root);
    await new window.RehabTreatmentHolds(pc).render();
    if(pc.episode_name&&data.episodes.some(e=>e.name===pc.episode_name))await this.details(pc.episode_name);
    else pc.episode_name=null;
    const courses=await C.api('rehab.patient_center_api.get_records',{patient:this.patient,encounter:this.encounter,episode:pc.episode_name||null,section:'courses',page:pc.section_pages.courses||1});
    if(this.alive())pc.renderRecords('courses',courses);
   }catch(e){if(this.alive())pc.content.replaceChildren(C.notice(C.errorMessage(e),true));}
  }
  async departmentEntry(host){
   const pc=this.pc,C=this.C;
   try{
    const result=await C.api('rehab.patient_department_api.get_entry',{patient:this.patient,encounter:this.encounter});if(!this.alive())return;
    const row=pc.el('div','pc-record'),e=result.entry;
    row.append(pc.el('strong','','实际入科时间'),pc.el('p','pc-scope-note',e?`${result.department} · ${pc.datetime(e.entered_at)} · ${C.userName(e.recorded_by)} 登记；依据：${e.evidence}`:'尚未登记；不会使用入院或入住床位时间代替。'));
    if(result.can_write)row.append(pc.button(e?'更正入科时间':'登记入科时间',()=>this.editDepartmentEntry(result)));
    row.append(pc.el('p','pc-scope-note',result.notice));host.append(row);
   }catch(e){if(this.alive())host.append(pc.el('p','pc-scope-note','入科时间不可用：'+C.errorMessage(e)));}
  }
  editDepartmentEntry(data){
   const pc=this.pc,C=this.C,request=uid();if(!this.alive())return;
   const d=new frappe.ui.Dialog({title:data.entry?'更正实际入科时间':'登记实际入科时间',fields:[
    {fieldname:'entered_at',fieldtype:'Datetime',label:'实际入科时间',reqd:1,default:data.entry?.entered_at||''},
    {fieldname:'evidence',fieldtype:'Small Text',label:'时间来源或核对依据（更正时说明原因）',reqd:1},
    {fieldname:'confirmed',fieldtype:'Check',label:'已核对患者、本次就诊、科室和实际时间'}],primary_action_label:'保存登记',primary_action:async values=>{
     if(!this.alive())return;if(!values.confirmed){frappe.msgprint('请确认已完成核对。');return;}
     d.get_primary_btn().prop('disabled',true);
     try{await C.api('rehab.patient_department_api.record_entry',{patient:this.patient,encounter:this.encounter,entered_at:values.entered_at,evidence:values.evidence,expected_previous:data.entry?.name||'',request_id:request,confirmed:1});d.hide();if(this.alive()){await this.render();await pc.loadList();}}
     catch(e){frappe.msgprint(C.errorMessage(e));}finally{d.get_primary_btn().prop('disabled',false);}
    }});d.show();
  }
  async details(name){
   const pc=this.pc,C=this.C,data=await this.api('get_episode',{name});if(!this.alive()||pc.episode_name!==name)return;
   const ep=data.episode,box=pc.card(ep.title,ep.status==='Active'?'进行中':'已结束');
   box.body.append(C.pairs([['就诊关联',ep.encounter_key.startsWith('ip:')?'住院／床旁':'门诊'],['建立时间',pc.datetime(ep.opened_at)],['建立人',C.userName(ep.opened_by)],['结束时间',ep.closed_at?pc.datetime(ep.closed_at):'—']]));
   const actions=pc.el('div','pc-case-actions');
   if(data.can_manage&&ep.status==='Active')actions.append(pc.button('关联业务记录',()=>this.add(ep),true),pc.button('结束诊疗过程',()=>this.close(ep)));
   actions.append(pc.button('查看操作记录',()=>this.history(ep)));
   box.body.append(actions);
   if(data.can_manage&&ep.status==='Active')box.body.append(pc.el('p','pc-scope-note','结束前须处理待复核来源及未完成任务；关联医嘱须已关闭、到期或完成全部计划次数。已有完成治疗时须关联归档的末期评估和康复小结。'));
   if(!data.links.length)box.body.append(pc.el('p','pc-no-tasks','尚无可见的关联记录。'));
   for(const link of data.links){
    const row=pc.el('article','pc-record'),top=pc.el('div','pc-record-top');
    top.append(pc.button(link.source_title||KINDS[link.section]||'业务记录',()=>link.section==='cases'?pc.setTab('cases'):pc.openRecord(link.section,{name:link.source_name})),pc.tag(!link.source_current?'来源需重新核对':(STATES[link.status]||link.status),link.status==='Active'&&link.source_current?'teal':'amber'));
    row.append(top,pc.el('div','pc-record-meta',[KINDS[link.section],link.source_name,link.match_basis==='Matched'?'来源已明确关联就诊':'历史来源独立核对',pc.datetime(link.created_at),C.userName(link.created_by)].join(' · ')));
    if(link.evidence)row.append(pc.el('p','pc-scope-note','登记依据：'+link.evidence));
    if(link.review_note)row.append(pc.el('p','pc-scope-note','复核说明：'+link.review_note));
    const buttons=pc.el('div','pc-case-actions');
    if(data.can_manage&&ep.status==='Active'&&link.status==='Pending'&&link.created_by!==frappe.session.user){
     buttons.append(pc.button('复核通过',()=>this.review(link,'approve'),true),pc.button('退回',()=>this.review(link,'reject')));
    }
    if(data.can_manage&&['Active','Pending'].includes(link.status))buttons.append(pc.button('撤销关联',()=>this.withdraw(link)));
    row.append(buttons);box.body.append(row);
   }
   pc.content.append(box.root);
  }
  async history(ep){
   const pc=this.pc,C=this.C;
   try{const data=await this.api('get_history',{name:ep.name});if(!this.alive())return;
    const d=new frappe.ui.Dialog({title:'诊疗过程操作记录',size:'large',fields:[{fieldname:'body',fieldtype:'HTML'}]}),area=d.fields_dict.body.$wrapper[0];
    const labels={Opened:'建立过程',Closed:'结束过程',SourceLinked:'关联来源',SourceReviewRequested:'登记待复核来源',SourceReviewed:'独立复核通过',SourceRejected:'退回来源',SourceWithdrawn:'撤销关联'};
    if(!data.rows.length)area.append(pc.el('p','pc-muted','当前没有可见操作记录。'));
    for(const item of data.rows){const row=pc.el('div','pc-record');row.append(pc.el('strong','',labels[item.action]||'过程操作'),pc.el('div','pc-record-meta',pc.datetime(item.event_time)+' · '+C.userName(item.actor)));if(item.reason)row.append(pc.el('p','pc-case-text',item.reason));area.append(row);}d.show();
   }catch(e){frappe.msgprint(C.errorMessage(e));}
  }
  async create(){
   const pc=this.pc,C=this.C,encounter=pc.data.encounter;
   if(!encounter||!this.alive())return;
   try{
    const all=await this.api('list_episodes',{patient:this.patient,encounter:'all'});if(!this.alive())return;
    const options=[{value:'',label:'不关联既往过程'},...all.episodes.filter(e=>e.status==='Closed'&&e.company===encounter.company).map(e=>({value:e.name,label:e.title+' · '+pc.datetime(e.closed_at)}))];
    const d=new frappe.ui.Dialog({title:'新建康复诊疗过程',fields:[{fieldname:'title',fieldtype:'Data',label:'诊疗过程名称',reqd:1},{fieldname:'previous',fieldtype:'HTML'}],primary_action_label:'建立过程',primary_action:async values=>{
     if(!this.alive())return;d.get_primary_btn().prop('disabled',true);
     try{const result=await this.api('create_episode',{patient:this.patient,encounter_key:this.encounter,title:values.title,predecessor:previous.input.value||null,request_id:request});d.hide();if(this.alive()){pc.episode_name=result.episode.name;pc.section_pages={};await pc.selectPatient(this.patient);}}
     catch(e){frappe.msgprint(C.errorMessage(e));}finally{d.get_primary_btn().prop('disabled',false);}
    }});
    const previous=C.field('延续既往诊疗过程',{options});d.fields_dict.previous.$wrapper[0].append(previous.wrap);const request=uid();d.show();
   }catch(e){frappe.msgprint(C.errorMessage(e));}
  }
  add(ep){
   const pc=this.pc,C=this.C;if(!this.alive())return;
   let selected=[],page=1,sequence=0;
   const d=new frappe.ui.Dialog({title:'关联业务记录',size:'large',fields:[{fieldname:'picker',fieldtype:'HTML'},
    {fieldname:'evidence',fieldtype:'Small Text',label:'核对依据（历史未关联记录必填）'},
    {fieldname:'confirmed',fieldtype:'Check',label:'已核对患者、就诊及来源记录'}],primary_action_label:'登记关联',primary_action:async values=>{
     if(!this.alive()||pc.episode_name!==ep.name)return;
     const row=selected.find(x=>x.name===choice.input.value);if(!row){frappe.msgprint('请选择来源记录。');return;}
     if(!values.confirmed){frappe.msgprint('请确认已核对患者、就诊及来源记录。');return;}
     if(row.basis==='NeedsReview'&&!String(values.evidence||'').trim()){frappe.msgprint('历史未关联记录须填写实际核对依据。');return;}
     d.get_primary_btn().prop('disabled',true);
     try{const result=await this.api('add_source',{episode:ep.name,section:kind.input.value,source_name:row.name,evidence:values.evidence||'',confirmed:1,request_id:request});d.hide();frappe.show_alert({message:result.link.status==='Pending'?'已登记，等待另一位临床人员复核。':'已关联来源记录。',indicator:'green'});if(this.alive())await pc.selectPatient(this.patient);}
     catch(e){frappe.msgprint(C.errorMessage(e));}finally{d.get_primary_btn().prop('disabled',false);}
    }});
   const area=d.fields_dict.picker.$wrapper[0],kind=C.field('来源类型',{value:'orders',options:Object.entries(KINDS).map(([value,label])=>({value,label}))}),scope=C.field('查询范围',{value:'visit',options:[{value:'visit',label:'本次就诊'},{value:'patient',label:'本次就诊及患者历史'}]}),choice=C.field('来源记录',{options:[{value:'',label:'请选择'}]}),status=pc.el('p','pc-scope-note'),nav=pc.el('div','pc-case-actions');
   const prev=pc.button('上一页',()=>{page--;load();}),next=pc.button('下一页',()=>{page++;load();});nav.append(prev,next);area.append(kind.wrap,scope.wrap,choice.wrap,status,nav);
   const request=uid();
   const load=async()=>{const own=++sequence;choice.input.disabled=true;status.textContent='正在读取来源…';
    try{const data=await this.api('list_candidates',{episode:ep.name,section:kind.input.value,scope:scope.input.value,page});if(own!==sequence||!this.alive())return;
     selected=data.rows;choice.input.replaceChildren(new Option('请选择',''));
     for(const row of selected)choice.input.add(new Option(`${row.title} · ${row.name} · ${row.basis==='Matched'?'本次就诊':'待独立复核'}`,row.name));
     status.textContent=!data.available?'当前账号无权读取此类来源。':selected.length?'选择一条来源；历史未关联记录须由另一位临床人员复核。':'当前页没有可关联的来源。';
     prev.disabled=page<=1;next.disabled=!data.has_more;
    }catch(e){if(own===sequence)status.textContent=C.errorMessage(e);}finally{if(own===sequence)choice.input.disabled=false;}
   };
   kind.input.addEventListener('change',()=>{page=1;load();});scope.input.addEventListener('change',()=>{page=1;load();});d.show();load();
  }
  review(link,decision){
   const pc=this.pc,C=this.C,d=new frappe.ui.Dialog({title:decision==='approve'?'独立复核来源':'退回历史来源',fields:[{fieldname:'note',fieldtype:'Small Text',label:'复核说明',reqd:1},{fieldname:'confirmed',fieldtype:'Check',label:'已独立核对患者、就诊和来源依据'}],primary_action_label:decision==='approve'?'确认关联':'退回',primary_action:async values=>{
    if(!this.alive())return;d.get_primary_btn().prop('disabled',true);
    try{await this.api('review_source',{name:link.name,expected_modified:link.modified,decision,note:values.note,confirmed:values.confirmed?1:0});d.hide();if(this.alive())await this.pc.selectPatient(this.patient);}
    catch(e){frappe.msgprint(C.errorMessage(e));}finally{d.get_primary_btn().prop('disabled',false);}
   }});d.show();
  }
  withdraw(link){
   const C=this.C,d=new frappe.ui.Dialog({title:'撤销来源关联',fields:[{fieldname:'reason',fieldtype:'Small Text',label:'撤销原因',reqd:1}],primary_action_label:'撤销关联',primary_action:async values=>{
    if(!this.alive())return;d.get_primary_btn().prop('disabled',true);
    try{await this.api('withdraw_source',{name:link.name,expected_modified:link.modified,reason:values.reason});d.hide();if(this.alive())await this.pc.selectPatient(this.patient);}
    catch(e){frappe.msgprint(C.errorMessage(e));}finally{d.get_primary_btn().prop('disabled',false);}
   }});d.show();
  }
  close(ep){
   const C=this.C,d=new frappe.ui.Dialog({title:'结束康复诊疗过程',fields:[{fieldname:'reason',fieldtype:'Small Text',label:'结束原因',reqd:1},{fieldname:'confirmed',fieldtype:'Check',label:'已核对关联医嘱、治疗任务及结案资料'}],primary_action_label:'结束过程',primary_action:async values=>{
    if(!this.alive())return;d.get_primary_btn().prop('disabled',true);
    try{await this.api('close_episode',{name:ep.name,expected_modified:ep.modified,reason:values.reason,confirmed:values.confirmed?1:0});d.hide();if(this.alive())await this.pc.selectPatient(this.patient);}
    catch(e){frappe.msgprint(C.errorMessage(e));}finally{d.get_primary_btn().prop('disabled',false);}
   }});d.show();
  }
 }
 window.RehabPatientEpisodes=PatientEpisodes;
})();

/* Native Desk handoff jobs: pending request, personal acceptance, retained refusal. */
(()=>{
 const STATUS={Pending:'待本人接收',Accepted:'已接收',Rejected:'已拒绝待跟进',Withdrawn:'已撤回'};
 class TransferWorkspace{
  constructor(host){
   this.host=host;this.U=host.U;this.C=host.C;this.page=host.page;this.root=this.U.E('div','rv-page rv-transfers');this.page.main.append(this.root);this.memory=new Map();this.seq=0;
   frappe.router?.on('change',()=>{if(!this.active()&&this.dirty())this.remember();document.body.classList.toggle('rehab-v3-transfer-active',this.active());});
   window.addEventListener('beforeunload',e=>{if(this.active()&&(this.dirty()||this.pending)){e.preventDefault();e.returnValue='';}});
   document.addEventListener('keydown',e=>{if(e.key==='Escape'&&this.active()&&!this.sheet&&!document.querySelector('dialog[open]'))this.leave(()=>frappe.set_route('rehab-handoffs'));});
  }
  active(){const r=frappe.get_route(),i=r.indexOf('rehab-handoffs');return i>=0&&String(r[i+2]||'').startsWith('transfer-');}
  call(method,args={}){return this.C.api('rehab.transfer_api.'+method,args);}
  values(){return Object.fromEntries(Object.entries(this.fields||{}).map(([k,f])=>[k,f.input.type==='checkbox'?f.input.checked:f.input.value]));}
  capture(){return JSON.stringify(this.values());}
  dirty(){return !!this.fields&&this.capture()!==this.baseline;}
  context(){const r=this.data?.request,t=this.data?.task;return r?{actor:this.user,patient:r.patient,company:r.company,order:r.rehab_order,request:r.name,digest:r.source_digest}:t?{actor:this.user,patient:t.patient,company:t.company,order:t.rehab_order,task:t.name}:null;}
  remember(){if(this.name&&this.fields&&(this.dirty()||this.pending))this.memory.set(this.name+':'+this.mode,{values:this.values(),pending:this.pending,context:this.context()});}
  closeSheet(){if(this.sheet){this.sheet.root._transferNavigating=true;this.sheet.finish();this.sheet=null;}}
  async show(name,mode){
   this.remember();this.closeSheet();if(this.user!==frappe.session.user)this.memory.clear();this.user=frappe.session.user;this.name=name;this.mode=mode;this.root.hidden=false;this.host.root.hidden=true;document.body.classList.add('rehab-v3-transfer-active');
   const version=++this.seq;this.busy=false;this.disabledBefore=new Map();this.fields={};this.teamPanel=null;this.conditions=null;this.previewButton=null;this.baseline='{}';this.pending=null;this.preview=null;this.data=null;
   this.frame(mode==='transfer-future'?'长期转派范围与未来任务预览':mode==='transfer-single'?'单次任务转派申请':mode==='transfer-result'?'交接处理结果与责任时间轴':'接收交接与责任确认');
   try{
    const create=['transfer-single','transfer-future'].includes(mode),data=await this.call(create?'get_options':'get_state',{name});if(version!==this.seq)return;this.data=data;
    if(create)this.editor(data,mode==='transfer-future');else this.incoming(data,mode);
    this.baseline=this.capture();
    const memory=this.memory.get(name+':'+mode),context=this.context();
    if(memory&&JSON.stringify(memory.context)===JSON.stringify(context)){for(const [k,v]of Object.entries(memory.values)){const f=this.fields[k];if(!f||f.input.readOnly)continue;if(f.input.type==='checkbox')f.input.checked=!!v;else f.input.value=v;}this.pending=memory.pending;}
    else if(memory)this.memory.delete(name+':'+mode);
    if(this.teamPanel&&this.fields.therapy_team.input.value!=='__keep')this.teamPanel.hidden=false;this.refreshContext();this.renderPending();
   }catch(e){if(version===this.seq){this.note(this.C.errorMessage(e),true);const old=this.memory.get(name+':'+mode);if(old?.pending&&old.context?.actor===this.user&&old.pending.args.name===name){this.pending=old.pending;this.renderPending();}}}
  }
  hide(){this.remember();this.closeSheet();this.root.hidden=true;document.body.classList.remove('rehab-v3-transfer-active');}
  frame(title){
   const U=this.U,E=U.E;this.contextEpisode=null;this.root.replaceChildren();const head=E('header','rv-heading'),copy=E('div');copy.append(E('p','rv-breadcrumb','治疗管理 / 交接与异常'),E('h2','',title));head.append(copy,U.button('返回列表',()=>this.leave(()=>frappe.set_route('rehab-handoffs'))));
   this.message=E('div','rv-transfer-message');this.body=E('div','rv-transfer-body');this.actions=E('div','rv-actions');const footer=E('footer','rv-footer');footer.append(E('span','rv-caption','接收前原责任继续明确，执行前重新核验'),this.actions);this.root.append(head,this.message,this.body,footer);
  }
  note(value,error=false){const n=this.U.notice(value,error);(this.sheet?.message||this.message).replaceChildren(n);if(error){n.tabIndex=-1;n.focus({preventScroll:true});n.scrollIntoView({block:'nearest'});}}
  field(key,label,options={},parent){const f=this.U.field(label,options);f.input.dataset.transferField=key;this.fields[key]=f;parent?.append(f.root);return f;}
  refreshContext(){if(this.contextEpisode&&this.fields.episode)this.contextEpisode.textContent=this.fields.episode.input.value||'请明确选择康复疗程';}
  hero(source,parent){
   const U=this.U,E=U.E,c=U.card('');c.root.classList.add('rv-transfer-patient','rv-transfer-context');c.root.setAttribute('aria-label','当前患者、就诊与疗程');c.head.remove();const avatar=E('span','rv-transfer-avatar',String(source.patient_name||'患').replace(/【演示】/g,'').trim().slice(0,1));const who=E('div','rv-transfer-who');who.append(E('strong','',source.patient_name),E('small','',source.patient));
   const facts=U.pairs([['当前就诊',source.encounter_key||source.encounter],['康复疗程',source.episode||'请在下方明确选择']]);this.contextEpisode=facts.querySelectorAll('dd')[1];
   c.body.append(avatar,who,facts,U.button('查看全景档案',()=>this.leave(()=>{frappe.route_options={rehab_list_patient:source.patient,rehab_list_encounter:source.encounter_key||source.encounter,rehab_list_episode:this.fields.episode?.input.value||source.episode||''};frappe.set_route('rehab-patients',source.patient,'overview');})));parent.append(c.root);
  }
  sheetForm(title){
   const d=this.U.dialog(title,{drawer:true});this.sheet=d;d.root.classList.add('rv-transfer-sheet');d.message=this.U.E('div','rv-transfer-message');d.body.prepend(d.message);
   const back=()=>this.leave(()=>frappe.set_route('rehab-handoffs'));
   d.root.querySelector('.rv-dialog-close').addEventListener('click',e=>{e.stopImmediatePropagation();back();},true);
   d.root.addEventListener('cancel',e=>{e.preventDefault();e.stopImmediatePropagation();back();},true);
   d.root.addEventListener('close',()=>{if(!d.root._transferNavigating&&this.active())frappe.set_route('rehab-handoffs');});return d;
  }
  editor(data,future){
   const U=this.U,E=U.E,t=data.task;let parent=this.body,actions=this.actions;
   if(!future){const background=U.card('原任务责任');background.body.append(U.pairs([['患者',t.patient_name],['任务',t.name],['原责任人',data.responsible_name],['状态','接收前保留原任务责任']]));this.body.append(background.root);const d=this.sheetForm('单次任务转派申请');parent=d.body;actions=d.actions;}
   this.hero({...t,encounter_key:data.encounter_key,episode:data.episodes.length===1?data.episodes[0].name:''},parent);
   const card=U.card(future?'长期转派':'转派信息'),grid=E('div','rv-grid');card.body.append(grid);parent.append(card.root);
   this.field('task','任务',{value:t.name,readonly:true},grid);this.field('patient','患者',{value:t.patient_name+' · '+t.patient,readonly:true},grid);
   this.field('project','项目 / 时间',{value:t.therapy_type+' / '+t.starts_at+' — '+t.ends_at,readonly:true},grid);this.field('from','原责任人',{value:data.responsible_name,readonly:true},grid);
   const ep=this.field('episode','康复疗程 *',{options:[{value:'',label:'请选择明确关联疗程'},...data.episodes.map(r=>({value:r.name,label:r.title+' · '+r.name}))],value:data.episodes.length===1?data.episodes[0].name:''},grid);
   ep.root.classList.add('rv-span-all');ep.root.hidden=!future&&data.episodes.length===1;
   this.field('receiver',future?'接收治疗师 *':'接收人 *',{options:[{value:'',label:'请选择接收治疗师'},...data.therapists.map(r=>({value:r.name,label:r.full_name||'未维护姓名'}))]},grid);
   if(future){
    this.field('mode','转派范围 *',{options:[{value:'remaining',label:'本疗程同项目的已有未来任务'},...(data.can_permanent?[{value:'permanent',label:'已有未来任务及涉及医嘱的后续新排任务'}]:[])],value:'remaining'},grid);
    this.field('effective_from','开始生效 *',{type:'datetime-local',value:String(t.starts_at).replace(' ','T').slice(0,16)},grid);
    this.field('effective_to','结束时间（留空至本疗程同项目安排结束）',{type:'datetime-local'},grid);
    const info=E('p','rv-caption','仅纳入所选患者、本次就诊和疗程中，同项目、同原治疗师的未来任务；逐条列明医嘱来源。历史执行、其他项目及其他责任人的任务持续保留。持续转派约束本次列明医嘱的后续新排任务，新增医嘱须另行核对。');grid.append(info);
   }else this.field('mode','转派类型',{value:'仅本次任务',readonly:true},grid);
   if(data.can_change_team){const panel=E('div','rv-span-all');panel.hidden=true;this.teamPanel=panel;this.field('therapy_team','治疗组安排',{options:[{value:'__keep',label:'保留各任务原治疗组'},{value:'',label:'改为个人派工'},...(data.teams||[]).map(t=>({value:t.name,label:t.team_name}))],value:'__keep'},panel);grid.append(panel);const change=U.button('⋯',()=>{panel.hidden=!panel.hidden;});change.setAttribute('aria-label','调整治疗组');card.head.append(change);}
   const reason=this.field('reason','转派原因 *',{type:future?'textarea':'text'},grid);reason.root.classList.add('rv-span-all');reason.input.maxLength=2000;
   this.field('handoff','交接内容 *',{type:'textarea'},grid).root.classList.add('rv-span-all');
   this.conditions=U.card(future?'范围预览':'接收资格');this.conditions.body.append(U.notice('尚未核对拟接收人。提交前核对每条任务的资质、患者授权、班次和资源；申请不代表已获治疗或计费授权。'));parent.append(this.conditions.root);
   if(future){this.previewButton=U.button('预览未来任务',()=>this.previewScope());parent.append(this.previewButton);}
   const submit=U.button(future?'提交长期转派':'发送转派申请',()=>this.submitRequest(),true);actions.append(submit,U.button('取消',()=>this.leave(()=>frappe.set_route('rehab-handoffs'))));
   for(const [key,f]of Object.entries(this.fields))f.input.addEventListener('input',()=>{this.preview=null;if(key==='episode')this.refreshContext();if(['episode','receiver','mode','effective_from','effective_to','therapy_team'].includes(key))this.conditions.body.replaceChildren(U.notice('接收人或范围已变化，请重新核对接收条件。'));});
   if(!data.episodes.length)this.note('该任务尚无可读取且有效的疗程医嘱关联，请先在档案中核对，不能跨就诊猜测疗程。',true);
   if(future&&!data.can_permanent){submit.disabled=true;this.note('长期转派由具有当前任务权限的排程岗位发起。',true);}
  }
  requestValues(){const v=this.values(),t=this.data.task,future=this.mode==='transfer-future';return{name:t.name,expected_modified:t.modified,assigned_to:v.receiver,episode:v.episode,mode:future?v.mode:'single',...(v.therapy_team!==undefined&&v.therapy_team!=='__keep'?{therapy_team:v.therapy_team}:{}),...(future?{range_scope:'episode-project',effective_from:v.effective_from,effective_to:v.effective_to||null}:{}),...(future&&v.mode==='permanent'?{expected_assignment_token:this.data.assignment.token}:{})};}
  async previewScope(){
   if(this.busy||this.pending)return null;const args=this.requestValues();if(!args.assigned_to||!args.episode){this.note('请选择明确关联疗程和接收治疗师。',true);return null;}
   const version=this.seq,key=JSON.stringify(args),current=()=>version===this.seq&&this.active()&&key===JSON.stringify(this.requestValues());this.preview=null;this.setBusy(true);this.conditions.body.replaceChildren(this.U.notice('正在逐条核对任务范围与接收条件…'));
   try{const future=this.mode==='transfer-future',p=await this.call(future?'preview_scope':'preview',args);if(!current())return null;
    if(future){this.renderDiagnostics(p);if(!p.can_request||!p.diagnostics?.ready||!p.preview_token)return null;}
    else{this.conditions.body.replaceChildren(this.U.pairs([['项目资质与班次','本次范围核对通过；接收时重新核验'],['患者资料授权','当前资料访问范围核对通过'],['时间与资源','本次逐条核对通过'],['原任务责任','接收人确认前持续保留']]));}
    this.preview={args:key,data:p};return p;
   }catch(e){if(current()){this.conditions.body.replaceChildren(this.U.notice('本次核对未完成，请重新预览。',true));this.note(this.C.errorMessage(e),true);}return null;}finally{if(version===this.seq)this.setBusy(false);}
  }
  renderDiagnostics(p){
   const U=this.U,E=U.E,r=p.diagnostics;this.conditions.body.replaceChildren();if(!r?.rows?.length){this.conditions.body.append(U.notice('未取得完整范围结果，请重新预览。',true));return;}
   this.conditions.body.append(U.pairs([['医嘱 / 任务范围',(p.order_count||1)+' 条医嘱 · '+r.total+' 条任务'],['本次核对',r.ready?'本次逐条核对通过':r.ready_count+' 条通过 · '+r.blocked_count+' 条待处理'],['原任务责任','接收人确认前持续保留']]));
   const wrap=E('div','rv-table-wrap'),table=E('table','rv-table rv-transfer-diagnostics'),head=E('thead'),tr=E('tr');for(const label of ['任务','来源医嘱','原定时间','核对结果','处理入口'])tr.append(E('th','',label));head.append(tr);table.append(head);const body=E('tbody');
   for(const row of r.rows){const line=E('tr');line.dataset.diagnosticTask=row.name;line.append(E('td','',row.name),E('td','',row.rehab_order),E('td','',row.starts_at+' — '+row.ends_at));const result=E('td'),actions=E('td');result.append(E('strong',row.ready?'rv-transfer-pass':'rv-transfer-blocked',row.ready?'通过':'待处理'));
    for(const problem of row.issues){const note=E('p','rv-transfer-issue');note.append(E('strong','',problem.label+'：'),E('span','',problem.message));result.append(note);}
    const destinations=new Set(row.issues.map(i=>i.action));for(const action of destinations){const label={receiver:'调整接收人',schedule:'调整排程',inspect_task:'查看原任务',queue:'查看交接队列'}[action];if(label)actions.append(U.button(label,()=>this.resolveDiagnostic(row,action)));}
    line.append(result,actions);body.append(line);
   }table.append(body);wrap.append(table);this.conditions.body.append(wrap,U.notice(r.ready?'接收时重新核验全部范围；交接确认与执行前身份、风险、医嘱及签章核验分别记录。':'存在待处理任务，整批暂不能提交。处理后请返回并重新核对全部范围。',!r.ready));
  }
  resolveDiagnostic(row,action){
   if(this.busy||this.pending)return;if(action==='receiver'){const field=this.fields.receiver;field.root.scrollIntoView({block:'center'});field.input.focus({preventScroll:true});return;}
   this.leave(()=>{if(action==='queue'){frappe.set_route('rehab-handoffs');return;}frappe.route_options={rehab_transfer_return:{actor:this.user,source_task:this.name,target_task:row.name,mode:'transfer-future'}};frappe.set_route('rehab-schedule',row.name);});
  }
  async submitRequest(){
   if(this.pending||this.busy)return;const v=this.values();if(!String(v.reason||'').trim()||!String(v.handoff||'').trim()){this.note('请填写转派原因和交接内容。',true);return;}
   const args=this.requestValues(),future=this.mode==='transfer-future';
   if(future&&(!this.preview||this.preview.args!==JSON.stringify(args))){if(await this.previewScope())this.note('未来任务范围已预览，请核对后再次提交长期转派。');return;}
   const p=future?this.preview.data:await this.previewScope();if(!p)return;
   this.pending={method:'request',args:{...args,preview_token:p.preview_token,reason:v.reason,handoff:v.handoff,request_id:crypto.randomUUID()}};this.remember();await this.sendPending();
  }
  incoming(data,mode){
   const U=this.U,E=U.E,r=data.request;this.hero(r,this.body);const summary=U.card(mode==='transfer-result'?'当前有效责任':'待接收交接');summary.root.classList.add('rv-transfer-summary');summary.body.append(U.pairs([['交接单',r.name],['转派类型',r.mode==='single'?'单次转派':r.mode==='permanent'?'持续转派':'范围内未来任务'],['任务',r.source_task],['转出人',r.from_name],['拟接收人',r.receiver_name],['当前状态',STATUS[data.status]]]));
   if(mode==='transfer-result'){const columns=E('div','rv-transfer-result-columns'),timeline=U.card('责任链'),rows=[[r.creation,'发送转派申请',r.actor_name,'原责任人 '+r.from_name+' 在接收前持续保留']];if(data.decision)rows.push([data.decision.creation,STATUS[data.status],data.decision.actor_name||r.receiver_name,data.status==='Accepted'?'接收人本人确认，原责任记录持续保留':'本次转派未生效，任务与原责任持续保留']);for(const [at,title,actor,note]of rows){const item=E('div','rv-transfer-chain-item');item.append(E('time','',at||'时间待核对'),E('strong','',title),E('p','',actor),E('small','',note));timeline.body.append(item);}columns.append(timeline.root,summary.root);this.body.append(columns);}else this.body.append(summary.root);
   if(r.scope_kind==='episode-project')summary.body.append(U.notice('本疗程同项目范围：'+r.order_count+' 条医嘱，逐条保持原医嘱与就诊标识。'+(r.mode==='permanent'?'持续派工仅覆盖本次列明医嘱，新增医嘱须另行核对。':'')));
   if(data.viewer_is_lead)summary.body.append(U.notice('当前以交接负责组长身份跟进；接收确认仍由拟接收治疗师本人完成。'));
   if(r.team_mode==='Fixed')summary.body.append(U.notice('本次治疗组安排：'+r.team_label));
   const content=U.card('交接内容'),paper=E('article','rv-transfer-paper');paper.append(E('p','rv-caption',r.company),E('h3','','交接内容'),E('p','',r.patient_name+' · '+r.therapy_type),E('p','',r.handoff),E('p','rv-caption','转派原因：'+r.reason));content.body.append(paper);this.body.append(content.root);
   const scope=U.card('任务范围与当前责任');scope.body.append(this.table(['任务','来源医嘱','原定时间','当前状态','当前责任人'],data.tasks.map((t,i)=>[t.name,t.rehab_order||r.rehab_order,t.starts_at+' — '+t.ends_at,({Scheduled:'待执行前接单',Accepted:'已接单',Completed:'已完成',Cancelled:'已取消','Not Completed':'未完成'}[data.current[i].status]||data.current[i].status),data.current[i].assigned_name])));this.body.append(scope.root);
   if(data.source_changed&&data.status==='Pending')this.note('任务、医嘱或疗程已变化，不能直接接收旧交接；可说明原因拒绝，或由转出人撤回后重新申请。',true);
   if(data.decision){const record=U.card('处理证据');record.body.append(U.pairs([['处理时间',data.decision.creation],['结果',STATUS[data.status]],['说明',data.decision.reason],['建议可用时间',data.decision.suggested_at],['执行与费用','交接不产生实际执行、签章或费用']]));this.body.append(record.root);}
   this.notifications(data,this.body);
   if(mode==='transfer-reject'&&data.can_receive){this.refusal(data);return;}
   if(data.can_receive){const ack=this.field('ack','本人已逐项阅读交接内容、任务范围及当前患者风险',{type:'checkbox'},this.body);ack.input.checked=false;const accept=U.button('确认接收',()=>{if(!ack.input.checked){this.note('请先阅读并确认本次交接内容和任务范围。',true);return;}this.mutate('accept',{name:r.name,expected_digest:r.source_digest,acknowledged:1});},true);accept.disabled=data.source_changed;this.actions.append(accept,U.button('拒绝并说明',()=>this.leave(()=>frappe.set_route('rehab-handoffs',r.name,'transfer-reject'))));}
   if(data.can_withdraw)this.actions.append(U.button('撤回未生效申请',()=>this.withdraw(data)));
   if(data.status==='Rejected'&&data.can_withdraw===false&&[r.actor,r.from_therapist].includes(this.user))this.actions.append(U.button('重新分派',()=>frappe.set_route('rehab-handoffs',r.source_task,'transfer-single')));
   this.actions.append(U.button('返回队列',()=>this.leave(()=>frappe.set_route('rehab-handoffs'))));
   if(mode==='transfer-result'&&data.can_view_task)this.actions.prepend(U.button('查看治疗任务',()=>frappe.set_route('rehab-treatment-workstation',r.source_task),true));
   if(data.status==='Accepted')this.body.append(U.notice('拟接收人已本人确认，责任按本次处理记录生效。任务进入待执行前接单与核验；原核验不沿用，尚未形成实际执行或费用。'));
  }
  refusal(data){
   const U=this.U,E=U.E,r=data.request,d=this.sheetForm('拒绝交接与重新分派');this.hero(r,d.body);const c=U.card('拒绝原因'),grid=E('div','rv-grid');c.body.append(grid);d.body.append(c.root);
   this.field('request','交接单',{value:r.name,readonly:true},grid);this.field('recipient','接收人',{value:r.receiver_name,readonly:true},grid);
   this.field('category','原因类别 *',{options:[{value:'',label:'请选择原因类别'},{value:'时间冲突',label:'时间冲突'},{value:'资质或排班变化',label:'资质或排班变化'},{value:'患者临床条件待核对',label:'患者临床条件待核对'},{value:'其他',label:'其他'}]},grid);
   this.field('reason','冲突说明 *',{type:'textarea'},grid).root.classList.add('rv-span-all');this.field('suggested_at','建议可用时间',{type:'datetime-local'},grid);this.field('notice','当前通知对象',{value:data.notifications?.current_targets?.map(t=>t.name).join('、')||r.from_name+'、申请人 '+r.actor_name,readonly:true},grid);
   if(data.notifications&&data.notifications.lead_state!=='Ready')d.body.append(U.notice(data.notifications?.lead_state==='Unconfigured'?'尚未配置当前负责组长，仍由申请人及原责任人协调。':'当前组长不能读取完整交接来源，请原责任人联系有权限的管理岗位协调。',true));
   const retained=U.card('拒绝后责任');retained.root.classList.add('rv-transfer-retained');retained.body.append(U.pairs([['本次转派','尚未生效'],['原责任人',r.from_name+'保留'],['原预约','由原责任人与排程岗位继续协调'],['历史申请','保留拒绝原因，进入站内交接待办']]));d.body.append(retained.root);
   d.actions.append(U.button('提交拒绝并通知',()=>{const v=this.values();if(!v.category||!String(v.reason||'').trim()){this.note('请选择原因类别并填写冲突说明。',true);return;}this.mutate('reject',{name:r.name,expected_digest:r.source_digest,reason_category:v.category,reason:v.reason,suggested_at:v.suggested_at||null});},true),U.button('返回交接',()=>this.leave(()=>frappe.set_route('rehab-handoffs',r.name,'transfer-receive'))));
  }
  withdraw(data){const d=this.U.dialog('撤回未生效申请',{drawer:false}),f=this.U.field('撤回原因 *',{type:'textarea'});d.body.append(f.root);d.actions.append(this.U.button('确认撤回',()=>{if(!f.input.value.trim())return;d.finish();this.mutate('withdraw',{name:data.request.name,expected_digest:data.request.source_digest,reason:f.input.value});},true),this.U.button('返回',d.finish));}
  notifications(data,parent){
   const value=data.notifications;if(!value)return;const U=this.U,E=U.E,card=U.card('站内交接通知'),state={Ready:'已配置且具备当前来源权限',Unconfigured:'尚未配置当前负责组长',Unavailable:'配置或来源权限待核对'},roles={Requester:'申请人',SourceTherapist:'原责任治疗师',Receiver:'拟接收治疗师',TeamLead:'负责组长'};
   card.body.append(U.pairs([['当前负责组长',value.current_leads.map(r=>r.name).join('、')||state[value.lead_state]],['当前可加入待办的人员',value.current_targets?.map(r=>r.name).join('、')||'当前无可读取完整来源的通知对象']]));
   card.body.append(U.notice('以下记录表示已加入站内交接待办；交接接收确认及外部消息送达分别记录。'));
   const list=E('div');card.body.append(list);parent.append(card.root);let rows=[],version=this.seq;
   const render=v=>{rows.push(...v.history);list.replaceChildren();if(rows.length)list.append(this.table(['对应状态','通知对象','建立时职责','加入待办时间'],rows.map(r=>[STATUS[r.event]||r.event,r.recipient_name,r.roles.map(x=>roles[x]||x).join('、'),r.queued_at])));else list.append(E('p','rv-caption','暂无站内通知建立记录。'));if(v.has_more){const more=U.button('更多通知记录',async()=>{more.disabled=true;try{const next=await this.call('get_notice_history',{name:data.request.name,page:v.page+1});if(version===this.seq)render(next);}catch(e){if(version===this.seq){this.note(this.C.errorMessage(e),true);more.disabled=false;}}});list.append(more);}};render(value);
  }
  table(headers,rows){const U=this.U,E=U.E,wrap=E('div','rv-table-wrap'),table=E('table','rv-table'),head=E('thead'),tr=E('tr');for(const h of headers)tr.append(E('th','',h));head.append(tr);table.append(head);const body=E('tbody');for(const values of rows){const tr=E('tr');for(const v of values)tr.append(E('td','',v||'—'));body.append(tr);}table.append(body);wrap.append(table);return wrap;}
  mutate(method,args){if(this.busy||this.pending)return;this.pending={method,args:{...args,request_id:crypto.randomUUID()}};this.remember();this.sendPending();}
  setBusy(value){
   if(value&&!this.busy)this.disabledBefore=new Map([...this.actions.querySelectorAll('button'),...(this.conditions?.body.querySelectorAll('button')||[]),...(this.previewButton?[this.previewButton]:[]),...Object.values(this.fields).map(f=>f.input)].map(e=>[e,e.disabled]));
   this.busy=value;this.sheet?.setBusy(value);if(value)for(const e of this.disabledBefore.keys())e.disabled=true;else for(const [e,disabled]of this.disabledBefore||[])e.disabled=disabled;
  }
  async sendPending(){
   if(this.busy||!this.pending)return;const p=this.pending,version=this.seq;this.setBusy(true);let phase='preflight';
   try{
    if(p.method==='accept'&&window.RehabInsuranceAction)await window.RehabInsuranceAction.guardMethod('rehab.transfer_api.accept',p.args);
    phase='write';p.sent=true;const response=await frappe.call({method:'rehab.transfer_api.'+p.method,args:p.args,type:'POST',silent:true});if(response.exc||!response.message)throw Error('服务器回执待核对，请查询原结果。');if(version!==this.seq)return;await this.saved(response.message);
   }catch(e){if(version===this.seq){this.note(this.C.errorMessage(e),true);const keep=e?.rehab_keep_request||e?.responseJSON?.rehab_keep_request||phase==='preflight'&&p.sent;if(!keep&&(phase==='preflight'||e?.exc_type||e?.responseJSON?.exc_type))this.pending=null;this.renderPending();}}
   finally{if(version===this.seq)this.setBusy(false);}
  }
  async saved(result){this.pending=null;this.memory.delete(this.name+':'+this.mode);this.baseline=this.capture();this.closeSheet();frappe.set_route('rehab-handoffs',result.request,result.status==='Pending'?'transfer-receive':'transfer-result');}
  renderPending(){
   const parent=this.sheet?.message||this.message;parent.querySelector('.rv-transfer-recovery')?.remove();if(!this.pending)return;const p=this.pending,box=this.U.E('div','rv-transfer-recovery');box.append(this.U.notice('该请求回执尚待核对，继续使用原请求编号，避免重复交接。'),this.U.button('查询原转派结果',()=>this.recover()),this.U.button('重试原请求',()=>this.sendPending()));parent.append(box);
  }
  async recover(){if(this.busy||!this.pending)return;const p=this.pending;this.setBusy(true);try{const r=await this.call(p.method==='request'?'recover_request':'recover_decision',p.method==='request'?{request_id:p.args.request_id}:{name:p.args.name,action:p.method,request_id:p.args.request_id});if(r.found||r.terminal)await this.saved(r);else this.note('尚未查到原请求结果，可使用相同编号重试；原输入继续保留。');}catch(e){this.note(this.C.errorMessage(e),true);}finally{this.setBusy(false);this.renderPending();}}
  leave(go){
   if(this.busy)return;if(!this.dirty()&&!this.pending){this.closeSheet();go();return;}
   const d=this.U.dialog('当前交接尚未提交',{drawer:false});d.body.append(this.U.notice(this.pending?'原请求回执待核对，请保留本页后继续查询同一结果。':'可以保留当前输入后返回，或放弃尚未提交的内容。'));
   d.actions.append(this.U.button('继续编辑',d.finish),this.U.button('保留本页并返回',()=>{this.remember();d.finish();this.closeSheet();go();}));if(!this.pending)d.actions.append(this.U.button('放弃修改并返回',()=>{this.memory.delete(this.name+':'+this.mode);this.baseline=this.capture();d.finish();this.closeSheet();go();}));
  }
 }
 window.RehabTransferWorkspace=TransferWorkspace;
 window.renderRehabTransferQueue=async(host,parent,version)=>{
  const U=host.U,E=U.E,card=U.card('转派交接'),filter=E('div','rv-filter'),task=U.link('治疗任务','Rehab Treatment Task'),status=U.field('转派状态',{options:[{value:'Pending',label:'待本人接收'},{value:'Rejected',label:'已拒绝待跟进'},{value:'Accepted',label:'已接收'},{value:'Withdrawn',label:'已撤回'}],value:host.transferStatus||'Pending'});parent.append(card.root);filter.append(task.root,status.root);card.body.append(filter);const results=E('div');card.body.append(results);
  const go=mode=>{const value=task.get();if(!value){results.replaceChildren(U.notice('请先选择当前授权范围内的治疗任务。',true));return;}frappe.set_route('rehab-handoffs',value,mode);};filter.append(U.button('发起单次转派',()=>go('transfer-single'),true),U.button('长期转派',()=>go('transfer-future')));
  const load=async()=>{host.transferStatus=status.input.value;try{const data=await host.C.api('rehab.transfer_api.get_queue',{patient:host.patient||'',status:host.transferStatus,page:host.transferPage||1});if(version!==host.seq)return;if(data.can_manage_routing&&!filter.querySelector('[data-routing-settings]')){const settings=U.button('交接提醒设置',()=>frappe.set_route('List','Rehab Handoff Routing'));settings.dataset.routingSettings='1';filter.append(settings);}results.replaceChildren();if(!data.rows.length){results.append(E('div','rv-empty','当前筛选下没有可读取的转派交接。'));return;}const table=E('table','rv-table'),head=E('thead'),h=E('tr');for(const v of ['交接单 / 患者','任务 / 范围','原责任人','拟接收人','状态','操作'])h.append(E('th','',v));head.append(h);table.append(head);const body=E('tbody');for(const row of data.rows){const tr=E('tr');for(const v of [row.name+' / '+row.patient_name,row.source_task+' · '+row.task_count+'条',row.from_name,row.receiver_name,STATUS[row.status]])tr.append(E('td','',v));const td=E('td');td.append(U.button(row.can_receive?'接收交接':'查看交接',()=>frappe.set_route('rehab-handoffs',row.name,'transfer-receive')));tr.append(td);body.append(tr);}table.append(body);const wrap=E('div','rv-table-wrap');wrap.append(table);results.append(wrap);const pager=E('div','rv-pager'),prev=U.button('上一页',()=>{host.transferPage--;load();}),next=U.button('下一页',()=>{host.transferPage++;load();});prev.disabled=data.page<=1;next.disabled=!data.has_more;pager.append(prev,E('span','','第 '+data.page+' 页 · '+data.total+' 条'),next);results.append(pager);}catch(e){if(version===host.seq)results.replaceChildren(U.notice(host.C.errorMessage(e),true));}};
  filter.append(U.button('查询转派',()=>{host.transferPage=1;load();}));await load();
 };
})();

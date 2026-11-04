/* Document 04-04-06/07/10: native Desk, preserved facts and personal responsibility. */
(()=>{
 const LABELS={Running:'执行中',NeedsHandoff:'待补交接',PendingReview:'待医师复核',Reviewed:'已复核待处理',MakeupScheduled:'已建补做任务'};
 const DECISIONS={AllowMakeup:'允许依据有效医嘱另建补做任务',Hold:'继续暂停，待进一步临床处理',NoFurther:'本次无需补做，保留中断事实'};
 const ACTIONS={Received:'负责医护接收交接',Review:'医师本人复核',Handling:'后续处理意见',Makeup:'创建关联补做任务'};
 class Workspace{
  constructor(wrapper){
   this.U=window.RehabMedicalUI;this.C=window.rehab_clinical;this.page=frappe.ui.make_app_page({parent:wrapper,title:'交接与异常',single_column:true});
   this.root=this.U.E('div','rv-page rv-interruptions');this.page.main.append(this.root);this.seq=0;this.pageNo=1;this.memory=new Map();
   this.page.set_secondary_action('刷新',()=>this.leave(()=>this.show()),'refresh');
   const widgets=()=>document.body.classList.toggle('rehab-v3-interruption-active',this.active());frappe.router?.on('change',widgets);widgets();
   for(const [label,selector]of [['任务与预警','.rt-dock'],['康复助手','.rai-dock']])this.page.add_menu_item?.(label,()=>document.querySelector(selector)?.click());
   frappe.router?.on('change',()=>{if(!this.active()&&this.name&&this.fields&&(this.dirty()||this.pending))this.remember();});
   window.addEventListener('beforeunload',event=>{if(this.active()&&(this.dirty()||this.pending)){event.preventDefault();event.returnValue='';}});
   document.addEventListener('keydown',event=>{if(event.key==='Escape'&&this.active()&&this.name&&!document.querySelector('dialog[open]'))this.leave(()=>frappe.set_route('rehab-handoffs'));});
  }
  active(){return frappe.get_route().includes('rehab-handoffs');}
  call(method,args={}){return this.C.api('rehab.interruption_api.'+method,args);}
  snapshot(){return JSON.stringify(Object.fromEntries(Object.entries(this.fields||{}).map(([key,f])=>[key,f.input?.type==='checkbox'?f.input.checked:f.get?f.get():f.input?.value])));}
  dirty(){return this.fields&&this.baseline!==this.snapshot();}
  leave(go){
   if(this.busy)return;
   if(!this.dirty()&&!this.pending){go();return;}
   const d=this.U.dialog('当前处理尚未确认',{drawer:false});d.body.append(this.U.notice(this.pending?'原请求尚待核对，返回后请继续查询同一结果。':'输入尚未提交，可以保留本页内容后返回。'));
   d.actions.append(this.U.button('继续处理',d.finish),this.U.button('保留本页并返回',()=>{this.remember();d.finish();go();}));
  }
  remember(){if(this.name)this.memory.set(this.name+':'+this.mode,{snapshot:this.snapshot(),pending:this.pending});}
  async show(){
   const user=frappe.session?.user||'';if(this.user!==user){this.memory.clear();this.pending=null;}else if(this.name&&this.fields&&(this.dirty()||this.pending))this.remember();this.user=user;
   const route=frappe.get_route(),i=route.indexOf('rehab-handoffs');this.name=route[i+1]||'';this.mode=route[i+2]||'register';this.pending=null;
   if(this.name)await this.open(this.name,this.mode);else await this.queue();
  }
  frame(title){
   const U=this.U,E=U.E;this.root.replaceChildren();this.fields={};this.baseline='{}';this.options=null;
   const h=E('header','rv-heading'),copy=E('div');copy.append(E('p','rv-breadcrumb','治疗管理 / 交接与异常'),E('h2','',title));h.append(copy,U.button('返回列表',()=>this.leave(()=>frappe.set_route('rehab-handoffs'))));
   this.message=E('div','rv-interruption-message');this.body=E('div','rv-interruption-body');this.actions=E('div','rv-actions');const f=E('footer','rv-footer');f.append(E('span','rv-caption','保留原患者、就诊、疗程、执行及责任历史'),this.actions);this.root.append(h,this.message,this.body,f);
  }
  note(value,error=false){const notice=this.U.notice(value,error);this.message.replaceChildren(notice);if(error&&this.active()){notice.tabIndex=-1;notice.focus({preventScroll:true});this.message.scrollIntoView({block:'start'});}}
  field(key,label,options={},parent){const f=this.U.field(label,options);this.fields[key]=f;f.input.dataset.interruptionField=key;if(options.type==='datetime-local')f.input.step='1';parent?.append(f.root);return f;}
  check(key,label,parent){const f=this.field(key,label,{type:'checkbox'},parent);f.root.classList.add('rv-interruption-check');return f;}
  async queue(){
   const version=++this.seq;this.name='';this.frame('交接与异常处理队列');const U=this.U,E=U.E;
   const filter=E('form','rv-filter'),patient=U.link('患者','Patient',this.patient||''),status=U.field('处理状态',{options:[{value:'',label:'全部中断'},...Object.entries(LABELS).filter(([key])=>key!=='Running').map(([value,label])=>({value,label}))],value:this.status||''});
   filter.append(patient.root,status.root,U.button('查询',()=>{this.patient=patient.get();this.status=status.input.value;this.pageNo=1;this.queue();},true));filter.addEventListener('submit',event=>event.preventDefault());this.body.append(filter);
   const card=U.card('中断与补做待处理事项');card.body.className='rv-table-wrap';this.body.append(card.root);
   card.body.append(U.notice('正在读取当前岗位授权范围内的原始中断记录…'));
   try{const data=await this.call('get_queue',{page:this.pageNo,status:this.status||'',patient:this.patient||''});if(version!==this.seq)return;card.body.replaceChildren();
    if(!data.rows.length)card.body.append(E('div','rv-empty','当前筛选下没有可读取的中断记录。'));
    else{const table=E('table','rv-table'),head=E('thead'),tr=E('tr');for(const label of ['原任务 / 执行','患者 / 项目','实际中断','原执行责任','负责医护接收人','状态','操作'])tr.append(E('th','',label));head.append(tr);table.append(head);const body=E('tbody');
     for(const row of data.rows){const t=E('tr');for(const values of [[row.name,row.execution],[row.patient_name,row.therapy_type],[row.actual_end],[row.actor_name],[row.receiver_name]]){const td=E('td','',values[0]);if(values[1])td.append(E('small','',values[1]));t.append(td);}const state=E('td');state.append(U.badge(LABELS[row.status]||row.status,row.status==='MakeupScheduled'?'green':'amber'));const action=E('td'),b=U.button('查看',()=>frappe.set_route('rehab-handoffs',row.name,row.status==='NeedsHandoff'?'register':'review'));b.className='rv-link';action.append(b);t.append(state,action);body.append(t);}table.append(body);card.body.append(table);}
    const pager=E('div','rv-pager');pager.append(U.button('上一页',()=>{if(this.pageNo>1){this.pageNo--;this.queue();}}),E('span','','第 '+data.page+' 页 · '+data.total+' 条'),U.button('下一页',()=>{if(data.has_more){this.pageNo++;this.queue();}}));pager.firstChild.disabled=data.page<=1;pager.lastChild.disabled=!data.has_more;card.body.append(pager);
    this.body.append(U.notice('当前已接入中断交接、医师复核及关联补做。单次转派、长期转派与改约的独立申请流程仍在继续完善。'));
   }catch(error){if(version===this.seq){card.body.replaceChildren();this.note(this.C.errorMessage(error),true);}}
  }
  async open(name,mode){
   const route=frappe.get_route(),i=route.indexOf('rehab-handoffs');if(route[i+1]!==name||(route[i+2]||'register')!==mode)frappe.set_route('rehab-handoffs',name,mode);
   const version=++this.seq;this.name=name;this.mode=mode;this.frame(mode==='register'?'执行中断与已发生事实登记':mode==='result'?'交接处理结果与责任时间轴':'中断复核与补做任务建立');
   try{const data=await this.call('get_state',{name});if(version!==this.seq)return;
    if(data.task.name!==name||data.execution.treatment_task!==name||['patient','company'].some(k=>data.task[k]!==data.execution[k]))throw Error('返回数据与原任务或患者不一致。');
    this.data=data;this.identity();if(mode==='register')this.registration();else if(mode==='result')this.result();else this.review();
    const memory=this.memory.get(name+':'+mode);if(memory){const values=JSON.parse(memory.snapshot);for(const [key,f]of Object.entries(this.fields)){if(!(key in values))continue;if(f.input?.type==='checkbox')f.input.checked=values[key];else if(f.control)await f.control.set_value(values[key]);else f.input.value=values[key];}this.pending=memory.pending;this.note(this.pending?'保留的原请求仍待核对，请先查询结果。':'已恢复本页未确认输入，请核对当前原始来源。');}
    this.baseline=this.snapshot();this.renderPending();
   }catch(error){if(version===this.seq){this.data=null;this.body.replaceChildren();this.note(this.C.errorMessage(error),true);}}
  }
  identity(){const U=this.U,r=this.data.execution,t=this.data.task,c=U.card(t.patient_name+' · '+t.patient);c.root.classList.add('rv-interruption-identity');c.body.append(U.pairs([['本次就诊',r.encounter_key],['康复疗程',r.episode],['原医嘱 / 项目',r.rehab_order+' / '+t.therapy_type],['原执行责任',r.actor_name]]));for(const value of c.body.querySelectorAll('dd'))value.title=value.textContent;this.body.append(c.root);}
  original(){const U=this.U,r=this.data.execution,c=U.card('原始中断记录');c.root.classList.add('rv-interruption-original');c.body.append(U.pairs([['原任务',r.treatment_task],['原执行',r.name],['实际开始 / 中断',r.actual_start+' / '+(r.actual_end||'尚未结束')],['实际完成量',r.amount==null?'尚未登记':r.amount+' '+r.unit],['状态',r.status==='Interrupted'?'已中断，原事实保留':'执行中'],['患者反应',r.reaction],['临床复核',this.data.review?DECISIONS[this.data.review.decision]+' · '+this.data.review.actor_name:'待授权医师复核']]));if(r.clinical_notice)c.body.append(U.notice('原执行核对提示：'+r.clinical_notice,true));return c;}
  registration(){
   const U=this.U,E=U.E,data=this.data,r=data.execution,layout=E('div','rv-workspace'),c=U.card('中断记录'),aside=U.card('保留与阻断'),grid=E('div','rv-grid');layout.append(c.root,aside.root);this.body.append(layout);
   for(const [label,value]of [['执行流水',r.name],['患者',data.task.patient_name+' · '+r.patient],['治疗开始',r.actual_start]])grid.append(U.field(label,{value,readonly:true}).root);
   if(data.can_register){
    if(r.status==='Running'){
     this.field('time_mode','中断时间登记方式',{value:'Now',options:[{value:'Now',label:'现场中断：首次保存时取院内当前时间'},{value:'Recorded',label:'补录真实中断时间'}]},grid);
     this.field('actual_end','实际中断时间',{type:'datetime-local'},grid);this.field('entry_reason','实际时间补录说明',{type:'textarea'},grid);
     this.field('amount','已完成实际量 *',{type:'number'},grid).input.step='any';this.field('unit','实际量单位 *',{options:[{value:'',label:'请选择'},...data.units.map(value=>({value,label:value}))]},grid);
     this.field('result','已发生治疗及中断经过 *',{type:'textarea'},grid);this.field('reaction','患者反应 *',{type:'textarea'},grid);
     const toggle=()=>{const v=this.fields.time_mode.input.value==='Recorded';this.fields.actual_end.root.hidden=!v;this.fields.entry_reason.root.hidden=!v;};this.fields.time_mode.input.addEventListener('change',toggle);toggle();
    }else for(const [label,value]of [['实际中断',r.actual_end],['已完成实际量',r.amount+' '+r.unit],['已保存中断经过',r.result],['患者反应',r.reaction]])grid.append(U.field(label,{value,readonly:true,type:label.includes('经过')||label==='患者反应'?'textarea':'text'}).root);
    this.field('reason','中断原因 *',{type:'textarea'},grid);this.field('handling','现场处理及待交接事项 *',{type:'textarea'},grid);this.field('receiver','负责医护接收人 *',{options:[{value:'',label:'请选择原患者授权范围内的负责医护'},...data.receivers]},grid);
    for(const key of ['reason','handling','reaction','result','entry_reason'])this.fields[key]?.root.classList.add('rv-wide');
    this.actions.append(U.button('提交中断并交接',()=>this.register('review'),true),U.button('保存过程记录',()=>this.register('register')));
   }else{grid.append(U.pairs([['中断原因',data.handoff?.reason],['现场处理及待交接事项',data.handoff?.handling],['负责医护接收人',data.handoff?.receiver_name],['交接录入时间',data.handoff?.recorded_at]]));this.actions.append(U.button('中断复核与后续处理',()=>this.leave(()=>frappe.set_route('rehab-handoffs',this.name,'review')),true));}
   c.body.append(grid);aside.body.append(U.pairs([['已发生部分治疗','如实保留'],['恢复或补做','须授权医师复核及有效医嘱'],['自动标记完成','禁止'],['费用','另按真实执行与院内规则核对']]));
   c.body.append(U.notice('院内时间：'+data.time_zone+'。两项保存操作均登记真实中断并生成专业复核待办。'));
  }
  values(){const out={};for(const [key,f]of Object.entries(this.fields))out[key]=f.input?.type==='checkbox'?(f.input.checked?1:0):f.get?f.get():f.input.value;return out;}
  async register(next){
   if(this.busy||this.pending)return;const data=this.data,values=this.values();if(values.time_mode==='Now'){values.actual_end='';values.entry_reason='';}
   this.pending={method:'register',args:{name:this.name,expected_modified:data.execution.modified,...values,request_id:crypto.randomUUID()},next};this.remember();await this.send();
  }
  setBusy(value){this.busy=value;this.body.inert=value;for(const b of this.actions.querySelectorAll('button'))b.disabled=value;}
  async send(){
   if(this.busy||!this.pending)return;const pending=this.pending,name=this.name,seq=this.seq;this.setBusy(true);
   try{await this.call(pending.method,pending.args);if(seq!==this.seq||name!==this.name)return;this.pending=null;this.memory.delete(name+':'+this.mode);this.baseline=this.snapshot();this.setBusy(false);await this.open(name,pending.next||'result');this.note('已保存原中断交接及本次本人处理记录。执行量、签署及费用分别保留。');}
   catch(error){if(seq===this.seq){this.note(this.C.errorMessage(error),true);if(error?.exc_type||error?.responseJSON?.exc_type){this.pending=null;this.memory.delete(name+':'+this.mode);}this.renderPending();}}
   finally{if(seq===this.seq)this.setBusy(false);else this.busy=false;}
  }
  renderPending(){
   this.pendingBar?.remove();this.pendingBar=null;for(const f of Object.values(this.fields))if(f.input)f.input.disabled=!!this.pending;if(!this.pending)return;
   const U=this.U,b=U.E('div','rv-interruption-pending');this.pendingBar=b;b.append(U.notice('原请求结果尚未确认。请查询原结果或沿用同一请求重试；当前输入已保留。',true));
   if(this.pending.method==='register')b.append(U.button('查询原中断交接结果',()=>this.query()));
   b.append(U.button('沿用原请求重试',()=>this.send()));this.message.append(b);for(const f of Object.values(this.fields))if(f.input)f.input.disabled=true;
  }
  async query(){
   if(this.busy||!this.pending)return;const pending=this.pending,seq=this.seq;this.setBusy(true);
   try{const result=await this.call('query_registration',{name:this.name,request_id:pending.args.request_id});if(seq!==this.seq)return;
    if(result.status==='Saved'){const name=this.name;this.pending=null;this.memory.delete(name+':'+this.mode);this.setBusy(false);await this.open(name,pending.next);this.note('已找到原中断交接结果，没有重复登记。');}
    else this.note(result.status==='Conflict'?'原执行已有其他交接，请刷新核对原记录。':'尚未找到原请求保存结果，可以沿用同一原请求重试。',true);
   }catch(error){if(seq===this.seq)this.note(this.C.errorMessage(error),true);}
   finally{if(seq===this.seq){this.setBusy(false);this.renderPending();}}
  }
  review(){
   const U=this.U,E=U.E,data=this.data,r=data.execution;this.body.append(this.original().root);
   if(!data.handoff){this.body.append(U.notice('原执行尚未完成负责医护交接登记，请由原治疗师补齐。'));this.actions.append(U.button('返回中断记录',()=>this.leave(()=>frappe.set_route('rehab-handoffs',this.name,'register'))));return;}
   const handoff=U.card('临床交接');handoff.body.append(U.pairs([['中断原因',data.handoff.reason],['现场处理',data.handoff.handling],['负责医护接收人',data.handoff.receiver_name],['接收情况',data.events.some(x=>x.action==='Received')?'本人已接收':'待接收人本人确认']]));this.body.append(handoff.root);
   if(data.can_receive){this.check('received_ack','本人已阅读原中断事实、患者反应及现场处理',handoff.body);handoff.body.append(U.button('确认接收临床交接',()=>this.mutate('receive',{acknowledged:this.fields.received_ack.input.checked?1:0},'review'),true));}
   if(data.can_review){const c=U.card('授权医师复核'),grid=E('div','rv-grid');this.field('decision','后续临床安排结论 *',{options:Object.entries(DECISIONS).map(([value,label])=>({value,label})),value:data.review?.decision||'Hold'},grid);this.field('review_content','复核意见及后续安排依据 *',{type:'textarea'},grid).root.classList.add('rv-wide');this.check('review_ack','本人已核对原实际起止、部分执行量、患者反应及交接事实',grid);c.body.append(grid,U.notice('由原医嘱授权医师本人记录复核意见。复核记录不会替代医嘱有效性或 CA 签章验证。'),U.button('保存医师复核',()=>this.mutate('review',{decision:this.fields.decision.input.value,content:this.fields.review_content.input.value,expected_review:data.review?.name||'',acknowledged:this.fields.review_ack.input.checked?1:0},'review'),true));this.body.append(c.root);}
   if(data.review){const c=U.card('已关联的医师复核意见');c.body.append(U.pairs([['复核人 / 时间',data.review.actor_name+' / '+data.review.event_time],['复核结论',DECISIONS[data.review.decision]],['意见及依据',data.review.content],['复核标识',data.review.name]]));this.body.append(c.root);}
   if(data.can_manage&&data.review){const c=U.card('后续安排'),grid=E('div','rv-grid');this.field('handling_content','本次后续处理说明 *',{type:'textarea'},grid).root.classList.add('rv-wide');c.body.append(grid);this.body.append(c.root);this.actions.append(U.button('仅保存处理意见',()=>this.mutate('save_handling',{review_event:data.review.name,content:this.fields.handling_content.input.value},'result')));
    if(data.can_makeup){const order=U.link('补做依据医嘱 *','Rehab Order',r.rehab_order);this.fields.rehab_order=order;grid.append(order.root,U.button('读取医嘱与排程资源',()=>this.loadOptions(grid)));this.makeupGrid=grid;this.makeupButton=U.button('创建关联补做任务',()=>this.makeup(),true);this.makeupButton.disabled=true;this.actions.prepend(this.makeupButton);c.body.append(U.notice('使用新的任务标识，重新检查有效医嘱、原疗程、人员资质和资源。原部分量仍计入频次历史，超出医嘱次数须另行开立有效医嘱。'));}
   }
   if(data.makeup_task)this.body.append(U.notice('已建立关联补做任务：'+data.makeup_task));
   this.actions.append(U.button('返回中断记录',()=>this.leave(()=>frappe.set_route('rehab-handoffs',this.name,'register'))),U.button('责任时间轴',()=>this.leave(()=>frappe.set_route('rehab-handoffs',this.name,'result'))));
  }
  async loadOptions(grid){
   if(this.busy)return;const version=this.seq,wanted=this.fields.rehab_order.get();this.options=null;this.makeupButton.disabled=true;
   try{const options=await this.call('get_makeup_options',{name:this.name,rehab_order:wanted});if(version!==this.seq||this.fields.rehab_order.get()!==wanted)return;
    for(const key of ['assigned_to','starts_at','ends_at','room','equipment','therapy_team','risk_acknowledged']){this.fields[key]?.root.remove();delete this.fields[key];}
    this.options=options;const choose=(rows,label)=>[{value:'',label},...rows.map(row=>({value:row.name,label:row.full_name||row.resource_name||row.team_name||row.name}))];
    this.field('assigned_to','接收治疗师 *',{options:choose(options.therapists,'请选择治疗师')},grid);this.field('starts_at','计划开始 *',{type:'datetime-local'},grid);this.field('ends_at','计划结束 *',{type:'datetime-local'},grid);
    this.field('room','治疗场地 *',{options:choose(options.resources.filter(x=>x.resource_type==='Room'),'请选择场地')},grid);this.field('equipment','治疗设备',{options:choose(options.resources.filter(x=>x.resource_type==='Equipment'),'无设备')},grid);this.field('therapy_team','治疗组',{options:choose(options.teams,'沿用人员当前治疗组')},grid);this.check('risk_acknowledged','已阅读本次有效医嘱注意事项及排程风险',grid);
    this.makeupButton.disabled=false;this.note('已读取所选医嘱的当前排程资源，请核对后建立新的补做任务。');
   }catch(error){if(version===this.seq)this.note(this.C.errorMessage(error),true);}
  }
  makeup(){
   if(!this.options||this.options.order.name!==this.fields.rehab_order.get()){this.note('依据医嘱已变化，请重新读取资源并核对。',true);return;}
   const values=this.values();this.mutate('create_makeup',{review_event:this.data.review.name,content:values.handling_content,rehab_order:values.rehab_order,assigned_to:values.assigned_to,starts_at:values.starts_at,ends_at:values.ends_at,room:values.room,equipment:values.equipment,therapy_team:values.therapy_team,risk_acknowledged:values.risk_acknowledged},'result');
  }
  mutate(method,args,next){if(this.busy||this.pending)return;this.pending={method,args:{name:this.name,...args,request_id:crypto.randomUUID()},next};this.remember();this.send();}
  result(){
   const U=this.U,E=U.E,data=this.data;this.body.append(this.original().root);const c=U.card('处理结果与责任时间轴'),list=E('ol','rv-interruption-timeline');
   if(data.handoff){const item=E('li');item.append(E('strong','','原治疗师保存中断交接'),E('p','',data.handoff.actor_name+' · '+data.handoff.recorded_at),E('p','','负责医护接收人：'+data.handoff.receiver_name),E('p','',data.handoff.handling));list.append(item);}
   for(const row of data.events){const item=E('li');item.append(E('strong','',ACTIONS[row.action]||row.action),E('p','',row.actor_name+' · '+row.event_time),E('p','',row.decision?DECISIONS[row.decision]:row.content));if(row.decision)item.append(E('p','',row.content));if(row.related_task)item.append(E('p','','关联新任务：'+row.related_task));if(row.review_event)item.append(E('small','','依据复核：'+row.review_event));list.append(item);}c.body.append(list);this.body.append(c.root);
   this.actions.append(U.button('查看实际执行',()=>this.leave(()=>frappe.set_route('rehab-treatment-workstation',this.name,'recorded'))),U.button('中断复核与后续处理',()=>this.leave(()=>frappe.set_route('rehab-handoffs',this.name,'review')),true));
  }
 }
 window.RehabInterruptionWorkspace=Workspace;
})();

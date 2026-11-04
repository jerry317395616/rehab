/* Document 04-04-06/07/10: native Desk, preserved facts and personal responsibility. */
(()=>{
 const LABELS={Running:'执行中',NeedsHandoff:'待补交接',PendingReview:'待医师复核',Reviewed:'已复核待处理',MakeupScheduled:'已建补做任务'};
 const DECISIONS={AllowMakeup:'允许依据有效医嘱另建补做任务',Hold:'继续暂停，待进一步临床处理',NoFurther:'本次无需补做，保留中断事实'};
 const ACTIONS={Received:'负责医护接收交接',Review:'医师本人复核',Handling:'后续处理意见',Makeup:'创建关联补做任务'};
 class Workspace{
  constructor(wrapper){
   this.U=window.RehabMedicalUI;this.C=window.rehab_clinical;this.page=frappe.ui.make_app_page({parent:wrapper,title:'交接与异常',single_column:true});
   this.root=this.U.E('div','rv-page rv-interruptions');this.page.main.append(this.root);this.seq=0;this.pageNo=1;this.memory=new Map();
   this.page.set_secondary_action('刷新',()=>this.change?.active()?this.change.leave(()=>this.show()):this.transfer?.active()?this.transfer.leave(()=>this.show()):this.leave(()=>this.show()),'refresh');
   const widgets=()=>document.body.classList.toggle('rehab-v3-interruption-active',this.active());frappe.router?.on('change',widgets);widgets();
   for(const [label,selector]of [['任务与预警','.rt-dock'],['康复助手','.rai-dock']])this.page.add_menu_item?.(label,()=>document.querySelector(selector)?.click());
   frappe.router?.on('change',()=>{if(!this.active()&&this.name&&this.fields&&(this.dirty()||this.pending))this.remember();});
   window.addEventListener('beforeunload',event=>{if(this.active()&&(this.dirty()||this.pending)){event.preventDefault();event.returnValue='';}});
   document.addEventListener('keydown',event=>{if(event.key==='Escape'&&this.active()&&this.name&&!document.querySelector('dialog[open]'))this.leave(()=>frappe.set_route('rehab-handoffs'));});
  }
  active(){const r=frappe.get_route(),i=r.indexOf('rehab-handoffs');return i>=0&&!/^(transfer|change)-/.test(String(r[i+2]||''));}
  call(method,args={}){return this.C.api('rehab.interruption_api.'+method,args);}
  snapshot(){return JSON.stringify(Object.fromEntries(Object.entries(this.fields||{}).map(([key,f])=>[key,f.input?.type==='checkbox'?f.input.checked:f.get?f.get():f.input?.value])));}
  dirty(){return this.fields&&this.baseline!==this.snapshot();}
  leave(go){
   if(this.busy)return;
   if(!this.dirty()&&!this.pending){go();return;}
   const d=this.U.dialog('当前处理尚未确认',{drawer:false});d.body.append(this.U.notice(this.pending?'原请求尚待核对，返回后请继续查询同一结果。':'输入尚未提交，可以保留本页内容后返回。'));
   d.actions.append(this.U.button('继续处理',d.finish),this.U.button('保留本页并返回',()=>{this.remember();d.finish();go();}));
  }
  sourceContext(){const r=this.data?.execution;return r?{actor:this.user,execution:r.name,patient:r.patient,company:r.company,order:r.rehab_order,episode:r.episode,encounter:r.encounter_key,review:this.data.review?.name||''}:null;}
  remember(){const source=this.sourceContext();if(source&&this.changedReview)source.review=this.changedReview;if(this.name)this.memory.set(this.name+':'+this.mode,{snapshot:this.snapshot(),pending:this.pending,source});}
  async show(){
   const user=frappe.session?.user||'';if(this.user!==user){this.memory.clear();this.pending=null;}else if(this.name&&this.fields&&(this.dirty()||this.pending))this.remember();this.user=user;
   const current=frappe.get_route(),position=current.indexOf('rehab-handoffs');
   if(String(current[position+2]||'').startsWith('change-')){this.seq++;this.transfer?.hide();this.change||=new window.RehabScheduleChangeWorkspace(this);await this.change.show(current[position+1],current[position+2],current[position+3]||'');return;}
   this.change?.hide();if(String(current[position+2]||'').startsWith('transfer-')){this.seq++;this.transfer||=new window.RehabTransferWorkspace(this);await this.transfer.show(current[position+1],current[position+2]);return;}
   this.transfer?.hide();this.root.hidden=false;
   const route=frappe.get_route(),i=route.indexOf('rehab-handoffs');this.name=route[i+1]||'';this.mode=route[i+2]||'register';this.pending=null;
   if(this.name)await this.open(this.name,this.mode);else await this.queue();
  }
  frame(title){
   const U=this.U,E=U.E;this.root.replaceChildren();this.fields={};this.baseline='{}';this.options=null;this.resourcePanel=this.resourceGrid=this.makeupButton=this.contextPanel=this.supplement=this.projectPreview=this.planRange=this.orderStatus=this.checks=null;this.recordedTime='';this.changedReview=null;this.optionsError='';
   const h=E('header','rv-heading'),copy=E('div');copy.append(E('p','rv-breadcrumb','治疗管理 / 交接与异常'),E('h2','',title));h.append(copy,U.button('返回列表',()=>this.leave(()=>frappe.set_route('rehab-handoffs'))));
   this.message=E('div','rv-interruption-message');this.body=E('div','rv-interruption-body');this.actions=E('div','rv-actions');const f=E('footer','rv-footer');f.append(E('span','rv-caption','保留原患者、就诊、疗程、执行及责任历史'),this.actions);this.root.append(h,this.message,this.body,f);
  }
  note(value,error=false){const notice=this.U.notice(value,error);this.message.replaceChildren(notice);if(error&&this.active()){notice.tabIndex=-1;notice.focus({preventScroll:true});this.message.scrollIntoView({block:'start'});}}
  field(key,label,options={},parent){const f=this.U.field(label,options);this.fields[key]=f;f.input.dataset.interruptionField=key;if(options.type==='datetime-local')f.input.step='1';parent?.append(f.root);return f;}
  check(key,label,parent){const f=this.field(key,label,{type:'checkbox'},parent);f.root.classList.add('rv-interruption-check');return f;}
  async queue(){
   const version=++this.seq;this.name='';this.frame('交接与异常处理队列');const U=this.U,E=U.E;
   if(window.renderRehabTransferQueue)await window.renderRehabTransferQueue(this,this.body,version);
   if(window.renderRehabScheduleChanges)await window.renderRehabScheduleChanges(this,this.body,version);
   const filter=E('form','rv-filter'),patient=U.link('患者','Patient',this.patient||''),status=U.field('处理状态',{options:[{value:'',label:'全部中断'},...Object.entries(LABELS).filter(([key])=>key!=='Running').map(([value,label])=>({value,label}))],value:this.status||''});
   filter.append(patient.root,status.root,U.button('查询',()=>{this.patient=patient.get();this.status=status.input.value;this.pageNo=1;this.queue();},true));filter.addEventListener('submit',event=>event.preventDefault());this.body.append(filter);
   const card=U.card('中断与补做待处理事项');card.body.className='rv-table-wrap';this.body.append(card.root);
   card.body.append(U.notice('正在读取当前岗位授权范围内的原始中断记录…'));
   try{const data=await this.call('get_queue',{page:this.pageNo,status:this.status||'',patient:this.patient||''});if(version!==this.seq)return;card.body.replaceChildren();
    if(!data.rows.length)card.body.append(E('div','rv-empty','当前筛选下没有可读取的中断记录。'));
    else{const table=E('table','rv-table'),head=E('thead'),tr=E('tr');for(const label of ['原任务 / 执行','患者 / 项目','实际中断','原执行责任','负责医护接收人','状态','操作'])tr.append(E('th','',label));head.append(tr);table.append(head);const body=E('tbody');
     for(const row of data.rows){const t=E('tr');for(const values of [[row.name,row.execution],[row.patient_name,row.therapy_type],[row.actual_end],[row.actor_name],[row.receiver_name]]){const td=E('td','',values[0]);if(values[1])td.append(E('small','',values[1]));t.append(td);}const state=E('td');state.append(U.badge(LABELS[row.status]||row.status,row.status==='MakeupScheduled'?'green':'amber'));const action=E('td'),b=U.button('查看',()=>frappe.set_route('rehab-handoffs',row.name,row.status==='NeedsHandoff'?'register':'review'));b.className='rv-link';action.append(b);t.append(state,action);body.append(t);}table.append(body);card.body.append(table);}
    const pager=E('div','rv-pager');pager.append(U.button('上一页',()=>{if(this.pageNo>1){this.pageNo--;this.queue();}}),E('span','','第 '+data.page+' 页 · '+data.total+' 条'),U.button('下一页',()=>{if(data.has_more){this.pageNo++;this.queue();}}));pager.firstChild.disabled=data.page<=1;pager.lastChild.disabled=!data.has_more;card.body.append(pager);
    this.body.append(U.notice('转派由拟接收治疗师本人处理。改约、取消、医嘱停止与实际未完成分别留痕；已有实际执行进入中断及临床复核流程。'));
   }catch(error){if(version===this.seq){card.body.replaceChildren();this.note(this.C.errorMessage(error),true);}}
  }
  async open(name,mode){
   const route=frappe.get_route(),i=route.indexOf('rehab-handoffs');if(route[i+1]!==name||(route[i+2]||'register')!==mode)frappe.set_route('rehab-handoffs',name,mode);
   const version=++this.seq;this.name=name;this.mode=mode;this.frame(mode==='register'?'执行中断与已发生事实登记':mode==='result'?'交接处理结果与责任时间轴':'中断复核与补做任务建立');
   try{const data=await this.call('get_state',{name});if(version!==this.seq)return;
    if(data.task.name!==name||data.execution.treatment_task!==name||['patient','company'].some(k=>data.task[k]!==data.execution[k]))throw Error('返回数据与原任务或患者不一致。');
    this.data=data;this.identity();if(mode==='register')this.registration();else if(mode==='result')this.result();else this.review();
    const key=name+':'+mode,context=this.sourceContext();let memory=this.memory.get(key);
    if(memory?.source&&Object.keys(context).some(k=>k!=='review'&&memory.source[k]!==context[k])){this.memory.delete(key);memory=null;}
    if(this.resourcePanel){try{await this.orderReady;if(version!==this.seq)return;if(memory){const old=JSON.parse(memory.snapshot);if(old.rehab_order)await this.fields.rehab_order.control.set_value(old.rehab_order);}await this.loadOptions();}catch(error){this.optionsError=this.C.errorMessage(error);this.note('原中断事实继续保留；排程资料读取失败：'+this.optionsError,true);}if(version!==this.seq)return;}
    if(memory){const values=JSON.parse(memory.snapshot);for(const [field,f]of Object.entries(this.fields)){if(!(field in values))continue;if(f.input?.type==='checkbox')f.input.checked=values[field];else if(f.control)await f.control.set_value(values[field]);else f.input.value=values[field];}this.pending=memory.pending;
     if(mode==='review'&&memory.source&&memory.source.review!==context.review){this.changedReview=memory.source.review||'尚无复核';if(this.fields.review_ack)this.fields.review_ack.input.checked=false;this.note('已有新的医师复核。原输入已保留，提交前请核对最新意见。',true);this.message.append(this.U.button('核对最新复核',()=>this.confirmLatestReview()));}
     else this.note(this.pending?'保留的原请求仍待核对，请先查询结果。':'已恢复本页未确认输入，请核对当前原始来源。');
    }
    if(this.optionsError)this.note('本页输入和原中断事实保留；排程资料读取失败：'+this.optionsError,true);
    this.syncTime();this.syncMode();if(this.fields.result?.input.value&&this.supplement)this.supplement.open=true;if(this.fields.review_content?.input.value&&this.contextPanel)this.contextPanel.hidden=false;this.baseline=this.snapshot();this.renderPending();
   }catch(error){if(version===this.seq){this.data=null;this.body.replaceChildren();this.note(this.C.errorMessage(error),true);}}
  }
  identity(){
   const U=this.U,E=U.E,r=this.data.execution,t=this.data.task;
   if(this.mode==='result'){const bar=E('section','rv-interruption-identity rv-patient-hero'),avatar=E('span','rv-patient-avatar',t.patient_name.replace(/^【演示】\s*/,'').charAt(0)||'患'),name=E('div','rv-patient-name');avatar.setAttribute('aria-hidden','true');name.append(E('strong','',t.patient_name),E('small','',t.patient));bar.append(avatar,name,U.pairs([['当前就诊',r.encounter_key],['康复疗程',r.episode]]),U.button('查看全景档案',()=>{frappe.route_options={rehab_list_patient:t.patient,rehab_list_encounter:r.encounter_key,rehab_list_episode:r.episode};frappe.set_route('rehab-patients',t.patient,'overview');}));this.body.append(bar);return;}
   const c=U.card(t.patient_name+' · '+t.patient);c.root.classList.add('rv-interruption-identity');c.body.append(U.pairs([['本次就诊',r.encounter_key],['康复疗程',r.episode],['原医嘱 / 项目',r.rehab_order+' / '+t.therapy_type],['原执行责任',r.actor_name]]));for(const value of c.body.querySelectorAll('dd'))value.title=value.textContent;this.body.append(c.root);
  }
  stamp(value){return value?String(value).replace('T',' ').slice(0,19):'—';}
  conditionRows(parent,rows){
   const U=this.U,E=U.E;
   for(const [label,value,tone]of rows){const row=E('div','rv-condition-row'),name=E('span','rv-condition-label'),icon=E('span','rv-condition-icon','ⓘ');icon.setAttribute('aria-hidden','true');name.append(icon,E('span','',label));row.append(name,U.badge(value,tone||'muted'));parent.append(row);}
  }
  original(){
   const U=this.U,E=U.E,data=this.data,r=data.execution,c=U.card('原始中断记录');c.root.classList.add('rv-interruption-original');
   const review=data.review?data.review.actor_name+'已记录：'+DECISIONS[data.review.decision]:'待授权医师复核';
   c.body.append(U.pairs([['原任务',r.treatment_task],['原执行',r.name],['实际完成',r.amount==null?'尚未登记':r.amount+' '+r.unit],['状态',r.status==='Interrupted'?'已中断':'执行中'],['临床复核',review],['原记录','保留已发生事实']]));
   const more=U.button('交接与复核详情',()=>{this.contextPanel.hidden=!this.contextPanel.hidden;more.setAttribute('aria-expanded',String(!this.contextPanel.hidden));});more.classList.add('rv-context-toggle');c.head.append(more);
   const panel=E('div','rv-interruption-context-detail');this.contextPanel=panel;panel.hidden=!!data.review&&!data.can_receive;more.setAttribute('aria-expanded',String(!panel.hidden));
   panel.append(U.pairs([['实际开始',this.stamp(r.actual_start)],['实际中断',this.stamp(r.actual_end)],['中断录入时间',this.stamp(r.ended_recorded_at)],['实际时间登记说明',r.end_entry_reason||(r.end_time_source==='Now'?'现场保存时记录院内时间':'原记录未提供')],['已发生治疗及中断经过',r.result],['患者反应',r.reaction]]));
   if(data.handoff){panel.append(E('h4','','临床交接'),U.pairs([['中断原因',data.handoff.reason],['现场处理',data.handoff.handling],['负责医护接收人',data.handoff.receiver_name],['接收情况',data.events.some(x=>x.action==='Received')?'本人已接收':'待接收人本人确认']]));
    if(data.can_receive){this.check('received_ack','本人已阅读原中断事实、患者反应及现场处理',panel);panel.append(U.button('确认接收临床交接',()=>this.mutate('receive',{acknowledged:this.fields.received_ack.input.checked?1:0},'review'),true));}
   }
   if(data.review)panel.append(E('h4','','已关联的医师复核意见'),U.pairs([['复核人 / 时间',data.review.actor_name+' / '+this.stamp(data.review.event_time)],['复核结论',DECISIONS[data.review.decision]],['意见及依据',data.review.content],['复核标识',data.review.name]]));
   if(data.can_review){const grid=E('div','rv-grid rv-review-entry');grid.append(E('h4','rv-wide',data.review?'记录新的医师复核':'授权医师复核'));
    this.field('decision','后续临床安排结论 *',{options:Object.entries(DECISIONS).map(([value,label])=>({value,label})),value:data.review?.decision||'Hold'},grid).root.classList.add('rv-wide');
    this.field('review_content','复核意见及后续安排依据 *',{type:'textarea'},grid).root.classList.add('rv-wide');this.check('review_ack','本人已核对原实际起止、部分执行量、患者反应及交接事实',grid);
    grid.append(U.notice('由原医嘱授权医师本人记录复核意见；医嘱及签章仍须独立核验。'),U.button('保存医师复核',()=>this.mutate('review',{decision:this.fields.decision.input.value,content:this.fields.review_content.input.value,expected_review:data.review?.name||'',acknowledged:this.fields.review_ack.input.checked?1:0},'review'),true));panel.append(grid);
   }
   c.body.append(panel);if(r.clinical_notice)c.body.append(U.notice('原执行核对提示：'+r.clinical_notice,true));return c;
  }
  timeEditor(grid){
   const U=this.U,E=U.E,group=E('div','rv-field rv-interruption-time'),label=E('label','','中断时间 *'),input=E('input');input.id='interruption-time-'+crypto.randomUUID();label.htmlFor=input.id;input.setAttribute('aria-label','中断时间 *');input.dataset.interruptionField='actual_end';
   this.fields.actual_end={root:group,input};const mode=this.field('time_mode','中断时间登记方式',{value:'Now',options:[{value:'Now',label:'现场中断：保存时记录院内时间'},{value:'Recorded',label:'补录真实中断时间'}]});mode.root.classList.add('rv-time-mode');
   const reason=this.field('entry_reason','实际时间补录说明 *',{type:'textarea'});reason.root.classList.add('rv-time-reason');group.append(label,input,mode.root,reason.root);grid.append(group);mode.input.addEventListener('change',()=>this.syncTime());this.syncTime();
  }
  syncTime(){
   if(!this.fields.time_mode)return;const recorded=this.fields.time_mode.input.value==='Recorded',input=this.fields.actual_end.input;
   if(!recorded&&input.type==='datetime-local')this.recordedTime=input.value;
   const old=input.value;input.type=recorded?'datetime-local':'text';input.readOnly=!recorded;input.step='1';
   input.placeholder=recorded?'':'保存时记录院内当前时间';input.value=recorded?(old||this.recordedTime||''):'';this.fields.entry_reason.root.hidden=!recorded;
  }
  quantityEditor(grid){
   const U=this.U,E=U.E,group=E('div','rv-field rv-quantity-field'),label=E('label','','已完成实际量 *'),row=E('div','rv-composite');
   const amount=this.field('amount','已完成实际量 *',{type:'number'}),unit=this.field('unit','实际量单位 *',{options:[{value:'',label:'单位'},...this.data.units.map(value=>({value,label:value}))]});
   amount.input.id='interruption-amount-'+crypto.randomUUID();amount.input.min='0';amount.input.step='any';label.htmlFor=amount.input.id;row.append(amount.input,unit.input);group.append(label,row);amount.root=unit.root=group;grid.append(group);
  }
  registration(){
   const U=this.U,E=U.E,data=this.data,r=data.execution,editable=data.can_register,running=r.status==='Running',layout=E('div','rv-workspace'),c=U.card('中断记录'),aside=U.card('保留与阻断'),grid=E('div','rv-grid');layout.append(c.root,aside.root);this.body.append(layout);
   const ro=(label,value,type='text')=>grid.append(U.field(label,{value:value??'—',readonly:true,type}).root);
   ro('执行流水',r.name);ro('患者',data.task.patient_name+' · '+r.patient);ro('治疗开始',this.stamp(r.actual_start));
   if(editable&&running)this.timeEditor(grid);else ro('中断时间',r.actual_end?this.stamp(r.actual_end):'尚未登记中断');
   if(editable&&running)this.quantityEditor(grid);else ro('已完成实际量',r.amount==null?'尚未登记':r.amount+' '+r.unit);
   if(editable){const reason=this.field('reason','中断原因 *',{},grid);reason.input.maxLength=4000;const list=E('datalist');list.id='interruption-reasons-'+crypto.randomUUID();for(const text of ['患者诉不适，停止本次训练','患者要求中断','临床条件变化，待医师复核','设备或场地异常','其他中断原因']){const option=E('option');option.value=text;list.append(option);}reason.input.setAttribute('list',list.id);reason.root.append(list);
    this.field('handling','现场处理 *',{type:'textarea'},grid).root.classList.add('rv-wide');
   }else{ro('中断原因',data.handoff?.reason);const f=U.field('现场处理',{value:data.handoff?.handling||'尚未登记交接',readonly:true,type:'textarea'});f.root.classList.add('rv-wide');grid.append(f.root);}
   if(editable&&running)this.field('reaction','患者反应 *',{type:'textarea'},grid).root.classList.add('rv-wide');else{const f=U.field('患者反应',{value:r.reaction||'尚未登记',readonly:true,type:'textarea'});f.root.classList.add('rv-wide');grid.append(f.root);}
   if(editable)this.field('receiver','通知接收人 *',{options:[{value:'',label:'请选择原患者授权范围内的负责医护'},...data.receivers]},grid);else ro('通知接收人',data.handoff?.receiver_name||'尚未登记');
   ro('后续状态',editable?'保存后：中断待专业复核':LABELS[data.status]||'当前仅可查看');c.body.append(grid);
   if(editable&&running){const detail=E('details','rv-interruption-supplement');detail.append(E('summary','','补充已发生治疗经过（选填）'));this.field('result','补充已发生治疗经过',{type:'textarea'},detail);c.body.append(detail);this.supplement=detail;}
   if(editable){const submit=U.button('提交中断并交接',()=>this.register('review'));submit.classList.add('rv-button-danger');this.actions.append(submit,U.button('保存过程记录',()=>this.register('register')));}
   else this.actions.append(U.button('中断复核与后续处理',()=>this.leave(()=>frappe.set_route('rehab-handoffs',this.name,'review')),true));
   this.conditionRows(aside.body,[['已发生部分治疗','如实保留'],['恢复本任务','需专业复核'],['自动标记完成','禁止'],['费用','按实际量与院内规则另行核对']]);
   c.body.append(E('p','rv-caption','院内时间：'+data.time_zone+'。两项保存操作均登记真实中断；现场登记与补录时间分别记录。'));
  }
  values(){const out={};for(const [key,f]of Object.entries(this.fields))out[key]=f.input?.type==='checkbox'?(f.input.checked?1:0):f.get?f.get():f.input.value;return out;}
  async register(next){
   if(this.busy||this.pending)return;const data=this.data,values=this.values();if(values.time_mode==='Now'){values.actual_end='';values.entry_reason='';}if(data.execution.status==='Running'&&!values.result?.trim())values.result=values.reason;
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
   if(data.can_manage&&data.review){
    const c=U.card('后续安排'),grid=E('div','rv-grid'),choice=E('fieldset','rv-field rv-handling-choice'),legend=E('legend','','处理选择 *');choice.append(legend);
    const hidden=E('input');hidden.type='hidden';hidden.value=data.can_makeup?'makeup':'opinion';this.fields.handling_mode={root:choice,input:hidden};choice.append(hidden);
    const choices=data.can_makeup?[['makeup','另建补做任务'],['opinion','仅保存处理意见']]:[['opinion','仅保存处理意见']];
    for(const [value,label]of choices){const line=E('label','rv-radio-choice'),radio=E('input');radio.type='radio';radio.name='handling-mode-'+r.name;radio.value=value;radio.checked=value===hidden.value;radio.addEventListener('change',()=>{if(radio.checked){hidden.value=value;this.syncMode();}});line.append(radio,E('span','',label));choice.append(line);}grid.append(choice);
    const basis=U.field('补做依据 *',{value:data.review.actor_name+' · '+this.stamp(data.review.event_time),readonly:true});basis.input.title=data.review.name+'\n'+data.review.content;basis.root.append(E('small','rv-caption',DECISIONS[data.review.decision]));grid.append(basis.root);
    if(data.can_makeup){
     this.projectPreview=U.field('新任务项目',{value:data.task.therapy_type,readonly:true});grid.append(this.projectPreview.root);
     const range=E('div','rv-field rv-plan-range'),caption=E('span','','计划时间 *'),row=E('div','rv-composite');
     const start=this.field('starts_at','计划开始 *',{type:'datetime-local'}),end=this.field('ends_at','计划结束 *',{type:'datetime-local'});start.input.title='计划开始';end.input.title='计划结束';row.append(start.input,E('span','rv-range-separator','至'),end.input);range.append(caption,row);start.root=end.root=range;this.planRange=range;grid.append(range);
     this.field('assigned_to','接收治疗师 *',{options:[{value:'',label:'正在读取授权治疗师…'}]},grid);
     const resource=E('details','rv-resource-details');resource.append(E('summary','','医嘱与排程资源'));const inner=E('div','rv-grid');const order=U.link('补做依据医嘱 *','Rehab Order',r.rehab_order);this.fields.rehab_order=order;inner.append(order.root,U.button('读取医嘱与排程资源',()=>this.loadOptions()));
     this.orderReady=Promise.resolve(order.control.set_value(r.rehab_order));resource.append(inner);this.resourcePanel=resource;this.resourceGrid=inner;grid.append(resource);
    }
    const content=this.field('handling_content',data.can_makeup?'补做说明 *':'本次后续处理说明 *',{type:'textarea'},grid);content.root.classList.add('rv-wide');c.body.append(grid);this.body.append(c.root);
    this.actions.append(U.button('仅保存处理意见',()=>this.mutate('save_handling',{review_event:data.review.name,content:this.fields.handling_content.input.value},'result')));
    if(data.can_makeup){this.makeupButton=U.button('创建关联补做任务',()=>this.makeup(),true);this.makeupButton.disabled=true;this.actions.prepend(this.makeupButton);}
    const checks=U.card('复核条件');checks.root.classList.add('rv-interruption-checks');this.checks=checks;
    this.orderStatus=E('div');checks.body.append(this.orderStatus);this.conditionRows(checks.body,[['患者临床条件','授权医师已记录复核'],['资源','提交排程复核'],['原费用','独立核对，不自动重收']]);this.body.append(checks.root);this.renderOrderStatus();
   }else if(!data.review)this.body.append(U.notice(data.can_review?'请在原始中断记录中完成授权医师复核，再安排后续任务。':'原中断待授权医师复核，后续安排尚未开放。'));
   if(data.makeup_task)this.body.append(U.notice('已建立关联补做任务：'+data.makeup_task+'。后续执行按新任务核验。'));
   this.actions.append(U.button('返回中断记录',()=>this.leave(()=>frappe.set_route('rehab-handoffs',this.name,'register'))));
  }
  renderOrderStatus(){
   if(!this.orderStatus)return;this.orderStatus.replaceChildren();const label=this.options?.order?this.C.label(this.options.order.status)+' · 提交时重新核验':'提交时重新核验';this.conditionRows(this.orderStatus,[['医嘱仍有效',label]]);
  }
  syncMode(){
   const mode=this.data?.can_makeup&&this.fields.handling_mode?.input.value==='makeup'?'makeup':'opinion',creating=mode==='makeup';if(this.fields.handling_mode)this.fields.handling_mode.input.value=mode;
   for(const root of [this.projectPreview?.root,this.planRange,this.fields.assigned_to?.root,this.resourcePanel])if(root)root.hidden=!creating;
   if(this.makeupButton)this.makeupButton.disabled=!creating||!this.options||!!this.changedReview;
   if(this.fields.handling_content){const label=creating?'补做说明 *':'本次后续处理说明 *';this.fields.handling_content.root.firstChild.textContent=label;this.fields.handling_content.input.setAttribute('aria-label',label);}
   for(const radio of this.body.querySelectorAll('[name^="handling-mode-"]'))radio.checked=radio.value===mode;
  }
  async loadOptions(){
   if(this.busy||!this.fields.rehab_order)return;const version=this.seq,wanted=this.fields.rehab_order.get();this.options=null;this.makeupButton.disabled=true;
   try{const options=await this.call('get_makeup_options',{name:this.name,rehab_order:wanted});if(version!==this.seq||this.fields.rehab_order.get()!==wanted)return;
    const defaults=options.suggested_defaults||{},choose=(rows,label)=>[{value:'',label},...rows.map(row=>({value:row.name,label:row.full_name||row.resource_name||row.team_name||row.name}))];
    const oldAssigned=this.fields.assigned_to.input.value,assigned=this.fields.assigned_to.input;assigned.replaceChildren();for(const item of choose(options.therapists,'请选择治疗师')){const o=this.U.E('option','',item.label);o.value=item.value;assigned.append(o);}assigned.value=options.therapists.some(x=>x.name===oldAssigned)?oldAssigned:defaults.assigned_to||'';
    for(const key of ['room','equipment','therapy_team','risk_acknowledged']){this.fields[key]?.root.remove();delete this.fields[key];}
    this.field('room','治疗场地 *',{options:choose(options.resources.filter(x=>x.resource_type==='Room'),'请选择场地'),value:defaults.room||''},this.resourceGrid);
    this.field('equipment','治疗设备',{options:choose(options.resources.filter(x=>x.resource_type==='Equipment'),'无设备'),value:defaults.equipment||''},this.resourceGrid);
    this.field('therapy_team','治疗组',{options:choose(options.teams,'沿用人员当前治疗组'),value:defaults.therapy_team||''},this.resourceGrid);this.check('risk_acknowledged','已阅读本次有效医嘱注意事项及排程风险',this.resourceGrid);
    this.options=options;this.optionsError='';this.resourcePanel.open=!this.fields.room.input.value;this.renderOrderStatus();this.syncMode();
   }catch(error){if(version===this.seq){this.optionsError=this.C.errorMessage(error);this.resourcePanel.open=true;this.note('原中断事实继续保留；'+this.optionsError,true);}}
  }
  makeup(){
   if(this.fields.handling_mode?.input.value!=='makeup')return;
   if(!this.options||this.options.order.name!==this.fields.rehab_order.get()){this.resourcePanel.open=true;this.note('依据医嘱已变化，请重新读取资源并核对。',true);return;}
   const values=this.values();if(!values.room||!values.risk_acknowledged){this.resourcePanel.open=true;this.fields[!values.room?'room':'risk_acknowledged'].input.focus();this.note('请选择治疗场地，并阅读本次医嘱及排程风险。',true);return;}
   this.mutate('create_makeup',{review_event:this.data.review.name,content:values.handling_content,rehab_order:values.rehab_order,assigned_to:values.assigned_to,starts_at:values.starts_at,ends_at:values.ends_at,room:values.room,equipment:values.equipment,therapy_team:values.therapy_team,risk_acknowledged:values.risk_acknowledged},'result');
  }
  confirmLatestReview(){const U=this.U,d=U.dialog('核对最新医师复核',{drawer:false}),current=this.data.review;d.body.append(U.notice('原输入关联的复核：'+this.changedReview+'。以下为当前最新意见；确认后继续编辑，本次不提交业务。'),U.pairs([['最新复核',current?.name||'尚无复核'],['复核人',current?.actor_name],['复核结论',current?DECISIONS[current.decision]:'待授权医师复核'],['意见及依据',current?.content]]));d.actions.append(U.button('返回继续核对',d.finish),U.button('已核对，继续编辑',()=>{this.changedReview=null;this.remember();this.syncMode();this.note('已核对当前医师复核，原输入保留；请确认后提交。');d.finish();},true));}
  mutate(method,args,next){if(this.busy||this.pending)return;if(this.changedReview&&['review','save_handling','create_makeup'].includes(method)){this.confirmLatestReview();return;}this.pending={method,args:{name:this.name,...args,request_id:crypto.randomUUID()},next};this.remember();this.send();}
  result(){
   const U=this.U,E=U.E,data=this.data,r=data.execution,h=data.handoff,layout=E('div','rv-interruption-result-grid'),c=U.card((h?.name||r.name)+' 责任链'),current=U.card('当前有效责任'),list=E('ol','rv-interruption-timeline');
   const add=(time,title,content,detail='')=>{const li=E('li'),clock=E('time','',this.stamp(time));clock.dateTime=String(time||'').replace(' ','T');const text=E('div');text.append(E('strong','',title),E('p','',content));if(detail)text.append(E('small','',detail));li.append(clock,text);list.append(li);};
   add(r.actual_start,'实际开始治疗',r.actor_name,r.treatment_task);if(r.actual_end)add(r.actual_end,'实际中断',r.actor_name+' · '+r.amount+' '+r.unit,r.result||'');
   if(h)add(h.recorded_at,'保存中断交接',h.actor_name+' → '+h.receiver_name,h.handling);
   for(const row of data.events)add(row.event_time,ACTIONS[row.action]||row.action,row.actor_name+(row.decision?' · '+DECISIONS[row.decision]:''),row.content+(row.related_task?'\n关联新任务：'+row.related_task:'')+(row.review_event?'\n依据复核：'+row.review_event:''));
   c.body.append(list);current.body.append(U.pairs([['原任务',r.treatment_task],['原执行责任',r.actor_name],['负责医护接收人',h?.receiver_name],['交接接收',data.events.some(x=>x.action==='Received')?'接收人本人已确认':'待负责医护本人接收'],['医师复核',data.review?data.review.actor_name+' · '+DECISIONS[data.review.decision]:'待授权医师复核'],['后续安排',data.makeup_task?'关联新任务：'+data.makeup_task:'依据最新复核另行安排'],['实际执行证据',r.name]]));
   current.head.append(U.button('复核与后续安排',()=>this.leave(()=>frappe.set_route('rehab-handoffs',this.name,'review'))));layout.append(c.root,current.root);this.body.append(layout);
   const evidence=U.card('交接证据'),wrap=E('div','rv-table-wrap'),table=E('table','rv-table'),head=E('thead'),tr=E('tr');for(const label of ['记录','状态','说明'])tr.append(E('th','',label));head.append(tr);table.append(head);const tbody=E('tbody');
   const rows=[['实际中断',r.status==='Interrupted'?'已登记':'尚未登记',r.name+' · 原起止、部分量及反应保留'],['中断交接',h?'已保存':'待补交接',h?h.name+' · '+h.actor_name:'由原执行人登记'],['接收确认',data.events.some(x=>x.action==='Received')?'本人已接收':'待接收',h?.receiver_name||'待登记接收人'],['临床复核',data.review?'已记录':'待复核',data.review?data.review.name+' · '+data.review.actor_name:'授权医师本人复核'],['后续处理',data.events.some(x=>x.action==='Handling')?'已保存':'待处理','处理意见引用对应医师复核，原执行量持续保留'],['关联补做',data.makeup_task?'已建立待执行':'尚未建立',data.makeup_task||'新任务重新核验医嘱和资源'],['原费用','独立核对','费用与已发生执行分别核对']];
   for(const [label,status,description]of rows){const row=E('tr'),value=E('td');value.append(U.badge(status,['已保存','本人已接收','已记录','已登记'].includes(status)?'green':'muted'));row.append(E('td','',label),value,E('td','',description));tbody.append(row);}table.append(tbody);wrap.append(table);evidence.body.replaceChildren(wrap);this.body.append(evidence.root);
   this.actions.append(U.button('查看实际执行',()=>this.leave(()=>frappe.set_route('rehab-treatment-workstation',this.name,'recorded')),true),U.button('返回队列',()=>this.leave(()=>frappe.set_route('rehab-handoffs'))));
  }

 }
 window.RehabInterruptionWorkspace=Workspace;
})();

/* Actual contacts are recorded by authorized staff. No patient messaging transport. */
(() => {
  if (window.RehabFollowups) return;
  const labels = {Draft:'草稿', Active:'随访中', Closed:'已闭环', Terminated:'已终止', Pending:'待随访', Completed:'已完成', 'Not Completed':'未完成',
    Cancelled:'已取消', Superseded:'旧版已替代', Submitted:'已归档', Discarded:'草稿已弃用', Published:'已发布', Retired:'已停用',
    Fixed:'固定间隔', Nodes:'指定节点', Combined:'组合模式', Text:'文字', Choice:'单选', YesNo:'是／否',
    Telephone:'电话', InPerson:'面访', Video:'视频', Other:'其他', NoAnswer:'无人接听', Declined:'拒绝本次随访', Unable:'无法完成',
    Patient:'患者本人', Guardian:'监护人／代答人', NotReached:'未接通', Yes:'是', No:'否', NotAssessed:'未评估',
    'Rehab Physician':'康复医生', 'Rehab Therapist':'治疗师', 'Rehab Nurse':'护士', PlanCreated:'创建随访草稿', DraftUpdated:'保存计划草稿', PlanActivated:'临床确认并启用',
    PlanRevised:'修改随访计划', TaskSuperseded:'旧节点已由新版本替代', RecordDraftCreated:'建立联系记录草稿', RecordDraftSaved:'保存联系记录草稿', RecordArchived:'实际联系记录已归档',
    TaskCompleted:'完成随访节点', TaskNotCompleted:'登记未完成原因', RecordDraftDiscarded:'弃用草稿并保留原因', TaskDeferred:'延期随访', TaskReassigned:'转派随访', TaskReopened:'重新安排补访',
    TaskCancelled:'取消后续随访', PlanClosed:'随访计划已闭环', PlanTerminated:'随访计划已终止', ContactWithdrawn:'停止后续联系'};
  const label = value => labels[value] || value || '—';
  const choices = values => [{value:'',label:'请选择'}, ...values.map(value => ({value, label:label(value)}))];
  const local = value => String(value || '').slice(0,23).replace(' ','T');
  const uuid = prefix => prefix + '_' + crypto.randomUUID().replaceAll('-','').slice(0,16);
  const numberValue = input => input.value === '' ? null : Number(input.value);
  const people = rows => choices([]).concat(rows.map(row => ({value:row.name+'|'+row.role,label:(row.full_name || row.name)+' · '+label(row.role)})));

  class RulesEditor {
    constructor(C, host, value=null) {
      this.C=C;this.host=host;this.nodes=[];this.questions=[];
      const block=C.panel('随访时间规则与内容', '固定模式从起始日开始计第 1 次；同日节点合并为一次联系，保留全部节点来源。');
      this.body=block.body;host.append(block.root);
      const grid=C.el('div','rc-form-grid');
      this.mode=C.field('随访规则模式',{options:choices(['Fixed','Nodes','Combined']),value:value?.mode || ''});
      this.interval=C.field('固定间隔天数',{type:'number',value:value?.interval_days ?? ''});this.interval.input.min='1';
      this.repeat=C.field('固定节点次数',{type:'number',value:value?.repeat_count ?? ''});this.repeat.input.min='1';
      grid.append(this.mode.wrap,this.interval.wrap,this.repeat.wrap);this.body.append(grid);
      this.nodeArea=C.el('div','rc-stack');this.questionArea=C.el('div','rc-stack');
      this.addNode=C.button('增加指定随访节点',()=>this.node());
      this.body.append(C.el('h4','','指定节点（距起始日的日历天数）'),this.nodeArea,this.addNode,C.el('h4','','随访问题'),this.questionArea,C.button('增加随访问题',()=>this.question()));
      for(const row of value?.nodes || [])this.node(row);
      for(const row of value?.questions || [])this.question(row);
      this.mode.input.addEventListener('change',()=>this.toggle());this.toggle();
    }
    toggle(){const fixed=['Fixed','Combined'].includes(this.mode.input.value),nodes=['Nodes','Combined'].includes(this.mode.input.value);this.interval.wrap.hidden=!fixed;this.repeat.wrap.hidden=!fixed;this.nodeArea.hidden=!nodes;this.addNode.hidden=!nodes;}
    node(value={}) {
      const C=this.C,row={key:value.key || uuid('n')},box=C.el('div','rc-form-grid');
      row.offset=C.field('节点距起始日天数',{type:'number',value:value.offset_days ?? ''});row.offset.input.min='0';
      row.title=C.field('随访节点名称',{value:value.label || ''});
      box.append(row.offset.wrap,row.title.wrap,C.button('移除此节点',()=>{this.nodes=this.nodes.filter(x=>x!==row);box.remove();}));
      this.nodeArea.append(box);this.nodes.push(row);
    }
    question(value={}) {
      const C=this.C,row={key:value.key || uuid('q')},box=C.el('div','rc-panel-body rc-stack');box.style.border='1px solid var(--border-color)';
      const grid=C.el('div','rc-form-grid');row.title=C.field('随访问题名称',{value:value.label || ''});row.kind=C.field('回答类型',{options:choices(['Text','Choice','YesNo']),value:value.kind || ''});
      row.required=C.field('该问题必须回答',{type:'checkbox'});row.required.input.checked=!!value.required;
      row.options=C.field('单选选项（每行一个）',{type:'textarea',value:(value.choices || []).join('\n')});
      row.kind.input.addEventListener('change',()=>{row.options.wrap.hidden=row.kind.input.value!=='Choice';});row.options.wrap.hidden=value.kind!=='Choice';
      grid.append(row.title.wrap,row.kind.wrap,row.required.wrap,row.options.wrap);box.append(grid,C.button('移除此问题',()=>{this.questions=this.questions.filter(x=>x!==row);box.remove();}));
      this.questionArea.append(box);this.questions.push(row);
    }
    value() {
      const mode=this.mode.input.value;
      return {schema:'rehab-followup-v1',mode,interval_days:mode==='Nodes'?null:numberValue(this.interval.input),repeat_count:mode==='Nodes'?null:numberValue(this.repeat.input),
        nodes:mode==='Fixed'?[]:this.nodes.map(row=>({key:row.key,offset_days:numberValue(row.offset.input),label:row.title.input.value.trim()})),
        questions:this.questions.map(row=>({key:row.key,label:row.title.input.value.trim(),kind:row.kind.input.value,required:row.required.input.checked,
          choices:row.kind.input.value==='Choice'?row.options.input.value.split(/\r?\n/).map(x=>x.trim()).filter(Boolean):[]}))};
    }
  }

  class RehabFollowups {
    constructor(wrapper) {
      this.C=window.rehab_clinical;const C=this.C;this.seq=0;this.busy=false;
      this.page=frappe.ui.make_app_page({parent:wrapper,title:'康复随访',single_column:true});
      this.root=C.el('div','rehab-clinical rc-stack rc-followups');this.page.body.append(this.root);
      const hero=C.panel('把出院后的每一次联系留在档案中','制定随访计划，核对联系依据，记录实际结果，并追踪未完成和延期。');
      hero.body.append(C.notice('这里登记医护人员实际执行的联系。系统不会自动发送电话、短信或微信；无人接听不计随访完成，系统内归档不代表 CA 电子签章。'));
      const nav=C.el('nav','rc-actions');nav.append(C.button('随访计划',()=>this.route()),C.button('出院患者',()=>this.route('admissions')),C.button('随访模板',()=>this.route('templates')));
      this.message=C.el('div');this.body=C.el('div','rc-stack');this.root.append(hero.root,nav,this.message,this.body);
      this.page.set_secondary_action('刷新',()=>this.show(),'refresh');
    }
    route(kind='',name=''){frappe.set_route('rehab-followups',...[kind,name].filter(Boolean));}
    async open(kind,name){const route=frappe.get_route(),index=route.indexOf('rehab-followups');if(route[index+1]===kind&&route[index+2]===name)await this[kind](name);else this.route(kind,name);}
    async view(method,args={}){const seq=this.seq,result=await this.C.api(method,args);if(seq!==this.seq){const error=new Error('页面已切换，旧读取结果已忽略。');error.stale=true;throw error;}return result;}
    async perform(fn) {
      if(this.busy)return;this.busy=true;this.root.setAttribute('aria-busy','true');
      try{await fn();this.message.replaceChildren();}catch(error){if(!error.stale)this.message.replaceChildren(this.C.notice(this.C.errorMessage(error),true));}
      finally{this.busy=false;this.root.removeAttribute('aria-busy');if(this.refreshAfterBusy){this.refreshAfterBusy=false;await this.show();}}
    }
    async show() {
      const C=this.C,seq=++this.seq;this.message.replaceChildren(C.notice('正在读取随访资料…'));
      if(this.busy){this.refreshAfterBusy=true;this.body.replaceChildren(C.notice('正在完成上一项请求，随后读取当前页面。'));return;}
      this.body.replaceChildren(C.notice('正在读取当前页面，请稍候…'));
      try{
        this.options=await this.view('rehab.followup_api.get_options');if(seq!==this.seq)return;
        const route=frappe.get_route(),i=route.indexOf('rehab-followups'),kind=route[i+1] || '',name=route[i+2];
        this.body.replaceChildren();
        if(kind==='new'&&name){if(!this.options.can_plan)throw Error('当前账号没有制定随访计划的权限。');await this.planEditor(null,name);}
        else if(kind==='plan'&&name)await this.plan(name);
        else if(kind==='task'&&name)await this.task(name);
        else if(kind==='record'&&name)await this.record(name);
        else if(kind==='template'&&name)await this.template(name);
        else if(kind==='templates')await this.templates();
        else if(kind==='admissions')await this.admissions();
        else if(kind==='references'&&name)await this.references(name);
        else await this.board();
        if(seq===this.seq)this.message.replaceChildren();
      }catch(error){if(seq===this.seq)this.message.replaceChildren(C.notice(C.errorMessage(error),true));}
    }
    pager(panel,data,load) {
      const C=this.C,bar=C.el('div','rc-pager');bar.append(C.el('span','',`共 ${data.total} 项 · 第 ${data.page} 页`));
      const actions=C.el('div','rc-actions'),prev=C.button('上一页',()=>load(data.page-1)),next=C.button('下一页',()=>load(data.page+1));
      prev.disabled=data.page<=1;next.disabled=data.page*data.page_size>=data.total;actions.append(prev,next);bar.append(actions);panel.append(bar);
    }
    sourceNotice(){if(this.options.source_read_allowed)return false;this.body.append(this.C.notice('当前账号尚未获得原生住院记录及入出院时间字段的读取权限。请由医院管理员按岗位配置；随访派工不会自动授予原生病历权限。'));return true;}
    async board() {
      if(this.sourceNotice())return;const C=this.C,p=C.panel('随访计划与进度','可按患者姓名、原生住院编号或计划名称检索。');this.body.append(p.root);
      const filters=C.el('form','rc-toolbar'),search=C.field('随访患者或住院编号'),status=C.field('随访计划状态',{options:[{value:'',label:'全部状态'},...['Draft','Active','Closed','Terminated'].map(value=>({value,label:label(value)}))]}),kind=C.field('随访类型筛选');
      const results=C.el('div');p.body.append(filters,results);
      const selectedPatient=frappe.route_options?.patient || '';if(frappe.route_options?.patient){delete frappe.route_options.patient;}
      const load=page=>this.perform(async()=>{const data=await this.view('rehab.followup_api.get_board',{search:search.input.value,status:status.input.value,followup_type:kind.input.value,patient:selectedPatient,page});
        results.replaceChildren();if(!data.plans.length)results.append(C.notice('当前权限与筛选范围内没有随访计划。'));
        for(const row of data.plans){const card=C.panel(row.title,`${row.patient_name} · ${row.inpatient_record}`),s=row.progress;
          card.body.append(C.pairs([['状态',label(row.status)],['随访类型',row.followup_type],['实际完成',`${s.Completed} / ${s.total}`],['待随访／逾期',`${s.Pending} / ${s.overdue}`],['未完成／取消',`${s['Not Completed']} / ${s.Cancelled}`]]),C.button('打开随访计划',()=>this.route('plan',row.name),true));results.append(card.root);}
        this.pager(results,data,load);
      });
      filters.append(search.wrap,status.wrap,kind.wrap,C.button('查询随访计划',()=>load(1),true));filters.addEventListener('submit',e=>{e.preventDefault();load(1);});await load(1);
    }
    async admissions() {
      if(this.sourceNotice())return;const C=this.C,p=C.panel('已出院患者','按原生住院记录及实际入出院时间查询；医院就诊号仅对经独立核对的完整编号精确匹配。');this.body.append(p.root);
      const filters=C.el('form','rc-filter-grid'),search=C.field('姓名、患者编号、住院编号或完整医院就诊号'),inputs={};
      filters.append(search.wrap);
      for(const [key,title]of Object.entries({admitted_from:'入院开始日期',admitted_to:'入院结束日期',discharged_from:'出院开始日期',discharged_to:'出院结束日期'})){inputs[key]=C.field(title,{type:'date'});filters.append(inputs[key].wrap);}
      const results=C.el('div','rc-stack');p.body.append(filters,results);
      const load=page=>this.perform(async()=>{const data=await this.view('rehab.followup_api.get_admissions',{search:search.input.value,page,...Object.fromEntries(Object.entries(inputs).map(([key,f])=>[key,f.input.value]))});results.replaceChildren();
        for(const row of data.admissions){const card=C.panel(row.patient_name,row.name);card.body.append(C.pairs([['机构',row.company],['科室',row.medical_department],['实际入院',row.admitted_datetime],['实际出院',row.discharge_datetime]]));
          if(this.options.can_plan)card.body.append(C.button('制定随访计划',()=>this.perform(()=>this.planEditor(null,row.name)),true));card.body.append(C.button('核对医院就诊号',()=>this.route('references',row.name)));results.append(card.root);}
        if(!data.admissions.length)results.append(C.notice('当前权限及日期范围内没有符合条件的出院患者。'));this.pager(results,data,load);
      });filters.append(C.button('查询出院患者',()=>load(1),true));filters.addEventListener('submit',e=>{e.preventDefault();load(1);});
      const history=C.panel('核对曾登记的住院关联','住院出院状态被更正后，可输入完整原生住院记录编号查阅并停用历史关联。');
      const historyName=C.field('完整原生住院记录编号');history.body.append(historyName.wrap,C.button('查看住院关联历史',()=>{const name=historyName.input.value.trim();if(!name){this.message.replaceChildren(C.notice('请输入完整原生住院记录编号。',true));return;}this.route('references',name);}));this.body.append(history.root);
      await load(1);
    }
    async references(name) {
      const C=this.C,data=await this.view('rehab.encounter_reference_api.list_references',{inpatient_record:name});this.body.replaceChildren();
      const p=C.panel('医院就诊号核对',`原生住院记录 ${name}；先核对原系统患者及住院身份，再由另一名临床人员审核。`);
      p.body.append(C.notice('编号须来自医院实际资料，保留前导零和大小写；草稿不可用于检索。此处是人工核对关联，不表示已连接 HIS。'),C.button('返回出院患者',()=>this.route('admissions')));
      if(!data.source_valid)p.body.append(C.notice('当前住院来源不满足实际出院条件，仅可查看及按权限停用历史关联，不能登记或审核新关联。',true));
      for(const item of data.references){const r=item.reference,card=C.el('div','rc-record');card.append(C.pairs([['关联患者编号',r.patient],['来源系统',r.reference_system],['原始就诊号',r.reference_value],['状态',r.status==='Draft'?'待审核':r.status==='Verified'?'已核对':'已停用'],['登记人',C.userName(r.created_by)],['登记依据',r.source_note],['审核人',C.userName(r.verified_by)],['审核时间',r.verified_at],['审核依据',r.verification_note],['停用原因',r.withdrawal_note]]));
        if(!item.source_current)card.append(C.notice('原住院身份或时间已变化，该关联不能用于检索；请核对原始资料。',true));
        if(item.can_verify&&item.source_current)card.append(C.button('独立审核关联',()=>this.reason('独立审核依据','确认审核',async(reason,box)=>{await C.api('rehab.encounter_reference_api.change_reference',{name:r.name,expected_modified:r.modified,action:'verify',reason,confirmed:!!box.querySelector('input[type="checkbox"]')?.checked});await this.references(name);},'我已核对原系统就诊号、患者和本次住院记录')));
        if(item.can_withdraw)card.append(C.button('停用关联',()=>this.reason('停用原因','确认停用',async reason=>{await C.api('rehab.encounter_reference_api.change_reference',{name:r.name,expected_modified:r.modified,action:'withdraw',reason});await this.references(name);})));p.body.append(card);}
      if(!data.references.length)p.body.append(C.notice('本次住院尚无可见的院端编号关联。'));
      if(data.can_create){const system=C.field('医院来源系统名称'),value=C.field('原始就诊号'),note=C.field('实际来源及身份核对依据',{type:'textarea'}),request=uuid('ref');
        p.body.append(system.wrap,value.wrap,note.wrap,C.button('登记待审核关联',()=>this.perform(async()=>{await C.api('rehab.encounter_reference_api.create_reference',{inpatient_record:name,reference_system:system.input.value,reference_value:value.input.value,source_note:note.input.value,request_id:request});await this.references(name);}),true));}
      this.body.append(p.root);
    }
    async plan(name) {
      const C=this.C,data=await this.view('rehab.followup_api.get_plan',{name});this.data=data;this.body.replaceChildren();const d=data.plan,s=data.progress,p=C.panel(d.title,`${d.patient_name} · ${d.inpatient_record}`);
      p.body.append(C.pairs([['状态',label(d.status)],['随访类型',d.followup_type],['当前规则版本',d.revision],['入院时间',d.admitted_at],['实际出院',d.discharged_at],['起始日期',d.starts_on],['联系依据',d.contact_basis],['临床确认',`${C.userName(d.activated_by, '未确认')} ${d.activated_at || ''}`],['完成／待随访／未完成／取消',`${s.Completed} / ${s.Pending} / ${s['Not Completed']} / ${s.Cancelled}`]]));
      if(!data.source_valid)p.body.append(C.notice(data.source_error,true));
      if(d.status==='Draft'&&data.capabilities.can_confirm)p.body.append(C.button('确认并启用随访计划',()=>this.reason('临床确认并启用','确认并启用',async(reason,box)=>{
        const checked=box.querySelector('input[type="checkbox"]')?.checked;await C.api('rehab.followup_api.activate_plan',{name,expected_modified:d.modified,confirmation:reason,contact_confirmed:checked?1:0});await this.plan(name);
      },'我已核实允许按记录的联系依据执行随访'),true));
      if(data.capabilities.can_manage&&['Draft','Active'].includes(d.status)){
        if(d.status==='Draft'||data.capabilities.can_confirm)p.body.append(C.button('修改随访计划',()=>this.perform(()=>this.planEditor(data))));
        if(d.status==='Active'&&data.capabilities.can_confirm)p.body.append(C.button('确认随访闭环',()=>this.reason('随访总结','确认闭环',async reason=>{await C.api('rehab.followup_api.close_plan',{name,expected_modified:d.modified,action:'close',reason});await this.plan(name);})));
        p.body.append(C.button('终止此随访计划',()=>this.reason('记录终止原因','终止计划',async reason=>{await C.api('rehab.followup_api.close_plan',{name,expected_modified:d.modified,action:'terminate',reason});await this.plan(name);})));
      }
      if(data.capabilities.can_stop_contact&&['Draft','Active'].includes(d.status))p.body.append(C.button('记录停止联系',()=>this.reason('停止联系依据及原因','停止后续联系',async reason=>{await C.api('rehab.followup_api.close_plan',{name,expected_modified:d.modified,action:'withdraw',reason});await this.plan(name);})));
      this.body.append(p.root);
      const tasks=C.panel('随访节点','已完成记录原样保留；计划修改只为未成功节点生成新版本。');
      for(const task of data.tasks){const row=C.el('div','rc-record');row.append(C.el('strong','',`${task.node_label} · ${label(task.status)}`),C.pairs([['原计划日期',task.original_due_on],['当前日期',task.due_on],['指定执行人',C.userName(task.assigned_to)],['原因',task.closed_reason]]),C.button('查看随访任务',()=>this.route('task',task.name)));tasks.body.append(row);}
      if(!data.tasks.length)tasks.body.append(C.notice(d.status==='Draft'?'计划尚未启用，不生成执行任务。':'没有当前可见节点。'));
      this.body.append(tasks.root);this.historyControls(name);
    }
    reason(title,action,fn,ack=null) {
      const C=this.C,dialog=new frappe.ui.Dialog({title,fields:[{fieldname:'content',fieldtype:'HTML'}]});const host=dialog.fields_dict.content.$wrapper[0],note=C.field('原因或确认说明',{type:'textarea'});host.classList.add('rc-followups');host.append(note.wrap);
      if(ack){const checkbox=C.field(ack,{type:'checkbox'});host.append(checkbox.wrap);}
      host.append(C.button(action,()=>this.perform(async()=>{await fn(note.input.value,host);dialog.hide();}),true));dialog.show();
    }
    historyControls(name) {
      const C=this.C,p=C.panel('版本与执行历史','保留旧节点、每次联系、变更原因及操作人。'),buttons=C.el('div','rc-actions'),results=C.el('div');p.body.append(buttons,results);this.body.append(p.root);
      const load=(kind,page=1)=>this.perform(async()=>{const data=await this.view('rehab.followup_api.get_history',{name,kind,page});results.replaceChildren();
        for(const row of data.rows){const item=C.el('div','rc-record');
          if(kind==='records')item.append(C.el('p','',`${row.performed_at || '未填实际时间'} · ${label(row.outcome)} · ${label(row.status)}`),C.button('查看本次联系',()=>this.route('record',row.name)));
          else if(kind==='revisions'){const value=JSON.parse(row.policy_json);item.append(C.el('strong','',`规则版本 ${row.revision}`),C.el('p','',`${row.changed_at} · ${C.userName(row.changed_by)} · ${row.reason}`),C.el('p','',`${label(value.rules.mode)}；起始日 ${value.starts_on}；${value.rules.questions.length} 项问题。`));}
          else item.append(C.el('p','',`${row.event_time || row.due_on} · ${label(row.action || row.status)} · ${C.userName(row.actor || row.assigned_to, '')}`),C.el('p','',row.reason || row.closed_reason || row.node_label || ''));
          results.append(item);
        }this.pager(results,data,page=>load(kind,page));
      });for(const [kind,title]of Object.entries({records:'联系记录',revisions:'计划版本',tasks:'全部任务版本',events:'操作留痕'}))buttons.append(C.button(title,()=>load(kind)));
    }
    async planEditor(data=null,inpatientRecord=null) {
      const C=this.C,old=data?.plan,options=await this.view('rehab.followup_api.get_options',{inpatient_record:old?.inpatient_record || inpatientRecord}),p=C.panel(old?'修改随访计划':'制定出院随访计划',`${options.source.patient_name} · ${options.source.inpatient_record}`);
      this.body.replaceChildren(p.root);const grid=C.el('div','rc-form-grid'),title=C.field('随访计划名称',{value:old?.title || ''}),kind=C.field('随访类型',{value:old?.followup_type || ''}),start=C.field('随访起始日',{type:'date',value:old?.starts_on || ''}),assignee=C.field('默认随访责任人及角色',{options:people(options.assignees),value:old?old.assigned_to+'|'+old.assigned_role:''}),basis=C.field('联系依据及授权记录',{type:'textarea',value:old?.contact_basis || ''}),reference=C.field('随访规则及内容依据',{type:'textarea',value:data?.policy.reference || ''});
      if(old)kind.input.disabled=true;
      const templateOptions=[{value:'',label:'自定义随访内容'},...options.templates.map(r=>({value:r.name,label:`${r.title} · 第 ${r.version} 版`}))];
      if(data?.policy.template?.name&&!options.templates.some(row=>row.name===data.policy.template.name))templateOptions.push({value:data.policy.template.name,label:`原计划模板 · 历史第 ${data.policy.template.version} 版（保留来源）`});
      const template=C.field('复用已发布随访模板',{options:templateOptions,value:data?.policy.template?.name || ''});
      grid.append(title.wrap,kind.wrap,start.wrap,assignee.wrap,basis.wrap,reference.wrap,template.wrap);p.body.append(grid);
      const editorHost=C.el('div','rc-stack');p.body.append(editorHost);let editor=new RulesEditor(C,editorHost,data?.policy.rules);
      template.input.addEventListener('change',()=>this.perform(async()=>{if(!template.input.value)return;const loaded=await this.view('rehab.followup_api.get_template',{name:template.input.value});editorHost.replaceChildren();editor=new RulesEditor(C,editorHost,loaded.rules);if(!kind.input.disabled)kind.input.value=loaded.template.followup_type;reference.input.value=loaded.template.reference;}));
      const reason=C.field('修改已启用计划的原因',{type:'textarea'});if(old?.status==='Active')p.body.append(reason.wrap);
      const preview=C.el('div');p.body.append(C.button('预览全部随访日期',()=>this.perform(async()=>{const value=await C.api('rehab.followup_api.preview_rules',{rules:editor.value(),starts_on:start.input.value});preview.replaceChildren(C.table(['日期','随访节点'],value.nodes,r=>[r.due_on,r.label]));})),preview);
      const request=uuid('followup_plan');p.body.append(C.button(old?'保存计划修改':'保存计划草稿',()=>this.perform(async()=>{
        const [person,role]=assignee.input.value.split('|'),args={title:title.input.value,starts_on:start.input.value,assigned_to:person,assigned_role:role,rules:editor.value(),reference:reference.input.value,contact_basis:basis.input.value,template:template.input.value || null};
        const result=old?await C.api('rehab.followup_api.update_plan',{...args,name:old.name,expected_modified:old.modified,reason:reason.input.value}):await C.api('rehab.followup_api.create_plan',{...args,inpatient_record:inpatientRecord,followup_type:kind.input.value,request_id:request});
        await this.open('plan',result.plan.name);
      }),true),C.button('返回随访计划',()=>old?this.plan(old.name):this.route()));
    }
    async templates() {
      const C=this.C,p=C.panel('随访内容与规则模板','草稿经临床角色确认发布后可复用；发布后的内容冻结，调整请复制新版本。');this.body.append(p.root);
      if(this.options.can_plan)p.body.append(C.button('新建随访模板',()=>this.templateEditor(),true));
      const results=C.el('div');p.body.append(results);
      const load=page=>this.perform(async()=>{const data=await this.view('rehab.followup_api.get_templates',{page});results.replaceChildren();
        for(const row of data.templates){const item=C.el('div','rc-record');item.append(C.el('strong','',`${row.title} · 第 ${row.version} 版 · ${label(row.status)}`),C.el('p','rc-muted',`${row.company} · ${row.followup_type}`),C.button('查看随访模板',()=>this.route('template',row.name)));results.append(item);}
        if(!data.templates.length)results.append(C.notice('没有当前可见的随访模板。'));this.pager(results,data,load);
      });await load(1);
    }
    async template(name) {
      const C=this.C,data=await this.view('rehab.followup_api.get_template',{name}),d=data.template,p=C.panel(d.title,`第 ${d.version} 版 · ${label(d.status)}`);this.body.replaceChildren(p.root);
      p.body.append(C.pairs([['机构',d.company],['随访类型',d.followup_type],['规则模式',label(data.rules.mode)],['依据',d.reference],['审核说明',d.review_note],['停用原因',d.retirement_reason]]));
      for(const question of data.rules.questions)p.body.append(C.el('p','',`${question.label} · ${label(question.kind)} · ${question.required?'必答':'可选'}`));
      if(data.can_edit)p.body.append(C.button('编辑随访模板草稿',()=>this.templateEditor(data)));
      if(this.options.can_plan)p.body.append(C.button('复制为新版本',()=>this.templateEditor(data,true)));
      if(this.options.can_review&&d.status==='Draft')p.body.append(C.button('临床审核并发布',()=>this.reason('临床审核随访模板','确认发布',async reason=>{await C.api('rehab.followup_api.change_template',{name,expected_modified:d.modified,action:'publish',reason});await this.template(name);}),true));
      if(this.options.can_plan&&d.status!=='Retired')p.body.append(C.button('停用随访模板',()=>this.reason('停用模板原因','确认停用',async reason=>{await C.api('rehab.followup_api.change_template',{name,expected_modified:d.modified,action:'retire',reason});await this.template(name);})));
    }
    templateEditor(data=null,copy=false) {
      const C=this.C,old=data?.template,p=C.panel(copy?'复制随访模板为新版本':old?'编辑随访模板草稿':'新建随访模板');this.body.replaceChildren(p.root);
      const grid=C.el('div','rc-form-grid'),title=C.field('随访模板名称',{value:old?.title || ''}),company=C.field('模板所属机构',{options:[{value:'',label:'请选择机构'},...this.options.companies.map(r=>({value:r.name,label:r.name}))],value:old?.company || ''}),type=C.field('模板随访类型',{value:old?.followup_type || ''}),reference=C.field('模板内容与规则依据',{type:'textarea',value:old?.reference || ''});
      if(old)company.input.disabled=true;grid.append(title.wrap,company.wrap,type.wrap,reference.wrap);p.body.append(grid);const editor=new RulesEditor(C,p.body,data?.rules),request=uuid('followup_template');
      p.body.append(C.button('保存随访模板草稿',()=>this.perform(async()=>{const args={title:title.input.value,followup_type:type.input.value,rules:editor.value(),reference:reference.input.value};
        const result=old&&!copy?await C.api('rehab.followup_api.update_template',{...args,name:old.name,expected_modified:old.modified}):await C.api('rehab.followup_api.create_template',{...args,company:company.input.value,request_id:request,copy_from:copy?old.name:null});await this.open('template',result.template.name);
      }),true));
    }
    async task(name) {
      const C=this.C,data=await this.view('rehab.followup_api.get_task',{name}),d=data.task,p=C.panel(d.node_label,`${data.current_patient_name} · ${label(d.status)}`);this.body.replaceChildren(p.root);
      p.body.append(C.pairs([['原计划／当前日期',`${d.original_due_on} / ${d.due_on}`],['随访执行人',C.userName(d.assigned_to)],['联系依据',data.plan.contact_basis],['当前原生联系方式',Object.values(data.contact).join(' · ') || '无获准读取的联系方式'],['已记录原因',d.closed_reason]]),C.button('返回随访计划',()=>this.route('plan',d.followup_plan)));
      if(data.source_error)p.body.append(C.notice(data.source_error,true));
      const actions=C.el('div','rc-actions');p.body.append(actions);
      if(d.status==='Pending'&&(data.capabilities.can_record||data.capabilities.can_manage)){
        actions.append(C.button('延期本次随访',()=>this.taskChange(data,'reschedule')),C.button('登记本次未完成',()=>this.taskChange(data,'close')));
        if(data.capabilities.can_manage)actions.append(C.button('转派本次随访',()=>this.taskChange(data,'reassign')));
      }
      if(d.status==='Not Completed'&&data.capabilities.can_manage)actions.append(C.button('重新安排补访',()=>this.taskChange(data,'reopen')));
      if(data.capabilities.can_record)this.recordEditor(data,data.draft);
      const history=C.panel('本节点的实际联系记录','无人接听保留为联系尝试；成功随访和未完成原因分别保留。');
      for(const row of data.history){const item=C.el('div','rc-record');item.append(C.el('p','',`${row.performed_at || '未填时间'} · ${label(row.outcome)} · ${label(row.status)}`),C.button('查看联系记录',()=>this.route('record',row.name)));history.body.append(item);}
      this.body.append(history.root);if(data.history_has_more)history.body.append(C.button('查看完整历史',()=>this.route('plan',d.followup_plan)));
    }
    recordEditor(data,existing=null) {
      const C=this.C,p=C.panel('填写本次实际随访','未完成联系请登记实际原因；需要后续处置时填写具体安排。本页不自动生成临床结论。');this.body.append(p.root);
      p.body.append(C.notice(`时间使用站点时区 ${data.timezone}。实际联系时间须人工填写并核对先后，支持精确到秒。`));
      const values=existing?.values || {},grid=C.el('div','rc-form-grid'),fields={};
      const definitions={performed_at:['实际联系时间',null,'datetime-local'],method:['随访方式',['Telephone','InPerson','Video','Other']],outcome:['本次联系结果',['Completed','NoAnswer','Declined','Unable']],respondent:['实际联系对象',['Patient','Guardian','Other','NotReached']],
        relationship:['代答人与患者的关系'],needs_action:['需要后续处置',['Yes','No','NotAssessed']]};
      for(const [key,[title,options,type]]of Object.entries(definitions)){fields[key]=C.field(title,{...(options?{options:choices(options)}:{type:type || 'text'}),value:key==='performed_at'?local(values[key]):values[key] || ''});grid.append(fields[key].wrap);}
      fields.performed_at.input.step='1';
      fields.identity_confirmed=C.field('已核实联系对象身份',{options:[{value:'',label:'请选择'},{value:'yes',label:'是'},{value:'no',label:'否'}],value:values.identity_confirmed===true?'yes':values.identity_confirmed===false?'no':''});grid.append(fields.identity_confirmed.wrap);p.body.append(grid);
      const answers=[];
      for(const question of data.snapshot.questions){const current=values.answers?.[question.key],f=C.field(question.label+(question.required?'（必答）':''),{...(question.kind==='Text'?{type:'textarea'}:{options:question.kind==='YesNo'?[{value:'',label:'请选择'},{value:'yes',label:'是'},{value:'no',label:'否'}]:[{value:'',label:'请选择'},...question.choices.map(value=>({value,label:value}))]}),value:question.kind==='YesNo'?(current===true?'yes':current===false?'no':''):current ?? ''});p.body.append(f.wrap);answers.push({question,field:f});}
      for(const [key,title]of Object.entries({summary:'实际随访结论或未完成原因',action_plan:'后续处置安排',early_reason:'提前随访原因'})){fields[key]=C.field(title,{type:'textarea',value:values[key] || ''});p.body.append(fields[key].wrap);}
      let saved=existing,request=uuid('followup_contact');const state=C.el('p','rc-muted',saved?'已有未归档草稿':'实际时间、身份及回答均须人工核对。');p.body.append(state);
      const payload=()=>({...Object.fromEntries(Object.entries(fields).map(([key,f])=>[key,key==='identity_confirmed'?(f.input.value==='yes'?true:f.input.value==='no'?false:null):key==='performed_at'?(f.input.value || null):f.input.value])),answers:Object.fromEntries(answers.map(({question,field})=>[question.key,question.kind==='YesNo'?(field.input.value==='yes'?true:field.input.value==='no'?false:null):field.input.value || null]))});
      const saveDraft=async()=>{saved=await C.api('rehab.followup_api.save_record',{followup_task:data.task.name,values:payload(),name:saved?.record.name || null,expected_modified:saved?.record.modified || null,request_id:request});state.textContent='草稿已保存，尚未归档。';return saved;};
      p.body.append(C.button('保存实际联系草稿',()=>this.perform(saveDraft)),C.button('确认并归档本次随访',()=>this.perform(async()=>{const result=await saveDraft();await C.api('rehab.followup_api.submit_record',{name:result.record.name,expected_modified:result.record.modified,request_id:request+'_submit'});await this.task(data.task.name);}),true));
      p.body.append(C.button('弃用本次草稿并保留原因',()=>{if(!saved){this.message.replaceChildren(C.notice('尚未保存草稿，无需弃用。'));return;}this.reason('弃用随访草稿原因','保留原稿并弃用',async reason=>{await C.api('rehab.followup_api.discard_record',{name:saved.record.name,expected_modified:saved.record.modified,reason});await this.task(data.task.name);});}));
    }
    async record(name) {
      const C=this.C,data=await this.view('rehab.followup_api.get_record',{name}),d=data.record,v=data.values,p=C.panel('实际随访联系记录',`${label(d.status)} · ${label(v.outcome)}`);this.body.replaceChildren(p.root);
      p.body.append(C.pairs([['实际时间',v.performed_at],['记录人',C.userName(d.recorded_by)],['联系方式',label(v.method)],['联系对象',label(v.respondent)],['身份核对',v.identity_confirmed===true?'已核实':v.identity_confirmed===false?'未核实':'未填写'],['结论或未完成原因',v.summary],['后续处置',`${label(v.needs_action)} ${v.action_plan}`],['提前原因',v.early_reason],['系统归档时间',d.submitted_at],['弃用原因',d.discard_reason]]));
      for(const question of data.snapshot.questions){const value=v.answers[question.key];p.body.append(C.el('p','',`${question.label}：${typeof value==='boolean'?(value?'是':'否'):value ?? '未回答'}`));}
      p.body.append(C.notice('记录为系统内冻结保存。多方 CA 签章尚未接通。'),C.button('返回随访任务',()=>this.route('task',d.followup_task)));
    }
    taskChange(data,action) {
      const C=this.C,dialog=new frappe.ui.Dialog({title:{reschedule:'延期随访',reassign:'转派随访',close:'记录未完成',reopen:'重新安排补访'}[action],fields:[{fieldname:'content',fieldtype:'HTML'}]}),host=dialog.fields_dict.content.$wrapper[0],reason=C.field('本次变更原因',{type:'textarea'}),due=C.field('新的实际计划日期',{type:'date'}),person=C.field('新的随访责任人及角色',{options:people([])});
      host.append(reason.wrap);if(['reschedule','reopen'].includes(action))host.append(due.wrap);
      if(['reassign','reopen'].includes(action)){
        host.append(person.wrap);this.perform(async()=>{const plan=await this.view('rehab.followup_api.get_plan',{name:data.task.followup_plan}),options=await this.view('rehab.followup_api.get_options',{inpatient_record:plan.plan.inpatient_record});
          person.input.replaceChildren();for(const row of people(options.assignees)){const opt=C.el('option','',row.label);opt.value=row.value;person.input.append(opt);}});
      }
      host.append(C.button('确认保存变更',()=>this.perform(async()=>{const [assigned_to,assigned_role]=person.input.value.split('|');await C.api('rehab.followup_api.change_task',{name:data.task.name,expected_modified:data.task.modified,action,reason:reason.input.value,due_on:due.input.value || null,assigned_to:assigned_to || null,assigned_role:assigned_role || null});dialog.hide();await this.task(data.task.name);}),true));dialog.show();
    }
  }
  window.RehabFollowups=RehabFollowups;
})();

/* Equipment queue and inspection UI; controlled writes remain in equipment_api. */
(() => {
  const API = 'rehab.equipment_workbench_api.';
  const STATUS = {Active:'启用', Retired:'已停用', Open:'待复核', Released:'已解除', Cancelled:'已取消', Passed:'合格', Failed:'不合格', Fault:'故障', Inspection:'巡检异常', Maintenance:'计划维保', Administrative:'行政停用', Scheduled:'已排程', Accepted:'已接单', Completed:'已完成', Pending:'待维修', Planned:'待维保', Overdue:'已逾期', Submitted:'已提交', Draft:'草稿', 'Partially Depreciated':'部分折旧', 'Fully Depreciated':'已提足折旧', Sold:'已出售', Scrapped:'已报废', 'In Maintenance':'维保中', 'Out of Order':'故障', Issue:'已领用', Receipt:'已归还', Capitalized:'已资本化', 'Work In Progress':'在建'};
  const label = x => STATUS[x] || x || '—';
  const stamp = x => String(x || '').slice(0, 19).replace('T', ' ');
  const local = x => String(x || '').slice(0, 19).replace(' ', 'T');

  class EquipmentWorkbench {
    constructor(wrapper) {
      this.C = window.rehab_clinical;
      this.wrapper = wrapper;
      wrapper.classList.add('equipment-workbench-page');
      this.page = frappe.ui.make_app_page({parent:wrapper, title:'设备与巡检', single_column:true});
      this.root = this.el('div', 'rehab-clinical ew');
      this.page.body.append(this.root);
      this.data = null; this.seq = 0; this.queueSeq = 0; this.showSeq = 0; this.pageNo = 1; this.view = null;
      this.tab = 'inspection'; this.busy = false; this.dirty = false; this.inspection = null;
      this.selection = {get: () => this.data?.resource.name || ''};
      this.build();
      this.page.set_secondary_action('刷新', async () => {
        if (await this.canLeave()) { await this.loadQueue(); if (this.data) await this.load(this.data.resource.name, true); }
      }, 'refresh');
      window.addEventListener('beforeunload', e => { if (this.dirty || this.busy) { e.preventDefault(); e.returnValue=''; } });
      frappe.router.on('change', () => {
        if (!frappe.get_route().includes('rehab-equipment') && this.dirty)
          frappe.show_alert({message:'设备巡检还有未归档内容，请返回设备工作台处理。', indicator:'orange'}, 8);
      });
    }
    el(tag, cls='', text) { return this.C.el(tag, cls, text); }
    button(text, handler, primary=false) { return this.C.button(text, () => { if (!this.busy) return handler(); }, primary); }
    call(method, args={}) { return this.C.api(API + method, args); }
    badge(text, cls='') { return this.el('span', 'ew-badge ' + cls, text); }
    build() {
      const C=this.C, toolbar=this.el('div','ew-toolbar');
      this.search=C.field('设备名称或编号',{placeholder:'设备名称、编号、机构或科室'});
      this.company=C.linkField('机构','Company'); this.department=C.linkField('科室','Medical Department');
      this.start=C.field('检查时段开始',{type:'datetime-local'}); this.end=C.field('检查时段结束',{type:'datetime-local'});
      this.filters=this.el('div','ew-filters'); this.filters.hidden=true;
      this.filters.append(this.company.wrap,this.department.wrap,this.start.wrap,this.end.wrap,
        this.button('应用筛选',()=>{this.pageNo=1;this.loadQueue();},true),
        this.button('清除时段',()=>{this.start.input.value='';this.end.input.value='';this.pageNo=1;this.loadQueue();}));
      toolbar.append(this.search.wrap,this.button('查询',()=>{this.pageNo=1;this.loadQueue();},true),
        this.button('更多筛选',()=>{this.filters.hidden=!this.filters.hidden;}),this.clock=this.el('span','ew-clock'));
      this.search.input.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();this.pageNo=1;this.loadQueue();}});
      this.metrics=this.el('div','ew-metrics'); this.metricButtons={};
      for(const [key,title] of [['all','全部设备'],['mine','我的待巡检'],['today','今日应检'],['overdue','已逾期'],['holds','故障/停用'],['review','待复核']]) {
        const b=this.button('',()=>{this.view=key;this.pageNo=1;this.loadQueue();}); b.className='ew-metric';
        b.append(this.el('span','',title),this.el('strong','','—')); this.metricButtons[key]=b; this.metrics.append(b);
      }
      this.message=this.el('div','ew-message');
      const body=this.el('div','ew-layout'); this.queue=this.el('aside','ew-queue');
      const qhead=this.el('div','ew-panel-head'); qhead.append(this.el('h3','','设备队列'),this.queueCount=this.el('span','ew-muted','—'));
      this.queue.append(qhead,this.queueList=this.el('div','ew-queue-list'),this.pager=this.el('div','ew-pager'));
      this.workspace=this.el('section','ew-workspace'); this.workspace.append(this.el('div','ew-empty','选择设备，查看当前状态并处理巡检或异常。'));
      body.append(this.queue,this.workspace); this.root.append(toolbar,this.filters,this.metrics,this.message,body);
    }
    async show() {
      const route=frappe.get_route(), i=route.indexOf('rehab-equipment');
      if(i<0)return;
      const name=route[i+1], token=++this.showSeq;
      const active=()=>token===this.showSeq && frappe.get_route().includes('rehab-equipment');
      try {
        const options=await this.call('get_options');
        if(!active())return;
        this.options=options;
        if (this.view===null) this.view=this.options.default_scope;
        if (this.options.can_manage && !this.menuReady) {
          this.menuReady=true; this.page.add_menu_item('新增排程设备',async()=>{if(await this.canLeave())frappe.new_doc('Rehab Resource',{resource_type:'Equipment'});});
        }
        await this.loadQueue();
        if(!active())return;
        if(name && this.data?.resource.name!==name) await this.load(name);
        else if(!this.data && this.queueRows?.length) await this.load(this.queueRows[0].name);
      } catch(e) { this.message.replaceChildren(this.C.notice(this.C.errorMessage(e),true)); }
    }
    async loadQueue() {
      const token=++this.queueSeq; this.queueList.replaceChildren(this.C.notice('正在读取授权范围内的设备及巡检待办…'));
      try {
        const d=await this.call('get_queue',{company:this.company.get(),department:this.department.get(),search:this.search.input.value.trim(),view:this.view,page:this.pageNo,starts_at:this.start.input.value||undefined,ends_at:this.end.input.value||undefined});
        if(token!==this.queueSeq)return; this.queueRows=d.rows; this.queueCount.textContent=`${d.matched} 台`;
        this.clock.textContent=`医院时间 ${d.timezone} · 状态时段 ${stamp(d.starts_at)} 至 ${stamp(d.ends_at)} · 待办按设备数统计`;
        for(const [key,b] of Object.entries(this.metricButtons)){b.querySelector('strong').textContent=d.counts[key]||0;b.setAttribute('aria-pressed',String(this.view===key));}
        this.queueList.replaceChildren();
        for(const row of d.rows) {
          const b=this.button('',()=>this.load(row.name)); b.className='ew-device'; b.dataset.resource=row.name;
          b.setAttribute('aria-pressed',String(this.data?.resource.name===row.name));
          b.append(this.el('strong','',row.resource_name),this.el('span','ew-muted',`${row.name} · ${row.department}`));
          const marks=this.el('div','ew-badges'); marks.append(this.badge(row.available?'所选时段设备状态可用':'所选时段设备状态不可用',row.available?'good':'warn'));
          if(row.plans.some(p=>p.state==='overdue')) marks.append(this.badge('巡检逾期','bad'));
          else if(row.plans.some(p=>p.state==='today')) marks.append(this.badge('今日应检','warn'));
          if(row.open_holds)marks.append(this.badge('故障/停用 '+row.open_holds,'bad'));
          const next=row.plans.map(p=>p.next_due).sort()[0]; b.append(marks,this.el('span','ew-muted',next?'下次应检 '+next:'未配置启用的巡检计划'));
          this.queueList.append(b);
        }
        if(!d.rows.length)this.queueList.append(this.el('p','ew-empty',this.view==='mine'?'当前没有分配给本人且已到期的巡检；可选择“全部设备”。':'当前筛选范围没有匹配的设备。'));
        const prev=this.button('上一页',()=>{this.pageNo--;this.loadQueue();}), next=this.button('下一页',()=>{this.pageNo++;this.loadQueue();});
        prev.disabled=d.page<=1;next.disabled=!d.has_more;this.pager.replaceChildren(this.el('span','',`第 ${d.page} 页`),prev,next);
      } catch(e) {if(token===this.queueSeq)this.queueList.replaceChildren(this.C.notice(this.C.errorMessage(e),true));}
    }
    async canLeave() {
      if(this.busy)return false;
      if(!this.dirty)return true;
      return new Promise(resolve=>{
        let settled=false; const done=value=>{if(!settled){settled=true;resolve(value);}};
        const dialog=new frappe.ui.Dialog({title:'巡检内容尚未归档',fields:[{fieldname:'info',fieldtype:'HTML',options:'本次填写只保留在当前页面。请继续填写并归档，或明确放弃后再切换。'}],
          primary_action_label:'继续填写',primary_action:()=>{done(false);dialog.hide();},
          secondary_action_label:'放弃本次填写',secondary_action:()=>{this.dirty=false;this.inspection=null;done(true);dialog.hide();}});
        dialog.$wrapper.on('hidden.bs.modal',()=>done(false));dialog.show();
      });
    }
    async load(name, force=false) {
      if(!name || (!force && !this.busy && !await this.canLeave()))return;
      const token=++this.seq;this.workspace.replaceChildren(this.C.notice('正在读取设备档案…'));
      try {
        const data=await this.call('get_context',{name});if(token!==this.seq)return;
        this.data=data;this.dirty=false;this.inspection=null;this.root.classList.add('ew-has-device');this.root.classList.remove('ew-queue-view');
        this.renderShell();await this.renderTab();await this.loadQueue();
      } catch(e) {if(token===this.seq)this.workspace.replaceChildren(this.C.notice(this.C.errorMessage(e),true));}
    }
    renderShell() {
      const d=this.data,r=d.resource;this.workspace.replaceChildren();
      const head=this.el('div','ew-work-head');const back=this.button('‹ 设备队列',async()=>{if(await this.canLeave())this.root.classList.add('ew-queue-view');});back.classList.add('ew-mobile');
      head.append(back,this.el('h3','','设备状态与工作记录'),this.button('刷新设备',()=>this.load(r.name)));
      const tools=this.el('div','ew-head-tools');tools.append(this.button('排程资源资料',async()=>{if(await this.canLeave())this.C.open('Rehab Resource',r.name);}));
      if(d.can_report)tools.append(this.button('登记故障或停用',async()=>{if(await this.canLeave())this.hold();},true));head.append(tools);
      const area=r.area_display===null?'区域不可读取':r.area_display||'区域未登记';
      this.identity=this.el('div','ew-identity');this.identity.append(this.el('h2','',r.resource_name),this.el('p','',`设备编号 ${r.name} · ${r.company} · ${r.department} · ${area}`));
      const badges=this.el('div','ew-badges');badges.append(this.badge(d.availability.available?'未来 30 分钟设备状态可用':'未来 30 分钟设备状态不可用',d.availability.available?'good':'bad'),this.badge(d.availability.asset_linked?'已关联原生资产':'未关联原生资产'));
      this.identity.append(badges,this.el('p',d.availability.available?'ew-muted':'ew-reason',d.availability.available?'设备状态不代表预约空闲，实际排程和治疗执行时会再次检查。':d.availability.reasons.join('；')));
      this.nav=this.el('div','ew-tabs');this.tabButtons={};
      for(const [key,title] of [['inspection','巡检'],['holds','故障与停用'],['usage','使用统计'],['asset','资产与维保'],['events','操作留痕']]){
        const b=this.button(title,async()=>{if(await this.canLeave()){this.tab=key;await this.renderTab();}});b.setAttribute('role','tab');this.tabButtons[key]=b;this.nav.append(b);
      }
      this.body=this.el('div','ew-content');this.editor=this.el('div','ew-editor');this.workspace.append(head,this.identity,this.nav,this.body);
    }
    async renderTab() {
      for(const [key,b] of Object.entries(this.tabButtons))b.setAttribute('aria-selected',String(this.tab===key));
      this.body.replaceChildren();this.editor=this.el('div','ew-editor');
      if(this.tab==='inspection')return this.renderInspections();
      if(this.tab==='holds')return this.renderHolds();
      if(this.tab==='usage')return this.renderUsage();
      if(this.tab==='asset')return this.renderAsset();
      return this.renderEvents();
    }
    renderInspections() {
      const C=this.C,d=this.data,head=this.el('div','ew-section-head');head.append(this.el('h3','','巡检计划与记录'));
      if(d.can_manage)head.append(this.button('新增巡检计划',async()=>{if(await this.canLeave())this.plan();},true));this.body.append(head);
      if(!d.plans.length)this.body.append(C.notice('当前设备没有可见的巡检计划。'));
      for(const p of d.plans){
        const card=this.el('article','ew-card');card.append(this.el('h4','',`${p.plan_title} · ${label(p.status)}`),this.el('p','ew-muted',`责任人 ${C.userName(p.assigned_to)} · 每 ${p.interval_days} 天 · 下次应检 ${p.next_due}`),this.el('p','ew-muted',`规范依据：${p.reference || '未显示'}`));
        const actions=this.el('div','ew-card-actions');if(p.can_inspect)actions.append(this.button('登记巡检',()=>this.inspect(p),true));
        if(d.can_manage && p.status==='Active')actions.append(this.button('停用计划',async()=>{if(await this.canLeave())this.reasonDialog('停用巡检计划',async v=>this.perform(d.resource.name,async()=>{await C.api('rehab.equipment_api.retire_plan',{name:p.name,expected_modified:p.modified,reason:v.reason});await this.load(d.resource.name,true);}),false);}));
        card.append(actions);this.body.append(card);
      }
      if(d.plans.length===50)this.body.append(C.notice('此处显示最近 50 个计划，更多计划请在列表中查询。'));
      this.body.append(this.editor,this.el('h3','ew-subhead','最近巡检记录'));
      this.body.append(C.table(['实际时间','巡检人','结果','操作'],d.inspections,row=>[row.performed_at,C.userName(row.performed_by),label(row.result),this.button('逐项结果',async()=>{if(await this.canLeave())this.viewInspection(row.name);})]),
        this.button('全部巡检记录',async()=>{if(await this.canLeave())frappe.set_route('List','Rehab Equipment Inspection',{resource:d.resource.name});}),
        this.button('全部巡检计划',async()=>{if(await this.canLeave())frappe.set_route('List','Rehab Equipment Plan',{resource:d.resource.name});}));
    }
    async inspect(plan) {
      if(!await this.canLeave())return;
      const C=this.C,d=this.data, schema=JSON.parse(plan.schema_json), requestId=crypto.randomUUID();
      this.inspection={plan,requestId,fields:[]};this.editor.replaceChildren();const p=C.panel('登记巡检 · '+plan.plan_title,`${d.resource.resource_name} · 责任人 ${C.userName(plan.assigned_to)} · ${plan.reference}`);
      const mark=()=>{this.dirty=true;this.formState.textContent='本次填写尚未归档';};
      for(const item of schema){
        const row=this.el('div','ew-check-row'), result=C.field(item.label,{options:[{value:'',label:'请明确选择'},{value:'Pass',label:'合格'},{value:'Fail',label:'不合格'},{value:'NA',label:'不适用'}]}),note=C.field(item.label+'说明',{type:'textarea',placeholder:'不合格或不适用须填写原因'});
        note.wrap.hidden=true;result.input.addEventListener('change',()=>{note.wrap.hidden=!['Fail','NA'].includes(result.input.value)&&!note.input.value;mark();});note.input.addEventListener('input',mark);
        row.append(result.wrap,note.wrap);p.body.append(row);this.inspection.fields.push({key:item.key,label:item.label,result,note});
      }
      const time=C.field('实际巡检时间',{type:'datetime-local'}),notes=C.field('巡检补充说明',{type:'textarea'});time.input.step='1';
      for(const f of [time,notes])f.input.addEventListener('input',mark);
      const clock=this.button('记录当前时间',async()=>{const value=await this.call('get_options');time.input.value=local(value.now);mark();});
      this.inspection.time=time;this.inspection.notes=notes;this.formState=this.el('span','ew-muted','逐项确认结果，并填写实际巡检时间');
      const actions=this.el('div','ew-card-actions');actions.append(this.formState,this.button('确认并归档巡检',()=>this.confirmInspection(),true),this.button('收起',async()=>{if(await this.canLeave())this.editor.replaceChildren();}));
      p.body.append(time.wrap,clock,notes.wrap,this.formNotice=this.el('div'),actions);this.editor.append(p.root);p.root.scrollIntoView({behavior:'smooth',block:'start'});
    }
    async confirmInspection() {
      const v=this.inspection;if(!v)return;const answers={};let failed=0,na=0;
      for(const row of v.fields){const result=row.result.input.value,note=row.note.input.value.trim();if(!result||result!=='Pass'&&!note){this.formNotice.replaceChildren(this.C.notice('请逐项明确结果；不合格或不适用须填写原因。',true));return;}if(result==='Fail')failed++;if(result==='NA')na++;answers[row.key]={result,note};}
      if(na===v.fields.length||!v.time.input.value){this.formNotice.replaceChildren(this.C.notice(na===v.fields.length?'不能将全部项目标记为不适用。':'请填写实际巡检时间。',true));return;}
      let allowClose=false;const d=this.data,dialog=new frappe.ui.Dialog({title:'确认归档设备巡检',fields:[{fieldname:'summary',fieldtype:'HTML'},{fieldname:'confirmed',fieldtype:'Check',label:'已核对设备、实际时间及逐项结果'}],primary_action_label:'确认归档',primary_action:async values=>{
        if(!values.confirmed){frappe.msgprint('请先确认设备及巡检结果。');return;}
        dialog.get_primary_btn().prop('disabled',true);const ok=await this.perform(d.resource.name,async()=>{
          const result=await this.C.api('rehab.equipment_api.inspect',{name:v.plan.name,request_id:v.requestId,performed_at:v.time.input.value,answers_json:JSON.stringify(answers),notes:v.notes.input.value});
          this.dirty=false;this.inspection=null;allowClose=true;dialog.hide();this.tab=result.hold?'holds':'inspection';await this.load(d.resource.name,true);
          this.message.replaceChildren(this.C.notice(result.hold?'巡检不合格，已登记设备停用；原有预约保留，请核对受影响任务。':'巡检已归档。'));
          if(result.hold)await this.affected(result.hold.name);
        });dialog.get_primary_btn().prop('disabled',false);if(!ok)this.formNotice?.replaceChildren(this.C.notice('归档未完成，输入仍保留；请核对提示后重试。',true));
      }});
      const summary=this.el('div','ew-confirm');summary.append(this.el('strong','',`${d.resource.resource_name} · ${d.resource.name}`),this.el('p','',`${v.plan.plan_title} · 实际巡检 ${stamp(v.time.input.value)}`),this.el('p','',`合格 ${v.fields.length-failed-na} 项 · 不合格 ${failed} 项 · 不适用 ${na} 项`),this.el('p','',failed?'不合格将登记停用，原有预约保留。':'归档后巡检记录不可直接改写。'));
      dialog.fields_dict.summary.$wrapper[0].append(summary);dialog.$wrapper.on('hide.bs.modal',e=>{if(this.busy&&!allowClose)e.preventDefault();});dialog.show();
    }
    renderHolds() {
      const C=this.C,d=this.data,head=this.el('div','ew-section-head');head.append(this.el('h3','','故障与停用'));
      if(d.can_report)head.append(this.button('登记故障或停用',()=>this.hold(),true));this.body.append(head,C.notice('巡检不合格需完成同计划的合格复检，再由管理者复核解除；原有预约保留。'));
      for(const row of d.holds){
        const card=this.el('article','ew-card');card.append(this.el('h4','',`${label(row.hold_type)} · ${label(row.status)}`),this.el('p','ew-muted',`开始 ${stamp(row.starts_at)} · 有效结束 ${stamp(row.effective_end)||'尚未解除'}`),this.el('p','',row.reason || '—'));
        if(row.inspection && row.status==='Open')card.append(this.el('p','ew-reason','先完成同计划合格复检，再由管理者复核解除。'));
        const actions=this.el('div','ew-card-actions');if(row.status==='Open')actions.append(this.button('查看受影响预约',()=>this.affected(row.name)));
        if(d.can_manage && row.status==='Open')actions.append(this.button('复核关闭',()=>this.close(row)));
        if(row.resolution)card.append(this.el('p','ew-muted','处理说明：'+row.resolution));card.append(actions);this.body.append(card);
      }
      if(!d.holds.length)this.body.append(C.notice('当前设备没有可见的故障或停用记录。'));
      if(d.holds.length===50)this.body.append(C.notice('此处显示最近 50 条停用记录。'));
      this.body.append(this.editor,this.button('全部停用记录',()=>frappe.set_route('List','Rehab Equipment Hold',{resource:d.resource.name})));
    }
    hold() {
      const d=this.data,name=d.resource.name;let dialog;
      const kinds=[{value:'Fault',label:'设备故障'},...(d.can_manage?[{value:'Maintenance',label:'计划维保'},{value:'Administrative',label:'行政停用'}]:[])];
      dialog=this.dialog('登记故障或计划停用',[
        {fieldname:'kind',label:'类型',fieldtype:'Select',options:kinds,default:'Fault',reqd:1},
        {fieldname:'start',label:'开始时间（故障可留空取当前时间）',fieldtype:'Datetime'},
        {fieldname:'end',label:'计划结束时间（故障须留空）',fieldtype:'Datetime'},
        {fieldname:'reason',label:'原因与发现情况',fieldtype:'Small Text',reqd:1}
      ],v=>this.perform(name,async()=>{
        const result=await this.C.api('rehab.equipment_api.report_hold',{name,hold_type:v.kind,starts_at:v.start,until_at:v.end,reason:v.reason});
        dialog.hide();this.tab='holds';await this.load(name,true);this.message.replaceChildren(this.C.notice('停用已登记，原有预约保留，请核对受影响任务。'));
        await this.affected(result.hold.name);
      }));
    }
    async affected(hold) {
      const name=this.data.resource.name, editor=this.editor, tab=this.tab;editor.replaceChildren(this.C.notice('正在读取授权范围内受影响的预约…'));
      try{const d=await this.call('get_affected',{name,hold});if(this.data?.resource.name!==name||this.tab!==tab||this.editor!==editor)return;
        const p=this.C.panel('受影响的未关闭预约','原预约不会自动删除或改期。此处仅显示当前账号有权查看的任务。');
        if(!d.readable)p.body.append(this.C.notice('当前账号无完整治疗任务读取权限。'));
        else {p.body.append(this.C.table(['任务','开始','结束','状态','处理'],d.rows,r=>[r.name,r.starts_at,r.ends_at,label(r.status),this.button('打开排程',()=>frappe.set_route('rehab-schedule',r.name))]));if(!d.rows.length)p.body.append(this.C.notice('当前权限范围内没有受影响的未关闭预约。'));if(d.has_more)p.body.append(this.C.notice('此处显示前 30 条，请在排程中继续查询。'));}
        editor.replaceChildren(p.root);
      }catch(e){if(this.data?.resource.name===name&&this.tab===tab&&this.editor===editor)editor.replaceChildren(this.C.notice(this.C.errorMessage(e),true));}
    }
    renderUsage() {
      const C=this.C,d=this.data,p=C.panel('设备使用统计','预约占用和实际完成分别计算；按可读取来源展示。');
      const month=String(this.options.now).slice(0,7)+'-01T00:00', start=C.field('统计开始',{type:'datetime-local',value:month}),end=C.field('统计结束（不含）',{type:'datetime-local',value:local(this.options.now)});
      this.reportBody=this.el('div','ew-report');const bar=this.el('div','ew-report-bar');bar.append(start.wrap,end.wrap,this.button('查询使用统计',()=>this.perform(d.resource.name,async()=>this.usage(await C.api('rehab.equipment_api.get_usage',{name:d.resource.name,starts_at:start.input.value,ends_at:end.input.value}))),true));
      p.body.append(bar,this.button('运营与设备效益分析',()=>{frappe.route_options={company:d.resource.company,equipment:d.resource.name};frappe.set_route('rehab-analytics');}),this.reportBody);this.body.append(p.root);
    }
    renderAsset() {
      const C=this.C,d=this.data,p=C.panel('原生资产与维保',d.native_basis);
      if(!d.asset){p.body.append(C.notice(d.availability.asset_linked?'已关联资产，当前账号无资产明细读取权限。':'尚未关联原生资产；已有治疗历史的资源不能补写资产归属。'));if(d.can_manage&&!d.availability.asset_linked)p.body.append(this.button('关联原生资产',()=>this.bind(),true));}
      else {
        p.body.append(C.pairs([['资产',d.asset.asset_name||d.asset.name],['状态',label(d.asset.status)],['购置日期',d.asset.purchase_date],['可用日期',d.asset.available_for_use_date],['处置日期',d.asset.disposal_date],['地点',d.asset.location],['供应商',d.asset.supplier]]),this.button('打开原生资产',()=>C.open('Asset',d.asset.name)));
        for(const [key,dt,title] of [['purchase_receipt','Purchase Receipt','采购入库单'],['purchase_invoice','Purchase Invoice','采购发票']])if(d.asset[key])p.body.append(this.button(title,()=>C.open(dt,d.asset[key])));
        for(const [key,dt,title] of [['repairs','Asset Repair','维修记录'],['maintenance','Asset Maintenance Log','维保与校准']]){
          const value=d[key];p.body.append(this.el('h4','ew-subhead',title));if(!value?.readable){p.body.append(C.notice('当前账号无此类原生记录读取权限。'));continue;}
          p.body.append(C.table(['记录','日期','完成日期','状态'],value.rows,r=>[C.link(r.name,dt,r.name),r.failure_date||r.due_date,r.completion_date,label(r.repair_status||r.maintenance_status)]),this.button('全部'+title,()=>frappe.set_route('List',dt,{[dt==='Asset Repair'?'asset':'asset_name']:d.asset.name})));
          if(value.has_more)p.body.append(C.notice('此处显示最近 30 条。'));
        }
      }
      this.body.append(p.root);
    }
    async renderEvents(){
      const name=this.data.resource.name;this.body.replaceChildren(this.C.notice('正在读取设备事件…'));
      try{const d=await this.call('get_events',{name});if(this.data?.resource.name!==name||this.tab!=='events')return;
        const labels={plan_create:'建立巡检计划',plan_retire:'停用巡检计划',inspection:'归档巡检',hold_create:'登记停用',hold_release:'复核解除',hold_cancel:'取消计划停用',asset_bind:'关联资产'};
        const p=this.C.panel('设备操作留痕','展示最近 50 条有权限读取的设备事件。');p.body.append(this.C.table(['时间','操作','人员','说明'],d.rows,r=>[r.event_time,labels[r.action]||r.action,this.C.userName(r.actor),r.reason]),this.button('全部设备事件',()=>frappe.set_route('List','Rehab Equipment Event',{resource:name})));if(d.has_more)p.body.append(this.C.notice('更多事件请在列表中查询。'));this.body.replaceChildren(p.root);
      }catch(e){if(this.data?.resource.name===name&&this.tab==='events')this.body.replaceChildren(this.C.notice(this.C.errorMessage(e),true));}
    }
    async viewInspection(id){
      const name=this.data.resource.name;await this.perform(name,async()=>{const v=await this.call('get_inspection',{name:id}),schema=JSON.parse(v.schema_snapshot),answers=JSON.parse(v.answers_json),p=this.C.panel(`${label(v.result)} · ${v.performed_at}`,`巡检人 ${this.C.userName(v.performed_by)} · ${v.name}`);p.body.append(this.C.table(['巡检项目','结果','说明'],schema,r=>[r.label,{Pass:'合格',Fail:'不合格',NA:'不适用'}[answers[r.key].result],answers[r.key].note]),this.C.pairs([['补充说明',v.notes]]),this.button('收起',()=>this.editor.replaceChildren()));this.editor.replaceChildren(p.root);p.root.scrollIntoView({behavior:'smooth',block:'start'});});
    }
  }
  for(const method of ['ensure','perform','dialog','reasonDialog','bind','plan','close','usage'])
    EquipmentWorkbench.prototype[method]=window.RehabEquipment.prototype[method];
  window.RehabEquipmentWorkbench=EquipmentWorkbench;
})();

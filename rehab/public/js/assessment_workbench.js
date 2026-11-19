/* Assessment workbench: scoped patient queue, independent scoring and acknowledged drafts. */
(() => {
  const API = 'rehab.assessment_workbench_api.';
  class AssessmentWorkbench {
    constructor(wrapper) {
      this.C = window.rehab_clinical; this.wrapper = wrapper;
      this.reportUI=new window.RehabAssessmentReports(this);this.historyUI=new window.RehabAssessmentHistory(this);
      wrapper.classList.add('assessment-workbench-page');
      this.page = frappe.ui.make_app_page({parent: wrapper, title: '康复评估', single_column: true});
      this.root = this.C.el('div', 'rehab-clinical aw'); this.page.body.append(this.root);
      this.queueRequest = 0; this.taskRequest = 0; this.historyRequest = 0; this.expandRequest = 0;
      this.page_number = 1; this.view = 'pending'; this.section='tasks'; this.selected_task = ''; this.expandedPatient = '';
      this.revision = 0; this.savedRevision = 0; this.dirty = false; this.pending = false;
      this.scope = frappe.user_roles.some(r => ['Rehab Manager','Rehab Physician','Rehab Auditor','System Manager'].includes(r)) ? 'visible' : 'mine';
      this.build(); this.page.add_inner_button('量表管理',()=>frappe.set_route('rehab-assessment-library')); this.page.set_secondary_action('刷新', () => this.refresh(), 'refresh');
      window.addEventListener('beforeunload', e => { if (this.dirty || this.savePromise) { e.preventDefault(); e.returnValue = ''; } });
      frappe.router.on('change', () => {
        if (!frappe.get_route().includes('rehab-assessments')) {
          this.reportUI.closeAll();this.historyUI.close();
          clearTimeout(this.autosaveTimer);
          if (this.dirty) frappe.show_alert({message: '评估还有未保存修改，请返回康复评估继续保存。', indicator: 'orange'}, 8);
        }
      });
    }
    el(tag, cls='', text) { return this.C.el(tag, cls, text); }
    button(label, fn, primary=false) { return this.C.button(label, fn, primary); }
    call(method, args={}) { return this.C.api(API+method, args); }
    build() {
      const top = this.el('div','aw-topbar'), copy = this.el('div');
      copy.append(this.el('strong','','康复评估'), this.el('span','aw-intro','从任务派工到评估归档，围绕本次就诊完成工作。'), this.dateLabel=this.el('span','aw-muted'));
      this.assignButton = this.button('＋ 安排评估', () => this.openAssignment(), true); this.assignButton.hidden=true;
      top.append(copy,this.assignButton); this.root.append(top);
      this.sectionNav=this.el('nav','aw-section-nav');this.sectionNav.setAttribute('aria-label','康复评估业务环节');this.sectionButtons={};
      for(const [key,label,description] of [['tasks','评估任务','查看待办与安排评估'],['implementation','评估实施','填写量表和临床结论'],['results','评估结果','查询归档和历史对比']]){const b=this.button('',()=>this.switchSection(key));b.className='aw-section-button';b.append(this.el('strong','',label),this.el('span','',description));this.sectionButtons[key]=b;this.sectionNav.append(b);}this.root.append(this.sectionNav);this.markSection('tasks');
      this.chips = this.el('div','aw-chips'); this.chips.setAttribute('aria-label','评估待办类别'); this.chipButtons={};
      for (const [key,label] of [['pending','全部待办'],['today','今日到期'],['progress','评估中'],['overdue','逾期'],['completed','今日归档']]) {
        const b=this.button('',()=>this.changeView(key)); b.className='aw-chip'; b.dataset.view=key;
        b.append(this.el('span','',label),this.el('strong','','—')); b.setAttribute('aria-pressed',String(key===this.view));
        this.chipButtons[key]=b;this.chips.append(b);
      }
      this.root.append(this.chips);const shell=this.el('div','aw-shell');
      this.sidebar=this.el('aside','aw-queue');const filters=this.el('form','aw-filters');
      const head=this.el('div','aw-queue-head');head.append(this.queueTitle=this.el('h3','','患者待办'),this.patientTotal=this.el('span','aw-count','—')); filters.append(head);
      this.scopeControl=this.C.field('任务范围',{options:[{value:'mine',label:'我的评估'},{value:'dispatched',label:'我派工的'},{value:'visible',label:'全部可见任务'}],value:this.scope});
      this.scopeControl.input.addEventListener('change',()=>{this.scope=this.scopeControl.input.value;this.search();});
      this.searchControl=this.C.field('患者、量表或任务检索',{placeholder:'姓名、拼音、首字母或编号'});
      const searchLine=this.el('div','aw-search-line');this.queryButton=this.button('查询',()=>this.search(),true);searchLine.append(this.searchControl.wrap,this.queryButton);
      filters.append(this.scopeControl.wrap,searchLine);
      const extra=this.el('details','aw-more-filters');extra.append(this.el('summary','','更多筛选'));
      this.patient_filter=this.C.linkField('限定患者','Patient');
      this.stageControl=this.C.field('评估阶段',{options:[{value:'',label:'全部阶段'},...['Initial','Interim','Final'].map(value=>({value,label:this.C.label(value)}))]});
      this.companyControl=this.C.linkField('机构','Company');this.departmentControl=this.C.linkField('科室','Medical Department');
      this.viewControl=this.C.field('记录类别',{options:[{value:'pending',label:'待完成'},{value:'today',label:'今日到期'},{value:'progress',label:'评估中'},{value:'overdue',label:'逾期'},{value:'completed',label:'今日归档'},{value:'results',label:'全部已归档结果'},{value:'all',label:'全部记录（含历史）'}],value:this.view});
      this.viewControl.input.addEventListener('change',()=>this.changeView(this.viewControl.input.value));
      extra.append(this.patient_filter.wrap,this.stageControl.wrap,this.companyControl.wrap,this.departmentControl.wrap,this.viewControl.wrap,this.button('重置筛选',()=>this.resetFilters()));
      filters.append(extra);filters.addEventListener('submit',e=>{e.preventDefault();this.search();});
      this.queueNotice=this.el('div','aw-queue-notice');this.patientList=this.el('div','aw-patients');this.pager=this.el('div','aw-pager');
      this.sidebar.append(filters,this.queueNotice,this.patientList,this.pager);
      this.workspace=this.el('section','aw-workspace');this.workspace.setAttribute('aria-label','当前评估工作区');
      shell.append(this.sidebar,this.workspace);this.root.append(shell);this.empty();
    }
    async show() {
      const options={...(frappe.route_options||{})},route=frappe.get_route(),index=route.indexOf('rehab-assessments'),menuSections={'menu-tasks':'tasks','menu-implementation':'implementation','menu-results':'results'},section=menuSections[route[index+1]];
      let patient;if(section){patient=options.patient||'';if(frappe.route_options)delete frappe.route_options.patient;if(!await this.canLeave()){frappe.set_route('rehab-assessments');return;}this.reportUI.closeAll();this.historyUI.close();this.selected_task='';this.task_data=null;++this.taskRequest;this.root.classList.remove('aw-mobile-detail');this.view=section==='results'?'results':'pending';this.viewControl.input.value=this.view;this.markSection(section);this.empty();}else patient=this.C.patientContext('rehab-assessments');
      if(frappe.route_options){delete frappe.route_options.task;delete frappe.route_options.assign_assessment;delete frappe.route_options.course_node_stage;if(!Object.keys(frappe.route_options).length)frappe.route_options=null;}
      if(['Initial','Interim','Final'].includes(options.course_node_stage)){this.stage=options.course_node_stage;this.stageControl.input.value=this.stage;}
      if(patient && patient!==this.patient_filter.get()){
        if(!await this.canLeave())return;
        await this.patient_filter.control.set_value(patient);this.scope='visible';this.scopeControl.input.value=this.scope;this.view='all';this.viewControl.input.value='all';
        if(!options.task){this.selected_task='';this.task_data=null;++this.taskRequest;this.markSection('tasks');this.empty();}
      }
      await this.loadQueue();
      if(options.task)await this.loadTask(options.task);
      else if(options.assign_assessment && this.canAssign)await this.openAssignment();
      else if(this.dirty && !this.autosavePaused)this.scheduleSave();
    }
    empty() {
      const result=this.section==='results',node=this.el('div','aw-empty');node.append(this.el('div','aw-empty-symbol',result?'✓':'＋'),this.el('h3','',result?'选择患者，查看评估结果':'选择患者，开始评估'),this.el('p','',result?'从左侧选择患者和已归档量表，查看评分、结论、历史趋势及报告。':'从左侧待办中选择患者和量表。患者身份、填写进度和保存状态会持续显示。'));
      this.workspace.replaceChildren(node);
    }
    markSection(section){this.section=section;for(const [key,b] of Object.entries(this.sectionButtons||{}))b.setAttribute('aria-current',key===section?'page':'false');if(this.queueTitle)this.queueTitle.textContent=section==='results'?'归档患者':'患者待办';}
    async switchSection(section){if(section==='implementation'&&this.task_data&&this.task_data.task.status!=='Completed'){this.markSection(section);this.root.classList.add('aw-mobile-detail');return;}await this.changeView(section==='results'?'results':'pending',section);}
    filters() {return {search:this.searchControl.input.value.trim(),view:this.view,scope:this.scope,patient:this.patient_filter.get(),company:this.companyControl.get(),department:this.departmentControl.get(),stage:this.stageControl.input.value};}
    async resetFilters(){await Promise.all([this.patient_filter.control.set_value(''),this.companyControl.control.set_value(''),this.departmentControl.control.set_value('')]);this.searchControl.input.value='';this.stageControl.input.value='';await this.changeView('pending');}
    async changeView(view,section=null){if(!await this.canLeave()){this.viewControl.input.value=this.view;return;}this.reportUI.closeAll();this.historyUI.close();this.selected_task='';this.task_data=null;++this.taskRequest;this.root.classList.remove('aw-mobile-detail');this.view=view;this.viewControl.input.value=view;this.markSection(section||(['completed','results'].includes(view)?'results':'tasks'));this.empty();await this.search();}
    async search(){this.page_number=1;this.expandedPatient='';++this.expandRequest;await this.loadQueue();}
    async loadQueue() {
      const token=++this.queueRequest,args={...this.filters(),page:this.page_number};this.queryButton.disabled=true;
      this.queueNotice.replaceChildren(this.C.notice('正在读取待办…'));
      try{
        const d=await this.call('get_queue',args);if(token!==this.queueRequest)return;
        this.queueData=d;this.canAssign=d.can_assign;this.assignButton.hidden=!this.canAssign;
        this.dateLabel.textContent=`${d.date} · 医院时间 ${d.timezone}`;this.patientTotal.textContent=d.total;
        for(const[key,b]of Object.entries(this.chipButtons)){b.querySelector('strong').textContent=d.counts[key]??'—';b.setAttribute('aria-pressed',String(key===this.view));}
        this.queueNotice.replaceChildren();this.patientList.replaceChildren();
        for(const row of d.patients){
          const block=this.el('section','aw-patient');block.dataset.patient=row.patient;
          const b=this.button('',()=>this.expandPatient(row.patient));b.className='aw-patient-head';b.setAttribute('aria-expanded','false');
          const title=this.el('div','aw-patient-title');title.append(this.el('strong','',row.patient_name),this.el('span','aw-count',row.task_count+'项'));
          const isResult=this.view==='results'||this.view==='completed',date=this.el('span',row.first_due<d.date&&!isResult&&this.view!=='all'?'aw-overdue':'aw-muted',isResult?`最近归档 ${row.last_submitted||'请查看具体记录'}`:`最早到期 ${row.first_due}`);
          b.append(title,this.el('span','aw-patient-id',row.patient),date);block.append(b,this.el('div','aw-patient-tasks'));this.patientList.append(block);
        }
        if(!d.patients.length)this.patientList.append(this.el('div','aw-list-empty',this.section==='results'?'当前授权范围没有已归档结果。可调整患者、科室或任务范围。':'当前范围没有评估任务。可调整待办类别或任务范围。'));
        this.pager.replaceChildren(this.el('span','',`共 ${d.total} 位 · 第 ${d.page} 页`));
        const prev=this.button('上一页',()=>{--this.page_number;this.expandedPatient='';this.loadQueue();}),next=this.button('下一页',()=>{++this.page_number;this.expandedPatient='';this.loadQueue();});
        prev.disabled=d.page<=1;next.disabled=!d.has_more;const actions=this.el('div');actions.append(prev,next);this.pager.append(actions);
        if(this.expandedPatient&&d.patients.some(r=>r.patient===this.expandedPatient))await this.expandPatient(this.expandedPatient,true);
      }catch(e){if(token===this.queueRequest){this.queueNotice.replaceChildren(this.C.notice(this.C.errorMessage(e),true));this.patientList.replaceChildren();this.pager.replaceChildren();}}
      finally{if(token===this.queueRequest)this.queryButton.disabled=false;}
    }
    async expandPatient(patient,reload=false,page=1) {
      const block=[...this.patientList.querySelectorAll('.aw-patient')].find(n=>n.dataset.patient===patient);if(!block)return;
      if(this.expandedPatient===patient&&!reload&&block.querySelector('.aw-mini-task')){block.classList.toggle('aw-expanded');block.querySelector('.aw-patient-head').setAttribute('aria-expanded',String(block.classList.contains('aw-expanded')));return;}
      const token=++this.expandRequest;this.expandedPatient=patient;
      for(const p of this.patientList.querySelectorAll('.aw-patient')){p.classList.toggle('aw-expanded',p===block);p.querySelector('.aw-patient-head').setAttribute('aria-expanded',String(p===block));}
      const body=block.querySelector('.aw-patient-tasks');body.replaceChildren(this.C.notice('正在读取量表…'));
      try{
        const d=await this.call('get_tasks',{...this.filters(),patient,page});if(token!==this.expandRequest||this.expandedPatient!==patient||!block.isConnected)return;
        body.replaceChildren();
        for(const t of d.tasks){
          const b=this.button('',()=>this.loadTask(t.name));b.className='aw-mini-task';b.dataset.task=t.name;b.setAttribute('aria-pressed',String(t.name===this.selected_task));
          b.append(this.el('strong','',t.assessment_template),this.el('span','aw-task-meta',`${this.C.label(t.stage)} · ${this.C.label(t.status)}`),this.el('span','aw-task-meta',`${t.due_date} · ${this.C.userName(t.assigned_to)}`));body.append(b);
        }
        if(!d.tasks.length)body.append(this.el('p','aw-muted','该患者在当前筛选下没有任务。'));
        if(page>1)body.append(this.button('上一组量表',()=>this.expandPatient(patient,true,page-1)));
        if(d.has_more)body.append(this.button('更多量表',()=>this.expandPatient(patient,true,page+1)));
        if(!reload&&d.tasks.length===1&&page===1&&!d.has_more)await this.loadTask(d.tasks[0].name);
      }catch(e){if(token===this.expandRequest)body.replaceChildren(this.C.notice(this.C.errorMessage(e),true));}
    }
    async canLeave() {
      clearTimeout(this.autosaveTimer);if(this.savePromise)await this.savePromise;if(this.pending)return false;if(!this.dirty)return true;
      return new Promise(resolve=>{
        let resolved=false;const done=v=>{if(!resolved){resolved=true;resolve(v);}};
        const d=new frappe.ui.Dialog({title:'当前评估有未保存修改',fields:[{fieldtype:'HTML',fieldname:'message',options:'<p>可以先保存草稿，再切换任务；也可以继续编辑。</p>'}],
          primary_action_label:'保存并切换',primary_action:async()=>{d.get_primary_btn().prop('disabled',true);const ok=await this.save(false);d.get_primary_btn().prop('disabled',false);if(ok&&!this.dirty){done(true);d.hide();}},
          secondary_action_label:'放弃本次修改',secondary_action:()=>{this.dirty=false;done(true);d.hide();}});
        d.$wrapper.on('hidden.bs.modal',()=>done(false));d.show();
      });
    }
    async refresh(){if(!await this.canLeave())return;await this.loadQueue();if(this.selected_task)await this.loadTask(this.selected_task,true);}
    async loadTask(name,force=false) {
      if(name===this.selected_task&&!force&&this.task_data){this.root.classList.add('aw-mobile-detail');return;}
      if(!await this.canLeave())return;
      this.reportUI.closeAll();this.historyUI.close();
      const token=++this.taskRequest;++this.historyRequest;this.selected_task=name;this.task_data=null;
      this.root.classList.add('aw-mobile-detail');this.workspace.replaceChildren(this.C.notice('正在核对患者身份与评估任务…'));
      try{const d=await this.call('get_workspace',{name});if(token!==this.taskRequest)return;this.render(d);
        for(const b of this.patientList.querySelectorAll('[data-task]'))b.setAttribute('aria-pressed',String(b.dataset.task===name));
      }catch(e){if(token===this.taskRequest)this.workspace.replaceChildren(this.C.notice(this.C.errorMessage(e),true));}
    }
    render(d) {
      clearTimeout(this.autosaveTimer);this.task_data=d;this.dirty=false;this.revision=0;this.savedRevision=0;this.autosavePaused=false;this.conflict=false;
      const t=d.task,p=d.identity;this.markSection(t.status==='Completed'?'results':'implementation');this.workspace.replaceChildren();
      const identity=this.el('header','aw-identity'),top=this.el('div','aw-identity-top');
      const back=this.button('‹ 待办',()=>this.root.classList.remove('aw-mobile-detail'));back.classList.add('aw-mobile-back');
      const name=this.el('div','aw-identity-name');name.append(this.el('h2','',p.patient_name),this.el('span','aw-demographics',`${p.sex==='Male'?'男':p.sex==='Female'?'女':p.sex||'性别未记录'} · ${p.age==null?'年龄未记录':p.age+'岁'}`));
      const tools=this.el('div','aw-identity-tools');tools.append(this.button('患者中心',async()=>{if(await this.canLeave()){frappe.route_options={patient:p.name};frappe.set_route('rehab-patients',p.name);}}),this.button('参考资料',()=>this.toggleSupport()));
      top.append(back,name,tools);const meta=this.el('div','aw-identity-meta');meta.append(this.el('span','',`患者号 ${p.name}`));
      if(p.dob)meta.append(this.el('span','',`出生日期 ${String(p.dob).slice(0,10)}`));meta.append(this.el('span','',p.scope_label));
      if(p.episode)meta.append(this.el('span','',`${p.episode.name} · ${p.episode.department||t.department}`));if(p.bed)meta.append(this.el('span','',p.bed));
      identity.append(top,meta);const bar=this.el('div','aw-task-bar'),copy=this.el('div');
      copy.append(this.el('h3','',t.assessment_template),this.el('div','aw-muted',`${this.C.label(t.stage)}评估 · ${this.C.label(t.care_setting)} · 执行人 ${this.C.userName(t.assigned_to)} · 到期 ${t.due_date}`));
      const states=this.el('div','aw-task-states');states.append(this.C.badge(t.status),this.el('span','aw-ca-status','CA未接入'));bar.append(copy,states);
      this.workspace.append(identity,bar);this.taskNotice=this.el('div','aw-task-notice');this.workspace.append(this.taskNotice);
      this.editor=this.el('div','aw-editor');this.formScroll=this.el('div','aw-form-scroll');this.formScroll.tabIndex=-1;this.support=this.el('aside','aw-support');this.support.setAttribute('aria-label','评估参考资料');
      this.progress=this.el('div','aw-progress');this.progressText=this.el('strong');this.progressBar=this.el('progress');this.progressBar.setAttribute('aria-label','评分完成进度');this.jumpButton=this.button('定位未完成',()=>this.jumpMissing());
      this.progress.append(this.progressText,this.progressBar,this.jumpButton);this.formScroll.append(this.progress);
      if(t.status==='Completed'){const summary=this.el('section','aw-result-summary'),copy=this.el('div');copy.append(this.el('span','aw-result-label','已归档评估结果'),this.el('strong','',`${t.total_score??'—'} 分`),this.el('span','aw-muted',`实际评估 ${t.assessed_at||'未登记'} · 归档 ${t.submitted_at||'未登记'}`));const actions=this.el('div','aw-result-actions');actions.append(this.button('查看历史评估与趋势',()=>this.loadHistory()),this.button('打印评估报告',()=>this.reportUI.open({name:t.name,kind:'single',scope:'episode',metric:0})));summary.append(copy,actions);this.formScroll.append(summary);}
      const timing=this.el('section','aw-timing');this.timeField=this.C.field(`实际评估时间（${d.timezone}）`,{type:'datetime-local',value:this.localTime(t.assessed_at)});this.timeField.input.disabled=!d.capabilities.can_edit;
      this.loadedTimeDisplay=this.timeField.input.value;this.timeField.input.step='1';
      this.timeField.input.addEventListener('input',()=>this.markDirty());timing.append(this.timeField.wrap);
      if(d.capabilities.can_edit)timing.append(this.button('记录当前医院时间',async()=>{try{const clock=await this.call('get_clock');if(this.task_data?.task.name!==t.name)return;this.timeField.input.value=this.localTime(clock.now);this.markDirty();}catch(e){this.taskNotice.replaceChildren(this.C.notice(this.C.errorMessage(e),true));}}));
      if(!t.assessed_at&&!d.capabilities.can_edit)timing.append(this.el('span','aw-muted','历史记录未登记实际评估时间'));this.formScroll.append(timing);
      const scores=this.el('section','aw-scores');scores.setAttribute('aria-label','量表评分');this.score_controls=[];
      for(const r of t.responses)this.renderQuestion(scores,r,d.capabilities.can_edit);this.formScroll.append(scores);
      const notes=this.el('section','aw-notes');notes.append(this.el('h3','','评估结论与建议'));
      this.conclusion=this.C.field('评估结论 *',{type:'textarea',value:t.conclusion||'',placeholder:'记录本次实际评估发现，由评估人核对确认'});
      this.recommendations=this.C.field('后续建议',{type:'textarea',value:t.recommendations||'',placeholder:'记录后续评估或康复安排建议'});
      for(const [control,kind]of [[this.conclusion,'Conclusion'],[this.recommendations,'Recommendation']]){
        control.input.disabled=!d.capabilities.can_edit;control.input.addEventListener('input',()=>this.markDirty());notes.append(control.wrap);
        const phrases=this.el('div','aw-phrases');if(d.capabilities.can_edit)for(const phrase of d.phrases.filter(p=>p.kind===kind))phrases.append(this.button(phrase.title,()=>{control.input.value=[control.input.value.trim(),phrase.content].filter(Boolean).join('\n');this.markDirty();}));notes.append(phrases);
      }
      this.formScroll.append(notes);this.editor.append(this.formScroll,this.support);this.workspace.append(this.editor);this.renderSupport();this.renderActions();this.preview();
    }
    localTime(value){return value?String(value).replace(' ','T').slice(0,19):'';}
    actualTime(){const v=this.timeField.input.value;if(v===this.loadedTimeDisplay)return this.task_data.task.assessed_at||'';return v?v.replace('T',' ')+(v.length===16?':00':''):'';}
    renderQuestion(parent,r,editable) {
      const row=this.el('article','aw-question');row.dataset.idx=r.idx;const title=this.el('div','aw-question-title'),h=this.el('h4','',`${r.idx}. ${r.parameter}`),state=this.el('span','aw-answer-state');
      title.append(h,state);row.append(title);if(r.description&&r.description!==r.parameter)row.append(this.el('p','aw-score-description',r.description));
      const controls=this.el('div','aw-score-controls'),group=this.el('div','aw-score-choices');group.setAttribute('role','radiogroup');group.setAttribute('aria-label',`${r.parameter} 分值选项`);
      const options=r.allowed_scores_json?JSON.parse(r.allowed_scores_json):[];
      if(!Array.isArray(options))throw Error('冻结评分选项异常，请联系量表维护人员核对。');
      if(options.length)controls.classList.add('aw-score-controls-options');
      const field=this.C.field(`${r.parameter} 得分`,options.length?{options:[{value:'',label:'未作答'},...options.map(o=>({value:String(o.score),label:`${o.score}分 · ${o.label}`}))],value:r.answered?String(r.score):''}:{type:'number',value:r.answered?r.score:''});field.wrap.classList.add('aw-number');field.input.step='1';field.input.min=r.minimum_score;field.input.max=r.maximum_score;field.input.disabled=!editable;field.input.inputMode='numeric';
      const entry={response:r,input:field.input,row,state,buttons:[],choices:options,editable};
      if(options.length)field.wrap.classList.add('aw-choice-select');
      const choose=value=>{if(!editable||this.pending)return;field.input.value=String(value);this.markDirty();this.preview();};
      const buttons=options.length?options:r.maximum_score-r.minimum_score<=10?Array.from({length:r.maximum_score-r.minimum_score+1},(_,i)=>({score:r.minimum_score+i,label:''})):[];
      for(const [index,o] of buttons.entries()){
        const n=o.score,b=this.button(o.label?`${n}分 · ${o.label}`:String(n),()=>choose(n));b.className='aw-score-choice'+(o.label?' aw-score-choice-labeled':'');b.type='button';b.setAttribute('role','radio');b.setAttribute('aria-label',`${r.parameter} ${n}分`+(o.label?' '+o.label:''));b.disabled=!editable;b.dataset.score=n;
        b.addEventListener('keydown',e=>{if(!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home','End'].includes(e.key))return;e.preventDefault();const sign=['ArrowRight','ArrowDown'].includes(e.key)?1:-1;const next=e.key==='Home'?0:e.key==='End'?buttons.length-1:Math.min(buttons.length-1,Math.max(0,index+sign));choose(buttons[next].score);entry.buttons[next]?.focus();});entry.buttons.push(b);group.append(b);
      }
      field.input.addEventListener('input',()=>{this.markDirty();this.preview();});
      const clear=this.button('清空',()=>{field.input.value='';this.markDirty();this.preview();});clear.disabled=!editable;entry.clear=clear;
      controls.append(group,field.wrap,clear);row.append(this.el('p','aw-score-range',options.length?'仅可选择本次派工审核版本规定的分值及说明':`范围 ${r.minimum_score}～${r.maximum_score} 分`),controls);
      entry.error=this.el('p','aw-score-error');entry.error.setAttribute('role','status');row.append(entry.error);this.score_controls.push(entry);parent.append(row);
    }
    preview() {
      if(this.task_data.task.rule_context){
        if(this.task_data.task.status==='Completed'||!this.task_data.capabilities.can_edit){
          this.applyRulePreview(this.task_data.task.rule_result);return;
        }
        clearTimeout(this.rulePreviewTimer);
        const generation=(this.rulePreviewGeneration||0)+1;this.rulePreviewGeneration=generation;
        if(this.totalLabel)this.totalLabel.textContent='正在按量表规则试算…';
        this.rulePreviewTimer=setTimeout(async()=>{
          try{await this.refreshRulePreview(generation);}
          catch(error){if(generation===this.rulePreviewGeneration&&this.totalLabel)this.totalLabel.textContent=this.C.errorMessage(error);}
        },200);
        return;
      }
      let total=0,answered=0,invalid=0;
      for(const x of this.score_controls){const value=x.input.value,n=Number(value),filled=value!=='';const ok=filled&&this.validScore(x,n);
        if(ok){total+=n;answered++;}if(filled&&!ok)invalid++;
        x.state.textContent=ok?'已填写':filled?'请检查':'未填写';x.row.classList.toggle('aw-question-answered',ok);x.input.setAttribute('aria-invalid',String(filled&&!ok));
        x.error.textContent=filled&&!ok?(x.choices.length?'请选择审核版本规定的有效选项。':`请输入 ${x.response.minimum_score}～${x.response.maximum_score} 之间的整数。`):'';
        for(const b of x.buttons){const selected=ok&&Number(b.dataset.score)===n;b.setAttribute('aria-checked',String(selected));b.tabIndex=selected||(!ok&&b===x.buttons[0])?0:-1;}
      }
      this.answered=answered;this.invalid=invalid;this.currentTotal=total;
      this.progressText.textContent=`已完成 ${answered}/${this.score_controls.length} 项`;this.progressBar.max=this.score_controls.length;this.progressBar.value=answered;this.jumpButton.disabled=answered===this.score_controls.length;
      if(this.totalLabel)this.totalLabel.textContent=invalid?'评分有误':`${answered===this.score_controls.length?'总分':'已填项合计'} ${total} 分`;
    }
    applyRulePreview(result){
      if(!result)return;
      this.rulePreviewResult=result;
      for(const row of result.trace){
        const entry=this.score_controls.find(control=>control.response.idx===row.idx);if(!entry)continue;
        const skipped=row.state==='Skipped',answered=row.state==='Answered';
        entry.state.textContent=skipped?'按规则跳过':answered?'已填写':row.required?'必答未填写':'可选未填写';
        entry.row.classList.toggle('aw-question-answered',answered);
        if(skipped)entry.input.value='';
        entry.input.disabled=!entry.editable||skipped;entry.clear.disabled=!entry.editable||skipped;
        for(const button of entry.buttons){
          const selected=answered&&Number(button.dataset.score)===row.raw;
          button.disabled=!entry.editable||skipped;button.setAttribute('aria-checked',String(selected));
          button.tabIndex=selected||(!answered&&button===entry.buttons[0])?0:-1;
        }
        entry.error.textContent=answered&&row.weighted!=null?`原始 ${row.raw} 分 · 换算 ${row.transformed} 分 · 加权 ${row.weighted} 分`:'';
      }
      this.answered=result.answered;this.invalid=0;this.currentTotal=result.total;
      this.progressText.textContent=`已作答 ${result.answered}/${result.active} 项`;
      this.progressBar.max=Math.max(1,result.active);this.progressBar.value=result.answered;
      this.jumpButton.disabled=!result.missing_required.length;
      const grade=result.grades?.total?.label;
      const dimensions=result.dimensions.map(row=>`${row.label} ${row.score}`);
      const norm=result.norm?.status==='Matched'?`标准分 ${result.norm.value}`:'';
      if(this.totalLabel)this.totalLabel.textContent=[`${result.ready?'规则总分':'暂计'} ${result.total} 分`,grade,norm,...dimensions].filter(Boolean).join(' · ');
    }
    async refreshRulePreview(generation){
      const token=this.taskRequest,revision=this.revision,data=this.payload(false);
      const result=await this.C.api('rehab.assessment_api.preview_rule_score',{name:data.name,responses:data.responses,expected_modified:data.expected_modified});
      if(this.taskRequest!==token||revision!==this.revision||generation!==this.rulePreviewGeneration)throw Error('作答已变化，请重新试算。');
      this.applyRulePreview(result);return result;
    }
    jumpMissing(){const rule=this.task_data?.task.rule_context?this.rulePreviewResult:null;const x=this.score_controls.find(x=>rule?rule.missing_required.includes(x.response.idx):x.input.value===''||x.input.getAttribute('aria-invalid')==='true');if(x){x.row.scrollIntoView({block:'center',behavior:'smooth'});x.input.focus({preventScroll:true});}}
    renderActions() {
      const d=this.task_data,t=d.task;this.actions=this.el('footer','aw-actions');const left=this.el('div','aw-action-state');this.totalLabel=this.el('strong');this.savedLabel=this.el('span','aw-save-state');this.savedLabel.setAttribute('role','status');this.savedLabel.setAttribute('aria-live','polite');left.append(this.totalLabel,this.savedLabel);
      const buttons=this.el('div','aw-action-buttons');
      if(d.capabilities.can_edit)buttons.append(this.button('保存草稿',()=>this.save(false)),this.button('提交并归档',()=>this.confirmSubmit(),true));
      else this.savedLabel.textContent=t.status==='Completed'?`系统归档 ${t.submitted_at} · CA未接入`:'只读 · 由指定执行人填写';
      if(d.capabilities.can_cancel){const menu=this.el('details','aw-action-menu');menu.append(this.el('summary','','更多'));menu.append(this.button('取消任务',()=>this.cancelTask()));buttons.append(menu);}
      if(t.status==='Completed')buttons.append(this.button('四方签署',()=>{frappe.route_options={source_doctype:'Rehab Assessment Task',source_name:t.name,patient:t.patient,company:t.company};frappe.set_route('rehab-consents');}));
      if(t.status==='Completed')buttons.append(this.button('查看方案推荐',()=>frappe.set_route('rehab-protocols','recommend',t.name)));
      if(t.status==='Completed'){const menu=this.el('details','aw-report-menu'),choices=this.el('div','aw-report-options');menu.append(this.el('summary','','报告'));choices.append(this.button('打印评估报告',()=>{menu.open=false;this.reportUI.open({name:t.name,kind:'single',scope:'episode',metric:0});}),this.button('报告输出记录',()=>{menu.open=false;this.reportUI.history();}));menu.append(choices);buttons.append(menu);}
      this.actions.append(left,buttons);this.workspace.append(this.actions);if(d.capabilities.can_edit)this.savedLabel.textContent=t.status==='Assigned'?'尚未开始填写':`上次保存 ${t.modified}`;
    }
    renderSupport() {
      const t=this.task_data.task;this.support.replaceChildren();const head=this.el('div','aw-support-head');head.append(this.el('h3','','参考资料'),this.button('关闭',()=>this.toggleSupport(false)));this.support.append(head);
      const details=this.el('details','aw-task-details');details.append(this.el('summary','','任务详情与量表说明'),this.C.pairs([['任务编号',t.name],['机构 / 科室',`${t.company} / ${t.department}`],['派工人',this.C.userName(t.assigned_by)],['评估阶段',this.C.label(t.stage)],['量表版本',t.template_digest?.slice(0,12)],['派工备注',t.remarks],['归档时间',t.submitted_at]]));
      if(t.template_description)details.append(this.el('p','aw-scale-description',t.template_description));this.support.append(details);
      if(t.scoring_profile_json){const rule=typeof t.scoring_profile_json==='string'?JSON.parse(t.scoring_profile_json):t.scoring_profile_json;details.append(this.C.pairs([['逐项评分规则',rule.content.title],['评分规则版本',String(rule.version)],['评分依据及权属',rule.content.source_reference]]));}
      const history=this.el('section','aw-history');history.append(this.el('h3','','历史评估'),this.el('p','aw-muted','按实际评估时间比较同版本总分或分项，缺失时间单列，未关联记录不推定为同次就诊。'),this.button('查看历史评估与趋势',()=>this.loadHistory()));this.support.append(history);
    }
    toggleSupport(value){this.workspace.classList.toggle('aw-support-open',value??!this.workspace.classList.contains('aw-support-open'));}
    async loadHistory() {
      await this.historyUI.open();
    }
    markDirty() {if(!this.task_data?.capabilities.can_edit||this.pending)return;this.dirty=true;this.revision++;this.savedLabel.textContent=this.autosavePaused?'尚未保存，请手动保存或重新读取':'有修改，等待自动暂存…';this.scheduleSave();}
    scheduleSave(){clearTimeout(this.autosaveTimer);if(!this.autosavePaused&&this.dirty&&frappe.get_route().includes('rehab-assessments'))this.autosaveTimer=setTimeout(()=>this.save(false,true),1800);}
    validScore(control,value){return Number.isInteger(value)&&value>=control.response.minimum_score&&value<=control.response.maximum_score&&(!control.choices.length||control.choices.some(o=>o.score===value));}
    payload(complete=false) {
      const responses=this.score_controls.map(x=>{const v=x.input.value;if(v===''){if(complete&&!this.task_data.task.rule_context)throw Error('请完成全部评分项目。');return {idx:x.response.idx,answered:0,score:null};}const n=Number(v);if(!this.validScore(x,n))throw Error(`请检查第 ${x.response.idx} 项的有效评分。`);return{idx:x.response.idx,answered:1,score:n};});
      const conclusion=this.conclusion.input.value.trim(),recommendations=this.recommendations.input.value.trim(),assessed_at=this.actualTime();
      if(complete&&!assessed_at)throw Error('请填写并确认实际评估时间（医院时间）。');if(complete&&!conclusion)throw Error('请填写评估结论。');
      return {name:this.task_data.task.name,responses:JSON.stringify(responses),conclusion,recommendations,assessed_at,expected_modified:this.task_data.task.modified};
    }
    async save(submit=false,automatic=false) {
      clearTimeout(this.autosaveTimer);if(this.savePromise){if(automatic)return false;await this.savePromise;}
      if(!this.task_data?.capabilities.can_edit||this.pending)return false;if(!submit&&!this.dirty)return true;
      let payload;try{
        if(this.task_data.task.rule_context){
          clearTimeout(this.rulePreviewTimer);this.rulePreviewGeneration=(this.rulePreviewGeneration||0)+1;
          const result=await this.refreshRulePreview(this.rulePreviewGeneration);
          if(submit&&!result.ready)throw Error('请完成当前规则要求的必答题。');
        }
        payload=this.payload(submit);
      }catch(e){this.savedLabel.textContent=automatic?'有未保存修改，请检查输入':'未保存';if(!automatic){this.taskNotice.replaceChildren(this.C.notice(e.message,true));this.jumpMissing();}return false;}
      const name=payload.name,token=this.taskRequest,revision=this.revision;this.savedLabel.textContent='正在保存…';if(submit)this.setPending(true);
      const promise=(async()=>{
        try{
          const result=await this.call(submit?'submit':'save_draft',payload);if(token!==this.taskRequest||this.selected_task!==name)return false;
          this.task_data.task.modified=result.task.modified;this.task_data.task.status=result.task.status;this.task_data.task.assessed_at=result.task.assessed_at;
          if(result.task.rule_result)this.task_data.task.rule_result=result.task.rule_result;
          const states=this.workspace.querySelector('.aw-task-states');if(states?.firstChild)states.replaceChild(this.C.badge(result.task.status),states.firstChild);
          this.savedRevision=revision;this.dirty=this.revision!==revision;this.autosavePaused=false;
          if(submit){const next={...this.task_data,...result};this.view='results';this.viewControl.input.value=this.view;this.render(next);this.taskNotice.replaceChildren(this.C.notice('评估已在系统内归档，评分与结论已冻结。CA尚未接入。'));await this.loadQueue();}
          else{this.savedLabel.textContent=this.dirty?'已保存部分修改，仍有新输入':`已保存 ${String(result.task.modified).slice(11,19)}（医院时间）`;this.taskNotice.replaceChildren();await this.loadQueue();}
          return true;
        }catch(e){if(token===this.taskRequest){this.autosavePaused=true;this.conflict=e?.exc_type==='TimestampMismatchError'||e?.responseJSON?.exc_type==='TimestampMismatchError';this.savedLabel.textContent='保存未成功 · 输入已保留';const message=this.C.notice(this.C.errorMessage(e),true);message.append(this.button('重新读取服务器版本',async()=>{if(await this.canLeave()){this.dirty=false;await this.loadTask(name,true);}}));this.taskNotice.replaceChildren(message);}return false;}
        finally{if(submit)this.setPending(false);}
      })();this.savePromise=promise;
      const ok=await promise;if(this.savePromise===promise)this.savePromise=null;
      if(this.dirty&&!this.autosavePaused)this.scheduleSave();return ok;
    }
    setPending(value){this.pending=value;for(const e of this.workspace.querySelectorAll('button,input,textarea,select')){if(value){e.dataset.awDisabled=String(e.disabled);e.disabled=true;}else if('awDisabled'in e.dataset){e.disabled=e.dataset.awDisabled==='true';delete e.dataset.awDisabled;}}}
    async confirmSubmit(){
      if(this.pending)return;clearTimeout(this.autosaveTimer);if(this.savePromise)await this.savePromise;
      try{
        this.payload(true);
        if(this.task_data.task.rule_context){
          clearTimeout(this.rulePreviewTimer);this.rulePreviewGeneration=(this.rulePreviewGeneration||0)+1;
          if(!(await this.refreshRulePreview(this.rulePreviewGeneration)).ready)throw Error('请完成当前规则要求的必答题。');
        }
      }catch(e){this.taskNotice.replaceChildren(this.C.notice(e.message,true));if(this.answered<this.score_controls.length)this.jumpMissing();else if(!this.actualTime())this.timeField.input.focus();else this.conclusion.input.focus();return;}
      const name=this.task_data.task.name,token=this.taskRequest,content=this.el('div','aw-submit-summary');content.append(this.el('p','',`${this.task_data.identity.patient_name} · ${this.task_data.identity.name}`),this.el('p','',`${this.task_data.task.assessment_template} · ${this.currentTotal}分`),this.el('p','',`实际评估 ${this.actualTime()}（${this.task_data.timezone}）`),this.el('p','','提交后评分、结论和建议将冻结。系统归档与CA电子签章分别记录。'));
      const dialog=new frappe.ui.Dialog({title:'确认提交评估',fields:[{fieldtype:'HTML',fieldname:'summary'}],primary_action_label:'确认归档',primary_action:async()=>{if(token!==this.taskRequest||this.selected_task!==name){dialog.hide();return;}dialog.get_primary_btn().prop('disabled',true);const ok=await this.save(true);if(ok)dialog.hide();else dialog.get_primary_btn().prop('disabled',false);}});dialog.fields_dict.summary.$wrapper[0].append(content);dialog.show();
    }
    async cancelTask(){if(!await this.canLeave())return;const name=this.selected_task;const d=new frappe.ui.Dialog({title:'取消评估任务',fields:[{fieldname:'reason',fieldtype:'Small Text',label:'取消原因',reqd:1}],primary_action_label:'确认取消',primary_action:async({reason})=>{if(this.pending||this.selected_task!==name)return;this.setPending(true);d.get_primary_btn().prop('disabled',true);try{await this.C.api('rehab.assessment_api.cancel_task',{name,reason,expected_modified:this.task_data.task.modified});this.dirty=false;d.hide();this.setPending(false);await this.loadTask(name,true);await this.loadQueue();}catch(e){frappe.msgprint(this.C.errorMessage(e));}finally{this.setPending(false);d.get_primary_btn().prop('disabled',false);}}});d.show();}
    async openAssignment(){
      if(!this.canAssign||!await this.canLeave())return;
      const dialog=new frappe.ui.Dialog({title:'安排患者评估',size:'large',fields:[{fieldtype:'HTML',fieldname:'content'}],primary_action_label:'确认派工',primary_action:()=>this.submitAssignment(dialog)});
      dialog.$wrapper.addClass('aw-assignment-modal');const body=this.el('div','rehab-clinical aw-assignment');dialog.fields_dict.content.$wrapper[0].append(body);
      const patient=this.C.linkField('患者','Patient',this.task_data?.identity.name||this.patient_filter.get());const top=this.el('div','aw-assignment-patient');top.append(patient.wrap,this.button('读取量表与人员',()=>this.assignmentOptions(dialog)));body.append(top);
      dialog.aw={body,patient,notice:this.el('div'),fieldsBody:this.el('div'),dirty:false,loading:0};body.append(dialog.aw.notice,dialog.aw.fieldsBody);
      dialog.$wrapper.on('hide.bs.modal',e=>{if(dialog.aw.submitting&&!dialog.aw.closing){e.preventDefault();return;}if(dialog.aw.dirty&&!dialog.aw.closing){e.preventDefault();frappe.confirm('派工安排尚未提交，是否放弃本次安排？',()=>{dialog.aw.closing=true;dialog.hide();});}});
      await patient.ready;dialog.show();if(patient.get())await this.assignmentOptions(dialog);
    }
    async assignmentOptions(dialog){
      const a=dialog.aw,patient=a.patient.get();if(a.submitting)return;if(!patient){a.notice.replaceChildren(this.C.notice('请先选择患者。',true));return;}const token=++a.loading;
      a.notice.replaceChildren(this.C.notice('正在读取可用量表、就诊和人员…'));
      try{const data=await this.call('get_assignment_context',{patient});if(token!==a.loading)return;if(a.patient.get()!==patient){a.notice.replaceChildren(this.C.notice('患者已改变，请重新读取当前患者的量表与人员。'));return;}a.data=data;a.loadedPatient=patient;a.request=null;a.fieldsBody.replaceChildren();a.notice.replaceChildren();if(data.unavailable_templates?.length)a.notice.append(this.C.notice('以下量表的评分定义待核对，未列入可派工项：'+data.unavailable_templates.map(r=>r.name+'（'+r.reason+'）').join('；')));
        const choices=(rows,label)=>[{value:'',label},...rows.map(r=>({value:r.name,label:r.name}))],grid=this.el('div','aw-assignment-grid');
        a.fields={company:this.C.field('机构 *',{options:choices(data.companies,'选择机构')}),department:this.C.field('科室 *',{options:choices(data.departments,'选择科室')}),care_setting:this.C.field('就诊场景 *',{options:['Outpatient','Inpatient','Bedside'].map(value=>({value,label:this.C.label(value)})),value:'Outpatient'}),episode:this.C.field('就诊关联',{options:[]}),stage:this.C.field('评估阶段 *',{options:['Initial','Interim','Final'].map(value=>({value,label:this.C.label(value)})),value:'Initial'}),due_date:this.C.field('截止日期 *',{type:'date',value:this.queueData.date}),remarks:this.C.field('派工备注',{type:'textarea'})};
        for(const v of Object.values(a.fields)){grid.append(v.wrap);v.input.addEventListener('input',()=>{a.dirty=true;});}
        if(data.companies.length===1)a.fields.company.input.value=data.companies[0].name;if(data.departments.length===1)a.fields.department.input.value=data.departments[0].name;
        const fillEpisodes=()=>{const care=a.fields.care_setting.input.value,company=a.fields.company.input.value,prior=a.fields.episode.input.value;const rows=data.episodes.filter(e=>(!company||e.company===company)&&(care==='Outpatient'?e.kind==='Patient Encounter':e.kind==='Inpatient Record'));
          a.fields.episode.input.replaceChildren();const blank=this.el('option','',care==='Outpatient'?'未关联门诊接诊（患者级）':'请选择当前住院记录');blank.value='';a.fields.episode.input.append(blank);for(const e of rows){const o=this.el('option','',e.label);o.value=e.key;a.fields.episode.input.append(o);}if(rows.some(e=>e.key===prior))a.fields.episode.input.value=prior;
        };
        a.fields.company.input.addEventListener('change',fillEpisodes);a.fields.care_setting.input.addEventListener('change',fillEpisodes);
        a.fields.episode.input.addEventListener('change',()=>{const e=data.episodes.find(e=>e.key===a.fields.episode.input.value);if(e){a.fields.company.input.value=e.company;a.fields.department.input.value=e.department;}});
        const ip=data.episodes.find(e=>e.kind==='Inpatient Record');if(ip){a.fields.company.input.value=ip.company;a.fields.department.input.value=ip.department;a.fields.care_setting.input.value='Inpatient';}fillEpisodes();if(ip)a.fields.episode.input.value=ip.key;
        a.fieldsBody.append(this.el('h3','',data.patient_name),grid,this.el('h4','','选择量表并指定执行人'));a.rows=[];
        const filter=this.C.field('筛选可用量表',{placeholder:'输入量表名称'});a.fieldsBody.append(filter.wrap);
        const list=this.el('div','aw-assignment-templates');
        for(const template of data.templates){const row=this.el('section','aw-assignment-row'),label=this.el('label','aw-template-check'),check=this.el('input');check.type='checkbox';check.setAttribute('aria-label','选择 '+template.name);label.append(check,this.el('strong','',template.name));
          const help=this.el('p','aw-muted',template.score_algorithm==='sum-options-integer-v2'?`${template.parameter_count} 项 · 各项分值及选项按已审核评分规则分别确定`:`${template.parameter_count} 项 · 单项 ${template.scale_min}～${template.scale_max} 分`),options=this.el('div','aw-assignment-roles');
          const role=this.C.field('执行角色',{options:[{value:'Rehab Therapist',label:'康复治疗师'},{value:'Rehab Physician',label:'康复医师'},{value:'Rehab Nurse',label:'康复护士'}],value:'Rehab Therapist'}),person=this.C.field('执行人',{options:[]});
          const fill=()=>{const old=person.input.value;person.input.replaceChildren();const blank=this.el('option','','请选择执行人');blank.value='';person.input.append(blank);for(const p of data.assignees.filter(p=>p.role===role.input.value)){const o=this.el('option','',p.full_name||this.C.userName(p.name));o.value=p.name;person.input.append(o);}person.input.value=old;};fill();role.input.addEventListener('change',()=>{fill();a.dirty=true;});person.input.addEventListener('change',()=>{a.dirty=true;});check.addEventListener('change',()=>{options.hidden=!check.checked;a.dirty=true;});
          options.append(role.wrap,person.wrap);options.hidden=true;row.append(label,help,options);list.append(row);a.rows.push({template:template.name,check,role:role.input,person:person.input,row});}
        filter.input.addEventListener('input',()=>{const value=filter.input.value.trim().toLowerCase();for(const r of a.rows)r.row.hidden=!r.template.toLowerCase().includes(value);});a.fieldsBody.append(list);
        if(!data.templates.length)a.fieldsBody.append(this.C.notice('当前没有可用评分量表，请先配置有效的量表。'));a.dirty=false;
      }catch(e){if(token===a.loading)a.notice.replaceChildren(this.C.notice(this.C.errorMessage(e),true));}
    }
    async submitAssignment(dialog){
      const a=dialog.aw;if(a.submitting)return;
      try{if(a.patient.get()!==a.loadedPatient)throw Error('患者已改变，请重新读取该患者的量表和人员。');const f=a.fields;if(!f)throw Error('请先读取量表与人员。');
        const args={patient:a.patient.get(),company:f.company.input.value,department:f.department.input.value,care_setting:f.care_setting.input.value,stage:f.stage.input.value,due_date:f.due_date.input.value,remarks:f.remarks.input.value.trim(),assignments:a.rows.filter(r=>r.check.checked).map(r=>({template:r.template,role:r.role.value,assignee:r.person.value}))};
        if(!args.company||!args.department||!args.due_date)throw Error('请填写机构、科室和截止日期。');if(!args.assignments.length||args.assignments.length>30)throw Error('每次请选择1至30个量表。');if(args.assignments.some(r=>!r.assignee))throw Error('请为每个已选量表指定执行人。');
        const episode=a.data.episodes.find(e=>e.key===f.episode.input.value);if(episode){if(episode.company!==args.company)throw Error('就诊机构与所选机构不一致。');args[episode.kind==='Inpatient Record'?'inpatient_record':'patient_encounter']=episode.name;}
        if(args.care_setting!=='Outpatient'&&!args.inpatient_record)throw Error('请选择患者当前的住院记录。');
        const fingerprint=JSON.stringify(args);if(a.request?.fingerprint!==fingerprint)a.request={fingerprint,id:crypto.randomUUID()};args.request_id=a.request.id;a.submitting=true;dialog.get_primary_btn().prop('disabled',true);a.controls=[...a.body.querySelectorAll('button,input,textarea,select')].map(e=>[e,e.disabled]);for(const[e]of a.controls)e.disabled=true;a.notice.replaceChildren(this.C.notice('正在创建评估任务…'));
        const result=await this.call('assign',args);a.dirty=false;a.closing=true;dialog.hide();frappe.show_alert({message:`已安排 ${result.tasks.length} 项评估${result.reused?'（恢复上次结果）':''}`,indicator:'green'});
        this.scope='visible';this.scopeControl.input.value=this.scope;this.view='pending';this.viewControl.input.value=this.view;this.selected_task='';this.task_data=null;++this.taskRequest;this.root.classList.remove('aw-mobile-detail');this.markSection('tasks');this.empty();this.searchControl.input.value='';this.stageControl.input.value='';await this.patient_filter.control.set_value(args.patient);await this.companyControl.control.set_value('');await this.departmentControl.control.set_value('');this.page_number=1;this.expandedPatient=args.patient;await this.loadQueue();
      }catch(e){a.notice.replaceChildren(this.C.notice(this.C.errorMessage(e),true));}finally{a.submitting=false;for(const[e,disabled]of a.controls||[])e.disabled=disabled;a.controls=[];dialog.get_primary_btn().prop('disabled',false);}
    }
  }
  window.RehabAssessmentWorkbench=AssessmentWorkbench;
})();

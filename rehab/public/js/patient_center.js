/* The active identity stays attached to every read and action. */
(() => {
 if(window.RehabPatients)return;
 const TABS=[['overview','诊疗总览'],['profile','患者基本信息'],['episodes','就诊与疗程记录'],['risk','诊断与风险信息'],['assessments','评估报告'],['orders','医嘱与治疗记录'],['cases','康复文书与签名'],['documents','随访与家庭训练记录'],['identity','身份与编号'],['timeline','诊疗时间线'],['treatment','治疗'],['nursing','护理'],['financial','费用与签名']];
 const SECTIONS={orders:['orders','plans','treatments','sessions'],assessments:['assessments','native_assessments'],treatment:['treatments','sessions','courses'],nursing:['nursing','native_nursing','clinical_records'],documents:['followups','notes']};
 const TITLES={orders:'康复医嘱',assessments:'康复评估',treatments:'治疗任务',nursing:'护理任务',followups:'康复随访'};
 class RehabPatients {
  constructor(wrapper){
   this.C=window.rehab_clinical;this.wrapper=wrapper;this.page=frappe.ui.make_app_page({parent:wrapper,title:'康复患者档案',single_column:true});
   this.root=this.C.el('div','rehab-clinical pc-center');this.page.body.append(this.root);this.page_number=1;this.list_request=0;this.detail_request=0;this.tab_request=0;this.selected_patient='';this.encounter='current';this.tab='overview';this.section_pages={};this.view='current';this.area='';this.care_setting='';
   this.page.set_secondary_action('刷新',()=>this.refresh(),'refresh');this.build();
   this.admissionDirty=false;this.admissionTimer=null;frappe.realtime?.on('rehab_admission_changed',()=>this.queueAdmissionRefresh(true));document.addEventListener('visibilitychange',()=>{if(!document.hidden&&this.admissionDirty)this.queueAdmissionRefresh(false);});
   setInterval(()=>{if(!document.hidden&&frappe.get_route().includes('rehab-patients'))this.queueAdmissionRefresh(false);},60000);
  }
  el(...args){return this.C.el(...args);}
  button(text,handler,primary=false){return this.C.button(text,handler,primary);}
  queueAdmissionRefresh(notify){this.admissionDirty=true;clearTimeout(this.admissionTimer);this.admissionTimer=setTimeout(()=>{if(document.hidden||!frappe.get_route().includes('rehab-patients'))return;this.admissionDirty=false;this.loadList();if(notify&&this.selected_patient&&!this.identity.querySelector('.pc-admission-refresh')){const b=this.button('住院状态已更新，刷新详情',()=>this.selectPatient(this.selected_patient));b.classList.add('pc-admission-refresh','pc-tag','pc-tag-amber');this.identity.querySelector('.pc-name-line')?.append(b);}},500);}
  build(){
   const C=this.C;this.root.dataset.hasPatient='false';this.root.dataset.queueView='false';
   const layout=this.el('div','pc-layout');this.queue=this.el('aside','pc-queue');this.queue.setAttribute('aria-label','患者队列');
   const head=this.el('div','pc-queue-head'),title=this.el('div','pc-queue-title');this.total=this.el('span','pc-count','—');title.append(this.el('h2','','患者队列'),this.total);head.append(title);
   const switches=this.el('div','pc-queue-switch');this.view_buttons={};for(const [value,label]of [['current','当前在治'],['mine','我的患者'],['all','全部患者']]){const b=this.button(label,()=>{this.view=value;if(value==='all')this.care_setting='';this.focus.input.value='';this.page_number=1;this.loadList();});b.dataset.view=value;switches.append(b);this.view_buttons[value]=b;}head.append(switches);
   const careTabs=this.el('div','pc-care-tabs');careTabs.setAttribute('role','group');careTabs.setAttribute('aria-label','在治患者就诊类型');this.careButtons={};for(const [value,label]of [['','全部'],['Inpatient','住院患者'],['Outpatient','门诊患者'],['Bedside','床旁康复患者']]){const b=this.button(label,()=>{this.care_setting=value;if(!['current','mine','today','assessment'].includes(this.view)){this.view='current';this.focus.input.value='';}this.page_number=1;this.loadList();});b.dataset.care=value;careTabs.append(b);this.careButtons[value]=b;}head.append(careTabs);
   const form=this.el('form','pc-search');this.search=C.field('患者姓名或编号',{placeholder:'姓名 / 拼音 / 患者编号'});this.search.input.setAttribute('autocomplete','off');this.search.input.addEventListener('keydown',e=>{if(e.key==='Escape'){this.search.input.value='';this.page_number=1;this.loadList();}});
   const bar=this.el('div','pc-search-line');this.query_button=this.button('查询',()=>this.searchPatients(),true);bar.append(this.search.wrap,this.query_button);form.append(bar);
   const filters=this.el('div','pc-queue-filters');this.focus=C.field('患者队列筛选',{options:[{value:'',label:'当前在治'},{value:'today',label:'今日治疗'},{value:'discharge_pending',label:'出院待处理'},{value:'history',label:'历史患者（已出院）'},{value:'assessment',label:'待评估'},{value:'inpatient',label:'在院患者'},{value:'followup',label:'出院随访'},{value:'paused',label:'治疗暂停中'},{value:'ended',label:'康复过程已结束'}]});
   this.focus.input.addEventListener('change',()=>{this.view=this.focus.input.value||'current';if(!['current','mine','today','assessment'].includes(this.view))this.care_setting='';this.page_number=1;this.loadList();});
   const advanced=this.button('筛选',()=>{this.advanced.hidden=!this.advanced.hidden;advanced.setAttribute('aria-expanded',String(!this.advanced.hidden));});advanced.setAttribute('aria-expanded','false');filters.append(this.focus.wrap,advanced);form.append(filters);
   this.advanced=this.el('div','pc-advanced');this.advanced.hidden=true;this.company=C.linkField('机构','Company');this.department=C.linkField('科室','Medical Department');this.dischargedFrom=C.field('出院日期起（历史患者）',{type:'date'});this.dischargedTo=C.field('出院日期止（历史患者）',{type:'date'});this.endedFrom=C.field('结束日期起',{type:'date'});this.endedTo=C.field('结束日期止',{type:'date'});this.endedReason=C.field('结束原因包含');this.endedTherapist=C.linkField('结束患者治疗师','User');this.therapist=C.linkField('在治治疗师（任务或医嘱）','User');this.therapyType=C.linkField('在治治疗项目','Therapy Type');this.sort=C.field('患者排序',{value:'name',options:[{value:'name',label:'患者姓名'},{value:'bed',label:'科室与当前床号（未记录排后）'},{value:'department_entered',label:'实际入科时间（未登记排后）'},{value:'admitted_at',label:'实际入院时间（未记录排后）'}]});this.advanced.append(this.company.wrap,this.department.wrap,this.dischargedFrom.wrap,this.dischargedTo.wrap,this.endedFrom.wrap,this.endedTo.wrap,this.endedReason.wrap,this.endedTherapist.wrap,this.therapist.wrap,this.therapyType.wrap,this.sort.wrap,this.button('重置筛选',()=>{this.search.input.value='';this.focus.input.value='';this.view='current';this.care_setting='';this.sort.input.value='name';this.company.control.set_value('');this.department.control.set_value('');this.dischargedFrom.input.value='';this.dischargedTo.input.value='';this.endedFrom.input.value='';this.endedTo.input.value='';this.endedReason.input.value='';this.endedTherapist.control.set_value('');this.therapist.control.set_value('');this.therapyType.control.set_value('');this.searchPatients();}));form.append(this.advanced);
   form.addEventListener('submit',e=>{e.preventDefault();this.searchPatients();});head.append(form);this.list_notice=this.el('div','pc-list-notice');head.append(this.list_notice);
   this.list=this.el('div','pc-patient-list');this.list.setAttribute('aria-label','患者列表');this.pager=this.el('div','pc-pager');this.queue.append(head,this.list,this.pager);
   this.workspace=this.el('section','pc-workspace');this.workspace.setAttribute('aria-label','当前患者诊疗工作区');this.identity=this.el('div','pc-identity');this.tabs=this.el('div','pc-tabs');this.tabs.setAttribute('role','tablist');this.tabs.setAttribute('aria-label','患者业务板块');this.content=this.el('div','pc-content');this.content.id='pc-patient-panel';this.content.setAttribute('role','tabpanel');this.content.setAttribute('tabindex','0');
   this.workspace.append(this.identity,this.tabs,this.content);layout.append(this.queue,this.workspace);this.root.append(layout);this.empty();
  }
  async show(){
   const route=frappe.get_route(),modes=['section-active','section-courses','section-discharged'],area=modes.includes(route[1])?route[1]:'';
   const changed=area!==this.area;if(changed){this.area=area;this.care_setting='';this.page_number=1;this.view=area==='section-discharged'?'history':'current';this.focus.input.value=this.view==='history'?'history':'';this.tab=area==='section-courses'?'episodes':'overview';}
   const patient=(area?route[2]:route[1])||frappe.route_options?.patient||this.selected_patient;
   if(frappe.route_options?.patient)delete frappe.route_options.patient;
   if(frappe.route_options?.rehab_list_patient===patient){this.pending_history_encounter=frappe.route_options.rehab_list_encounter||'all';this.pending_list_episode=frappe.route_options.rehab_list_episode||null;delete frappe.route_options.rehab_list_patient;delete frappe.route_options.rehab_list_encounter;delete frappe.route_options.rehab_list_episode;}
   const requestedTab=frappe.route_options?.rehab_patient_tab;if(TABS.some(t=>t[0]===requestedTab)){this.tab=requestedTab;}if(requestedTab)delete frappe.route_options.rehab_patient_tab;
   const routeTab=area?route[3]:route[2],tab=TABS.some(t=>t[0]===routeTab)?routeTab:this.tab;
   if(this.local_tab_change&&patient===this.selected_patient&&this.data){this.local_tab_change=false;this.tab=tab;this.renderTabs();await this.renderTab();return;}
   this.local_tab_change=false;this.loadList();
   if(patient){if(patient!==this.selected_patient)this.encounter='current';this.tab=tab;await this.selectPatient(patient);}else this.empty();
  }
  async refresh(){await this.loadList();if(this.selected_patient)await this.selectPatient(this.selected_patient);}
  searchPatients(){this.page_number=1;this.reveal_selection=true;this.loadList();}
  empty(){this.identity.replaceChildren();this.tabs.replaceChildren();this.content.replaceChildren();const box=this.el('div','pc-empty');box.append(this.el('div','pc-empty-symbol','＋'),this.el('h2','','选择患者，开始今日诊疗'),this.el('p','','从患者队列中选择一位患者，核对身份后查看待办与诊疗记录。'));this.content.append(box);this.root.dataset.hasPatient='false';}
  async loadList(){
   const request=++this.list_request,C=this.C,scroll=this.list.scrollTop;this.query_button.disabled=true;this.list_notice.replaceChildren(this.el('span','','正在读取患者…'));
   for(const [value,b]of Object.entries(this.view_buttons))b.setAttribute('aria-pressed',String(this.view===value));for(const [value,b]of Object.entries(this.careButtons))b.setAttribute('aria-pressed',String(this.care_setting===value));
   try{
    const data=await C.api('rehab.patient_center_api.get_queue',{search:this.search.input.value.trim(),view:this.view,company:this.company.get(),department:this.department.get(),page:this.page_number,ended_from:this.endedFrom.input.value,ended_to:this.endedTo.input.value,ended_reason:this.endedReason.input.value.trim(),ended_therapist:this.endedTherapist.get(),discharged_from:this.dischargedFrom.input.value,discharged_to:this.dischargedTo.input.value,care_setting:this.care_setting,sort_by:this.sort.input.value,therapist:['current','mine','today','assessment','discharge_pending'].includes(this.view)?this.therapist.get():'',therapy_type:['current','mine','today','assessment','discharge_pending'].includes(this.view)?this.therapyType.get():''});if(request!==this.list_request)return;
    this.total.textContent=data.total;this.list.replaceChildren();this.list_notice.replaceChildren();
    for(const p of data.patients){
     const row=this.button('',()=>{this.root.dataset.queueView='false';this.pending_history_encounter=p.history_encounter?.key||p.care_encounter||(p.care_needs_selection?'all':null);if(p.name===this.selected_patient){this.selectPatient(p.name);}else this.routePatient(p.name,this.tab);});row.className='pc-patient-row';row.dataset.patient=p.name;row.setAttribute('aria-pressed',String(p.name===this.selected_patient));
     const avatar=this.el('span','pc-avatar',this.initial(p.patient_name)),body=this.el('div','pc-patient-copy');body.append(this.el('strong','pc-patient-name',p.patient_name));
     body.append(this.el('div','pc-patient-meta',[this.sex(p.sex),p.age!=null?`${p.age}岁`:null,this.view==='history'?(p.history_encounter?.discharged_at?'出院 '+p.history_encounter.discharged_at.slice(0,10):null):(p.admission?.bed||p.admission?.department)].filter(Boolean).join(' · ')||'基本资料未完善'));
     const badges=this.el('div','pc-patient-badges');if(this.view==='discharge_pending')badges.append(this.tag('已出院待处理'));else if(this.view==='history')badges.append(this.tag('历史住院 · 已出院','teal'));else if(p.encounter_unverified)badges.append(this.tag('就诊状态待核对'));if(p.care_needs_selection)badges.append(this.tag('请选择本次就诊'));for(const [key,label]of [['assessment','待评估'],['review','待确认'],['signature','待签章'],['therapy','今日治疗'],['nursing','待护理核对']])if(this.view!=='history'&&p.tasks[key]>0){badges.append(this.tag(`${label} ${p.tasks[key]}`,key==='therapy'?'teal':'amber'));if(badges.children.length>=2)break;}
     if(!badges.children.length)badges.append(this.el('span','pc-patient-meta',Object.values(p.tasks).some(n=>n===null)?'部分业务未获授权':'暂无可见待办'));
     body.append(badges,this.el('span','pc-patient-id',p.name));row.append(avatar,body,this.el('span','pc-chevron','›'));this.list.append(row);
    }
    if(!data.patients.length)this.list.append(C.notice(this.view==='mine'?'没有与当前账号存在负责或分派关系的可见患者。':'当前筛选条件下没有可见患者。'));
    const prev=this.button('上一页',()=>{this.page_number--;this.loadList();}),next=this.button('下一页',()=>{this.page_number++;this.loadList();});prev.disabled=data.page<=1;next.disabled=!data.has_more;
    this.pager.replaceChildren(this.el('span','',`共 ${data.total} 位 · 第 ${data.page} 页`),prev,next);this.list.scrollTop=scroll;if(this.reveal_selection){this.list.querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest'});this.reveal_selection=false;}
   }catch(e){if(request===this.list_request){this.list_notice.replaceChildren(C.notice(C.errorMessage(e),true));this.list.replaceChildren();this.pager.replaceChildren();}}
   finally{if(request===this.list_request)this.query_button.disabled=false;}
  }
  routePatient(patient,tab){frappe.set_route('rehab-patients',...(this.area?[this.area,patient,tab]:[patient,tab]));}
  initial(name){return String(name||'患').replace(/【演示】|（虚构）|\d+/g,'').trim().slice(-2);}
  sex(value){return ({Male:'男',Female:'女',Other:'其他'})[value]||value||'';}
  async selectPatient(patient){
   const request=++this.detail_request;this.tab_request++;if(patient!==this.selected_patient){this.encounter='current';this.section_pages={};this.episode_name=null;}
   if(this.pending_history_encounter){this.encounter=this.pending_history_encounter;this.episode_name=null;this.section_pages={};this.pending_history_encounter=null;}if(this.pending_list_episode){this.episode_name=this.pending_list_episode;this.pending_list_episode=null;}this.selected_patient=patient;this.root.dataset.hasPatient='true';this.identity.replaceChildren(this.el('div','pc-loading','正在核对患者身份…'));this.tabs.replaceChildren();this.content.replaceChildren(this.C.notice('正在读取患者诊疗资料…'));this.data=null;
   for(const row of this.list.querySelectorAll('[data-patient]'))row.setAttribute('aria-pressed',String(row.dataset.patient===patient));
   try{const data=await this.C.api('rehab.patient_center_api.get_workspace',{patient,encounter:this.encounter,episode:this.episode_name||null});if(request!==this.detail_request)return;if(data.patient.name!==this.selected_patient)throw Error('患者资料不一致，请刷新重试。');this.data=data;this.encounter=data.encounter_key;this.renderIdentity();this.renderTabs();this.loadHoldBadge(request);this.loadMPIBadge(request);await this.renderTab();}
   catch(e){if(request===this.detail_request){this.identity.replaceChildren();this.content.replaceChildren(this.C.notice(this.C.errorMessage(e),true));}}
  }
  async loadMPIBadge(request){
   try{const d=await this.C.api('rehab.patient_mpi_api.get_link_status',{patient:this.selected_patient});if(request!==this.detail_request||!d.is_alias)return;const b=this.button('原患者编号已关联主档案 · 查看',()=>{this.pending_history_encounter=null;this.episode_name=null;frappe.set_route('rehab-patients',d.primary_patient,'overview');});b.classList.add('pc-tag','pc-tag-amber');this.identity.querySelector('.pc-name-line')?.append(b);}catch(_){/* Identity controls remain available in the identity tab. */}
  }
  async loadHoldBadge(request){
   if(!this.data?.encounter)return;
   try{const d=await this.C.api('rehab.treatment_hold_api.list_holds',{patient:this.selected_patient,encounter_key:this.encounter});
    if(request!==this.detail_request)return;const n=d.rows.filter(r=>r.status==='Active').length;if(!n)return;
    const button=this.button(`治疗暂停 ${n}`,()=>this.setTab('episodes'));button.classList.add('pc-tag','pc-tag-amber');button.title='查看当前账号可见的治疗暂停记录';this.identity.querySelector('.pc-name-line')?.append(button);
   }catch(e){if(request===this.detail_request){const note=this.el('span','pc-tag pc-tag-amber','暂停状态待核对');note.title=this.C.errorMessage(e);this.identity.querySelector('.pc-name-line')?.append(note);}}
  }
  renderIdentity(){
   const C=this.C,d=this.data,p=d.patient,e=d.encounter;this.identity.replaceChildren();
   const back=this.button('‹ 返回患者队列',()=>{this.root.dataset.queueView='true';});back.classList.add('pc-mobile-back');this.identity.append(back);
   const upper=this.el('div','pc-identity-upper'),name=this.el('div','pc-identity-name'),title=this.el('div','pc-name-line');title.append(this.el('h2','',p.patient_name),this.el('span','pc-demographics',[this.sex(p.sex),p.age!=null?`${p.age}岁`:null].filter(Boolean).join(' · ')));
   if(e?.status)title.append(this.tag(e.status==='Discharged'?'历史住院 · 已出院':({Admitted:'在院','Discharge Scheduled':'待出院','Admission Scheduled':'待入院'})[e.status]||e.status,'teal'));name.append(title);
   const ids=this.el('div','pc-identity-ids');ids.append(this.el('span','',`患者编号 ${p.name}`),this.el('span','',e?`${e.kind==='Inpatient Record'?'系统住院记录':'门诊接诊'} ${e.name}`:'当前范围：患者全部记录'));name.append(ids);upper.append(name);
   const actions=this.el('div','pc-identity-actions');
   if(this.view==='discharge_pending')actions.append(this.button('出院待处理任务',()=>this.schedule()));if(e?.kind==='Inpatient Record'&&e.status==='Discharged')actions.append(this.button('制定随访计划',()=>this.newFollowup()));
   if(d.capabilities.can_create_order)actions.append(this.button('＋ 新建医嘱',()=>this.newOrder(),true));
   if(d.capabilities.can_assign_assessment)actions.append(this.button('分派评估',()=>this.assess(null,true)));
   if(!d.capabilities.can_create_order&&!d.capabilities.can_assign_assessment)actions.append(this.button('评估工作台',()=>this.assess()),this.button('治疗排程',()=>this.schedule()));
   const more=this.el('details','pc-more'),summary=this.el('summary','','更多');summary.setAttribute('aria-label','更多患者操作');more.append(summary);const menu=this.el('div','pc-more-menu');menu.append(this.button('知情同意与签署',()=>{frappe.route_options={patient:this.selected_patient};frappe.set_route('rehab-consents');}),this.button('基本资料',()=>this.setTab('profile')),this.button('治疗排程',()=>this.schedule()),this.button('康复随访',()=>this.followup()));more.append(menu);actions.append(more);upper.append(actions);this.identity.append(upper);
   const context=this.el('div','pc-context-line');if(e){context.append(this.el('span','',e.department||'科室未记录'));if(e.starts_at)context.append(this.el('span','',`入院 ${this.datetime(e.starts_at)}`));if(e.ends_at)context.append(this.el('span','',`出院 ${this.datetime(e.ends_at)}`));const bed=e.bed;if(bed)context.append(this.el('span','',bed.state==='current'?bed.bed_name:bed.state==='closed'?'历史住院，不展示当前床位':bed.message));if(e.practitioner_name)context.append(this.el('span','',`主管医师 ${e.practitioner_name}`));if(e.kind==='Patient Encounter')context.append(this.el('span','pc-context-warning','未关联就诊的历史医嘱请在全部就诊中核对。'));}
   if(this.view==='discharge_pending')context.append(this.el('span','pc-context-warning','请核对本次住院的医嘱、治疗任务、评估、护理及未完成记录。'));
   if(d.episode){context.append(this.tag('当前康复过程：'+d.episode.title,'teal'),this.button('退出过程筛选',()=>{this.episode_name=null;this.section_pages={};this.selectPatient(this.selected_patient);}));}
   const encounters=C.field('就诊范围',{value:d.encounter_key,options:[{value:'all',label:'全部就诊'},...d.encounters.map(r=>({value:r.key,label:(r.starts_at?r.starts_at.slice(0,10)+' · ':'')+r.label}))]});encounters.input.addEventListener('change',()=>{this.encounter=encounters.input.value;this.section_pages={};this.episode_name=null;this.selectPatient(this.selected_patient);});context.append(encounters.wrap);const extra=this.el('div','pc-identity-extra');extra.id='pc-identity-extra';extra.append(context);this.identity.dataset.expanded='false';const expand=this.button('就诊与风险信息 ▾',()=>{const on=this.identity.dataset.expanded!=='true';this.identity.dataset.expanded=String(on);expand.setAttribute('aria-expanded',String(on));});expand.classList.add('pc-mobile-info');expand.setAttribute('aria-controls','pc-identity-extra');expand.setAttribute('aria-expanded','false');this.identity.append(expand,extra);
   const safety=this.el('div','pc-safety');safety.append(this.el('span','',`△ 过敏记录：${d.allergy.state==='recorded'?'已记录，请核对档案':'待核实'}`),this.el('span','','△ 风险信息：以当前医嘱核对为准'));extra.append(safety);this.identity.append(this.el('div','pc-mobile-risk',d.allergy.state==='recorded'?'△ 已有过敏记录，请核对':'△ 过敏与风险资料待核实'));
  }
  newOrder(){const p=this.data.patient,e=this.data.encounter,v={patient:p.name};if(e){v.company=e.company;v.clinical_department=e.department;v.care_setting=e.kind==='Inpatient Record'?'Inpatient':'Outpatient';if(e.kind==='Inpatient Record')v.inpatient_record=e.name;else v.patient_encounter=e.name;}if(this.episode_name)frappe.show_alert({message:'保存医嘱后，请返回康复诊疗过程关联此记录。',indicator:'orange'});frappe.new_doc('Rehab Order',v);}
  assess(task=null,assign=false){if(assign&&this.episode_name)frappe.show_alert({message:'分派评估后，请返回康复诊疗过程关联任务。',indicator:'orange'});frappe.route_options={patient:this.selected_patient,...(task?{task}:{}),...(assign?{assign_assessment:1}:{})};frappe.set_route('rehab-assessments');}
  schedule(){frappe.route_options={patient:this.selected_patient,...(this.view==='discharge_pending'?{discharge_view:'discharged'}:{})};frappe.set_route('rehab-schedule');}
  newFollowup(){const e=this.data?.encounter;if(!e||e.kind!=='Inpatient Record'||e.status!=='Discharged')return;frappe.route_options={patient:this.selected_patient};frappe.set_route('rehab-followups','new',e.name);}
  followup(name){frappe.route_options={patient:this.selected_patient};frappe.set_route('rehab-followups',...(name?['plan',name]:[]));}
  tag(text,tone='amber'){return this.el('span','pc-tag pc-tag-'+tone,text);}
  status(key,value){if(value==='Completed')return ['assessments','clinical_records'].includes(key)?'已归档':'已完成';return ({Scheduled:'已排程',Accepted:'已接单',Verified:'已核对，待执行',Mismatch:'核对不符',Submitted:'已归档','Not Completed':'未完成',Active:'进行中',Closed:'已闭环','Not Started':'未开始','In Progress':'进行中'})[value]||this.C.label(value);}
  setTab(value){this.tab=value;if(this.selected_patient){this.local_tab_change=true;this.routePatient(this.selected_patient,value);}else{this.renderTabs();this.renderTab();}}
  renderTabs(){this.tabs.replaceChildren();for(const [value,label]of TABS){const b=this.button(label,()=>this.setTab(value));b.id='pc-tab-'+value;b.setAttribute('role','tab');b.setAttribute('aria-controls','pc-patient-panel');b.setAttribute('aria-selected',String(this.tab===value));b.tabIndex=this.tab===value?0:-1;b.addEventListener('keydown',event=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;event.preventDefault();const index=TABS.findIndex(t=>t[0]===this.tab),next=event.key==='Home'?0:event.key==='End'?TABS.length-1:(index+(event.key==='ArrowRight'?1:TABS.length-1))%TABS.length;this.setTab(TABS[next][0]);setTimeout(()=>this.tabs.querySelector('[aria-selected=true]')?.focus(),50);});this.tabs.append(b);}this.content.setAttribute('aria-labelledby','pc-tab-'+this.tab);}
  async renderTab(){
   if(!this.data)return;const seq=++this.tab_request,patient=this.selected_patient,encounter=this.encounter;this.content.scrollTop=0;
   if(this.tab==='overview'){this.overview();return;}
   if(this.tab==='profile'){await this.profile(seq,patient);return;}
   if(this.tab==='risk'){await new window.RehabPatientRisk(this).render();return;}
   if(this.tab==='identity'){await new window.RehabPatientMPI(this).render();return;}
   if(this.tab==='episodes'){this.episodeView=new window.RehabPatientEpisodes(this);await this.episodeView.render();return;}
   if(this.tab==='timeline'){await this.timeline(seq,patient,encounter);return;}
   if(this.tab==='financial'){await this.historyFinancial(seq,patient,encounter);return;}
   if(this.tab==='cases'){this.caseNotes=new window.RehabCaseNotes(this);await this.caseNotes.render();if(seq===this.tab_request)await this.documentSignatures(seq,patient,encounter);return;}
   const C=this.C,sections=SECTIONS[this.tab];this.content.replaceChildren(C.notice('正在读取业务记录…'));
   try{const results=await Promise.all(sections.map(section=>C.api('rehab.patient_center_api.get_records',{patient,encounter,episode:this.episode_name||null,section,page:this.section_pages[section]||1})));if(seq!==this.tab_request||patient!==this.selected_patient||encounter!==this.encounter)return;this.content.replaceChildren();if(this.tab==='assessments'){const tools=this.card('评估报告','查看已归档评估与报告，按当前就诊范围核对');tools.body.append(this.button('打开评估工作台',()=>this.assess()));this.content.append(tools.root);}for(let i=0;i<sections.length;i++)this.renderRecords(sections[i],results[i]);if(this.tab==='documents')await new window.RehabHomeTraining(this).render();}
   catch(e){if(seq===this.tab_request)this.content.replaceChildren(C.notice(C.errorMessage(e),true));}
  }
  async profile(seq,patient){
   const C=this.C;this.content.replaceChildren(C.notice('正在读取患者资料…'));
   try{
    const data=await C.api('rehab.patient_center_api.get_profile',{patient});
    if(seq!==this.tab_request||patient!==this.selected_patient)return;
    this.content.replaceChildren();
    const sections=[['identity','身份信息',{patient_name:'姓名',sex:'性别',dob:'出生日期',blood_group:'血型',status:'档案状态'}],['contact','联系方式',{mobile:'手机',phone:'电话',email:'电子邮箱'}],['clinical','病史与过敏信息',{allergies:'过敏记录',medical_history:'既往病史',surgical_history:'手术史',medication:'用药记录'}]];
    for(const [key,title,labels] of sections){
     const box=this.card(title,'患者档案 · 按权限显示');const values=data.groups[key]||{};
     const pairs=Object.entries(labels).filter(([field])=>Object.hasOwn(values,field)).map(([field,label])=>[label,field==='sex'?this.sex(values[field]):(values[field]||'未记录')]);
     if(pairs.length)box.body.append(C.pairs(pairs));else box.body.append(this.el('p','pc-muted','当前账号无可查看的资料。'));
     if(key==='clinical')box.body.append(this.el('p','pc-scope-note','请结合当前医嘱与实际情况核对；未记录不代表没有相关风险。'));
     this.content.append(box.root);
    }
    const source=this.card('资料维护','患者档案');source.body.append(this.el('p','pc-muted','资料来自当前患者档案；请按医院流程核对和维护。'));
    if(data.can_edit)source.body.append(this.button('编辑患者资料',()=>C.open('Patient',patient)));
    this.content.append(source.root);
   }catch(e){if(seq===this.tab_request&&patient===this.selected_patient)this.content.replaceChildren(C.notice(C.errorMessage(e),true));}
  }
  async timeline(seq,patient,encounter){
   const C=this.C;this.content.replaceChildren(C.notice('正在读取诊疗事件…'));
   try{
    const data=await C.api('rehab.patient_center_api.get_timeline',{patient,encounter,episode:this.episode_name||null,page:this.section_pages.timeline||1});
    if(seq!==this.tab_request||patient!==this.selected_patient||encounter!==this.encounter)return;
    this.content.replaceChildren();const card=this.card('诊疗时间线',data.scope);
    card.body.append(this.el('p','pc-scope-note','显示有权限查看的医嘱、评估、治疗、护理、随访、病例沟通和小结事件。'));
    if(data.unavailable.length)card.body.append(C.notice('部分事件因来源或字段权限不可见。'));
    const actions={Submitted:'提交',Accepted:'临床确认',Rejected:'退回',Cancelled:'撤销',Created:'创建',Scheduled:'排程',Verified:'核对',Completed:'完成',AssessmentSubmitted:'评估归档',Assigned:'分派',DraftCreated:'创建草稿',DraftEdited:'修改草稿',Archived:'系统内归档',Posted:'发布沟通',PrintPrepared:'准备打印',ExportPrepared:'准备导出',Opened:'建立过程',Closed:'结束过程',SourceLinked:'关联来源',SourceReviewRequested:'登记待复核来源',SourceReviewed:'独立复核通过',SourceRejected:'退回来源',SourceWithdrawn:'撤销关联'};
    for(const r of data.rows){const item=this.el('article','pc-record'),top=this.el('div','pc-record-top');
     top.append(this.button(`${r.title} · ${actions[r.action]||'流程更新'}`,()=>r.kind==='cases'?this.setTab('cases'):r.kind==='episodes'?this.setTab('episodes'):this.openRecord(r.kind,r)));
     item.append(top,this.el('div','pc-record-meta',[this.datetime(r.at),C.userName(r.actor,'未记录操作人'),r.scope==='episode'?'本次康复过程':r.scope==='patient'?'患者级记录':'已关联就诊'].join(' · ')));card.body.append(item);}
    if(!data.rows.length)card.body.append(this.el('p','pc-no-tasks','当前范围没有可见的诊疗事件。'));
    const nav=this.el('div','pc-record-pager'),prev=this.button('上一页',()=>{this.section_pages.timeline=data.page-1;this.renderTab();}),next=this.button('下一页',()=>{this.section_pages.timeline=data.page+1;this.renderTab();});
    prev.disabled=data.page<=1;next.disabled=!data.has_more;nav.append(this.el('span','',`第 ${data.page} 页`),prev,next);card.body.append(nav);this.content.append(card.root);
   }catch(e){if(seq===this.tab_request&&patient===this.selected_patient&&encounter===this.encounter)this.content.replaceChildren(C.notice(C.errorMessage(e),true));}
  }
  card(title,subtitle){const root=this.el('section','pc-card'),head=this.el('div','pc-card-head');head.append(this.el('h3','',title));if(subtitle)head.append(this.el('span','pc-card-subtitle',subtitle));const body=this.el('div','pc-card-body');root.append(head,body);return{root,head,body};}
  overview(){
   const d=this.data,m=d.metrics;this.content.replaceChildren();const metrics=this.el('div','pc-metrics');
   const selectedScope=d.episode?'本次康复过程':d.encounter?'所选就诊已关联':'患者全部记录';
   for(const [title,value,scope,tab]of [['待评估',m.assessment,selectedScope,'assessments'],['待确认医嘱',m.review,selectedScope,'orders'],['今日治疗',m.therapy===null?null:`${m.therapy_completed??'—'} / ${m.therapy}`,d.date+' · '+selectedScope,'treatment'],['待护理核对',m.nursing,selectedScope,'nursing']]){const b=this.button('',()=>this.setTab(tab));b.className='pc-metric';b.append(this.el('span','pc-metric-label',title),this.el('strong','pc-metric-value',value===null?'—':value),this.el('span','pc-metric-scope',value===null?'未获授权':scope));metrics.append(b);}this.content.append(metrics);
   const work=this.card('今日待办',d.date+' · '+d.timezone);this.todoTable(work.body,d.todo);if(d.todo_truncated)work.body.append(this.C.notice('仅显示前100项待办，请进入对应业务板块查看完整记录。'));work.body.append(this.el('p','pc-scope-note',d.episode?'仅显示已明确关联且当前可读的过程来源及其治疗、护理任务。':d.encounter?'评估仅显示明确关联本次就诊的记录；其他业务以各条范围标记为准。未关联的历史评估可在全部就诊中查看。':'当前展示患者级记录；选择就诊可收窄已有明确关联的业务。'));this.content.append(work.root);
   if(d.episode){const care=this.card('康复目标与进展','本过程已关联的可读归档记录'),a=d.latest_assessment,s=d.care_summary;
    care.body.append(this.C.pairs([['最近评估结论',a?.conclusion||'当前无可见记录'],['康复目标',s?.goals||'当前无可见归档小结'],['阶段结果',s?.outcome||'当前无可见归档小结']]));
    care.body.append(this.el('p','pc-scope-note',s?`小结来源：${s.title} · ${this.datetime(s.at)}；评估与小结请打开原始记录核对。`:'评估与小结请打开原始记录核对。'));
    const actions=this.el('div','pc-case-actions');if(a)actions.append(this.button('查看评估',()=>this.assess(a.name)));if(s)actions.append(this.button('查看康复小结',()=>this.setTab('cases')));care.body.append(actions);this.content.append(care.root);}
   const bottom=this.el('div','pc-overview-bottom'),summary=this.card('康复资料概况','按已获授权的实际记录展示'),a=d.latest_assessment;
   summary.body.append(this.C.pairs([['就诊范围',d.encounter?d.encounter.label:'患者全部记录'],[d.episode?'过程内最近评估':'最近患者评估',a?(a.template_name_snapshot||a.assessment_template):'暂无可见归档评估'],['评估结果',a?`${a.total_score} 分 · ${this.C.label(a.stage)}`:'—'],['归档时间',a?this.datetime(a.submitted_at):'—']]));summary.body.append(this.el('p','pc-scope-note',d.episode?'最近评估仅来自本过程的有效关联。康复问题和目标请以评估结论及临床文书为准。':'最近评估为患者级记录，不能自动视为本次就诊评估。康复问题和目标请以评估结论及临床文书为准。'));
   const recent=this.card('近期动态','按业务更新时间排序');for(const r of d.recent){const item=this.el('div','pc-timeline-row');item.append(this.el('span','pc-timeline-dot'),this.el('div','pc-timeline-copy',this.datetime(r.at)+(r.scope==='patient'?' · 患者级':'')),this.button(`${TITLES[r.kind]}更新 · ${this.status(r.kind,r.status)}`,()=>this.openRecord(r.kind,r)));if(r.assigned_to)item.append(this.el('span','pc-timeline-staff',this.C.userName(r.assigned_to)));recent.body.append(item);}if(!d.recent.length)recent.body.append(this.el('p','pc-muted','暂无可见业务更新。'));bottom.append(summary.root,recent.root);this.content.append(bottom);
  }
  datetime(v){return v?String(v).replace('T',' ').slice(0,16):'—';}
  todoTable(container,rows){
   if(!rows.length){container.append(this.el('div','pc-no-tasks','当前范围内没有可见的到期或今日任务。'));return;}
   const table=this.el('table','pc-todo-table'),head=this.el('thead'),tr=this.el('tr');for(const label of ['时间','事项','责任人','状态','操作'])tr.append(this.el('th','',label));head.append(tr);table.append(head);const body=this.el('tbody');
   for(const r of rows){const row=this.el('tr');row.dataset.kind=r.kind;row.dataset.record=r.name;const time=this.el('td','pc-task-time',r.at?(r.at.startsWith(this.data.date)?r.at.slice(11,16)||'今日':r.at.slice(0,10)):'待处理'),title=this.el('td','pc-task-title');title.append(this.el('strong','',r.title),this.el('span','pc-task-subtitle',TITLES[r.kind]+(r.scope==='patient'?' · 患者级记录':'')));
    const who=this.el('td','pc-task-who',this.C.userName(r.assigned_to,'未指定')),status=this.el('td','pc-task-status');status.append(this.tag(r.execution_state||this.status(r.kind,r.status),['Completed','Submitted'].includes(r.status)?'teal':'amber'));if(r.execution_state)status.append(this.el('span','pc-task-subtitle','执行前仍需核对临床授权'));
    const action=this.el('td','pc-task-action');action.append(this.button(r.action_label,()=>this.openRecord(r.kind,r),r.action_label==='审核医嘱'));row.append(time,title,who,status,action);body.append(row);
   }table.append(body);container.append(table);
  }
  async documentSignatures(seq,patient,encounter){
   const C=this.C,box=this.card('知情同意与签署','按所选就诊的明确来源与当前权限显示');this.content.append(box.root);
   try{const data=await C.api('rehab.patient_history_api.get_signature_history',{patient,encounter,page:this.section_pages.case_signatures||1});if(seq!==this.tab_request||patient!==this.selected_patient||encounter!==this.encounter)return;box.body.append(C.notice('系统内采集不等同 CA 验签；当前显示所选就诊范围，未按康复过程筛选。'));if(!data.accessible)box.body.append(C.notice('当前账号缺少相关文书或来源读取权限。'));else if(!data.rows.length)box.body.append(this.el('p','pc-muted','当前范围没有可见签署文书。'));
    for(const r of data.rows){const row=this.el('article','pc-record');row.append(this.el('strong','',r.title||'签署文书'),this.el('p','pc-record-meta',`${r.issued_at} · ${C.label(r.status)} · ${r.signature_verified?'已验证':'未完成 CA 验签'}${r.fresh?'':' · 来源已变化'}`));for(const x of r.captures)row.append(this.el('p','pc-record-meta',`${x.actor_name||'参与人'} · ${x.captured_at} · ${x.signature_verified?'已验证':'未验签'}`));row.append(this.button('查看签署文书',()=>{frappe.route_options={patient,company:this.data.encounter?.company||'',case_name:r.name};frappe.set_route('rehab-consents');}));box.body.append(row);}if(data.accessible)this.historyPager(box.body,data,'case_signatures');
   }catch(e){if(seq===this.tab_request)box.body.append(C.notice(C.errorMessage(e),true));}
  }
  async historyFinancial(seq,patient,encounter){
   const C=this.C;this.content.replaceChildren(C.notice('正在核对费用与签署记录权限…'));
   try{const [fees,orders,signatures]=await Promise.all([C.api('rehab.patient_history_api.get_financial_history',{patient,encounter,page:this.section_pages.fees||1}),C.api('rehab.patient_history_api.get_order_signatures',{patient,encounter,page:this.section_pages.order_signatures||1}),C.api('rehab.patient_history_api.get_signature_history',{patient,encounter,page:this.section_pages.signatures||1})]);
    if(seq!==this.tab_request||patient!==this.selected_patient||encounter!==this.encounter)return;this.content.replaceChildren();
    const feesBox=this.card('费用历史','仅显示明确关联本范围医嘱或执行记录的原始收费明细');
    feesBox.body.append(C.notice('以下为当前账号可见的原生发票明细，不是全部费用或结算总额；HIS 收费数据尚未接入。'));
    if(!fees.accessible)feesBox.body.append(C.notice('当前账号缺少费用来源或所需字段权限。'));
    else if(!fees.rows.length)feesBox.body.append(this.el('p','pc-muted','没有可见且明确关联的收费明细。'));
    for(const r of fees.rows){const row=this.el('article','pc-record');row.append(this.button(`${r.item_code||'收费项目'} · ${r.invoice}`,()=>C.open('Sales Invoice',r.invoice)),this.el('div','pc-record-meta',`${r.posting_date} · ${['草稿','已提交','已取消'][r.docstatus]||'待核对'} · ${r.is_return?'退费':'收费'} · ${r.qty} ${r.uom||''} · 未税净额 ${r.net_amount} ${r.currency||''}`),this.el('div','pc-record-id',`医嘱 ${r.rehab_order}${r.session?' · 治疗 '+r.session:''}${r.return_against?' · 原发票 '+r.return_against:''}`));feesBox.body.append(row);}
    if(fees.accessible)this.historyPager(feesBox.body,fees,'fees');this.content.append(feesBox.root);
    const orderBox=this.card('医嘱签章状态','显示原医嘱的签章记录；不在此处重新验签');
    if(!orders.accessible)orderBox.body.append(C.notice('当前账号缺少医嘱签章字段权限。'));else if(!orders.rows.length)orderBox.body.append(this.el('p','pc-muted','当前范围内没有可见医嘱。'));
    for(const r of orders.rows){const row=this.el('article','pc-record');row.append(this.button(`${r.therapy_type||'康复医嘱'} · ${r.name}`,()=>C.open('Rehab Order',r.name)),this.el('div','pc-record-meta',`${r.signature_verified?'记录显示已验签（本次未重新核验）':'未完成 CA 验签'}${r.signed_at?' · '+r.signed_at:''}${r.signed_by?' · '+C.userName(r.signed_by):''}${r.signature_provider?' · '+r.signature_provider:''}${r.signature_reference?' · 证据编号 '+r.signature_reference:''}`));orderBox.body.append(row);}
    if(orders.accessible)this.historyPager(orderBox.body,orders,'order_signatures');this.content.append(orderBox.root);
    const signBox=this.card('签名与知情同意','仅显示明确关联本范围业务且当前有权查看的文书');signBox.body.append(C.notice('系统内采集不等同 CA 验签；请进入文书查看参与人、内容版本和流转记录。'));
    if(!signatures.accessible)signBox.body.append(C.notice('当前账号缺少关联业务所需的读取权限。'));
    else if(!signatures.rows.length)signBox.body.append(this.el('p','pc-muted','没有可见且明确关联的签署文书。'));
    for(const r of signatures.rows){const row=this.el('article','pc-record');row.append(this.el('strong','',r.title||'签署文书'),this.el('div','pc-record-meta',`${r.issued_at} · ${this.C.label(r.status)} · ${r.signature_verified?'已验证':'未完成 CA 验签'}${r.fresh?'':' · 来源已变化'}`));for(const c of r.captures)row.append(this.el('div','pc-record-meta',`${c.actor_name||'参与人'} · ${c.captured_at} · ${c.signature_verified?'已验证':'未验签'}`));row.append(this.button('查看签署文书',()=>{frappe.route_options={patient,company:this.data.encounter?.company||'',case_name:r.name};frappe.set_route('rehab-consents');}));signBox.body.append(row);}
    if(signatures.accessible)this.historyPager(signBox.body,signatures,'signatures');this.content.append(signBox.root);if(this.data.encounter?.kind==='Inpatient Record'){const log=this.card('档案访问留痕','按权限查看在患者档案中选中本次出院住院记录后的访问');const target=this.el('div');log.body.append(this.button('查看访问记录',()=>this.historyAudit(target,patient,encounter,1)),target);this.content.append(log.root);}
   }catch(e){if(seq===this.tab_request)this.content.replaceChildren(C.notice(C.errorMessage(e),true));}
  }
  async historyAudit(host,patient,encounter,page){
   host.replaceChildren(this.C.notice('正在核对审计权限…'));try{const result=await this.C.api('rehab.patient_history_api.get_audit_history',{patient,encounter,page});if(patient!==this.selected_patient||encounter!==this.encounter||!host.isConnected)return;host.replaceChildren();if(!result.accessible){host.append(this.C.notice('仅授权管理员和审计岗位可查看本次住院的访问记录。'));return;}for(const row of result.rows)host.append(this.el('p','pc-record-meta',`${this.datetime(row.accessed_at)} · ${this.C.userName(row.actor)} · ${row.section}`));if(!result.rows.length)host.append(this.el('p','pc-muted','暂无可见访问记录。'));const bar=this.el('div','pc-record-pager'),prev=this.button('上一页',()=>this.historyAudit(host,patient,encounter,page-1)),next=this.button('下一页',()=>this.historyAudit(host,patient,encounter,page+1));prev.disabled=page<=1;next.disabled=!result.has_more;bar.append(this.el('span','',`第 ${page} 页`),prev,next);host.append(bar);}catch(e){if(host.isConnected)host.replaceChildren(this.C.notice(this.C.errorMessage(e),true));}
  }
  historyPager(host,data,key){const bar=this.el('div','pc-record-pager'),prev=this.button('上一页',()=>{this.section_pages[key]=data.page-1;this.renderTab();}),next=this.button('下一页',()=>{this.section_pages[key]=data.page+1;this.renderTab();});prev.disabled=data.page<=1;next.disabled=!data.has_more;bar.append(this.el('span','',`第 ${data.page} 页`),prev,next);host.append(bar);}
  openRecord(key,row){const C=this.C;if(key==='assessments')return this.assess(row.name);if(key==='treatments')return frappe.set_route('rehab-schedule',row.name);if(key==='nursing'&&row.treatment_task)return frappe.set_route('rehab-nursing',row.treatment_task);if(key==='clinical_records')return frappe.set_route('rehab-care',row.treatment_task,row.name);if(key==='courses')return frappe.set_route('rehab-courses',row.rehab_order);if(key==='followups')return this.followup(row.name);const doctype={orders:'Rehab Order',plans:'Therapy Plan',native_assessments:'Patient Assessment',sessions:'Therapy Session',nursing:'Rehab Nursing Task',native_nursing:'Nursing Task',notes:'Clinical Note'}[key];if(doctype)C.open(doctype,row.name);}
  renderRecords(key,data){
   const C=this.C,box=this.card(data.title,data.scope_label);if(!data.accessible){box.body.append(C.notice(data.reason==='unlinked_type'?'此类记录尚无本次康复过程关联，请退出过程筛选后按就诊或患者范围查看。':'当前账号未获授权读取此类记录或所需字段。'));this.content.append(box.root);return;}
   if(!data.rows.length)box.body.append(this.el('p','pc-no-tasks','当前范围内没有可见记录。'));
   for(const r of data.rows){const row=this.el('article','pc-record'),top=this.el('div','pc-record-top'),name=r.therapy_type||r.template_name_snapshot||r.assessment_template||r.title||r.clinical_note_type||r.name;top.append(this.button(name,()=>this.openRecord(key,r)));if(r.status)top.append(this.tag(this.status(key,r.status),['Completed','Submitted','Closed'].includes(r.status)?'teal':'amber'));else if(r.docstatus!=null)top.append(this.tag(['草稿','已归档','已取消'][r.docstatus],r.docstatus===1?'teal':'amber'));row.append(top);
    const values=[r.starts_at?`${this.datetime(r.starts_at)} 至 ${String(r.ends_at||'').slice(11,16)}`:null,r.due_date?`到期 ${r.due_date}`:null,r.start_date,r.posting_date,r.assessment_datetime,r.stage?C.label(r.stage):null,r.assigned_to?C.userName(r.assigned_to):null,r.recorded_by?C.userName(r.recorded_by):null,r.practitioner_name,r.sessions_planned!=null?`计划 ${r.sessions_planned} 次`:null,r.total_sessions!=null?`治疗进度 ${r.total_sessions_completed??0} / ${r.total_sessions}`:null,r.status==='Completed'&&r.total_score!=null?`得分 ${r.total_score}`:null,r.room_label,r.equipment_label];row.append(this.el('div','pc-record-meta',values.filter(v=>v!==null&&v!==undefined&&v!=='').join(' · ')),this.el('span','pc-record-id',r.name));box.body.append(row);
   }
   const nav=this.el('div','pc-record-pager'),prev=this.button('上一页',()=>{this.section_pages[key]=data.page-1;this.renderTab();}),next=this.button('下一页',()=>{this.section_pages[key]=data.page+1;this.renderTab();});prev.disabled=data.page<=1;next.disabled=!data.has_more;nav.append(this.el('span','',`第 ${data.page} 页`),prev,next);box.body.append(nav);this.content.append(box.root);
  }
 }
 window.RehabPatients=RehabPatients;
})();

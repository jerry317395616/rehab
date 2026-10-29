/* Project teams and retained deliverables. All authored text is rendered literally. */
(() => {
 'use strict';
 const el=(tag,text='',cls='')=>{const n=document.createElement(tag);n.textContent=text;if(cls)n.className=cls;return n;};
 const states={Draft:'草稿',Active:'进行中',Closed:'已关闭',Cancelled:'已取消',Open:'在办', 'In Review':'待审核',Returned:'已退回',Approved:'已审核',Superseded:'已被新版替代',Withdrawn:'已撤回'};
 const refNames={'Project':'ERPNext 项目','Task':'ERPNext 任务','Rehab Knowledge Article':'宣教知识版本'};
 class Discipline {
  constructor(wrapper){
   this.root=el('main','','rdp');wrapper.append(this.root);this.options=null;this.project=null;this.work=null;this.busy=false;
   this.header=el('div','','rdp-actions');this.body=el('div','','rdp-stack');this.message=el('p','','rdp-message');
   this.company=frappe.ui.form.make_control({parent:$(this.header),render_input:true,df:{fieldtype:'Link',fieldname:'rdp_company',options:'Company',label:'机构',change:()=>this.refresh()}});
   this.company.$input.attr('aria-label','运营机构');this.header.append(this.button('项目列表',()=>this.projects()),this.button('刷新',()=>this.refresh()));
   this.root.append(this.header,this.message,this.body);this.ready=this.perform(async()=>{this.options=await this.api('get_options');this.body.append(el('p','先选择机构，再进入学科运营项目。','rdp-note'));});
  }
  button(label,fn){const b=el('button',label);b.type='button';b.addEventListener('click',()=>{if(!this.busy)fn();});return b;}
  api(method,args={}){return frappe.call({method:'rehab.discipline_api.'+method,args}).then(r=>r.message);}
  media(method,args={}){return frappe.call({method:'rehab.discipline_media.'+method,args}).then(r=>r.message);}
  async perform(fn){
   if(this.busy)return;this.busy=true;this.root.setAttribute('aria-busy','true');this.message.textContent='正在核对当前项目和权限…';
   try{await fn();this.message.textContent='';}catch(e){if(e?.status===403||e?.httpStatus===403){this.body.replaceChildren();this.project=null;this.work=null;}this.message.textContent='操作未完成，请核对提示并刷新当前资料。';}
   finally{this.busy=false;this.root.setAttribute('aria-busy','false');}
  }
  async refresh(){if(this.work)return this.openWork(this.work.work.name);if(this.project)return this.board(this.project.project.name);return this.projects();}
  notice(){return el('p','运营资料按当前团队与原始依据权限读取。成果审核记录需结合实际交付核验，不自动代表合同服务验收。','rdp-note');}
  card(title){const c=el('section','','rdp-card');c.append(el('h3',title));return c;}
  dialog(title,fields,fn){
   const request=crypto.randomUUID();let pending=false;
   const d=new frappe.ui.Dialog({title,fields,primary_action_label:'保存',primary_action:async values=>{
    if(pending)return;pending=true;d.disable_primary_action();
    try{await fn(values,request,d);d.hide();}finally{pending=false;d.enable_primary_action();}
   }});d.show();return d;
  }
  textField(fieldname,label,value='',reqd=1,type='Data'){return {fieldname,label,fieldtype:type,default:value,reqd};}
  async projects(page=1){return this.perform(async()=>{
   const company=this.company.get_value();this.project=null;this.work=null;this.body.replaceChildren(this.notice());if(!company){this.body.append(el('p','请选择运营机构。'));return;}
   this.options=await this.api('get_options',{company});const r=await this.api('get_projects',{company,page_number:page});
   if(r.can_create)this.body.append(this.button('新建运营项目',()=>this.projectForm()));
   for(const p of r.rows){const c=this.card(p.title);c.append(el('p',`${states[p.status]} · ${p.starts_on} 至 ${p.ends_on}`),this.button('进入项目',()=>this.board(p.name)));this.body.append(c);}
   if(!r.rows.length)this.body.append(el('p','当前机构没有可查看的运营项目。'));
   this.pager(page,r.has_more,n=>this.projects(n));
  });}
  pager(page,more,fn){const p=el('div','','rdp-actions');if(page>1)p.append(this.button('上一页',()=>fn(page-1)));if(more)p.append(this.button('下一页',()=>fn(page+1)));this.body.append(p);}
  projectForm(existing=null){
   const v=existing?.content||{},roles=this.options.team_roles,reverse=Object.fromEntries(Object.entries(roles).map(([k,v])=>[v,k]));
   const fields=[this.textField('title','项目名称',v.title),{fieldname:'company',fieldtype:'Link',options:'Company',label:'机构',default:v.company||this.company.get_value(),read_only:1,reqd:1},this.textField('starts_on','开始日期',v.starts_on||this.options.server_date,1,'Date'),this.textField('ends_on','结束日期',v.ends_on||this.options.server_date,1,'Date'),this.textField('objective','项目目标与范围',v.objective,1,'Text'),{fieldname:'native_project',fieldtype:'Link',options:'Project',label:'关联 ERPNext 项目（可选）',default:v.native_project||''},
    {fieldname:'team',fieldtype:'Table',label:'运营团队',reqd:1,in_place_edit:true,data:(v.team||[{user:this.options.self,role:'Coordinator',responsibility:''}]).map(m=>({...m,role:roles[m.role]})),fields:[{fieldname:'user',fieldtype:'Link',options:'User',label:'成员账号',reqd:1,in_list_view:1},{fieldname:'role',fieldtype:'Select',options:Object.values(roles).join('\n'),label:'职责角色',reqd:1,in_list_view:1},{fieldname:'responsibility',fieldtype:'Small Text',label:'职责说明',in_list_view:1}]}];
   this.dialog(existing?'调整项目与团队':'新建运营项目',fields,async(values,key)=>{
    const content={title:values.title,company:values.company,starts_on:values.starts_on,ends_on:values.ends_on,objective:values.objective,native_project:values.native_project||'',team:(values.team||[]).map(m=>({user:m.user,role:reverse[m.role],responsibility:m.responsibility||''}))};
    const r=await this.api(existing?'edit_project':'create_project',existing?{name:existing.project.name,expected_modified:existing.project.modified,content}:{content,request_id:key});await this.board(r.project.name);
   });
  }
  async board(name,page=1){return this.perform(async()=>{
   this.work=null;const r=await this.api('get_board',{name,kind:this.filterKind||'',status:this.filterStatus||'',search:this.filterSearch||'',page_number:page});this.project=r.project;this.body.replaceChildren(this.notice());
   const p=r.project,c=this.card(p.project.title);c.append(el('p',`${states[p.project.status]} · ${p.project.starts_on} 至 ${p.project.ends_on}`),el('p',p.content.objective,'rdp-prose'));
   const team=el('ul');for(const m of p.content.team)team.append(el('li',`${m.user} · ${this.options.team_roles[m.role]}${m.responsibility?' · '+m.responsibility:''}`));c.append(team);
   const actions=el('div','','rdp-actions');if(p.can_manage&&['Draft','Active'].includes(p.project.status))actions.append(this.button('调整团队与目标',()=>this.projectForm(p)));
   if(p.can_manage&&p.project.status==='Draft')actions.append(this.button('启用项目',()=>this.projectAction('activate')));
   if(p.can_manage&&['Draft','Active'].includes(p.project.status)){actions.append(this.button('关闭项目',()=>this.projectAction('close')),this.button('取消项目',()=>this.projectAction('cancel')));}
   actions.append(this.button('直播课程',()=>frappe.set_route('rehab-live-center',name)),this.button('操作历史',()=>this.history(name)));c.append(actions);this.body.append(c);
   const metrics=el('div','','rdp-metrics');for(const [key,label] of [['open','在办'],['overdue','逾期'],['in_review','待审'],['approved_current','当前依据有效的已审核成果'],['closed','已关闭']])metrics.append(el('div',label+'：'+r.counts[key]));this.body.append(metrics);
   const filters=el('div','','rdp-actions'),select=(label,options,value,change)=>{const wrap=el('label',label),s=el('select');s.setAttribute('aria-label',label);s.append(new Option('全部',''));for(const [k,v]of Object.entries(options))s.append(new Option(v,k));s.value=value||'';s.onchange=()=>change(s.value);wrap.append(s);filters.append(wrap);};
   select('任务类别',this.options.kinds,this.filterKind,v=>{this.filterKind=v;this.board(name);});select('任务状态',{Open:'在办',Closed:'已关闭',Cancelled:'已取消'},this.filterStatus,v=>{this.filterStatus=v;this.board(name);});
   const search=el('input');search.setAttribute('aria-label','检索运营任务');search.value=this.filterSearch||'';filters.append(search,this.button('检索任务',()=>{this.filterSearch=search.value;this.board(name);}));if(r.can_create)filters.append(this.button('新建运营任务',()=>this.workForm()));this.body.append(filters);
   for(const w of r.rows){const item=this.card(w.title);item.append(el('p',`${this.options.kinds[w.kind]} · ${states[w.status]} · ${w.assigned_to} · 截止 ${w.due_on}`),el('p',`最新成果：${states[w.revision_status]||'尚未建立'}${w.approved_current?' · 已有当前有效审核成果':''}`),this.button('办理任务',()=>this.openWork(w.name)));this.body.append(item);}
   if(!r.rows.length)this.body.append(el('p','当前条件下没有可查看的运营任务。'));this.pager(page,r.has_more,n=>this.board(name,n));
  });}
  projectAction(action){const p=this.project;const send=async reason=>{await this.api('change_project',{name:p.project.name,expected_modified:p.project.modified,action,reason});await this.board(p.project.name);};if(action==='activate'){this.dialog('启用运营项目',[{fieldname:'confirm',fieldtype:'Check',label:'已核对项目目标、期间及团队职责',reqd:1}],()=>send(''));return;}this.dialog(action==='close'?'关闭运营项目':'取消运营项目',[this.textField('reason','原因','',1,'Small Text')],v=>send(v.reason));}
  workForm(existing=null){
   const p=this.project,v=existing?.content||{},kindMap=this.options.kinds,reverse=Object.fromEntries(Object.entries(kindMap).map(([k,v])=>[v,k]));
   const fields=[this.textField('title','任务名称',v.title),{fieldname:'kind',fieldtype:'Select',label:'任务类别',options:Object.values(kindMap).join('\n'),default:kindMap[v.kind]||kindMap.Survey,reqd:1},
    {fieldname:'assigned_to',fieldtype:'Select',label:'团队执行人',options:p.content.team.filter(m=>['Coordinator','Editor'].includes(m.role)).map(m=>m.user).join('\n'),default:v.assigned_to,reqd:1},this.textField('due_on','截止日期',v.due_on||p.project.ends_on,1,'Date'),this.textField('brief','任务要求与交付内容',v.brief,1,'Text'),{fieldname:'native_task',fieldtype:'Link',options:'Task',label:'关联 ERPNext 任务（可选）',default:v.native_task||''}];
   this.dialog(existing?'调整任务':'新建运营任务',fields,async(values,key)=>{const content={title:values.title,kind:reverse[values.kind],assigned_to:values.assigned_to,due_on:values.due_on,brief:values.brief,native_task:values.native_task||''};const r=await this.api(existing?'edit_work':'create_work',existing?{name:existing.work.name,expected_modified:existing.work.modified,content}:{project_name:p.project.name,content,request_id:key});await this.openWork(r.work.name);});
  }
  async openWork(name){return this.perform(async()=>{
   const w=await this.api('get_work',{name}),p=await this.api('get_project',{name:w.work.project}),assets=await this.media('get_assets',{work_name:name}),versions=await this.api('get_revisions',{work_name:name});this.project=p;this.work=w;this.assets=assets;this.body.replaceChildren(this.notice());
   const c=this.card(w.work.title);c.append(el('p',`${this.options.kinds[w.work.kind]} · ${states[w.work.status]} · ${w.work.assigned_to} · 截止 ${w.work.due_on}`),el('p',w.content.brief,'rdp-prose'));const a=el('div','','rdp-actions');a.append(this.button('返回项目',()=>this.board(p.project.name)));
   if(p.can_manage&&w.work.status==='Open'&&p.project.status==='Active')a.append(this.button('调整任务',()=>this.workForm(w)),this.button('关闭任务',()=>this.workAction('close')),this.button('取消任务',()=>this.workAction('cancel')));
   if(w.can_edit)a.append(this.button('建立成果版本',()=>this.revisionForm()));if(assets.can_upload)a.append(this.button('上传成果素材',()=>this.uploadForm()));a.append(this.button('视频剪辑',()=>frappe.set_route('rehab-video-editor',w.work.name)),this.button('品牌设计',()=>frappe.set_route('rehab-brand-designer',w.work.name)));c.append(a);this.body.append(c);
   const materials=this.card('任务素材');for(const m of assets.rows){const item=el('div','','rdp-asset');item.append(el('strong',m.title),el('p',`${m.media_kind} · ${m.byte_size} 字节`));if(m.media_kind==='Video'){const video=el('video');video.controls=true;video.preload='none';video.src=m.url;item.append(video);}else if(m.media_kind==='Image'){const image=el('img');image.alt=m.title;image.loading='lazy';image.src=m.url;item.append(image);}else{const link=el('a','下载 PDF');link.href=m.url;link.rel='noopener';item.append(link);}materials.append(item);}if(!assets.rows.length)materials.append(el('p','尚无素材。'));this.body.append(materials);this.renderVersions(versions,1);
  });}
  renderVersions(r,page){const c=this.card('成果版本与审核');for(const v of r.rows)c.append(this.button(`第${v.version}版 · ${states[v.status]} · ${v.created_by}`,()=>this.openRevision(v.name)));if(!r.rows.length)c.append(el('p','尚未建立成果版本。'));const paging=el('div','','rdp-actions');if(page>1)paging.append(this.button('上一页版本',()=>this.versionPage(page-1)));if(r.has_more)paging.append(this.button('下一页版本',()=>this.versionPage(page+1)));c.append(paging);this.versionsPanel?.remove();this.versionsPanel=c;this.body.append(c);}
  versionPage(n){this.perform(async()=>this.renderVersions(await this.api('get_revisions',{work_name:this.work.work.name,page_number:n}),n));}
  workAction(action){const w=this.work;this.dialog(action==='close'?'关闭运营任务':'取消运营任务',[this.textField('reason','原因','',1,'Small Text')],async v=>{await this.api('change_work',{name:w.work.name,expected_modified:w.work.modified,action,reason:v.reason});await this.openWork(w.work.name);});}
  revisionForm(copy=null){
   const v=copy?.content||{},assets=this.assets.rows;let d;
   const fields=[this.textField('summary','成果摘要',v.summary,1,'Small Text'),this.textField('body','调研结果、文案或交付正文',v.body,1,'Text'),{fieldname:'asset_box',fieldtype:'HTML',label:'引用本任务素材'},
    {fieldname:'references',fieldtype:'Table',label:'关联原始依据（可选）',in_place_edit:true,data:(v.references||[]).map(r=>({reference_type:r.doctype,reference_name:r.name})),fields:[{fieldname:'reference_type',fieldtype:'Select',label:'依据类型',options:'Project\nTask\nRehab Knowledge Article',reqd:1,in_list_view:1},{fieldname:'reference_name',fieldtype:'Dynamic Link',options:'reference_type',label:'依据编号',reqd:1,in_list_view:1}]},
    {fieldname:'rights_basis',fieldtype:'Select',label:'成果权属',options:'原创\n已获授权',default:v.rights_basis==='Permission'?'已获授权':'原创',reqd:1},this.textField('rights_note','权属或授权依据',v.rights_note,1,'Small Text'),{fieldname:'no_patient_information',fieldtype:'Check',label:'已核对成果与素材均不包含可识别患者信息',reqd:1,default:0},this.textField('performed_on','实际服务日期（会议或直播服务必填）',v.performed_on||'',0,'Date'),{fieldname:'participant_count',fieldtype:'Int',label:'实际参与人数（未知可填0）',default:v.participant_count||0}];
   d=this.dialog('建立新成果版本',fields,async(values,key)=>{
    const selected=[...d.fields_dict.asset_box.$wrapper[0].querySelectorAll('input:checked')].map(n=>n.value);
    const content={summary:values.summary,body:values.body,assets:selected,references:(values.references||[]).map(x=>({doctype:x.reference_type,name:x.reference_name})),rights_basis:values.rights_basis==='原创'?'Original':'Permission',rights_note:values.rights_note,no_patient_information:values.no_patient_information===1,performed_on:values.performed_on||'',participant_count:values.participant_count||0};const r=await this.api('create_revision',{work_name:this.work.work.name,content,request_id:key});await this.openRevision(r.revision.name);
   });
   const box=d.fields_dict.asset_box.$wrapper[0];box.replaceChildren(el('p','选择需要随本版本冻结的素材：'));for(const a of assets){const label=el('label',a.title,'rdp-asset-choice'),input=el('input');input.type='checkbox';input.value=a.name;input.checked=(v.assets||[]).includes(a.name);label.prepend(input);box.append(label);}if(!assets.length)box.append(el('p','请先在任务中上传素材。'));
  }
  uploadForm(){
   const work=this.work.work.name;let d;d=this.dialog('上传任务成果素材',[{fieldname:'file_box',fieldtype:'HTML'},{fieldname:'rights_basis',fieldtype:'Select',label:'素材权属',options:'原创\n已获授权',default:'原创',reqd:1},this.textField('rights_note','权属或授权依据','',1,'Small Text'),{fieldname:'checked',fieldtype:'Check',label:'已核对不包含可识别患者信息',reqd:1}],async(v,key)=>{
    const file=d.fields_dict.file_box.$wrapper[0].querySelector('input').files[0];if(!file){frappe.throw('请选择素材文件。');return;}const data=new FormData();data.append('file',file);data.append('work_name',work);data.append('rights_basis',v.rights_basis==='原创'?'Original':'Permission');data.append('rights_note',v.rights_note);data.append('no_patient_information',v.checked===1?'true':'false');data.append('request_id',key);
    const r=await fetch('/api/method/rehab.discipline_media.upload',{method:'POST',headers:{'X-Frappe-CSRF-Token':frappe.csrf_token},body:data,credentials:'same-origin'});const result=await r.json();if(!r.ok||!result.message?.asset){frappe.throw('上传未完成，请核对格式、大小、权属声明及当前权限。');return;}await this.openWork(work);
   });const input=el('input');input.type='file';input.accept='.png,.jpg,.jpeg,.webp,.mp4,.webm,.pdf';input.setAttribute('aria-label','运营素材文件');d.fields_dict.file_box.$wrapper[0].append(el('p','支持图片、PDF 和已校验格式的视频；文件将按当前项目权限私有保存。'),input);
  }
  async openRevision(name){return this.perform(async()=>{
   const r=await this.api('get_revision',{name}),w=await this.api('get_work',{name:r.revision.work}),p=await this.api('get_project',{name:w.work.project}),assets=await this.media('get_assets',{work_name:w.work.name});this.work=w;this.project=p;this.assets=assets;this.body.replaceChildren(this.notice());
   const c=this.card(`${w.work.title} · 第${r.revision.version}版`);c.append(el('p',`${states[r.revision.status]} · 作者 ${r.revision.created_by}`),el('p',r.source_current?'任务要求与原始依据仍一致。':'任务要求或原始依据已变化，此版本不能作为当前有效成果。','rdp-note'),el('h4',r.content.summary),el('p',r.content.body,'rdp-prose'),el('p','权属依据：'+r.content.rights_note));
   if(r.content.performed_on)c.append(el('p',`填报实际日期：${r.content.performed_on} · 参与人数：${r.content.participant_count}`));if(r.revision.review_note)c.append(el('p','审核意见：'+r.revision.review_note,'rdp-prose'));
   const selected=new Set(r.content.assets);for(const a of assets.rows.filter(a=>selected.has(a.name)))c.append(el('p','成果素材：'+a.title));
   for(const ref of r.content.references)c.append(this.button('查看'+refNames[ref.doctype]+' · '+ref.name,()=>frappe.set_route('Form',ref.doctype,ref.name)));
   const actions=el('div','','rdp-actions');actions.append(this.button('返回任务',()=>this.openWork(w.work.name)));if(w.can_edit)actions.append(this.button('以此建立新版本',()=>this.revisionForm(r)));
   if(r.can_submit)actions.append(this.button('提交独立审核',()=>this.reviewForm(r,'submit')));if(r.can_review)actions.append(this.button('审核通过',()=>this.reviewForm(r,'approve')),this.button('退回修改',()=>this.reviewForm(r,'return')));if(r.can_recall)actions.append(this.button('撤回送审',()=>this.reviewForm(r,'recall')));if(r.can_withdraw)actions.append(this.button('撤回已审核成果',()=>this.reviewForm(r,'withdraw')));c.append(actions);this.body.append(c);
  });}
  reviewForm(r,action){const fields=action==='submit'?[{fieldname:'reviewer',fieldtype:'Select',label:'独立审核人',options:this.project.content.team.filter(m=>['Coordinator','Reviewer'].includes(m.role)&&m.user!==r.revision.created_by).map(m=>m.user).join('\n'),reqd:1}]:[this.textField('note',action==='approve'?'审核意见与核验依据':'原因','',1,'Small Text')];this.dialog({submit:'提交审核',approve:'审核通过',return:'退回修改',recall:'撤回送审',withdraw:'撤回已审核成果'}[action],fields,async v=>{await this.api('review_revision',{name:r.revision.name,expected_modified:r.revision.modified,action,reviewer_user:v.reviewer||'',note:v.note||''});await this.openRevision(r.revision.name);});}
  history(name,page=1){this.perform(async()=>{const r=await this.api('get_history',{project_name:name,page_number:page});this.body.replaceChildren(this.button('返回项目',()=>this.board(name)));for(const h of r.rows){const c=this.card(h.action);c.append(el('p',`${h.event_time} · ${h.actor}`),el('p',h.reason||'','rdp-prose'));this.body.append(c);}this.pager(page,r.has_more,n=>this.history(name,n));});}
 }
 window.RehabDiscipline=Discipline;
})();

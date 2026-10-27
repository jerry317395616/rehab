/* Native Frappe forms and existing team scope; publication controls follow server permissions. */
(() => {
  'use strict';
  const el=window.RehabLiveElement;
  const states={Draft:'草稿','In Review':'待审核',Returned:'已退回',Approved:'已发布',Live:'直播中',Ended:'已结束',Cancelled:'已取消',Withdrawn:'已撤回'};
  const audiences={Public:'公开观看',Whitelist:'白名单观看'};
  class LiveAdmin {
    constructor(host){
      this.root=el('main','','rl-admin');host.append(this.root);this.toolbar=el('div','','rl-toolbar');
      this.status=el('p','','rl-status');this.body=el('div');this.root.append(this.toolbar,this.status,this.body);
      this.company=frappe.ui.form.make_control({parent:$(this.toolbar),render_input:true,df:{fieldtype:'Link',options:'Company',fieldname:'rl_company',label:'机构',change:()=>this.projects()}});
      this.company.$input.attr('aria-label','直播机构');this.toolbar.append(this.button('项目列表',()=>this.projects()),this.button('学科运营',()=>frappe.set_route('rehab-discipline')));
      this.ready=this.api('get_options').then(d=>{this.options=d;});
      frappe.router.on('change',()=>{if(frappe.get_route()[0]!=='rehab-live-center')this.closePlayer();});
    }
    api(method,args={}){return frappe.call({method:'rehab.live_api.'+method,args}).then(r=>r.message);}
    discipline(method,args={}){return frappe.call({method:'rehab.discipline_api.'+method,args}).then(r=>r.message);}
    button(label,fn){const b=el('button',label);b.type='button';b.onclick=()=>{if(!this.busy)fn();};return b;}
    card(title){const c=el('section','','rl-card');c.append(el('h3',title));return c;}
    closePlayer(){this.player?.destroy();this.player=null;}
    async perform(fn){
      await this.ready;if(this.busy)return;this.busy=true;this.root.setAttribute('aria-busy','true');this.status.textContent='正在核对课程与当前权限…';
      try{await fn();this.status.textContent='';}
      catch(_){this.closePlayer();this.body.replaceChildren();this.status.textContent='资料暂不可读取或当前账号无权限，请刷新并核对项目。';}
      finally{this.busy=false;this.root.setAttribute('aria-busy','false');}
    }
    async activate(){await this.ready;const name=frappe.get_route()[1];if(name)return this.courses(name);if(this.course)return this.open(this.course.course.name);if(this.context)return this.courses(this.context.project.name);return this.projects();}
    pager(page,more,fn){const n=el('nav','','rl-actions');if(page>1)n.append(this.button('上一页',()=>fn(page-1)));if(more)n.append(this.button('下一页',()=>fn(page+1)));this.body.append(n);}
    projects(page=1){return this.perform(async()=>{
      this.closePlayer();this.course=null;this.context=null;this.body.replaceChildren();const company=this.company.get_value();
      if(!company){this.body.append(el('p','请选择机构，再进入所属运营项目。','rl-status'));return;}
      const d=await this.discipline('get_projects',{company,page_number:page});
      for(const p of d.rows){const c=this.card(p.title);c.append(el('p',`${states[p.status]||p.status} · ${p.starts_on} 至 ${p.ends_on}`),this.button('进入直播项目',()=>this.courses(p.name)));this.body.append(c);}
      if(!d.rows.length)this.body.append(el('p','当前机构没有可查看的运营项目，可在学科运营中建立项目和团队。','rl-status'));
      this.pager(page,d.has_more,n=>this.projects(n));
    });}
    courses(name,page=1){return this.perform(async()=>{
      this.closePlayer();this.course=null;const context=await this.api('get_context',{project_name:name}),d=await this.api('get_courses',{project_name:name,page_number:page});this.context=context;
      this.body.replaceChildren();const c=this.card(context.project.title);c.append(el('p','课程时间按站点 '+this.options.timezone+' 保存；日期表单会按本人时区显示。','rl-status'));
      if(context.can_create)c.append(this.button('新建直播课程',()=>this.form()));this.body.append(c);
      for(const r of d.rows){const row=this.card(r.title);row.append(el('p',`${states[r.status]} · ${audiences[r.audience]}`,'rl-kicker'),el('p',`${r.starts_at} 至 ${r.ends_at}（${this.options.timezone}）`),this.button('查看课程',()=>this.open(r.name)));this.body.append(row);}
      if(!d.rows.length)this.body.append(el('p','本项目尚无直播课程。','rl-status'));this.pager(page,d.has_more,n=>this.courses(name,n));
    });}
    dialog(title,fields,fn){
      let pending=false;const key=crypto.randomUUID();const d=new frappe.ui.Dialog({title,fields,primary_action_label:'保存',primary_action:async values=>{
        if(pending)return;pending=true;d.disable_primary_action();
        try{await fn(values,key);d.hide();}catch(_){this.status.textContent='保存尚未完成，请核对表单及系统提示。';}finally{pending=false;d.enable_primary_action();}
      }});d.show();return d;
    }
    field(fieldname,label,value='',fieldtype='Data',reqd=1){return {fieldname,label,default:value,fieldtype,reqd};}
    form(existing=null){
      const v=existing?.content||{},p=this.context.project;
      const now=this.options.server_time.slice(0,19),start=v.starts_at||(p.starts_on<=now.slice(0,10)&&now.slice(0,10)<=p.ends_on?now:p.starts_on+' 09:00:00');
      const end=new Date(start.replace(' ','T')+'Z');end.setUTCHours(end.getUTCHours()+1);
      const works=[{value:'',label:'不关联任务'},...this.context.works];
      const fields=[this.field('title','课程名称',v.title),this.field('presenter','主讲人',v.presenter),this.field('summary','课程介绍',v.summary,'Text'),
        this.field('starts_at','开课时间',start,'Datetime'),this.field('ends_at','结束时间',v.ends_at||end.toISOString().slice(0,19).replace('T',' '),'Datetime'),
        {fieldname:'audience',fieldtype:'Select',label:'观看范围',options:Object.values(audiences).join('\n'),default:audiences[v.audience]||audiences.Whitelist,reqd:1},
        {fieldname:'work',fieldtype:'Select',label:'关联直播服务任务',options:works.map(w=>({value:w.value,label:frappe.utils.escape_html(w.label)})),default:v.work||'',read_only:!!existing},
        this.field('review_due_on','复核截止日期',v.review_due_on||p.ends_on,'Date'),
        {fieldname:'rights_basis',fieldtype:'Select',label:'课程权属',options:'原创内容\n已获许可',default:v.rights_basis==='Permission'?'已获许可':'原创内容',reqd:1},
        this.field('rights_note','权属依据',v.rights_note,'Small Text'),
        {fieldname:'no_patient_information',fieldtype:'Check',label:'已核对课程介绍及直播安排不含可识别患者信息',default:!!v.no_patient_information,reqd:1}];
      this.dialog(existing?'编辑课程草稿':'新建直播课程',fields,async(values,key)=>{
        const value={project:p.name,work:values.work||'',title:values.title,presenter:values.presenter,summary:values.summary,
          starts_at:values.starts_at,ends_at:values.ends_at,audience:values.audience==='公开观看'?'Public':'Whitelist',review_due_on:values.review_due_on,
          rights_basis:values.rights_basis==='已获许可'?'Permission':'Original',rights_note:values.rights_note,no_patient_information:!!values.no_patient_information};
        const d=await this.api(existing?'edit_course':'create_course',existing?{name:existing.course.name,expected_modified:existing.course.modified,value}:{value,request_id:key});await this.open(d.course.name);
      });
    }
    open(name){return this.perform(async()=>{
      this.closePlayer();const d=await this.api('get_course',{name}),context=await this.api('get_context',{project_name:d.course.project});this.course=d;this.context=context;
      this.body.replaceChildren();const c=this.card(d.content.title),r=d.course,v=d.content;
      c.append(el('p',`${states[r.status]} · ${audiences[v.audience]}`,'rl-kicker'),el('p',`${v.presenter} · ${v.starts_at} 至 ${v.ends_at}（${this.options.timezone}）`),el('p',v.summary,'rl-prose'));
      const actions=el('div','','rl-actions');actions.append(this.button('返回课程列表',()=>this.courses(context.project.name)),this.button('刷新课程',()=>this.open(name)));
      if(d.can_edit)actions.append(this.button('编辑草稿',()=>this.form(d)));
      if(d.can_submit)actions.append(this.button('提交独立审核',()=>this.action('submit')));
      if(d.can_review&&r.status==='In Review')actions.append(this.button('审核发布',()=>this.action('approve')),this.button('退回课程',()=>this.action('return')));
      if(d.can_start)actions.append(this.button('开启直播',()=>this.action('start')));
      if(d.can_finish)actions.append(this.button('结束直播',()=>this.action('finish')));
      if(d.can_publish_replay)actions.append(this.button('审核开放回放',()=>this.action('publish_replay')));
      if(d.can_stop)actions.append(this.button(['Draft','In Review','Returned','Approved'].includes(r.status)?'取消课程':'撤回发布',()=>this.action(['Draft','In Review','Returned','Approved'].includes(r.status)?'cancel':'withdraw')));
      c.append(actions);this.body.append(c);
      const info=this.card('直播与回放');info.append(el('p',`已接收 ${r.segment_count||0} 份视频分片 · ${Math.round(r.total_duration||0)} 秒 · ${(Number(r.total_bytes||0)/1048576).toFixed(2)} MiB`),el('p',r.replay_reviewed_at?'回放已独立审核开放。':r.status==='Ended'?'回放尚未审核开放。':'已接收内容按课程状态和当前授权访问。','rl-status'));
      if(d.can_operate&&['Approved','Live'].includes(r.status))info.append(this.button('查看采集接入说明',()=>this.ingest()));
      if(['Approved','Live','Ended'].includes(r.status)){
        const link=el('a','打开观看页');link.href='/rehab-live?course='+encodeURIComponent(name);link.target='_blank';link.rel='noopener';info.append(link,this.button('预览课程视频',()=>{this.closePlayer();const host=el('div');info.append(host);this.player=new RehabLivePlayer(host,name,{onDenied:denied=>{if(denied)this.status.textContent='观看权限已变化，请刷新课程。';}});}));
      }
      this.body.append(info);
      if(d.can_manage&&v.audience==='Whitelist')this.body.append(this.button('管理观看名单',()=>this.history('Viewers')));
      this.body.append(this.button('查看操作历史',()=>this.history('Events')));
      if(r.review_note){const review=this.card('课程审核说明');review.append(el('p',r.review_note,'rl-prose'));this.body.append(review);}
    });}
    action(action){
      const d=this.course,labels={submit:'提交独立审核',approve:'审核发布',return:'退回课程',start:'开启直播',finish:'结束直播',publish_replay:'审核开放回放',cancel:'取消课程',withdraw:'撤回发布'};
      const fields=[this.field('reason',action==='approve'?'发布核对说明':'办理说明','','Small Text')];
      if(action==='submit')fields.unshift({fieldname:'reviewer',fieldtype:'Select',label:'指定审核人',options:[{value:'',label:''},...this.context.reviewers.filter(u=>![d.course.created_by,d.course.last_edited_by].includes(u)).map(u=>({value:u,label:frappe.utils.escape_html(u)}))],reqd:1});
      this.dialog(labels[action],fields,async values=>{const r=await this.api('change_course',{name:d.course.name,expected_modified:d.course.modified,expected_state_token:d.change_token,action,reason:values.reason,assigned_reviewer:values.reviewer});await this.open(r.course.name);});
    }
    history(kind,page=1){return this.perform(async()=>{
      this.closePlayer();const name=this.course.course.name,d=await this.api('get_history',{name,kind,page_number:page});this.body.replaceChildren();
      const card=this.card(kind==='Viewers'?'观看名单':'操作历史');card.append(this.button('返回课程',()=>this.open(name)));
      if(kind==='Viewers'&&this.course.can_manage&&!['Withdrawn','Cancelled'].includes(this.course.course.status))card.append(this.button('添加学员',()=>this.viewerForm()));
      for(const r of d.rows){const row=el('div','','rl-record');
        if(kind==='Viewers'){row.append(el('strong',r.user),el('p',`${r.status==='Active'?'已授权':'已撤回'} · 有效至 ${r.valid_until}`),el('p',r.reason,'rl-prose'));if(r.status==='Active')row.append(this.button('撤回该学员',()=>this.dialog('撤回观看授权',[this.field('reason','撤回依据','','Small Text')],async v=>{await this.api('revoke_viewer',{name,grant_name:r.name,reason:v.reason});await this.history('Viewers');})));}
        else row.append(el('strong',r.action),el('p',`${r.actor} · ${r.event_time}`),el('p',r.reason,'rl-prose'));
        card.append(row);
      }
      if(!d.rows.length)card.append(el('p','暂无记录。','rl-status'));this.body.append(card);this.pager(page,d.has_more,n=>this.history(kind,n));
    });}
    viewerForm(){const name=this.course.course.name;this.dialog('添加观看学员',[
      this.field('user','学员登录账号'),this.field('valid_until','授权截止日期',this.course.content.review_due_on,'Date'),this.field('reason','授权依据','','Small Text')],async(v,key)=>{await this.api('add_viewer',{name,user:v.user,valid_until:v.valid_until,reason:v.reason,request_id:key});await this.history('Viewers');});}
    ingest(){
      const name=this.course.course.name;this.perform(async()=>{const r=await frappe.call({method:'rehab.live_ingest.get_ingest',args:{name}}),d=r.message;
        const dialog=new frappe.ui.Dialog({title:'采集接入说明',fields:[{fieldname:'content',fieldtype:'HTML'}]});
        const host=dialog.fields_dict.content.$wrapper[0];host.replaceChildren(el('p','由本课程启用的执行人员在采集端运行医院部署的推流工具。账号密钥在采集端配置，不在课程页显示。'),el('p','课程编号：'+name),el('p','下一个分片序号：'+d.next_sequence),el('p','首次采集从0开始；网络续传保留完整清单，采集源重启使用新的时间线及接收端返回序号。'));
        const code=el('pre',`python rehab_live_publish.py --course ${name} --playlist stream.m3u8 --finish`);host.append(code);dialog.show();
      });
    }
  }
  window.RehabLiveAdmin=LiveAdmin;
})();

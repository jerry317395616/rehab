(() => {
  if(window.RehabSchedulingLimits)return;
  const C=window.rehab_clinical,{el,button,field,linkField:nativeLinkField,notice,panel,pairs,table,errorMessage}=C;
  const linkField=(label,doctype,value='')=>{
    const f=nativeLinkField(label,doctype,value);let selected=null;
    // Native Link formats an account as its display name asynchronously.
    // Retain the selected source identity until the user actually changes it;
    // a fast blur must never submit the display name as the account identifier.
    f.control.$input.on('input',()=>selected=null);
    f.control.$input.on('awesomplete-select',event=>{
      selected=null;
      const item=f.control.awesomplete?.get_item?.(event.originalEvent?.text?.value);
      if(item&&typeof item.value==='string'&&!item.action&&!item.value.includes('__link_option'))selected={id:item.value,label:f.control.get_translated(item.label||item.value)};
    });
    const get=f.get;f.get=()=>{
      const visible=f.control.get_label_value();
      return selected&&(visible===selected.id||visible===selected.label)?selected.id:get();
    };return f;
  };
  const api=(name,args={})=>C.api('rehab.cross_order_api.'+name,args);
  const labels={Draft:'草稿','Pending Review':'待独立审核',Published:'已审核发布',Rejected:'已退回',Withdrawn:'已停止'};
  const f=(label,type,value='',options)=>field(label,{type,value,options});
  class Limits {
    constructor(wrapper){this.page=frappe.ui.make_app_page({parent:wrapper,title:'跨医嘱频次规则',single_column:true});this.root=el('div','rehab-clinical rc-stack rc-cross-order-limits');this.page.main.append(this.root);this.generation=0;this.pageNumber=1;}
    hide(){this.generation++;this.root.replaceChildren();}
    go(name=''){frappe.set_route('rehab-scheduling-limits',...(name?[name]:[]));}
    async show(){
      const ticket=++this.generation;this.root.replaceChildren(notice('正在核对当前权限与规则版本…'));
      try{
        this.options=await api('get_options');const route=frappe.get_route(),name=route[1];
        if(ticket!==this.generation)return;
        this.root.replaceChildren();const nav=el('div','rc-actions');nav.append(button('规则列表',()=>{this.go();this.list();}),button('刷新',()=>this.show()));
        if(this.options.can_create)nav.append(button('新增规则',()=>this.editor()));this.root.append(nav);this.body=el('div','rc-stack');this.root.append(this.body);
        if(name&&name!=='new'){const data=await api('get_rule',{name});if(ticket===this.generation)this.detail(data);}
        else if(name==='new')this.editor();else await this.list();
      }catch(e){if(ticket===this.generation)this.root.replaceChildren(notice(errorMessage(e),true));}
    }
    async act(operation){
      if(this.busy)return;this.busy=true;this.message?.replaceChildren();const buttons=[...this.root.querySelectorAll('button')];buttons.forEach(b=>b.disabled=true);
      try{await operation();}catch(e){
        if(e?.status===403||e?.responseJSON?.exc_type==='PermissionError'){this.root.replaceChildren(notice(errorMessage(e),true));}
        else if(this.message?.isConnected)this.message.replaceChildren(notice(errorMessage(e),true));else frappe.msgprint(errorMessage(e));
      }finally{this.busy=false;buttons.forEach(b=>{if(b.isConnected)b.disabled=false;});}
    }
    async list(){
      const ticket=this.generation;this.body.replaceChildren(notice('正在读取规则…'));
      try{
        const data=await api('get_rules',{company:this.company||null,page_number:this.pageNumber});if(ticket!==this.generation)return;
        this.body.replaceChildren();this.message=el('div');this.body.append(this.message);
        const box=panel('院内项目组合计规则',this.options.notice),company=linkField('机构筛选','Company',this.company||'');
        box.body.append(company.wrap,button('查询',()=>this.act(async()=>{await company.ready;this.company=company.get();this.pageNumber=1;await this.list();})));
        box.body.append(table(['规则','机构','版本','状态','操作'],data.rules,r=>[r.title,r.company,r.version,`${labels[r.status]||r.status}${r.status==='Published'&&!r.is_current?' · 历史版本':''}`,button('查看规则',()=>this.go(r.name))]));
        if(!data.rules.length)box.body.append(notice('当前机构权限内没有规则。系统不会自动添加临床剂量限制。'));
        const nav=el('div','rc-actions');if(data.page>1)nav.append(button('上一页',()=>this.act(async()=>{this.pageNumber--;await this.list();})));if(data.has_more)nav.append(button('下一页',()=>this.act(async()=>{this.pageNumber++;await this.list();})));box.body.append(nav);this.body.append(box.root);
      }catch(e){if(ticket===this.generation)this.body.replaceChildren(notice(errorMessage(e),true));}
    }
    editor(value=null,draft=null,base=null){
      if(!this.options.can_create)return;
      const v=value||{},box=panel(draft?'修改未提交规则':'制定跨医嘱频次规则','院方明确填写限制及依据，由另一名临床人员独立审核。这里只核对本系统已登记记录；不会替代医嘱、签章或医保。');
      this.body.replaceChildren(box.root);this.message=el('div');box.body.append(this.message);const grid=el('div','rc-grid');box.body.append(grid);
      const title=f('规则名称','text',v.title||''),company=linkField('所属机构','Company',v.company||''),project=linkField('添加治疗项目','Therapy Type'),selected=new Set(v.therapy_types||[]),chips=el('div','rc-stack');
      const redraw=()=>{chips.replaceChildren();for(const name of selected){const row=el('div','rc-actions');row.append(el('span','',name),button('移除 '+name,()=>{selected.delete(name);redraw();}));chips.append(row);}if(!selected.size)chips.append(notice('尚未选择治疗项目。'));};redraw();
      const kind=f('周期方式','select',v.period_kind||'',[{value:'',label:'请选择'},{value:'Calendar',label:'固定日历周期'},{value:'Rolling',label:'滚动时间窗'}]),days=f('周期天数','number',v.period_days??''),limit=f('项目组合计次数上限','number',v.period_limit??''),gap=f('上次结束后最少间隔分钟','number',v.gap_minutes??''),from=f('生效日期','date',v.valid_from||''),to=f('结束日期','date',v.valid_to||''),review=f('复审期限','date',v.review_due_on||''),basis=f('院内制度及临床审核依据','textarea',v.basis||'');
      grid.append(title.wrap,company.wrap,kind.wrap,days.wrap,limit.wrap,gap.wrap,from.wrap,to.wrap,review.wrap);box.body.append(project.wrap,button('加入项目组',()=>this.act(async()=>{await project.ready;const name=project.get();if(!name)throw Error('请先选择治疗项目。');if(selected.size>=100&&!selected.has(name))throw Error('每组最多100个项目。');selected.add(name);redraw();})),chips,basis.wrap);
      box.body.append(notice('固定周期从生效日期起划分，滚动周期不在午夜重置。同一患者组内不同医嘱与项目共同计数。发布前的服务按当时版本核对，停止后不会回退旧版。'));
      const request='shared_limit_'+crypto.randomUUID().replaceAll('-','');box.body.append(button('保存规则草稿',()=>this.act(async()=>{
        await company.ready;const payload={schema:'rehab-cross-order-limit-v1',company:company.get(),title:title.input.value,therapy_types:[...selected],period_kind:kind.input.value,period_days:days.input.value,period_limit:limit.input.value,gap_minutes:gap.input.value,valid_from:from.input.value,valid_to:to.input.value,review_due_on:review.input.value,basis:basis.input.value,history_scope:'LocalOnly'};
        const data=draft?await api('save_draft',{name:draft.name,expected_modified:draft.modified,value:payload}):await api('create',{value:payload,request_id:request,base});
        if(frappe.get_route()[1]!==data.rule.name)this.go(data.rule.name);else this.detail(data);
      }),true));
    }
    detail(data){
      const d=data.rule,v=data.value,box=panel(d.title,`第${d.version}版 · ${labels[d.status]||d.status}${d.status==='Published'&&!data.is_current?' · 历史版本':''}`);this.body.replaceChildren(box.root);this.message=el('div');box.body.append(this.message);
      box.body.append(pairs([['机构',d.company],['制定人',C.userName(d.created_by)],['周期方式',v.period_kind==='Rolling'?'滚动时间窗':'固定日历周期'],['合计限制',`${v.period_days}天最多${v.period_limit}次`],['结束后间隔',`${v.gap_minutes}分钟`],['生效日期',v.valid_from],['结束日期',v.valid_to],['复审期限',v.review_due_on],['实际发布时间',d.published_at],['实际停止时间',d.withdrawn_at]]),el('p','',`组内治疗项目：${v.therapy_types.join('、')}`),el('p','',`院内依据：${v.basis}`),notice('本系统本地排程与实际记录合计核对；不证明外部HIS数据完整，不授予治疗、签章或计费权限。'));
      const actions=el('div','rc-actions');box.body.append(actions);
      if(data.can_edit){actions.append(button('修改草稿',()=>this.editor(v,d)));const reviewer=linkField('独立临床审核人','User');box.body.append(reviewer.wrap,button('提交独立审核',()=>this.act(async()=>{await reviewer.ready;this.detail(await api('submit',{name:d.name,expected_modified:d.modified,reviewer:reviewer.get()}));}),true));}
      if(data.can_review){const reason=f('临床审核结论','textarea');box.body.append(reason.wrap);for(const [label,decision] of [['审核并发布','publish'],['退回修改','reject']])box.body.append(button(label,()=>this.act(async()=>this.detail(await api('review',{name:d.name,expected_modified:d.modified,decision,reason:reason.input.value}))),decision==='publish'));}
      if(data.can_withdraw){const reason=f('停止当前版本的依据','textarea');box.body.append(reason.wrap,button('停止当前版本',()=>this.act(async()=>this.detail(await api('withdraw',{name:d.name,expected_modified:d.modified,reason:reason.input.value})))));}
      if(this.options.can_create)actions.append(button('复制为新版本',()=>this.editor(v,null,d.name)));
      if(d.review_note)box.body.append(el('p','',`审核结论：${d.review_note}`));if(d.withdraw_reason)box.body.append(el('p','',`停止依据：${d.withdraw_reason}`));
      const history=panel('版本操作记录','保留实际操作人、时间与依据，历史不覆盖；手机可横向滑动表格。');box.body.append(history.root);this.history(d.name,history.body,1);
    }
    async history(name,root,page){
      root.replaceChildren(notice('正在读取记录…'));try{const data=await api('get_events',{name,page_number:page});if(!root.isConnected)return;
        const actions={Created:'创建草稿',DraftUpdated:'修改草稿',Submitted:'提交审核',Published:'审核发布',Rejected:'审核退回',Withdrawn:'停止使用'};root.replaceChildren(table(['操作','人员','时间','依据'],data.events,r=>[actions[r.action]||r.action,C.userName(r.actor),r.event_time,r.reason]));const nav=el('div','rc-actions');if(data.page>1)nav.append(button('上一页记录',()=>this.history(name,root,data.page-1)));if(data.has_more)nav.append(button('下一页记录',()=>this.history(name,root,data.page+1)));root.append(nav);
      }catch(e){if(root.isConnected)root.replaceChildren(notice(errorMessage(e),true));}
    }
  }
  window.RehabSchedulingLimits=Limits;
})();

/* Explicit payment routing with independent administrative review. */
(() => {
  if(window.RehabFunding)return;
  const C=window.rehab_clinical,{el,field,button,panel,pairs,table,notice,errorMessage}=C;
  const labels={control:'机构支付管控',enforcement:'医保实时校验启用',binding:'医嘱支付关联',allocation:'已发生服务额度分配',Draft:'草稿','Pending Review':'待独立核对',Verified:'已核对',Rejected:'已拒绝',Withdrawn:'已停止',Required:'强制核对',Suspended:'经审核暂停',Insured:'医保分类','Self Pay':'已核对自费'};
  const label=x=>labels[x]||x||'—',id=()=>crypto.randomUUID().replaceAll('-','');
  const api=async(m,a={})=>{const r=await fetch('/api/method/rehab.funding_api.'+m,{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json','X-Frappe-CSRF-Token':frappe.csrf_token},body:JSON.stringify(a)}),d=await r.json();C.registerUserNames(d._rehab_user_names);if(!r.ok||d.exc_type||d.message===undefined)throw d;return d.message;};
  const ack=title=>{const f=field(title,{type:'checkbox'});f.input.checked=false;f.wrap.classList.add('rc-report-choice');return f;};
  class RehabFunding{
    constructor(parent){this.p=parent;this.page=1;}
    go(...parts){this.page=1;this.p.go(...parts);}
    async show(view,name,seq){
      if(view==='funding-record'){const route=frappe.get_route();return this.detail(route[2],route[3],seq);}
      if(view==='funding-controls')return this.list('control',null,seq);
      if(view==='funding-enforcements')return this.list('enforcement',null,seq);
      if(view==='funding-new-control')return this.editor('control');
      const data=await fetch('/api/method/rehab.insurance_case_api.get_case',{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json','X-Frappe-CSRF-Token':frappe.csrf_token},body:JSON.stringify({name})}).then(r=>r.json());
      if(data.exc_type||!data.message)throw data;if(!this.p.current(seq))return;this.case=data.message.document;return this.list('binding',this.case,seq);
    }
    async list(k,caseDoc,seq){
      const box=panel(label(k),k==='enforcement'?'此配置独立于支付分类，由另一名管理人员审核后才启用。只覆盖已声明的本系统来源；HIS历史和真实CA尚未接通。':'机构启用强制核对后，医嘱、排程、执行和计费须有明确支付归属。自费仍须独立核对，不能省略医保字段放行。');this.p.body.replaceChildren(box.root);
      const company=caseDoc?.company||this.p.companyPicker.get();if(!company){box.body.append(notice('请先选择机构。'));return;}
      if(caseDoc){this.p.company=company;this.p.companyPicker.set(company);this.p.patient=caseDoc.patient;this.p.patientPicker.set(caseDoc.patient);box.body.append(button('返回本次资费分类',()=>this.go('case',caseDoc.name)));}
      const d=await api('get_records',{k,company,insurance_case:caseDoc?.name||'',page_number:this.page});if(!this.p.current(seq))return;
      if(d.can_create)box.body.append(button(k==='enforcement'?'登记实时校验启用草稿':k==='control'?'登记机构支付管控草稿':'登记本次医嘱支付关联',()=>this.editor(k,null,caseDoc),true));
      box.body.append(table(['实际对象','版本','分类或模式','期间','状态','操作'],d.records,r=>[r.document.rehab_order||r.content.title||r.document.name,r.document.version,label(r.document.mode),r.content.valid_from+' — '+r.content.valid_to,label(r.document.status),button('核对支付管控记录',()=>this.go('funding-record',k,r.document.name))]));
      if(!d.records.length)box.body.append(notice('当前来源范围内没有已登记记录。'));if(this.page>1)box.body.append(button('上一页支付记录',()=>{this.page--;this.p.show();}));if(d.has_more)box.body.append(button('下一页支付记录',()=>{this.page++;this.p.show();}));
    }
    async detail(k,name,seq){
      const r=await api('get_record',{k,name});if(!this.p.current(seq))return;const d=r.document,v=r.content,box=panel(label(k)+' · '+label(d.status),d.name);this.p.company=d.company;this.p.companyPicker.set(d.company);if(d.patient){this.p.patient=d.patient;this.p.patientPicker.set(d.patient);}
      if(k==='enforcement')box.body.append(notice('本版控制实时医保规则核验，独立于支付分类。提示须由本次实际操作人确认，阻断不能确认放行；原生CA、护理、资源、价格及额度校验继续生效。'),pairs([['本版历史范围',v.history_scope==='LocalOnly'?'仅本系统康复来源，不包含未接入HIS的历史':'未明确']]));
      box.body.append(pairs([['机构',d.company],['患者',d.patient],['原康复医嘱',d.rehab_order],['实际治疗任务',d.treatment_task],['本次资费分类',d.insurance_case],['项目保障关联',d.coverage_link],['本版分类或模式',label(d.mode)],['版本',d.version],['适用期间',v.valid_from+' — '+v.valid_to],['机构复核截止',v.review_due_on],['原始核对依据',v.reference],['当前来源',r.source_current?'与冻结来源一致':'已变化，须重新核对'],['实际登记人',C.userName(d.created_by)],['最近修改人',C.userName(d.last_edited_by)],['指定独立核对人',C.userName(d.reviewer)],['实际核对人',C.userName(d.reviewed_by)],['审核时间',d.reviewed_at],['实际审核依据',d.review_note],['停止依据',d.withdraw_reason]]));
      if(r.allocation_quote){const q=r.allocation_quote;box.body.append(notice('这是已发生服务的财务分配，不代表治疗前已预留额度，不补造治疗或签章。'),pairs([['原生实际治疗',q.actual_session],['本次分配数量',q.row.qty+' '+q.billing_uom],['本次医保金额',q.row.insurance_coverage_amount+' '+q.currency],['实际折后单价',q.row.rate],['项目金额',q.row.amount],['折扣百分比',q.row.discount_percentage],['保障比例百分比',q.row.coverage_percentage]]));}
      if(r.can_edit)box.body.append(button('修改未提交支付草稿',()=>this.editor(k,r)));
      if(this.p.options.can_create&&k!=='allocation')box.body.append(button('以本版建立新支付版本',()=>this.editor(k,r,null,true)));
      if(r.can_submit){const reviewer=field('指定独立支付核对人账号'),yes=ack('已核对真实机构、就诊和原始来源，申请另一名管理人员独立审核');box.body.append(reviewer.wrap,yes.wrap,button('申请支付管控独立核对',()=>this.p.perform(async()=>{await api('submit',{k,name:d.name,expected_modified:d.modified,reviewer:reviewer.input.value,confirmed:yes.input.checked});this.go('funding-record',k,d.name);}),true));}
      if(r.can_review){const reason=field('本次独立支付核对依据',{type:'textarea'}),yes=ack('本人已独立核对实际来源、期间及支付归属，确认本次处理'),run=decision=>this.p.perform(async()=>{await api('review',{k,name:d.name,expected_modified:d.modified,decision,reason:reason.input.value,confirmed:yes.input.checked});this.go('funding-record',k,d.name);});box.body.append(reason.wrap,yes.wrap,button('独立核对通过本版支付记录',()=>run('approve'),true),button('拒绝本次支付记录',()=>run('reject')));}
      if(r.can_withdraw){const reason=field('停止本版后续使用的实际依据',{type:'textarea'});box.body.append(reason.wrap,button('停止本版支付记录后续使用',()=>this.p.perform(async()=>{await api('withdraw',{k,name:d.name,expected_modified:d.modified,reason:reason.input.value});this.go('funding-record',k,d.name);})));}
      const history=el('div');let page=1;const load=()=>this.p.perform(async()=>{const h=await api('get_history',{k,name:d.name,page_number:page});if(!this.p.current(seq))return;history.replaceChildren(table(['时间','实际操作人','事件','原始依据'],h.events,x=>[x.event_time,C.userName(x.actor),x.action,x.reason]));if(page>1)history.append(button('较近的支付回执',()=>{page--;load();}));if(h.has_more)history.append(button('较早的支付回执',()=>{page++;load();}));});box.body.append(button('查看原始支付核对回执',load),history,notice('支付核对或额度分配不构成医保政策通过，也不替代医嘱、CA、护理和实际执行条件。'));this.p.body.replaceChildren(box.root);
    }
    editor(k,data=null,caseDoc=null,copy=false,allocationContext=null){
      ++this.p.seq;if(!this.p.options.can_create)throw Error('当前岗位不能登记支付草稿。');const institution=['control','enforcement'].includes(k),v=data?structuredClone(data.content):{schema:k==='enforcement'?'rehab-insurance-enforcement-v1':'rehab-funding-'+k+'-v1',company:caseDoc?.company||allocationContext?.company||this.p.companyPicker.get(),valid_from:'',valid_to:'',reference:''};
      const box=panel(label(k)+'草稿','填写实际来源和明确期间，另一名管理人员核对后才生效。'),fields={},sources={};sources.company=this.p.nativePicker('本版支付机构','Company',v.company);box.body.append(sources.company.wrap);
      const put=(key,title,config={})=>{fields[key]=field(title,{value:v[key]||'',...config});box.body.append(fields[key].wrap);};
      if(institution){put('title',k==='enforcement'?'本版实时校验配置名称':'本版机构支付管控名称');put('mode',k==='enforcement'?'本版实时校验启用模式':'本版机构支付管控模式',{options:[{value:'',label:'请选择'},{value:'Required',label:'强制核对'},{value:'Suspended',label:'经审核暂停'}]});put('review_due_on',k==='enforcement'?'本版实时校验复核截止':'本版机构支付复核截止',{type:'date'});if(k==='enforcement')put('history_scope','本版实际历史覆盖范围',{options:[{value:'',label:'请明确选择'},{value:'LocalOnly',label:'仅本系统康复来源（未接入HIS历史）'}]});}
      else if(k==='binding'){
        const c=caseDoc||{name:v.insurance_case,patient:v.patient,company:v.company};v.patient=c.patient;v.insurance_case=c.name;box.body.append(pairs([['本次患者',v.patient],['本次资费分类',v.insurance_case]]));sources.order=this.p.picker('本次支付关联康复医嘱',v.rehab_order||'',async(search,page)=>{const d=await api('search_orders',{insurance_case:v.insurance_case,search,page_number:page});return {rows:d.orders.map(x=>({...x,display:x.name+' · '+x.therapy_type+' · '+x.status})),has_more:d.has_more};});box.body.append(sources.order.wrap);
      }else{
        if(allocationContext)for(const key of ['company','patient','treatment_task','coverage_link','valid_from','valid_to'])v[key]=allocationContext[key];box.body.append(pairs([['已完成实际任务',v.treatment_task],['本次患者',v.patient],['本次项目保障关联',v.coverage_link]]),notice('只为已提交且已完成、没有原收费的真实服务申请财务分配。不会补造治疗前预留。'));
      }
      put('valid_from','本次支付适用开始日',{type:'date'});put('valid_to','本次支付适用结束日',{type:'date'});put('reference','本次支付核对的实际原始依据',{type:'textarea'});
      if(!institution||data)sources.company.lock();if(data&&k==='binding')sources.order.lock();if(k==='allocation'){fields.valid_from.input.readOnly=true;fields.valid_to.input.readOnly=true;}
      const request=id();box.body.append(button(k==='enforcement'?'保存实时校验配置草稿':'保存支付管控草稿',()=>this.p.perform(async()=>{const content={...v,...Object.fromEntries(Object.entries(fields).map(([key,f])=>[key,f.input.value])),company:sources.company.get()};if(k==='binding')content.rehab_order=sources.order.get();const updating=data&&!copy,r=await api(updating?'update':'create',updating?{k,name:data.document.name,expected_modified:data.document.modified,content}:{k,content,request_id:request});this.go('funding-record',k,r.document.name);}),true),button(institution?'返回机构配置':'返回支付分类',()=>this.go(institution?(k==='enforcement'?'funding-enforcements':'funding-controls'):'case',institution?'':v.insurance_case||allocationContext?.insurance_case||data?.document.insurance_case)));this.p.body.replaceChildren(box.root);
    }
  }
  window.RehabFunding=RehabFunding;
})();

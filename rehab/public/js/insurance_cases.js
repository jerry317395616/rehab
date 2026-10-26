/* Native episode funding classification. No clinical, billing or payer approval. */
(() => {
  if (window.RehabInsuranceCases) return;
  const C=window.rehab_clinical,{el,field,button,panel,pairs,table,notice,errorMessage}=C;
  const labels={Draft:'草稿','Pending Review':'待独立核对',Published:'适用配置已审核',Verified:'资费分类已核对',Rejected:'已拒绝',Withdrawn:'已停止使用',Insured:'医保资费分类','Self Pay':'院方核对自费','Inpatient Record':'原生住院记录','Patient Appointment':'原生门诊预约','Patient Encounter':'原生门诊接诊',
    'Applicability drafted':'登记草稿','Applicability draft updated':'修改草稿','Applicability review requested':'申请独立核对','Applicability review approve':'独立核对通过','Applicability review reject':'独立核对拒绝','Applicability withdrawn':'停止后续使用'};
  const label=x=>labels[x]||x||'—',id=()=>crypto.randomUUID().replaceAll('-','');
  const choices=xs=>[{value:'',label:'请选择'},...xs.map(x=>({value:x,label:label(x)}))];
  const ack=title=>{const f=field(title,{type:'checkbox'});f.input.checked=false;f.wrap.classList.add('rc-report-choice');return f;};
  const api=async(method,args={},namespace='insurance_case')=>{const r=await fetch('/api/method/rehab.'+namespace+'_api.'+method,{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json','X-Frappe-CSRF-Token':frappe.csrf_token},body:JSON.stringify(args)}),data=await r.json();C.registerUserNames(data._rehab_user_names);if(!r.ok||data.exc_type||data.message===undefined)throw data;return data.message;};
  class RehabInsuranceCases {
    constructor(wrapper){this.page=frappe.ui.make_app_page({parent:wrapper,title:'医保适用与患者分类',single_column:true});this.root=el('div','rehab-clinical rc-insurance');this.page.main.append(this.root);this.seq=0;this.p=1;}
    hide(){this.active=false;this.seq++;}
    current(seq){return this.active&&seq===this.seq&&frappe.get_route()[0]==='rehab-insurance-cases';}
    go(...parts){this.p=1;const route=['rehab-insurance-cases',...parts.filter(Boolean)];if(JSON.stringify(route)===JSON.stringify(frappe.get_route()))this.show();else frappe.set_route(...route);}
    async perform(fn){if(this.busy)return;this.busy=true;try{await fn();}catch(e){if(this.active)this.message.replaceChildren(notice(errorMessage(e),true));}finally{this.busy=false;if(this.reload){this.reload=false;this.show();}}}
    async show(){if(this.busy){this.reload=true;return;}this.active=true;const seq=++this.seq;this.message=el('div');this.body=el('div');this.root.replaceChildren(this.message,this.body);
      try{const options=await api('get_options',{},'insurance');if(!this.current(seq))return;this.options=options;
        const bar=el('div','rc-actions');this.companyPicker=this.nativePicker('资费核对机构','Company',this.company||'',v=>this.company=v);this.patientPicker=this.patientField('本次患者',this.patient||'',()=>this.companyPicker.get(),v=>this.patient=v);
        bar.append(this.companyPicker.wrap,this.patientPicker.wrap,button('患者本次资费分类',()=>this.go()),button('机构适用配置',()=>this.go('scopes')),button('机构支付管控',()=>this.go('funding-controls')),button('医保目录与规则',()=>frappe.set_route('rehab-insurance')));
        if(options.can_read_enforcement)bar.append(button('医保实时校验启用',()=>this.go('funding-enforcements')));
        if(options.can_create)bar.append(button('新建机构适用版本',()=>this.go('new-scope')),button('登记本次资费分类',()=>this.go('new-case')));
        this.root.prepend(bar,notice('此入口记录院方核对的适用范围、资费分类和项目保障关联。项目关联内可核对实际任务的额度预留、计价及收费台账；完整诊疗合规与医保联网审批仍需另行核验。'));
        const [,view,name]=frappe.get_route();
        if(view==='history-record'){if(!this.history)this.history=new window.RehabInsuranceHistory(this);await this.history.show(name,seq);}
        else if(view==='check-record'){if(!this.checks)this.checks=new window.RehabInsuranceChecks(this);await this.checks.show(name,seq);}
        else if((view||'').startsWith('funding-')){if(!this.funding)this.funding=new window.RehabFunding(this);await this.funding.show(view,name,seq);}
        else if(['coverage','coverage-record','new-coverage'].includes(view)){if(!this.coverage)this.coverage=new window.RehabInsuranceCoverage(this);await this.coverage.show(view,name,seq);}
        else if(view==='new-scope'||view==='new-case'){if(!options.can_create)throw Error('当前岗位不能登记配置草稿。');this.editor(view==='new-scope'?'scope':'case');}
        else if(view==='scope'||view==='case')await this.detail(view,name,seq);
        else await this.list(view==='scopes'?'scope':'case',seq);
      }catch(e){if(this.current(seq))this.message.replaceChildren(notice(errorMessage(e),true));}
    }
    picker(title,initial,query,onChange){const wrap=el('div','rc-source-picker'),f=field(title,{value:initial||''}),results=el('div');let page=1,ticket=0;
      const changed=()=>{ticket++;results.replaceChildren();if(onChange)onChange(f.input.value.trim());};f.input.addEventListener('input',changed);
      const load=async()=>{const seq=this.seq,token=++ticket;try{const data=await query(f.input.value.trim(),page);if(!this.current(seq)||token!==ticket||!wrap.isConnected)return;results.replaceChildren();for(const r of data.rows)results.append(button(r.display||r.title||r.name,()=>{f.input.value=r.name;changed();}));if(!data.rows.length)results.append(el('p','rc-muted','当前权限范围内没有匹配来源。'));if(page>1)results.append(button('上一组匹配来源',()=>{page--;load();}));if(data.has_more)results.append(button('下一组匹配来源',()=>{page++;load();}));}catch(e){if(this.current(seq)&&token===ticket&&wrap.isConnected)results.replaceChildren(notice(errorMessage(e),true));}};
      wrap.append(f.wrap,button('查找'+title,()=>{page=1;load();}),results);return {wrap,get:()=>f.input.value.trim(),set:v=>{f.input.value=v||'';changed();},lock:()=>{f.input.readOnly=true;wrap.querySelector('button').disabled=true;}};
    }
    nativePicker(title,kind,value,onChange){return this.picker(title,value,async(search,page)=>{const d=await api('search_source',{kind,search,page_number:page},'insurance');return {rows:d.sources,has_more:d.has_more};},onChange);}
    patientField(title,value,company,onChange){return this.picker(title,value,async(search,page)=>{const d=await api('search_patients',{company:company(),search,page_number:page});return {rows:d.patients.map(p=>({...p,display:p.patient_name+' · '+p.name})),has_more:d.has_more};},onChange);}
    async list(kind,seq){const box=panel(kind==='scope'?'机构医保适用版本':'患者本次资费分类','患者分类须绑定实际住院、门诊预约或接诊，不能仅凭患者编号声明医保或自费。');box.body.append(button('查询当前选择',()=>{this.company=this.companyPicker.get();this.patient=this.patientPicker.get();this.p=1;this.show();}));this.body.replaceChildren(box.root);
      if(!this.companyPicker.get()||(kind==='case'&&!this.patientPicker.get())){box.body.append(notice('请先选择机构'+(kind==='case'?'及患者':'')+'。'));return;}
      const d=await api(kind==='scope'?'get_scopes':'get_cases',{company:this.companyPicker.get(),...(kind==='case'?{patient:this.patientPicker.get()}:{}),page_number:this.p});if(!this.current(seq))return;
      const rows=kind==='scope'?d.scopes:d.cases;box.body.append(table(kind==='scope'?['配置名称','版本','适用期间','状态','操作']:['原生就诊','资费分类','版本','适用期间','状态','操作'],rows,r=>{const actions=el('div','rc-actions');actions.append(button('核对本版',()=>this.go(kind,r.name)));
        if(this.options.can_create&&['Pending Review','Published','Verified'].includes(r.status))actions.append(button('停止本记录后续使用',()=>{const section=el('div'),reason=field('本次停止使用依据',{type:'textarea'});section.append(reason.wrap,button('确认停止本记录',()=>this.perform(async()=>{await api('withdraw_'+kind,{name:r.name,expected_modified:r.modified,reason:reason.input.value});this.show();})),button('保留本记录',()=>section.remove()));actions.append(section);}));
        return kind==='scope'?[r.title,r.version,r.valid_from+' — '+r.valid_to,label(r.status),actions]:[label(r.episode_type)+' · '+r.episode,label(r.mode),r.version,r.valid_from+' — '+r.valid_to,label(r.status),actions];}));
      if(!rows.length)box.body.append(notice('当前机构、患者及原生来源权限范围内没有记录。'));if(this.p>1)box.body.append(button('上一页记录',()=>{this.p--;this.show();}));if(d.has_more)box.body.append(button('下一页记录',()=>{this.p++;this.show();}));
    }
    async detail(kind,name,seq){const data=await api('get_'+kind,{name});if(!this.current(seq))return;const d=data.document,c=data.content;this.company=d.company;this.companyPicker.set(d.company);if(kind==='case'){this.patient=d.patient;this.patientPicker.set(d.patient);}
      const box=panel((c.title||label(c.mode))+' · '+label(d.status),d.name);box.body.append(pairs([['机构',d.company],['版本',d.version],['适用期间',c.valid_from+' — '+c.valid_to],['原生来源摘要',data.source_current?'一致':'已变化，须重新核对'],['登记人',C.userName(d.created_by)],['最近修改人',C.userName(d.last_edited_by)],['指定审核人',C.userName(d.reviewer)],['实际审核时间',d.reviewed_at],['审核依据',d.review_note],['停止依据',d.withdraw_reason]]));
      if(kind==='scope'){box.body.append(pairs([['实际机构核对依据',c.source_reference],['院方复核截止',c.review_due_on]]),table(['原生支付方','实际统筹地区','目录系列记录'],c.bindings,r=>[r.payor,r.jurisdiction,r.policy_anchor]));if(!c.bindings.length)box.body.append(notice('本版没有医保目录映射，医保分类无法通过核对；自费分类仍须独立核对实际来源。'));}
      else box.body.append(pairs([['患者',c.patient],['原生就诊类型',label(c.episode_type)],['原生就诊记录',c.episode],['机构适用配置',c.scope],['院方资费分类',label(c.mode)],['实际统筹地区',c.jurisdiction],['原生患者保单',c.insurance_policy],['原生支付方合同',c.contract],['本次分类及期间依据',c.reference]]),notice('资费分类核对不代表项目保障已获批准；本记录不授权治疗或生成费用。'));
      if(kind==='case'){const day=field('待核对的实际服务日期',{type:'date'}),preview=el('div');box.body.append(day.wrap,button('核对服务日期适用版本',()=>this.perform(async()=>{const r=await api('preview_applicability',{company:c.company,patient:c.patient,episode_type:c.episode_type,episode:c.episode,service_on:day.input.value});if(!this.current(seq))return;preview.replaceChildren(pairs([['本服务日资费分类',label(r.mode)],['实际分类版本',r.case_name+' / '+r.case_version],['实际适用目录版本',r.policy_name?r.policy_name+' / '+r.policy_version:'自费分类无医保目录判定']]),notice('本次仅核对资费分类及目录版本，未进行诊疗或医保项目合规判定。'));})),preview);}
      if(kind==='case')box.body.append(button('本次项目保障关联',()=>this.go('coverage',d.name)),button('本次医嘱支付关联',()=>this.go('funding-bindings',d.name)));
      if(data.can_edit)box.body.append(button('修改未提交草稿',()=>this.editor(kind,data)));
      if(this.options.can_create)box.body.append(button('以本版建立新的分类版本',()=>this.editor(kind,data,true)));
      if(data.can_submit){const who=field('指定资费独立审核人账号'),yes=ack('已实际核对原生来源、资费分类及适用期间');box.body.append(who.wrap,yes.wrap,button('申请独立核对',()=>this.perform(async()=>{await api('submit_'+kind,{name:d.name,expected_modified:d.modified,reviewer:who.input.value,confirmed:yes.input.checked});this.go(kind,d.name);}),true));}
      if(data.can_review){const reason=field('本次独立核对依据',{type:'textarea'}),yes=ack('本人已独立核对真实政策、保单合同或自费分类依据'),run=decision=>this.perform(async()=>{await api('review_'+kind,{name:d.name,expected_modified:d.modified,decision,reason:reason.input.value,confirmed:yes.input.checked});this.go(kind,d.name);});box.body.append(reason.wrap,yes.wrap,button('核对通过并冻结本版',()=>run('approve'),true),button('拒绝本次分类申请',()=>run('reject')));}
      const history=el('div');let p=1;const load=()=>this.perform(async()=>{const data=await api('get_'+kind+'_history',{name:d.name,page_number:p});if(!this.current(seq))return;history.replaceChildren(table(['时间','实际操作人','事件','原始依据'],data.events,r=>[r.event_time,C.userName(r.actor),label(r.action),r.detail]));if(p>1)history.append(button('查询较近事件',()=>{p--;load();}));if(data.has_more)history.append(button('查询较早事件',()=>{p++;load();}));});box.body.append(button('查询本版操作历史',load),history);this.body.replaceChildren(box.root);
    }
    editor(kind,data=null,copy=false){++this.seq;const c=data?structuredClone(data.content):{schema:'rehab-insurance-'+kind+'-v1',company:this.companyPicker.get(),valid_from:'',valid_to:''};
      const box=panel(kind==='scope'?'机构医保适用配置草稿':'本次原生就诊资费分类草稿','保留实际核对依据并交由另一名有来源权限的人员审核。住院分类同时用于该次住院内的床旁场景。'),fields={},sources={};
      sources.company=this.nativePicker('本版资费机构','Company',c.company);box.body.append(sources.company.wrap);
      const put=(key,title,config={})=>{fields[key]=field(title,{value:c[key]||'',...config});box.body.append(fields[key].wrap);return fields[key];};
      let bindings=null;
      if(kind==='scope'){put('title','机构适用版本名称');put('source_reference','实际机构适用范围核对依据',{type:'textarea'});put('review_due_on','机构适用复核截止日',{type:'date'});bindings=this.bindingsEditor(box.body,c.bindings||[],sources.company);}
      else{
        sources.patient=this.patientField('本版患者',c.patient||this.patientPicker.get(),()=>sources.company.get());box.body.append(sources.patient.wrap);
        put('episode_type','原生就诊类型',{options:choices(['Inpatient Record','Patient Appointment','Patient Encounter'])});
        const query=kind=>async(search,page)=>{const d=await api('search_sources',{company:sources.company.get(),patient:sources.patient.get(),kind:typeof kind==='function'?kind():kind,search,page_number:page});return {rows:d.sources,has_more:d.has_more};};
        sources.episode=this.picker('本版原生就诊记录',c.episode||'',query(()=>fields.episode_type.input.value));box.body.append(sources.episode.wrap);
        fields.episode_type.input.addEventListener('change',()=>sources.episode.set(''));
        sources.scope=this.picker('已审核机构适用记录',c.scope||'',async(search,page)=>{const d=await api('get_scopes',{company:sources.company.get(),page_number:page});return {rows:d.scopes.filter(r=>r.status==='Published'&&(!search||r.name.includes(search)||r.title.includes(search))).map(r=>({...r,display:r.title+' · '+r.name})),has_more:d.has_more};});box.body.append(sources.scope.wrap);
        put('mode','本次院方资费分类',{options:choices(['Insured','Self Pay'])});const insurance=el('section'),jurisdiction=field('本次实际统筹地区',{value:c.jurisdiction||''});fields.jurisdiction=jurisdiction;
        sources.insurance_policy=this.picker('本次原生患者保单',c.insurance_policy||'',query('Patient Insurance Policy'));sources.contract=this.picker('本次原生支付方合同',c.contract||'',query('Insurance Payor Contract'));
        insurance.append(jurisdiction.wrap,sources.insurance_policy.wrap,sources.contract.wrap);box.body.append(insurance);
        const mode=()=>{insurance.hidden=fields.mode.input.value!=='Insured';};fields.mode.input.addEventListener('change',mode);mode();
        const nativeInfo=el('div');box.body.append(button('核对所选原生就诊来源',()=>this.perform(async()=>{const d=await api('get_episode_source',{company:sources.company.get(),patient:sources.patient.get(),episode_type:fields.episode_type.input.value,episode:sources.episode.get()});nativeInfo.replaceChildren(pairs([['原生来源状态',d.status],['原生开始日期',d.started_on],['原生已关联保单',d.insurance_policy],['原生已关联支付方',d.insurance_payor]]));})),nativeInfo);
        put('reference','本次资费分类及保障起始期间核对依据',{type:'textarea'});
      }
      put('valid_from','本次资费适用开始日期',{type:'date'});put('valid_to','本次资费适用结束日期',{type:'date'});
      if(data){sources.company.lock();if(kind==='case'){sources.patient.lock();sources.episode.lock();fields.episode_type.input.disabled=true;}}
      const request=id();box.body.append(button('保存资费核对草稿',()=>this.perform(async()=>{const content={...c,...Object.fromEntries(Object.entries(fields).map(([k,f])=>[k,f.input.value])),...Object.fromEntries(Object.entries(sources).map(([k,f])=>[k,f.get()]))};if(kind==='scope')content.bindings=bindings();else if(content.mode==='Self Pay')Object.assign(content,{jurisdiction:'',insurance_policy:'',contract:''});const updating=data&&!copy,r=await api((updating?'update_':'create_')+kind,updating?{name:data.document.name,expected_modified:data.document.modified,content}:{content,request_id:request});this.company=content.company;if(kind==='case')this.patient=content.patient;this.go(kind,r.document.name);}),true),button('返回分类查询',()=>this.go(kind==='scope'?'scopes':'')));this.body.replaceChildren(box.root);
    }
    bindingsEditor(parent,initial,company){const box=panel('支付方与统筹地区目录系列','同一支付方及统筹地区只绑定一个已独立审核的目录系列，后续版本按服务日期解析。可以不添加医保映射；已有已提交保单的患者不会因此被视为自费。'),list=el('div'),rows=[];
      const add=(value={})=>{const wrap=el('section','rc-record'),payor=this.nativePicker('适用原生支付方','Insurance Payor',value.payor||''),jurisdiction=field('适用实际统筹地区',{value:value.jurisdiction||''}),anchor=this.picker('绑定的医保目录记录',value.policy_anchor||'',async(search,page)=>{const d=await api('get_policies',{company:company.get(),payor:payor.get(),page_number:page},'insurance');return {rows:d.policies.filter(r=>r.jurisdiction===jurisdiction.input.value&&(!search||r.name.includes(search)||r.title.includes(search))).map(r=>({...r,display:r.title+' · '+r.name})),has_more:d.has_more};}),r={payor,jurisdiction,anchor};
        wrap.append(payor.wrap,jurisdiction.wrap,anchor.wrap,button('移除本项支付方映射',()=>{rows.splice(rows.indexOf(r),1);wrap.remove();}));rows.push(r);list.append(wrap);};
      initial.forEach(add);box.body.append(list,button('增加支付方及统筹地区映射',()=>add()));parent.append(box.root);return ()=>rows.map(r=>({payor:r.payor.get(),jurisdiction:r.jurisdiction.input.value,policy_anchor:r.anchor.get()}));
    }
  }
  window.RehabInsuranceCases=RehabInsuranceCases;
})();

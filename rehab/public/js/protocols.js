/* Clinician-configured recommendations and selected order sets. Literal DOM only. */
(() => {
  if (window.RehabProtocols) return;
  const C=window.rehab_clinical,{el,button,field,linkField,panel,notice,pairs,table,errorMessage}=C;
  const call=(method,args={})=>C.api('rehab.protocol_api.'+method,args), uuid=()=>crypto.randomUUID().replaceAll('-','');
  const labels={Recommendation:'治疗方案推荐','Order Set':'合并医嘱',Assessment:'评估',Treatment:'治疗',Mixed:'评估与治疗',Select:'选择部分项目',All:'全部启用项目',
    Draft:'草稿','In Review':'待临床审核',Published:'已发布',Superseded:'已有新版本',Withdrawn:'已撤回',Deleted:'已删除',
    Initial:'初期',Interim:'中期',Final:'末期','Rehab Physician':'康复医生','Rehab Therapist':'康复治疗师','Rehab Nurse':'康复护士',
    Calendar:'固定日历周期',Rolling:'滚动窗口',Required:'必须使用设备',Optional:'设备非必需','Long Term':'长期',Temporary:'临时'};
  const label=x=>labels[x]||x||'—', choices=(xs,blank=true)=>[...(blank?[{value:'',label:'请选择'}]:[]),...xs.map(x=>({value:x,label:label(x)}))];
  const check=(title,value=false)=>{const f=field(title,{type:'checkbox'});f.input.checked=value===true;return f;};
  const blankDefaults=()=>({duration_min:null,duration_max:null,period_kind:'',period_days:null,period_limit:null,gap_minutes:null,weekdays:[],equipment:''});
  const empty=kind=>({schema:'rehab-protocol-v1',title:'',kind,category:'',impairment:'',description:'',reference:'',review_due_on:'',recommend_enabled:false,recommend_default:false,
    combination:'Select',business_type:kind==='Recommendation'?'Treatment':'Mixed',assessment_dispatch:false,treatment_dispatch:false,rule:null,items:[]});
  const number=input=>input.value===''?null:Number(input.value);
  class RehabProtocols {
    constructor(wrapper){this.page=frappe.ui.make_app_page({parent:wrapper,title:'方案推荐与合并医嘱',single_column:true});this.root=el('div','rehab-clinical rc-knowledge');this.page.main.append(this.root);this.seq=0;this.filters={status:'Published'};this.pageNumber=1;this.busy=false;}
    go(...parts){const route=['rehab-protocols',...parts];if(JSON.stringify(route)===JSON.stringify(frappe.get_route()))this.show();else frappe.set_route(...route);}
    async perform(fn){if(this.busy)return;this.busy=true;this.message.replaceChildren();try{await fn();}catch(e){this.message.replaceChildren(notice(errorMessage(e),true));}finally{this.busy=false;if(this.reload){this.reload=false;this.show();}}}
    async show(){
      if(this.busy){this.reload=true;return;}const seq=++this.seq;this.root.replaceChildren();const bar=el('div','rc-actions');
      bar.append(button('方案与组套目录',()=>this.go()),button('评估结果推荐',()=>this.go('recommend')),button('刷新',()=>this.show()));this.message=el('div');this.body=el('div');this.root.append(bar,this.message,this.body);
      try{this.options=await call('get_options');if(seq!==this.seq)return;const [,view,name,source]=frappe.get_route();
        if(view==='new'){this.editor(null,name==='Order Set'?'Order Set':'Recommendation');return;}
        if(view==='recommend'){this.recommend(name);return;}
        if(view==='use'){const value=await call('get_use',{name});if(seq===this.seq)this.receipt(value);return;}
        if(view==='detail'||view==='edit'||view==='apply'){
          const data=await call('get_protocol',{name});if(seq!==this.seq)return;this.options=await call('get_options',{company:data.protocol.company});if(seq!==this.seq)return;
          if(view==='edit'&&data.can_edit)this.editor(data);else if(view==='apply'&&data.can_apply)this.applyEditor(data,source);else this.detail(data);
        }else{const data=await call('get_catalog',{...this.filters,page:this.pageNumber});if(seq===this.seq)this.catalog(data);}
      }catch(e){if(seq===this.seq)this.body.replaceChildren(notice(errorMessage(e),true));}
    }
    catalog(data){
      this.body.replaceChildren();const box=panel('治疗方案推荐与合并医嘱库','维护类型、功能障碍、评估结果区间和临床审核后的默认值。合并分派保留每份原始单据及完整来源。');
      const area=el('div','rk-form-grid'),title=field('方案检索',{value:this.filters.search||''}),kind=field('方案用途',{options:[{value:'',label:'全部用途'},...choices(['Recommendation','Order Set'],false)],value:this.filters.kind||''}),status=field('方案状态',{options:[{value:'',label:'全部状态'},...choices(['Draft','In Review','Published','Superseded','Withdrawn','Deleted'],false)],value:this.filters.status||''}),category=field('类型筛选',{value:this.filters.category||''}),impairment=field('功能障碍筛选',{value:this.filters.impairment||''});
      area.append(title.wrap,kind.wrap,status.wrap,category.wrap,impairment.wrap);box.body.append(area,button('检索方案',()=>{this.filters={search:title.input.value,kind:kind.input.value,status:status.input.value,category:category.input.value,impairment:impairment.input.value};this.pageNumber=1;this.show();}));
      if(data.can_create)box.body.append(button('新建治疗方案',()=>this.go('new','Recommendation')),button('新建合并医嘱',()=>this.go('new','Order Set')));
      box.body.append(table(['名称','用途','类型','功能障碍','状态','版本','操作'],data.protocols,r=>[r.title,label(r.kind),r.category,r.impairment,label(r.status),r.version,button('查看方案',()=>this.go('detail',r.name))]));
      if(!data.protocols.length)box.body.append(notice('当前权限和筛选范围内没有方案或合并医嘱。'));
      if(data.page>1)box.body.append(button('上一页',()=>{this.pageNumber--;this.show();}));if(data.has_more)box.body.append(button('下一页',()=>{this.pageNumber++;this.show();}));this.body.append(box.root);
    }
    detail(data){
      const p=data.protocol,c=data.content;this.body.replaceChildren();const box=panel(p.title,label(p.kind));
      box.body.append(pairs([['机构',p.company],['状态',label(p.status)],['版本',p.version],['类型',p.category],['功能障碍',p.impairment],['复审日期',p.review_due_on],['组合方式',label(c.combination)],['医嘱业务类型',label(c.business_type)],['作者',C.userName(p.created_by)],['最近编辑人',C.userName(p.last_edited_by)],['指定审核人',C.userName(p.reviewer)],['审核意见',p.review_note]]),el('p','',c.description),el('p','',c.reference));
      if(c.rule)box.body.append(pairs([['推荐量表',c.rule.template],['量表版本',c.rule.template_digest],['匹配总分',`${c.rule.minimum} 至 ${c.rule.maximum}（含边界）`],['启用推荐',c.recommend_enabled?'是':'否'],['默认推荐',c.recommend_default?'是':'否']]));
      box.body.append(pairs([['允许评估分派',c.assessment_dispatch?'是':'否'],['允许治疗草稿',c.treatment_dispatch?'是':'否']]));
      box.body.append(table(['项目','业务','量表或治疗项目','默认次数或阶段','默认选择'],c.items,r=>[r.title,label(r.kind),r.template||r.therapy_type,r.kind==='Assessment'?label(r.stage):(r.sessions_planned??'未设置'),r.default_selected?'是':'否']));
      if(data.review_overdue)box.body.append(notice('已超过复审日期，停止推荐和新分派。',true));
      if(data.can_edit)box.body.append(button('编辑方案',()=>this.go('edit',p.name)));
      if(data.can_copy)box.body.append(button('复制为新版本',()=>this.editor(data,p.kind,true)));
      if(data.can_apply)box.body.append(button('选择并分派项目',()=>this.go('apply',p.name)));
      if(data.can_edit||data.can_review||data.can_remove){
        const reason=field('审核或移除说明',{type:'textarea'});box.body.append(reason.wrap);
        const run=(action,extra={})=>this.perform(async()=>{const value=await call('change_protocol',{name:p.name,expected_modified:p.modified,action,reason:reason.input.value,...extra});this.detail(value);});
        if(data.can_edit){const who=field('独立临床审核人',{options:[{value:'',label:'请选择审核人'},...this.options.reviewers.filter(u=>![p.created_by,p.last_edited_by].includes(u.name)).map(u=>({value:u.name,label:u.full_name||u.name}))]});box.body.append(who.wrap,button('提交方案审核',()=>run('submit',{assigned_reviewer:who.input.value})),button('删除方案草稿',()=>run('delete')));}
        if(data.can_review){const clinical=check('已核对临床适用范围及全部默认值'),rights=check('已核对内容依据与使用权属');box.body.append(clinical.wrap,rights.wrap,button('审核发布方案',()=>run('publish',{clinical_confirmed:clinical.input.checked,rights_confirmed:rights.input.checked}),true),button('退回方案',()=>run('return')));}
        if(p.status==='Published'&&data.can_remove)box.body.append(button('撤回方案',()=>run('withdraw')),button('从可用库删除方案',()=>run('delete')));
      }
      box.body.append(button('查看方案历史',()=>this.perform(async()=>{const v=await call('get_history',{name:p.name});this.body.append(table(['操作','人员','时间','说明'],v.events,r=>[r.action,C.userName(r.actor),r.event_time,r.reason]));})));
      this.body.append(box.root);
    }
    editor(data,kind='Recommendation',copy=false){
      this.body.replaceChildren();const source=data?.protocol,c=structuredClone(data?.content||empty(kind)),box=panel(copy?'新版本草稿':source?'编辑方案草稿':'新建'+label(kind),'只填入医院拟采用的配置和默认值。此处不记录任何患者的风险结论、签章或实际治疗结果。');
      const grid=el('div','rk-form-grid'),fields={},add=(key,title,config)=>{fields[key]=field(title,config);grid.append(fields[key].wrap);return fields[key];};
      const company=linkField('方案机构','Company',source?.company||'');if(source)company.control.df.read_only=1;grid.append(company.wrap);
      add('title','方案名称',{value:c.title});add('category','方案类型',{value:c.category});add('impairment','功能障碍',{value:c.impairment});
      add('review_due_on','方案复审日期',{type:'date',value:c.review_due_on});add('business_type','医嘱业务类型',{options:choices(['Assessment','Treatment','Mixed'],false),value:c.business_type});add('combination','组合方式',{options:choices(['Select','All'],false),value:c.combination});
      add('description','适用范围与使用说明',{type:'textarea',value:c.description});add('reference','临床依据与使用权属',{type:'textarea',value:c.reference});box.body.append(grid);
      const assessment=check('允许分派评估任务',c.assessment_dispatch),treatment=check('允许生成治疗医嘱草稿',c.treatment_dispatch);box.body.append(assessment.wrap,treatment.wrap);
      let rule=null;
      const templateChoices=[{value:'',label:'请选择量表版本'},...this.options.templates.map(t=>({value:t.name,label:t.name}))];
      if(c.kind==='Recommendation'){
        const area=panel('评估结果对应规则','区间含上下边界，按派工时冻结的量表版本匹配。功能障碍由使用者明确选择，不从患者文字资料自动推断。');
        const template=field('推荐依据量表',{options:templateChoices,value:c.rule?.template||''}),minimum=field('推荐最低总分',{type:'number',value:c.rule?.minimum??''}),maximum=field('推荐最高总分',{type:'number',value:c.rule?.maximum??''}),enabled=check('启用本方案推荐',c.recommend_enabled),preferred=check('设为匹配结果的默认推荐',c.recommend_default),version=el('p');
        let hash=c.rule?.template_digest||'';const update=()=>{hash=this.options.templates.find(t=>t.name===template.input.value)?.template_digest||'';minimum.input.value='';maximum.input.value='';version.textContent='当前绑定版本：'+(hash||'尚未选择');};
        template.input.addEventListener('change',update);version.textContent='当前绑定版本：'+(hash||'尚未选择');area.body.append(template.wrap,version,button('重新绑定当前量表版本',update),minimum.wrap,maximum.wrap,enabled.wrap,preferred.wrap);box.body.append(area.root);
        rule=()=>({value:{template:template.input.value,template_digest:hash,minimum:number(minimum.input),maximum:number(maximum.input)},enabled:enabled.input.checked,preferred:preferred.input.checked});
      }
      const items=[],list=el('div');box.body.append(el('h4','','方案项目与默认值'),list);
      const addItem=(kind,initial={})=>{
        if(items.length>=30){this.message.replaceChildren(notice('每个方案最多 30 个项目。',true));return;}
        const r={key:initial.key||'i_'+uuid().slice(0,20),kind,wrap:el('section','rk-block'),f:{}};r.wrap.append(el('h5','',label(kind)+'项目'));
        const put=(key,title,config)=>{r.f[key]=field(title,config);r.wrap.append(r.f[key].wrap);return r.f[key];};
        put('title','项目显示名称',{value:initial.title||''});r.selected=check('默认勾选此项目',initial.default_selected);r.wrap.append(r.selected.wrap);
        if(kind==='Assessment'){
          const t=put('template','评估项目量表',{options:templateChoices,value:initial.template||''});r.hash=initial.template_digest||'';const update=()=>{r.hash=this.options.templates.find(x=>x.name===t.input.value)?.template_digest||'';};t.input.addEventListener('change',update);r.wrap.append(button('绑定评估项目当前版本',update));
          put('stage','默认评估阶段',{options:choices(['Initial','Interim','Final']),value:initial.stage||''});put('role','评估执行角色',{options:choices(['Rehab Physician','Rehab Therapist','Rehab Nurse']),value:initial.role||''});
        }else{
          put('therapy_type','默认治疗项目',{options:[{value:'',label:'请选择治疗项目'},...this.options.therapies.map(x=>({value:x.name,label:x.name}))],value:initial.therapy_type||''});
          put('sessions_planned','默认治疗次数（可留空）',{type:'number',value:initial.sessions_planned??''});put('frequency','默认频次说明（可留空）',{value:initial.frequency||''});put('clinical_notes','默认医嘱内容（可留空）',{type:'textarea',value:initial.clinical_notes||''});put('order_term','默认医嘱期限',{options:choices(['Long Term','Temporary']),value:initial.order_term||''});
          const d=initial.defaults||blankDefaults();r.defaults={};for(const [key,title]of Object.entries({duration_min:'默认单次最短分钟',duration_max:'默认单次最长分钟',period_days:'默认周期天数',period_limit:'默认周期最多次数',gap_minutes:'默认结束后最少间隔分钟'})){r.defaults[key]=field(title,{type:'number',value:d[key]??''});r.wrap.append(r.defaults[key].wrap);}
          for(const [key,title,values]of [['period_kind','默认周期口径',['Calendar','Rolling']],['equipment','默认设备需求',['Required','Optional']]]){r.defaults[key]=field(title,{options:choices(values),value:d[key]||''});r.wrap.append(r.defaults[key].wrap);}
          r.days=['一','二','三','四','五','六','日'].map((x,i)=>{const f=check('默认允许星期'+x,d.weekdays.includes(i));r.wrap.append(f.wrap);return f;});
        }
        r.wrap.append(button('移除方案项目',()=>{items.splice(items.indexOf(r),1);r.wrap.remove();}));items.push(r);list.append(r.wrap);
      };
      c.items.forEach(r=>addItem(r.kind,r));box.body.append(button('增加评估项目',()=>addItem('Assessment')),button('增加治疗项目',()=>addItem('Treatment')));
      const content=()=>{const answer=rule?.();return {...c,...Object.fromEntries(Object.entries(fields).map(([k,f])=>[k,f.input.value])),assessment_dispatch:assessment.input.checked,treatment_dispatch:treatment.input.checked,
        recommend_enabled:answer?.enabled||false,recommend_default:answer?.preferred||false,rule:answer?.value||null,items:items.map(r=>{
          const values=Object.fromEntries(Object.entries(r.f).map(([k,f])=>[k,k==='sessions_planned'?number(f.input):f.input.value]));
          return {key:r.key,kind:r.kind,default_selected:r.selected.input.checked,...values,...(r.kind==='Assessment'?{template_digest:r.hash}:{defaults:{...Object.fromEntries(Object.entries(r.defaults).map(([k,f])=>[k,['period_kind','equipment'].includes(k)?f.input.value:number(f.input)])),weekdays:r.days.flatMap((f,i)=>f.input.checked?[i]:[])}})};})};};
      const requestId=uuid();box.body.append(button('保存方案草稿',()=>this.perform(async()=>{await company.ready;const v=content(),args=source&&!copy?{name:source.name,expected_modified:source.modified,content:v}:{company:company.get(),content:v,request_id:requestId,...(copy?{copy_from:source.name}:{})};const result=await call(source&&!copy?'update_protocol':'create_protocol',args);this.go('detail',result.protocol.name);}),true));if(this.options.unavailable_templates?.length)box.body.prepend(notice('以下量表评分待核对，不能新绑定或派工：'+this.options.unavailable_templates.map(r=>r.name+'（'+r.reason+'）').join('；')));this.body.append(box.root);
    }
    recommend(sourceName=''){
      this.body.replaceChildren();const box=panel('按已归档评估推荐治疗方案','匹配已审核且未到复审期限的当前方案，默认推荐仍须由临床人员结合本次患者情况确认。');
      const source=linkField('已归档评估','Rehab Assessment Task',sourceName),category=field('本次方案类型'),impairment=field('本次功能障碍'),results=el('div');box.body.append(source.wrap,category.wrap,impairment.wrap,button('匹配治疗方案',()=>this.perform(async()=>{
        await source.ready;const data=await call('get_recommendations',{source_assessment:source.get(),category:category.input.value,impairment:impairment.input.value});results.replaceChildren(pairs([['评估',data.source.name],['量表',data.source.assessment_template],['已归档总分',data.source.total_score],['版本',data.source.template_digest]]));
        results.append(table(['方案','默认推荐','说明','操作'],data.recommendations,r=>[r.title,r.default?'是':'否',r.description,button('核对并分派',()=>this.go('apply',r.name,source.get()))]));if(!data.recommendations.length)results.append(notice('没有匹配的有效推荐；请核对类型、功能障碍、量表版本及总分区间。'));
      })),results);this.body.append(box.root);
    }
    applyEditor(data,sourceName=''){
      this.body.replaceChildren();const p=data.protocol,c=data.content,box=panel('选择项目并分派：'+p.title,'评估生成待办任务；治疗生成草稿，仍须逐份填写实际风险、临床确认及 CA 签章后才能执行或收费。');
      const patient=linkField('本次患者','Patient'),source=linkField('来源已归档评估','Rehab Assessment Task',sourceName),area=el('div');box.body.append(patient.wrap,source.wrap,button('载入分派信息',()=>this.perform(async()=>{
        await Promise.all([patient.ready,source.ready]);const opts=await call('get_use_options',{name:p.name,patient:patient.get()||undefined,source_assessment:source.get()||undefined});await patient.control.set_value(opts.patient);this.dispatchFields(box,area,data,opts,patient,source);
      })),area);this.body.append(box.root);
    }
    dispatchFields(box,area,data,opts,patient,source){
      area.replaceChildren();const p=data.protocol,c=data.content,setting=field('本次就诊场景',{options:[{value:'',label:'请选择'},{value:'Outpatient',label:'门诊'},{value:'Inpatient',label:'住院'},{value:'Bedside',label:'床旁'}]}),department=field('本次收治科室',{options:[{value:'',label:'请选择'},...opts.departments.map(x=>({value:x.name,label:x.name}))]}),reason=field('本次适用依据与调整说明',{type:'textarea'}),rows=[];
      area.append(setting.wrap,department.wrap,reason.wrap);
      const people=role=>[{value:'',label:'请选择执行人'},...opts.users.filter(u=>u.name==='Administrator'||u.roles.includes(role)).map(u=>({value:u.name,label:u.full_name||u.name}))];
      for(const item of c.items){const enabled=c[item.kind==='Assessment'?'assessment_dispatch':'treatment_dispatch'],r={item,wrap:el('section','rk-block'),f:{}};r.selected=check('选择 '+item.title,enabled&&(c.combination==='All'||item.default_selected));r.selected.input.disabled=!enabled||c.combination==='All';r.wrap.append(r.selected.wrap,el('p','',label(item.kind)+' · '+(item.template||item.therapy_type)+(enabled?'':' · 已关闭此类分派')));
        if(enabled){const put=(key,title,config)=>{r.f[key]=field(title,config);r.wrap.append(r.f[key].wrap);};
          if(item.kind==='Assessment'){put('assignee','本次评估执行人',{options:people(item.role)});put('due_date','本次评估到期日期',{type:'date'});r.wrap.append(el('p','',label(item.stage)+' · '+label(item.role)));}
          else{put('clinical_reviewer','本次临床签收医生',{options:people('Rehab Clinical Reviewer')});put('assigned_therapist','本次指定治疗师（可选）',{options:people('Rehab Therapist')});put('start_date','本次治疗开始日期',{type:'date'});put('end_date','本次治疗结束日期（可选）',{type:'date'});put('sessions_planned','本次计划治疗次数',{type:'number',value:item.sessions_planned??''});put('frequency','本次治疗频次说明',{value:item.frequency});put('clinical_notes','本次医嘱内容',{type:'textarea',value:item.clinical_notes});put('order_term','本次医嘱期限',{options:choices(['Long Term','Temporary']),value:item.order_term});r.admission=linkField('本次关联住院记录（住院或床旁）','Inpatient Record');r.wrap.append(r.admission.wrap,el('p','','结构化治疗约束将带入草稿编辑器供核对；本次临床风险尚未填写。'));}
        }rows.push(r);area.append(r.wrap);
      }
      const ack=check('已逐项核对患者、适用范围、默认值和本次分派内容'),preview=el('div');area.append(ack.wrap);
      const payload=()=>({patient:patient.get(),care_setting:setting.input.value,department:department.input.value,source_assessment:source.get(),reason:reason.input.value,acknowledged:ack.input.checked,
        selected:rows.filter(r=>r.selected.input.checked).map(r=>r.item.key),overrides:rows.filter(r=>r.selected.input.checked).map(r=>({key:r.item.key,...Object.fromEntries(Object.entries(r.f).map(([k,f])=>[k,k==='sessions_planned'?number(f.input):f.input.value])),...(r.item.kind==='Treatment'?{inpatient_record:r.admission.get(),prescription_json:null}:{})}))});
      const requestId=uuid();area.append(button('预览本次分派',()=>this.perform(async()=>{const raw=payload(),response=await call('preview_use',{name:p.name,expected_modified:p.modified,payload:raw});const fingerprint=JSON.stringify(raw);preview.replaceChildren(notice('预览通过，尚未保存任何任务或医嘱。'),table(['所选项目','业务','实际处理'],response.preview.items,r=>[r.key,label(r.kind),r.kind==='Assessment'?r.assignee+' · '+r.due_date:'生成治疗医嘱草稿']));
        preview.append(button('确认创建本批任务与医嘱草稿',()=>this.perform(async()=>{if(JSON.stringify(payload())!==fingerprint)throw Error('分派内容已更改，请重新预览。');const result=await call('apply_protocol',{name:p.name,expected_modified:p.modified,payload:raw,request_id:requestId});this.go('use',result.use.name);}),true));
      })),preview);
    }
    receipt(data){this.body.replaceChildren();const box=panel('分派已完整保存','每份医嘱保留独立临床流程；治疗草稿尚未构成可执行或可计费的授权。');box.body.append(pairs([['分派编号',data.use.name],['患者',data.use.patient],['机构',data.use.company],['方案版本',data.use.protocol],['原始评估',data.use.source_assessment],['实际分派人',C.userName(data.use.actor)],['分派时间',data.use.creation]]));for(const [key,dt,title]of [['assessments','Rehab Assessment Task','评估任务'],['orders','Rehab Order','治疗医嘱草稿']])for(const name of data.result[key])box.body.append(button(title+' '+name,()=>frappe.set_route('Form',dt,name)));this.body.append(box.root);}
  }
  window.RehabProtocols=RehabProtocols;
})();

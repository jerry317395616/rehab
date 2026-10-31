/* Bounded independent reference review of frozen screening samples. */
(() => {
  const C=window.rehab_clinical,{el,button,field,linkField,panel,notice,pairs,table}=C;
  const api=(method,args={})=>C.api('rehab.screening_validation_api.'+method,args);
  const label=x=>({Pending:'待独立审核',Reviewed:'已完成对照',Withdrawn:'已撤回',Matched:'规则匹配',NotMatched:'未匹配规则',Unknown:'数据待核对',Closed:'住院关联已关闭',Needed:'需要介入', 'Not Needed':'本次不需要介入',Uncertain:'无法判断'}[x]||x||'—');
  const pct=x=>x===null?'分母为零，无法计算':(100*x).toFixed(1)+'%';
  const proto=window.RehabScreening.prototype;
  proto.validationList=async function(seq){
    if(!this.company){this.body.replaceChildren(notice('请选择机构。'));return;}
    const data=await api('get_validations',{company:this.company,page:this.pageNo});if(seq!==this.seq)return;
    const box=panel('筛查样本验证','人工选择当前在院样本，由另一名临床人员独立判断；结果仅描述本批样本。');
    if(this.validationSelectionCompany!==this.company){this.validationSelectionCompany=this.company;this.validationSelection=new Map();}
    const selected=this.validationSelection||(this.validationSelection=new Map()),count=el('span');
    const update=()=>{count.textContent='已选 '+selected.size+' / 10 个已审核批次';};update();
    if(this.options.can_screen)box.body.append(button('新建样本验证',()=>this.go('validation-new')));
    box.body.append(count,button('汇总所选批次',()=>this.perform(async()=>{const result=await api('aggregate_validations',{names:[...selected.keys()]});this.validationAggregate(result);}),true),button('清空选择',()=>{selected.clear();this.show();}));
    box.body.append(table(['选择','规则版本','样本数','状态','抽样人','审核人','创建时间','操作'],data.validations,r=>{
      const choose=field('选择验证批次 '+r.name,{type:'checkbox'});choose.input.disabled=r.status!=='Reviewed';choose.input.checked=selected.has(r.name);
      choose.input.addEventListener('change',()=>{if(choose.input.checked){if(selected.size>=10){choose.input.checked=false;this.message.replaceChildren(notice('每次最多汇总 10 个批次。',true));return;}selected.set(r.name,true);}else selected.delete(r.name);update();});
      return [choose.wrap,r.rule,r.samples,label(r.status),C.userName(r.actor),C.userName(r.reviewer),r.creation,button('查看',()=>this.go('validation-detail',r.name))];
    }));
    this.paging(data,box.body);this.body.replaceChildren(box.root);
  };
  proto.validationAggregate=function(data){
    const x=data.summary,box=panel('多批筛查样本汇总',data.note);
    box.body.append(pairs([['机构',data.company],['规则版本',data.rule],['汇总时间',data.as_of],['抽样数',x.sample_size],['可对照数',x.compared],['规则匹配且参考需要介入',x.true_positive],['规则匹配但参考不需要介入',x.false_positive],['规则未匹配但参考需要介入',x.false_negative],['规则未匹配且参考不需要介入',x.true_negative],['筛查无法判断数',x.screening_unknown],['参考无法判断数',x.reference_uncertain],['未计入对照数（两类可重叠）',x.excluded_from_comparison],['样本内参考灵敏度',pct(x.sensitivity)],['样本内参考特异度',pct(x.specificity)],['样本内参考阳性预测值',pct(x.positive_predictive_value)]]));
    box.body.append(table(['验证批次','样本数','抽样人','审核人','选择方法','来源已变化'],data.batches,r=>[r.name,r.summary.sample_size,C.userName(r.actor),C.userName(r.reviewer),r.sample_method,r.source_changed?'是':'否']));
    box.body.append(notice('比例由全部可对照样本重新计算，并非各批百分比的平均值。来源变化不改变已完成的历史判断；请结合每批抽样方法核对适用性。'));
    box.body.append(button('下载汇总 CSV',()=>{const url=URL.createObjectURL(new Blob([data.content],{type:'text/csv;charset=utf-8'})),a=el('a');a.href=url;a.download=data.filename;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}),button('返回验证列表',()=>this.go('validation')));this.body.replaceChildren(box.root);
  };
  proto.validationNew=async function(seq){
    if(!this.company){this.body.replaceChildren(notice('请选择机构。'));return;}
    const options=await api('get_reviewers',{company:this.company});if(seq!==this.seq)return;
    const box=panel('新建筛查样本验证','人工选择 1–50 次当前在院记录。审核人提交参考判断前不显示规则结果；不能替代全院回顾性研究。');
    const rule=linkField('筛查规则版本','Rehab Screening Rule',''),who=field('独立临床审核人',{options:[{value:'',label:'请选择'},...options.reviewers.map(x=>({value:x.name,label:x.full_name||x.name}))]}),method=field('抽样范围及选择方法',{type:'textarea'}),rows=el('div'),items=[];
    box.body.append(rule.wrap,who.wrap,method.wrap,el('h4','','选择本机构当前住院记录'),rows);
    const add=value=>{if(items.length>=50){this.message.replaceChildren(notice('每批最多 50 次住院。',true));return;}const row=el('div','rc-actions'),link=linkField('住院记录','Inpatient Record',value||''),item={row,link};items.push(item);row.append(link.wrap,button('移除样本',()=>{items.splice(items.indexOf(item),1);row.remove();}));rows.append(row);};
    add();box.body.append(button('增加住院样本',()=>add()),button('冻结样本并指定审核人',()=>this.perform(async()=>{
      await Promise.all([rule.ready,...items.map(x=>x.link.ready)]);const result=await api('create_validation',{company:this.company,rule:rule.get(),selected:items.map(x=>x.link.get()),assigned_reviewer:who.input.value,sample_method:method.input.value,request_id:this.validationRequest||(this.validationRequest=crypto.randomUUID().replaceAll('-',''))});this.validationRequest=null;this.go('validation-detail',result.name);
    }),true));this.validationRequest=null;this.body.replaceChildren(box.root);
  };
  proto.validationDetail=async function(name,seq){
    const data=await api('get_validation',{name});if(seq!==this.seq)return;
    this.company=data.company;const box=panel('筛查样本验证',data.note);
    box.body.append(pairs([['状态',label(data.status)],['机构',data.company],['规则版本',data.rule],['抽样人',C.userName(data.actor)],['审核人',C.userName(data.reviewer)],['抽样时间',data.created_at],['抽样方法',data.sample_method],['当前规则有效',data.rule_active?'是':'否']]),notice('每条为抽样时冻结的实际系统来源；审核前不显示预测结果，抽样不是随机性或代表性的证明。'));
    if(data.source_changed)box.body.append(notice('部分来源已变化；历史冻结输入保留，不能继续提交本次审核，请重新抽样。',true));
    const entries=[];
    for(const item of data.samples){
      const source=item.source,block=el('div','rs-item'),v=source.vital;
      block.append(pairs([['住院号',item.admission],['患者',source.patient_name+' · '+source.patient],['科室',source.department||'未记录'],['住院诊断',source.diagnoses.join('、')||'未记录'],['入院时间',source.admitted_at],['出生日期',source.dob||'规则未使用或未记录'],['体征',v?Object.entries(v).map(([k,val])=>k+'：'+val).join('；'):'规则未使用或无可用记录'],['冻结时间',item.observed_at]]));
      if(item.source_changed)block.append(notice('当前来源已变化。',true));
      if(data.status==='Reviewed'){
        const reference=data.labels.find(x=>x.admission===item.admission);block.append(pairs([['冻结规则判断',label(item.match.state)],['独立参考判断',label(reference.reference)],['判断依据',reference.basis]]));
      }else if(data.can_review){
        const decision=field('参考判断 '+item.admission,{options:[{value:'',label:'请选择'},...['Needed','Not Needed','Uncertain'].map(x=>({value:x,label:label(x)}))]}),basis=field('参考依据 '+item.admission,{type:'textarea'});entries.push({admission:item.admission,decision,basis});block.append(decision.wrap,basis.wrap);
      }
      box.body.append(block);
    }
    if(data.status==='Reviewed'){
      const x=data.summary;box.body.append(el('h4','','本批样本对照结果'),pairs([['抽样数',x.sample_size],['可对照数',x.compared],['规则匹配且参考需要介入',x.true_positive],['规则匹配但参考不需要介入',x.false_positive],['规则未匹配但参考需要介入',x.false_negative],['规则未匹配且参考不需要介入',x.true_negative],['筛查无法判断数',x.screening_unknown],['参考无法判断数',x.reference_uncertain],['未计入对照数（两类可重叠）',x.excluded_from_comparison],['样本内参考灵敏度',pct(x.sensitivity)],['样本内参考特异度',pct(x.specificity)],['样本内参考阳性预测值',pct(x.positive_predictive_value)]]));
    }
    if(data.can_review){
      const confirm=field('已根据原始依据独立完成全部样本的参考判断',{type:'checkbox'});box.body.append(confirm.wrap,button('提交独立判断并计算',()=>this.perform(async()=>{const result=await api('review_validation',{name:data.name,expected_modified:data.modified,reference_labels:entries.map(x=>({admission:x.admission,reference:x.decision.input.value,basis:x.basis.input.value})),confirmed:confirm.input.checked});this.go('validation-detail',result.name);}),true));
    }
    if(data.can_withdraw){const reason=field('撤回原因',{type:'textarea'});box.body.append(reason.wrap,button('撤回本次验证',()=>this.perform(async()=>{await api('withdraw_validation',{name:data.name,expected_modified:data.modified,reason:reason.input.value});this.go('validation-detail',data.name);})));}
    box.body.append(button('返回样本验证列表',()=>this.go('validation')));this.body.replaceChildren(box.root);
  };
})();

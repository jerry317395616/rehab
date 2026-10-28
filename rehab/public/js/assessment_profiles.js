/* Native scale scoring governance. Clinical values are authored and independently reviewed. */
(() => {
  if (window.RehabAssessmentProfiles) return;
  const C=window.rehab_clinical,{el,field,button,panel,notice,table,pairs,errorMessage}=C;
  const labels={'Pending Review':'待独立审核',Published:'已发布',Rejected:'已拒绝',Withdrawn:'已停用',Superseded:'已被新版替代'};
  const api=(method,args={})=>C.api('rehab.assessment_profile_api.'+method,args);
  const check=title=>{const value=field(title,{type:'checkbox'});value.wrap.classList.add('rap-check');return value;};
  class Profiles {
    constructor(wrapper){this.page=frappe.ui.make_app_page({parent:wrapper,title:'量表与逐项评分规则',single_column:true});this.root=el('div','rehab-clinical rc-assessment-profiles');this.page.main.append(this.root);this.seq=0;this.p=1;}
    hide(){this.active=false;this.seq++;}
    current(seq){return this.active&&this.seq===seq&&frappe.get_route()[0]==='rehab-assessment-library';}
    async perform(fn){if(this.busy)return;this.busy=true;this.message.replaceChildren();try{await fn();}catch(e){if(this.active)this.message.replaceChildren(notice(errorMessage(e),true));}finally{this.busy=false;}}
    go(...parts){const target=['rehab-assessment-library',...parts];if(JSON.stringify(target)===JSON.stringify(frappe.get_route()))this.show();else frappe.set_route(...target);}
    async show(){
      this.active=true;const seq=++this.seq;this.message=el('div');this.body=el('div');this.root.replaceChildren(this.message,this.body);
      try{this.options=await api('options');if(!this.current(seq))return;
        const bar=el('div','rc-actions');bar.append(button('量表评分版本',()=>this.go()),button('维护原生量表',()=>frappe.set_route('List','Patient Assessment Template')),button('返回评估工作台',()=>frappe.set_route('rehab-assessments')));
        this.root.prepend(bar,notice('逐项计分仅在临床人员独立审核后用于新派工。停用后停止新派工；旧任务和归档结果保留原评分版本。不同计分算法、分数临床解释及医院标准内容须另行核定。'));
        const [,view,name]=frappe.get_route();if(view==='profile')await this.detail(name,seq);else await this.list(seq);
      }catch(e){if(this.current(seq))this.message.replaceChildren(notice(errorMessage(e),true));}
    }
    async list(seq=this.seq){
      const box=panel('原生量表及受控评分版本','沿用原生量表的读取范围。可以查看当前和历史评分版本，编制新定义后交由另一位临床人员审核。');
      const search=field('原生量表名称或编号',{value:this.template||''}),results=el('div'),versions=el('div');let sourcePage=1,token=0;
      const find=async()=>{const n=++token;try{const d=await api('templates',{search:search.input.value,page_number:sourcePage});if(!this.current(seq)||n!==token)return;results.replaceChildren();for(const r of d.templates)results.append(button(r.name,()=>{this.template=r.name;search.input.value=r.name;results.replaceChildren();}));if(!d.templates.length)results.append(notice('当前权限范围内没有匹配量表。'));if(sourcePage>1)results.append(button('上一组量表',()=>{sourcePage--;find();}));if(d.has_more)results.append(button('下一组量表',()=>{sourcePage++;find();}));}catch(e){if(this.current(seq))results.replaceChildren(notice(errorMessage(e),true));}};
      box.body.append(search.wrap,button('检索原生量表',()=>{sourcePage=1;find();}),results,button('查询量表评分版本',()=>this.perform(async()=>{this.template=search.input.value.trim();this.p=1;await load();})));
      if(this.options.can_create)box.body.append(button('编制新版逐项评分',()=>this.perform(async()=>{const name=search.input.value.trim(),d=await api('template_version',{name});if(this.current(seq))this.editor(name,d);})));box.body.append(versions);this.body.replaceChildren(box.root);
      const load=async()=>{const d=await api('get_profiles',{template:this.template||null,page_number:this.p});if(!this.current(seq))return;
        versions.replaceChildren(table(['规则','原生量表','版本','状态','制定人','操作'],d.profiles,r=>[r.title,r.template,r.version,labels[r.status],C.userName(r.created_by),button('核对评分版本',()=>this.go('profile',r.name))]));if(!d.profiles.length)versions.append(notice('当前范围没有已提交的逐项评分版本；未扩展的原生量表沿用原评分。'));if(this.p>1)versions.append(button('上一页评分版本',()=>{this.p--;this.perform(load);}));if(d.has_more)versions.append(button('下一页评分版本',()=>{this.p++;this.perform(load);}));};await load();
    }
    itemTable(content){const area=el('div','rap-items');for(const r of content.items){const section=el('section','rap-item');section.append(el('h4','',`${r.idx}. ${r.parameter}`),el('p','rc-muted',r.description));if(r.kind==='Range')section.append(el('p','',`有效分值：${r.minimum}～${r.maximum}，整数求和`));else{const list=el('ul');for(const option of r.options)list.append(el('li','',`${option.score}分：${option.label}`));section.append(list);}area.append(section);}return area;}
    async detail(name,seq){
      const d=await api('get_profile',{name});if(!this.current(seq))return;const p=d.profile,c=d.content,box=panel(p.title,labels[p.status]);
      box.body.append(pairs([['原生量表',p.template],['版本',p.version],['制定人',C.userName(p.created_by)],['独立审核人',C.userName(p.reviewer)],['审核时间',p.reviewed_at],['审核或停用依据',p.review_note],['原生量表与冻结依据',d.source_current?'一致':'已变化，不能按旧定义发布']]),el('p','',c.source_reference),this.itemTable(c));
      if(d.can_copy)box.body.append(button('以此编制新版本',()=>this.perform(async()=>{const v=await api('template_version',{name:p.template});if(this.current(seq))this.editor(p.template,v,c);})));const reason=field('本次审核或停用实际依据',{type:'textarea'});
      if(d.can_review){const clinical=check('已逐项核对计分、选项说明和适用范围'),rights=check('已核对原始评分依据及内容使用权属');
        const run=decision=>this.perform(async()=>{await api('review_profile',{name:p.name,expected_modified:p.modified,decision,reason:reason.input.value,clinical_confirmed:clinical.input.checked,rights_confirmed:rights.input.checked});await this.detail(p.name,seq);});
        const approve=button('审核发布逐项评分',()=>run('approve'),true);approve.disabled=!d.source_current;box.body.append(reason.wrap,clinical.wrap,rights.wrap,approve,button('拒绝本评分版本',()=>run('reject')));
      }else if(d.can_withdraw)box.body.append(reason.wrap);
      if(d.can_withdraw)box.body.append(button('停止后续使用本评分版本',()=>this.perform(async()=>{await api('withdraw_profile',{name:p.name,expected_modified:p.modified,reason:reason.input.value});await this.detail(p.name,seq);})));
      const history=el('div');let page=1;const load=()=>this.perform(async()=>{const data=await api('history',{name:p.name,page_number:page});if(!this.current(seq))return;history.replaceChildren(table(['时间','人员','操作','依据'],data.events,r=>[r.event_time,C.userName(r.actor),({Submitted:'制定并送审',Published:'独立审核发布',Rejected:'拒绝',Withdrawn:'停用',Superseded:'由新版替代'})[r.action]||r.action,r.reason]));if(page>1)history.append(button('更近审核记录',()=>{page--;load();}));if(data.has_more)history.append(button('更早审核记录',()=>{page++;load();}));});box.body.append(button('查询评分版本历史',load),history);this.body.replaceChildren(box.root);
    }
    editor(name,data,previous=null){
      const base=data.base_snapshot,same=previous?.base_digest===data.base_digest,box=panel('编制并提交逐项评分','绑定原生量表：'+name+'。整数区间初值来自原生量表，须逐项核对；不预填临床选项或评分解释。提交后冻结，修订另建版本。');
      const title=field('评分规则名称',{value:previous?previous.title+'（新版）':''}),reference=field('实际评分依据、适用范围及内容权属',{type:'textarea',value:previous?.source_reference||''}),reviewer=field('指定另一位临床审核人',{options:[{value:'',label:'请选择独立审核人'},...data.reviewers.map(r=>({value:r.name,label:r.label}))]});box.body.append(title.wrap,reference.wrap,reviewer.wrap);
      if(previous&&!same)box.body.append(notice('原生量表已变化，已按当前项目重新编制；未自动套用旧分值或选项。',true));
      const rows=[];
      for(const p of base.parameters){
        const initial=same?previous.items.find(r=>r.idx===p.idx):null,section=panel(`${p.idx}. ${p.parameter}`,''),description=field(`第${p.idx}项评分说明`,{type:'textarea',value:initial?.description||p.description}),kind=field(`第${p.idx}项计分方式`,{options:[{value:'Range',label:'明确整数区间'},{value:'Choices',label:'指定分值及选项说明'}],value:initial?.kind||'Range'}),area=el('div');section.body.append(description.wrap,kind.wrap,area);
        let collect;const draw=()=>{area.replaceChildren();if(kind.input.value==='Range'){const low=field(`第${p.idx}项最低分`,{type:'number',value:initial?.kind==='Range'?initial.minimum:p.minimum_score}),high=field(`第${p.idx}项最高分`,{type:'number',value:initial?.kind==='Range'?initial.maximum:p.maximum_score});area.append(low.wrap,high.wrap);collect=()=>({minimum:low.input.value===''?null:Number(low.input.value),maximum:high.input.value===''?null:Number(high.input.value),options:[]});}
          else{const list=el('div'),choices=[];const add=(v={})=>{const wrap=el('section','rc-record'),score=field(`第${p.idx}项选项分值`,{type:'number',value:v.score??''}),label=field(`第${p.idx}项选项说明`,{value:v.label||''}),r={wrap,score,label};wrap.append(score.wrap,label.wrap,button('移除此评分选项',()=>{choices.splice(choices.indexOf(r),1);wrap.remove();}));choices.push(r);list.append(wrap);};for(const v of initial?.kind==='Choices'?initial.options:[])add(v);area.append(list,button(`第${p.idx}项增加评分选项`,()=>{if(choices.length>=30){this.message.replaceChildren(notice('每项最多30个评分选项。',true));return;}add();}));collect=()=>({minimum:null,maximum:null,options:choices.map(r=>({score:r.score.input.value===''?null:Number(r.score.input.value),label:r.label.input.value}))});}};
        draw();kind.input.addEventListener('change',draw);box.body.append(section.root);rows.push(()=>({idx:p.idx,parameter:p.parameter,description:description.input.value,kind:kind.input.value,...collect()}));
      }
      const request=crypto.randomUUID().replaceAll('-','');box.body.append(button('提交本评分定义供独立审核',()=>this.perform(async()=>{const d=await api('create_profile',{template:name,expected_base_digest:data.base_digest,title:title.input.value,source_reference:reference.input.value,items:rows.map(read=>read()),reviewer:reviewer.input.value,request_id:request});this.go('profile',d.profile.name);}),true),button('返回评分版本列表',()=>this.go()));this.body.replaceChildren(box.root);
    }
  }
  window.RehabAssessmentProfiles=Profiles;
})();

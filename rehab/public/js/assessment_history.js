(() => {
  const C=window.rehab_clinical,R=window.RehabAssessmentCharts,api=(m,a)=>C.api('rehab.assessment_history_api.'+m,a);
  class History {
    constructor(owner){this.owner=owner;this.seq=0;}
    alive(token){return this.dialog?.is_visible&&token===this.seq&&this.owner.task_data?.task.name===this.anchor&&frappe.get_route()[0]==='rehab-assessments';}
    close(){this.seq++;this.dialog?.hide();this.root?.replaceChildren();}
    async open(){
      this.close();
      this.owner.reportUI.closeAll();
      this.anchor=this.owner.task_data.task.name;this.dialog=new frappe.ui.Dialog({title:'历史评估与趋势',size:'extra-large',fields:[{fieldname:'content',fieldtype:'HTML'}]});
      this.root=C.el('div','rehab-clinical ah-history');this.dialog.fields_dict.content.$wrapper[0].append(this.root);const ownDialog=this.dialog,ownRoot=this.root;ownDialog.$wrapper.on('hidden.bs.modal',()=>{if(this.dialog===ownDialog)this.seq++;ownRoot.replaceChildren();});
      const bar=C.el('div','rc-toolbar');this.scope=C.field('历史比较范围',{options:[{value:'episode',label:'所选评估同一次明确就诊；未关联时仅本条'},{value:'patient',label:'该患者在本机构全部已授权就诊及未关联记录'}],value:'episode'});this.version=C.field('历史量表版本',{options:[{value:'current',label:'与所选评估相同的冻结版本'},{value:'all',label:'查看全部版本，分别比较'}],value:'current'});
      this.output=C.el('div');bar.append(this.scope.wrap,this.version.wrap,C.button('重新读取历史',()=>this.load()));this.root.append(bar,this.output);this.scope.input.addEventListener('change',()=>this.load());this.version.input.addEventListener('change',()=>this.load());this.dialog.show();await this.load();
    }
    async load(){
      const token=++this.seq,scope=this.scope.input.value,version=this.version.input.value;this.output.replaceChildren(C.notice('正在核对原始评估、实际时间及就诊来源…'));
      try{const data=await api('get_history',{name:this.anchor,scope,version});if(!this.alive(token))return;this.output.replaceChildren(C.notice(data.scope_label+' · 医院时区 '+data.timezone+'。'+data.notice));
        if(!data.groups.length)this.output.append(C.notice('当前范围没有已归档评估。未关联就诊的任务不会自动合并为同次就诊，可主动选择全部已授权记录。'));
        for(const group of data.groups)this.group(group,scope,token,data.approved_differences||{});
      }catch(e){if(this.alive(token))this.output.replaceChildren(C.notice(C.errorMessage(e),true));}
    }
    group(group,scope,token,approvedDifferences){
      const box=C.panel(`量表版本 ${group.template_digest.slice(0,12)}${group.current?' · 与所选评估一致':''}`,`${group.records.length}份归档结果；不同版本不合并计算。`),metric=C.field('对比评分项目',{options:[{value:'0',label:'总分'},...group.parameters.map(p=>({value:String(p.idx),label:p.idx+'. '+p.parameter}))],value:'0'}),bar=C.el('div','rc-toolbar'),chart=C.el('div'),list=C.el('div');
      const dated=group.records.filter(r=>r.assessed_at),anchor=group.records.find(r=>r.name===this.anchor)?.name||(dated.at(-1)||group.records.at(-1)).name;
      bar.append(metric.wrap,C.button('打印此版本对比报告',()=>{const index=Number(metric.input.value);this.close();this.owner.reportUI.open({name:anchor,kind:'comparison',scope,metric:index});}));box.body.append(bar,chart,list);this.output.append(box.root);let current=1;
      const ordered=[...R.chronological(group.records).filter(r=>r.assessed_at).reverse(),...group.records.filter(r=>!r.assessed_at).sort((a,b)=>b.submitted_at.localeCompare(a.submitted_at))];
      const draw=()=>{if(!this.alive(token))return;const index=Number(metric.input.value),model=R.plot(chart,group.records,index,metric.input.selectedOptions[0].textContent);list.replaceChildren();
        for(const row of ordered.slice((current-1)*10,current*10)){
          const details=C.el('details','ah-record'),value=R.value(row,index),summary=C.el('summary','',`${C.label(row.stage)} · ${value==null?'无本项得分':value+'分'} · ${row.assessed_at||'实际评估时间未登记'}`),body=C.el('div','ah-record-body');
          const delta=model.differences[row.name];body.append(C.pairs([['任务编号',row.name],['系统归档',row.submitted_at],['就诊关联',row.episode.inpatient_record||row.episode.patient_encounter||'未关联就诊'],['较前一明确时间记录',delta?(delta.difference>0?'+':'')+delta.difference+'分':'—']]));
          const mapped=index===0&&approvedDifferences[row.name];
          if(mapped)body.append(C.pairs([['审核换算',`V${mapped.from_version} → V${mapped.to_version}`],['前序换算分',mapped.mapped_prior],['跨版总分差',mapped.difference],['换算依据',mapped.reference]]));
          const detail=C.el('div');body.append(detail);details.append(summary,body);list.append(details);let request=0;
          details.addEventListener('toggle',async()=>{if(!details.open)return;const n=++request;detail.replaceChildren(C.notice('正在读取本条原始评分…'));try{const d=await api('get_record',{anchor:this.anchor,name:row.name,scope});if(!this.alive(token)||n!==request||!details.open)return;const r=d.record;detail.replaceChildren(C.table(['项目','实际分值','选项说明'],r.responses,p=>[p.parameter,p.answered?p.score:'未作答',p.selected_label||p.description]),C.el('p','ah-narrative','结论：'+(r.conclusion||'未填写')),C.el('p','ah-narrative','建议：'+(r.recommendations||'未填写')),C.button('打印本次评估报告',()=>{this.close();this.owner.reportUI.open({name:r.name,kind:'single',scope:'episode',metric:0});}));}catch(e){if(this.alive(token)&&n===request)detail.replaceChildren(C.notice(C.errorMessage(e),true));}});
        }
        const pages=C.el('div','rc-actions'),prev=C.button('上一组评估',()=>{current--;draw();}),next=C.button('下一组评估',()=>{current++;draw();});prev.disabled=current===1;next.disabled=current*10>=ordered.length;pages.append(prev,C.el('span','rc-muted',`第${current}页 · 共${ordered.length}份；未登记实际时间的记录单列在后。`),next);list.append(pages);
      };metric.input.addEventListener('change',draw);draw();
    }
  }
  window.RehabAssessmentHistory=History;
})();

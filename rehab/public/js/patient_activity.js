/* Separate authorized source counts with traceable, refreshed drill-down. */
(()=>{
 const METRICS=[['appointments','门诊有效预约','条'],['appointments_cancelled','已取消预约','条'],['appointments_no_show','登记未到预约','条'],['encounters','门诊接诊记录','次'],['encounter_patients','门诊接诊患者','人'],['admissions','实际新入院','次'],['inpatients','统计时点在院患者','人'],['scheduled_patients','已排治疗患者','人'],['scheduled_tasks','已排治疗任务','项'],['completed_patients','已完成治疗患者','人'],['completed_services','已核对治疗','次'],['unreconciled_services','治疗来源待核对','项']];
 const CARE={Outpatient:'门诊',Inpatient:'住院',Bedside:'床旁',Unknown:'类型待核对'};
 class PatientActivity{
  constructor(wrapper){this.C=window.rehab_clinical;this.page=frappe.ui.make_app_page({parent:wrapper,title:'患者接诊与康复服务',single_column:true});this.root=this.C.el('div','rehab-clinical pa-page');this.page.body.append(this.root);this.seq=0;this.build();}
  el(...args){return this.C.el(...args)}
  button(...args){return this.C.button(...args)}
  api(method,args){return this.C.api('rehab.patient_activity_api.'+method,args)}
  build(){
   const C=this.C;this.root.append(C.notice('预约、门诊接诊、住院和实际治疗分别按各自来源统计；当前结果仅覆盖账号可读取的记录。'));
   const panel=C.panel('查询范围','选择医院时间内的起止日期，可按机构、患者及业务条件筛选。');
   this.company=C.linkField('机构 *','Company',frappe.defaults.get_default('Company')||'');this.department=C.linkField('科室','Medical Department');this.patient=C.linkField('患者','Patient');this.therapist=C.linkField('治疗师','User');this.therapy=C.linkField('治疗项目','Therapy Type');
   this.start=C.field('开始日期 *',{type:'date'});this.end=C.field('结束日期 *',{type:'date'});this.care=C.field('就诊类型',{options:[{value:'',label:'全部'},{value:'Outpatient',label:'门诊'},{value:'Inpatient',label:'住院'},{value:'Bedside',label:'床旁'},{value:'Unknown',label:'类型待核对'}]});
   const grid=this.el('div','pa-filters');for(const f of [this.company,this.start,this.end,this.care,this.department,this.patient,this.therapist,this.therapy])grid.append(f.wrap);
   const actions=this.el('div','rc-actions');actions.append(this.button('查询',()=>this.load(),true),this.button('今天',()=>this.period('day')),this.button('近7天',()=>this.period('week')),this.button('本月',()=>this.period('month')),this.button('治疗排程',()=>frappe.set_route('rehab-schedule')));
   panel.body.append(grid,actions);this.root.append(panel.root);this.message=this.el('div');this.output=this.el('div','pa-output');this.details=this.el('div');this.root.append(this.message,this.output,this.details);
  }
  async show(){if(this.initialized)return;this.initialized=true;try{const clock=await this.C.api('rehab.schedule_workbench_api.get_clock',{});this.today=clock.date;this.start.input.value=this.today;this.end.input.value=this.today;if(this.company.get())await this.load();}catch(e){this.message.replaceChildren(this.C.notice(this.C.errorMessage(e),true));}}
  async period(kind){try{const clock=await this.C.api('rehab.schedule_workbench_api.get_clock',{});const today=clock.date;this.end.input.value=today;let start=today;if(kind==='month')start=today.slice(0,7)+'-01';if(kind==='week'){const d=new Date(today+'T12:00:00Z');d.setUTCDate(d.getUTCDate()-6);start=d.toISOString().slice(0,10);}this.start.input.value=start;await this.load();}catch(e){this.message.replaceChildren(this.C.notice(this.C.errorMessage(e),true));}}
  args(){return{company:this.company.get(),starts_on:this.start.input.value,ends_on:this.end.input.value,department:this.department.get(),patient:this.patient.get(),therapist:this.therapist.get(),therapy_type:this.therapy.get(),care_setting:this.care.input.value};}
  async load(){let q;try{q=this.args();}catch(e){this.message.replaceChildren(this.C.notice(this.C.errorMessage(e),true));return;}const token=++this.seq;this.report=null;this.message.replaceChildren();this.output.replaceChildren(this.C.notice('正在核对当前授权范围内的来源…'));this.details.replaceChildren();try{const result=await this.api('get_report',q);if(token!==this.seq)return;if(JSON.stringify(q)!==JSON.stringify(this.args())){this.output.replaceChildren(this.C.notice('筛选条件已变化，请重新查询。'));return;}this.report=result;this.query=q;this.render();}catch(e){if(token===this.seq)this.output.replaceChildren(this.C.notice(this.C.errorMessage(e),true));}}
  render(){const C=this.C,r=this.report;this.output.replaceChildren();this.output.append(C.notice(`机构：${r.query.company} · ${r.query.starts_on} 至 ${r.query.ends_on} · 医院时区 ${r.timezone} · 在院统计时点 ${r.as_of.slice(0,19)}`));
   const grid=this.el('div','pa-metrics');for(const [key,label,unit] of METRICS){const ok=r.availability[key]==='available';const b=this.button('',()=>this.detailsFor(key,1));b.className='pa-metric';b.disabled=!ok;b.append(this.el('span','',label),this.el('strong','',ok?String(r.counts[key])+' '+unit:'不可用'),this.el('small','',ok?'查看来源明细':r.availability[key]));grid.append(b);}this.output.append(grid);
   this.output.append(C.notice('门诊接诊含已登记的 Open、Ordered 和 Completed 记录；未来及已取消接诊不计入。预约不等于接诊；已排任务不等于已完成治疗。患者数按患者编号去重，记录数按各来源单据计算。'));
   this.output.append(C.notice('实际治疗仅统计已提交治疗记录与已完成任务、医嘱和患者身份核对一致的来源；未完成核对的来源单列。住院按实际入院及出院时间计算。'));
   for(const note of r.notes)this.output.append(C.notice(note,true));
  }
  async detailsFor(metric,page){const token=this.seq;if(!this.report)return;this.details.replaceChildren(this.C.notice('正在重新核对来源…'));try{const result=await this.api('get_details',{...this.query,metric,page,source_digest:this.report.source_digest});if(token!==this.seq)return;const C=this.C,title=METRICS.find(x=>x[0]===metric)?.[1]||'来源明细',panel=C.panel(title,`共 ${result.total_sources} 条来源 · ${result.note}`);
    const table=C.table(['患者','来源时间','类型','状态','项目 / 人员','原始记录'],result.rows,row=>[this.button(row.patient_name||row.patient,()=>frappe.set_route('rehab-patients',row.patient)),row.date,CARE[row.care_setting]||row.care_setting||'—',row.status||'—',[row.therapy_type,row.therapist?C.userName(row.therapist):''].filter(Boolean).join(' / ')||'—',this.button('打开',()=>row.doctype==='Rehab Treatment Task'?frappe.set_route('rehab-schedule',row.name):C.open(row.doctype,row.name))]);
    const nav=this.el('div','rc-actions'),prev=this.button('上一页',()=>this.detailsFor(metric,page-1)),next=this.button('下一页',()=>this.detailsFor(metric,page+1));prev.disabled=page<=1;next.disabled=!result.has_more;nav.append(prev,this.el('span','',`第 ${page} 页`),next);panel.body.append(table,nav);this.details.replaceChildren(panel.root);panel.root.scrollIntoView({block:'start'});
   }catch(e){if(token===this.seq)this.details.replaceChildren(this.C.notice(this.C.errorMessage(e),true));}}
 }
 window.RehabPatientActivity=PatientActivity;
})();

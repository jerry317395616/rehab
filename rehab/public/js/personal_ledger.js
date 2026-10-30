/* Own activity only; the server rechecks each original source on every read. */
(()=>{'use strict';
 const API='rehab.personal_ledger_api.';
 class RehabPersonalLedger{
  constructor(wrapper){
   this.C=window.rehab_clinical;this.page=frappe.ui.make_app_page({parent:wrapper,title:'本人工作台账',single_column:true});
   this.root=this.C.el('div','rehab-clinical');this.page.body.append(this.root);this.seq=0;this.visible=false;this.pageNumber=1;
   this.form=this.C.el('div','rc-actions');this.results=this.C.el('div');this.root.append(this.form,this.results);
   $(wrapper).on('hide',()=>this.hide());document.addEventListener('visibilitychange',()=>{if(document.hidden)this.clear();else if(this.visible)this.load();});
  }
  async show(){this.visible=true;const token=++this.seq;this.results.replaceChildren(this.C.notice('正在核对医院时间和本人权限…'));
   try{const options=await this.C.api(API+'get_options');if(token!==this.seq||!this.visible)return;
    if(!this.kind){const first=new Date(options.today+'T12:00:00Z');first.setUTCDate(first.getUTCDate()-6);
     this.kind=this.C.field('工作类型',{options:[{value:'reviews',label:'临床确认'},{value:'assessments',label:'评估归档'},{value:'treatments',label:'治疗任务办结'},{value:'nursing',label:'护理执行'},{value:'followups',label:'随访完成'}],value:'assessments'});
     this.start=this.C.field('开始日期',{type:'date',value:first.toISOString().slice(0,10)});this.end=this.C.field('结束日期',{type:'date',value:options.today});
     for(const input of [this.kind.input,this.start.input,this.end.input])input.addEventListener('change',()=>{this.pageNumber=1;this.clear();this.results.replaceChildren(this.C.notice('查询条件已变化，请重新查询。'));});
     this.form.append(this.kind.wrap,this.start.wrap,this.end.wrap,this.C.button('查询本人记录',()=>{this.pageNumber=1;this.load();},true));}
    this.timezone=options.timezone;await this.load();
   }catch(e){if(token===this.seq)this.results.replaceChildren(this.C.notice(this.C.errorMessage(e),true));}}
  clear(){++this.seq;this.results.replaceChildren();}
  hide(){this.visible=false;this.clear();}
  async load(){if(!this.visible||document.hidden||!this.kind)return;const token=++this.seq;this.results.replaceChildren(this.C.notice('正在核对本人记录及当前来源权限…'));
   try{const data=await this.C.api(API+'get_my_ledger',{kind:this.kind.input.value,start:this.start.input.value,end:this.end.input.value,page:this.pageNumber});
    if(token!==this.seq||!this.visible||document.hidden)return;
    if(!data.available){this.results.replaceChildren(this.C.notice(data.reason||'当前记录不可用。',true));return;}
    const box=this.C.panel('本人工作记录',`${data.start} 至 ${data.end} · 医院时间 ${data.timezone} · 核对时间 ${data.as_of} · 当前授权范围内共 ${data.total} 条。记录数量不等同薪酬绩效或临床疗效。`);
    if(!data.rows.length)box.body.append(this.C.notice('当前日期和权限范围内没有本人记录。'));
    for(const row of data.rows){const item=this.C.el('section','rc-record');item.append(this.C.el('h4','',row.title),this.C.el('p','',`${row.when} · ${row.description||'未记录名称'}${row.patient_name?' · '+row.patient_name:''}`));
     item.append(this.C.button('查看原始记录',()=>this.open(row)));box.body.append(item);}
    const pager=this.C.el('div','rc-actions');if(data.page>1)pager.append(this.C.button('上一页',()=>{this.pageNumber--;this.load();}));
    if(data.has_more)pager.append(this.C.button('下一页',()=>{this.pageNumber++;this.load();}));box.body.append(pager);this.results.replaceChildren(box.root);
   }catch(e){if(token===this.seq)this.results.replaceChildren(this.C.notice(this.C.errorMessage(e),true));}}
  open(row){if(row.route==='review')frappe.set_route('Form','Rehab Order',row.name);
   else if(row.route==='assessment'){frappe.route_options={patient:row.patient,task:row.name};frappe.set_route('rehab-assessments');}
   else if(row.route==='treatment')frappe.set_route('rehab-schedule',row.name);
   else if(row.route==='nursing')frappe.set_route('rehab-nursing','nursing-task',row.name);
   else if(row.route==='followup')frappe.set_route('rehab-followups','task',row.name);}
 }
 window.RehabPersonalLedger=RehabPersonalLedger;
})();

/* Scoped pauses retain their evidence and never alter the signed order. */
(() => {
 if(window.RehabTreatmentHolds)return;
 const uid=()=>`hold_${crypto.randomUUID().replaceAll('-','')}`;
 class TreatmentHolds{
  constructor(pc){this.pc=pc;this.C=pc.C;this.patient=pc.selected_patient;this.encounter=pc.encounter;}
  alive(){return this.pc.selected_patient===this.patient&&this.pc.encounter===this.encounter&&this.pc.tab==='episodes';}
  api(name,args){return this.C.api('rehab.treatment_hold_api.'+name,args);}
  async render(){
   const pc=this.pc,C=this.C,box=pc.card('暂停与恢复治疗','本次就诊 · 保留全部操作记录');
   pc.content.append(box.root);
   if(!pc.data.encounter){box.body.append(C.notice('请选择具体门诊或住院就诊，再查看和管理治疗暂停。'));return;}
   try{
    const data=await this.api('list_holds',{patient:this.patient,encounter_key:this.encounter});if(!this.alive())return;
    box.body.append(pc.el('p','pc-scope-note','暂停不修改已签署医嘱；恢复后仍需核对其他暂停、医嘱签章及排程资源。预计复核日期不会自动恢复治疗。'));
    if(data.can_manage||data.can_pause_task)box.body.append(pc.button('暂停治疗',()=>this.create(),true));
    if(data.can_stop)box.body.append(pc.button('结束医嘱治疗',()=>this.create('stop')));
    if(!data.rows.length)box.body.append(pc.el('p','pc-no-tasks','当前没有可见的暂停记录。'));
    for(const row of data.rows){
     const item=pc.el('article','pc-record'),top=pc.el('div','pc-record-top');
     const scope=row.treatment_task?'单次治疗任务':row.rehab_order?'指定医嘱':'本次就诊';
     top.append(pc.el('strong','',scope+(row.therapist?' · '+C.userName(row.therapist):'')),pc.tag(row.status==='Active'?'暂停中':row.status==='Stopped'?'康复侧已停止执行':'已恢复',row.status==='Resumed'?'teal':'amber'));
     item.append(top,pc.el('p','pc-case-text',(row.status==='Stopped'?'结束原因：':'暂停原因：')+row.reason),pc.el('div','pc-record-meta',`${pc.datetime(row.paused_at)} · ${C.userName(row.paused_by)}`));
     if(row.clinical_reference)item.append(pc.el('p','pc-scope-note','临床依据：'+row.clinical_reference));
     if(row.review_due)item.append(pc.el('p','pc-scope-note','预计复核：'+row.review_due));
     if(row.status==='Resumed')item.append(pc.el('p','pc-scope-note',`恢复：${pc.datetime(row.resumed_at)} · ${C.userName(row.resumed_by)} · ${row.resume_note}`));
     if(row.status==='Active'&&(data.can_manage||row.paused_by===frappe.session.user))item.append(pc.button('恢复此范围',()=>this.resume(row)));
     box.body.append(item);
    }
   }catch(e){if(this.alive())box.body.append(C.notice(C.errorMessage(e),true));}
  }
  async create(initialScope=null){
   const pc=this.pc,C=this.C;
   try{
    const data=await this.api('candidates',{patient:this.patient,encounter_key:this.encounter});if(!this.alive())return;
    const d=new frappe.ui.Dialog({title:'暂停或结束康复治疗',size:'large',fields:[{fieldname:'body',fieldtype:'HTML'},
     {fieldname:'reason',fieldtype:'Small Text',label:'操作原因',reqd:1},
     {fieldname:'reference',fieldtype:'Small Text',label:'临床通知或处置依据'},
     {fieldname:'review_due',fieldtype:'Date',label:'预计复核日期'},
     {fieldname:'confirmed',fieldtype:'Check',label:'已核对患者、就诊和影响范围'}],primary_action_label:'确认暂停',primary_action:async values=>{
      if(!this.alive()||!values.confirmed){frappe.msgprint('请先核对患者、就诊和影响范围。');return;}
      const selectedScope=scope.input.value,orderName=order.input.value,taskName=task.input.value,therapistName=therapist.get();
      if(['order','task','stop'].includes(selectedScope)&&!orderName){frappe.msgprint('请选择康复医嘱。');return;}
      if(selectedScope==='task'&&!taskName){frappe.msgprint('请选择单次治疗任务。');return;}
      if(selectedScope==='therapist'&&!therapistName){frappe.msgprint('请选择治疗师。');return;}
      d.get_primary_btn().prop('disabled',true);
      try{await this.api('create_hold',{patient:this.patient,encounter_key:this.encounter,reason:values.reason,request_id:request,
       rehab_order:['order','task','stop'].includes(selectedScope)?orderName:null,treatment_task:selectedScope==='task'?taskName:null,
       therapist:['therapist','order'].includes(selectedScope)?therapistName||null:null,clinical_reference:values.reference||'',review_due:values.review_due||null,stop:selectedScope==='stop'?1:0});
       d.hide();frappe.show_alert({message:selectedScope==='stop'?'康复侧停止执行已登记。':'治疗暂停已登记。',indicator:'orange'});if(this.alive())await pc.selectPatient(this.patient);
      }catch(e){frappe.msgprint(C.errorMessage(e));}finally{d.get_primary_btn().prop('disabled',false);}
     }});
    const root=d.fields_dict.body.$wrapper[0],request=uid();
    const scope=C.field('操作与范围',{value:initialScope==='stop'&&data.can_stop?'stop':data.can_manage?'visit':'task',options:data.can_manage?[{value:'visit',label:'暂停本次就诊全部治疗'},{value:'order',label:'暂停指定康复医嘱'},{value:'therapist',label:'暂停指定治疗师负责的治疗'},{value:'task',label:'暂停单次治疗任务'},...(data.can_stop?[{value:'stop',label:'结束指定医嘱的康复治疗'}]:[])]:[{value:'task',label:'暂停本人负责的单次治疗任务'}]});
    const order=C.field('康复医嘱',{options:[{value:'',label:'请选择医嘱'},...data.orders.map(r=>({value:r.name,label:`${r.therapy_type} · ${r.name}`}))]});
    const task=C.field('治疗任务',{options:[{value:'',label:'请选择治疗任务'}]}),therapist=C.linkField('限定治疗师','User'),preview=pc.el('p','pc-scope-note');
    const update=()=>{const v=scope.input.value;d.get_primary_btn().text(v==='stop'?'确认结束':'确认暂停');order.wrap.hidden=!['order','task','stop'].includes(v);task.wrap.hidden=v!=='task';therapist.wrap.hidden=!['therapist','order'].includes(v);
     const current=task.input.value;task.input.replaceChildren(new Option('请选择治疗任务',''));
     for(const row of data.tasks.filter(r=>r.rehab_order===order.input.value))task.input.add(new Option(`${row.therapy_type} · ${String(row.starts_at).slice(0,16)} · ${C.userName(row.assigned_to)}`,row.name));
     if([...task.input.options].some(x=>x.value===current))task.input.value=current;
     const affected=data.tasks.filter(r=>v==='visit'||(['order','stop'].includes(v)&&r.rehab_order===order.input.value&&(v==='stop'||!therapist.get()||r.assigned_to===therapist.get()))||(v==='task'&&r.name===task.input.value)||(v==='therapist'&&r.assigned_to===therapist.get()));
     preview.textContent=`当前权限可见的已排未关闭任务：${affected.length} 项。${v==='stop'?'这是康复侧停止执行登记，不能恢复；不代表 HIS 已停嘱或已完成 CA 签章。请按医院流程另行处理原医嘱。':'实际暂停范围以所选条件为准，其他未显示的任务也可能受影响。'} 原预约资源暂不自动释放。`;
    };
    scope.input.addEventListener('change',update);order.input.addEventListener('change',update);task.input.addEventListener('change',update);therapist.control.$input.on('change input',update);
    root.append(scope.wrap,order.wrap,task.wrap,therapist.wrap,preview);d.show();update();
   }catch(e){frappe.msgprint(C.errorMessage(e));}
  }
  resume(row){
   const pc=this.pc,C=this.C,d=new frappe.ui.Dialog({title:'恢复此项暂停',fields:[
    {fieldname:'note',fieldtype:'Small Text',label:'恢复依据',reqd:1},
    {fieldname:'confirmed',fieldtype:'Check',label:'已核对患者、暂停范围及恢复依据'}],primary_action_label:'确认恢复',primary_action:async values=>{
    if(!this.alive()||!values.confirmed){frappe.msgprint('请先完成核对。');return;}
    d.get_primary_btn().prop('disabled',true);try{const result=await this.api('resume_hold',{name:row.name,expected_modified:row.modified,note:values.note});d.hide();frappe.msgprint(result.message);if(this.alive())await pc.selectPatient(this.patient);}
    catch(e){frappe.msgprint(C.errorMessage(e));}finally{d.get_primary_btn().prop('disabled',false);}
   }});d.show();
  }
 }
 window.RehabTreatmentHolds=TreatmentHolds;
})();

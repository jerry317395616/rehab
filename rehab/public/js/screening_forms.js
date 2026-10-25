for (const dt of ['Rehab Screening Rule','Rehab Screening Case','Rehab Screening Event','Rehab Screening Batch']) {
  frappe.ui.form.on(dt,{refresh(frm){
    frm.disable_save();
    frm.add_custom_button('打开早期康复筛查',()=>{
      const view=dt==='Rehab Screening Rule'?'rule':dt==='Rehab Screening Case'?'case':dt==='Rehab Screening Batch'?'batch':'rules';
      frappe.set_route('rehab-screening',view,dt==='Rehab Screening Event'?'':frm.doc.name);
    });
  }});
}

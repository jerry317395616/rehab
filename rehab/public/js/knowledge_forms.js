for (const dt of ['Rehab Knowledge Article','Rehab Knowledge Media','Rehab Knowledge Event']) {
  frappe.ui.form.on(dt,{refresh(frm){
    frm.disable_save();
    frm.add_custom_button('知识库工作台',()=>{
      if(dt==='Rehab Knowledge Article'&&!frm.is_new()) frappe.set_route('rehab-knowledge','article',frm.doc.name);
      else if(dt==='Rehab Knowledge Event'&&frm.doc.article) frappe.set_route('rehab-knowledge','article',frm.doc.article);
      else frappe.set_route('rehab-knowledge');
    });
  }});
}

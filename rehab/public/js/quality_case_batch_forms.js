frappe.ui.form.on('Rehab Quality Case Batch',{refresh(frm){frm.disable_save();frm.add_custom_button('打开病例采集批次',()=>frappe.set_route('rehab-quality-cases','case-batch',frm.doc.name));}});

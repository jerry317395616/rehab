for (const dt of ['Rehab Protocol', 'Rehab Protocol Use', 'Rehab Protocol Event']) {
  frappe.ui.form.on(dt, {refresh(frm) {
    frm.disable_save();
    frm.add_custom_button('方案工作台', () => {
      if (dt === 'Rehab Protocol' && !frm.is_new()) frappe.set_route('rehab-protocols', 'detail', frm.doc.name);
      else if (dt === 'Rehab Protocol Use' && !frm.is_new()) frappe.set_route('rehab-protocols', 'use', frm.doc.name);
      else if (frm.doc.protocol) frappe.set_route('rehab-protocols', 'detail', frm.doc.protocol);
      else frappe.set_route('rehab-protocols');
    });
  }});
}

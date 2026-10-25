for (const dt of ['Rehab Alert Rule', 'Rehab Alert', 'Rehab Alert Event']) {
  frappe.ui.form.on(dt, {
    refresh(frm) {
      frm.disable_save();
      if (!frm.is_new()) frm.add_custom_button('在预警中心查看', () => {
        if (dt === 'Rehab Alert Event') frappe.set_route('rehab-alerts', 'alert', frm.doc.alert);
        else frappe.set_route('rehab-alerts', dt === 'Rehab Alert Rule' ? 'rule' : 'alert', frm.doc.name);
      });
    }
  });
}

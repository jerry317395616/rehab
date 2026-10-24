for (const type of ['Plan', 'Task', 'Record', 'Template', 'Revision', 'Event']) {
  frappe.ui.form.on('Rehab Followup ' + type, { refresh(frm) {
    frm.add_custom_button('康复随访工作台', () => {
      const kind = {Plan:'plan', Task:'task', Record:'record', Template:'template'}[type];
      if (kind) frappe.set_route('rehab-followups', kind, frm.doc.name);
      else frappe.set_route('rehab-followups', 'plan', frm.doc.followup_plan);
    });
    frm.set_intro('随访原始事实及版本保留；请从康复随访工作台按当前权限操作。系统内归档不代表已经完成 CA 电子签章。', 'blue');
  }});
}

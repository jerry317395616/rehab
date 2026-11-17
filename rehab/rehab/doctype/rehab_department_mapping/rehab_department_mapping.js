frappe.ui.form.on('Rehab Department Mapping', {
  setup(frm) {
    frm.set_query('department', () => ({ filters: { disabled: 0 } }));
  },
  async department(frm) {
    if (!frm.is_new()) return;
    const result = frm.doc.department
      ? await frappe.db.get_value('Department', frm.doc.department, 'company') : null;
    await frm.set_value('company', result?.message?.company || '');
  },
  refresh(frm) {
    frm.set_df_property('department', 'read_only', !frm.is_new());
    frm.set_df_property('medical_department', 'read_only', !frm.is_new());
  },
});

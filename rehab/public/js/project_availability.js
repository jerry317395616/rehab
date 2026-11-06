frappe.ui.form.on('Therapy Plan Template', {
  refresh(frm) {
    frm.set_query('therapy_type', 'therapy_types', () => ({
      filters: { is_billable: 1, disabled: 0, rehab_catalog_disabled: 0 },
    }));
  },
});

frappe.ui.form.on('Therapy Plan', {
  setup(frm) {
    frm.set_query('therapy_type', 'therapy_plan_details', () => ({
      filters: { disabled: 0, rehab_catalog_disabled: 0 },
    }));
    frm.set_query('therapy_plan_template', () => ({
      query: 'rehab.project_availability.package_link',
    }));
  },
});

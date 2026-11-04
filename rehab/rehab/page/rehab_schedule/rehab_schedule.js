/* Daily schedule workbench assets are scoped to this page. */
frappe.pages["rehab-schedule"].on_page_load = wrapper => {
  wrapper.rehab_schedule_ready = frappe.require([
    "/assets/rehab/js/clinical.js", "/assets/rehab/css/clinical.css",
    "/assets/rehab/js/schedule_workbench.js?v=transfer-diagnostics-20261104", "/assets/rehab/css/schedule_workbench.css?v=outpatient-context-20261104"
  ]).then(() => { wrapper.rehab_schedule = new window.RehabScheduleWorkbench(wrapper); });
};
frappe.pages["rehab-schedule"].on_page_show = async wrapper => {
  await wrapper.rehab_schedule_ready;
  await wrapper.rehab_schedule.show();
};

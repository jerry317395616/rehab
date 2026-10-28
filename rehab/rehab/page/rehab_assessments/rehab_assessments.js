/* Assessment page bootstrap; assets are scoped to this workbench. */
frappe.pages["rehab-assessments"].on_page_load = wrapper => {
  wrapper.rehab_assessments_ready = frappe.require([
    "/assets/rehab/js/clinical.js", "/assets/rehab/css/clinical.css",
    "/assets/rehab/js/assessment_workbench.js?v=0.86.0", "/assets/rehab/css/assessment_workbench.css?v=0.86.0"
  ]).then(() => { wrapper.rehab_assessments = new window.RehabAssessmentWorkbench(wrapper); });
};
frappe.pages["rehab-assessments"].on_page_show = async wrapper => {
  await wrapper.rehab_assessments_ready;
  await wrapper.rehab_assessments.show();
};

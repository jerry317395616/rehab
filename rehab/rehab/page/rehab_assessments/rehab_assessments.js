/* Assessment page bootstrap; assets are scoped to this workbench. */
frappe.pages["rehab-assessments"].on_page_load = wrapper => {
  wrapper.rehab_assessments_ready = frappe.require([
    "/assets/rehab/js/clinical.js", "/assets/rehab/css/clinical.css"
  ]).then(()=>frappe.require('/assets/rehab/js/assessment_charts.js?v=assessment-20261103.js'))
    .then(()=>frappe.require(['/assets/rehab/js/assessment_history.js?v=assessment-20261103.js','/assets/rehab/js/assessment_reports.js?v=assessment-20261103.js','/assets/rehab/css/assessment_history.css?v=assessment-20261103.css','/assets/rehab/js/assessment_workbench.js?v=assessment-20261103.js','/assets/rehab/css/assessment_workbench.css?v=assessment-20261103.css']))
    .then(() => { wrapper.rehab_assessments = new window.RehabAssessmentWorkbench(wrapper); });
};
frappe.pages["rehab-assessments"].on_page_show = async wrapper => {
  await wrapper.rehab_assessments_ready;
  await wrapper.rehab_assessments.show();
};

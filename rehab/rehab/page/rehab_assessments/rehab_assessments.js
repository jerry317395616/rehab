/* Assessment page bootstrap; assets are scoped to this workbench. */
frappe.pages["rehab-assessments"].on_page_load = wrapper => {
  wrapper.rehab_assessments_ready = frappe.require([
    "/assets/rehab/js/clinical.js", "/assets/rehab/css/clinical.css"
  ]).then(()=>frappe.require('/assets/rehab/js/assessment_charts.js?v=0.87.0'))
    .then(()=>frappe.require(['/assets/rehab/js/assessment_history.js?v=0.87.0','/assets/rehab/js/assessment_reports.js?v=0.87.0','/assets/rehab/css/assessment_history.css?v=0.87.0','/assets/rehab/js/assessment_workbench.js?v=0.87.0','/assets/rehab/css/assessment_workbench.css?v=0.87.0']))
    .then(() => { wrapper.rehab_assessments = new window.RehabAssessmentWorkbench(wrapper); });
};
frappe.pages["rehab-assessments"].on_page_show = async wrapper => {
  await wrapper.rehab_assessments_ready;
  await wrapper.rehab_assessments.show();
};

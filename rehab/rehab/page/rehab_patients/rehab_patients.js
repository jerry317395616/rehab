/* Load the patient workbench after its shared clinical dependency. */
frappe.pages['rehab-patients'].on_page_load = wrapper => {
  wrapper.rehab_patients_ready = frappe.require([
    '/assets/rehab/js/clinical.js', '/assets/rehab/css/clinical.css',
    '/assets/rehab/css/patient_center.css?v=patient-areas-20261102'
  ]).then(() => frappe.require(['/assets/rehab/js/case_notes.js?v=history-20261102','/assets/rehab/js/treatment_hold.js?v=hold2-20261102','/assets/rehab/js/patient_episode.js?v=patient-courses-20261102','/assets/rehab/js/patient_mpi.js?v=mpi-20261102','/assets/rehab/js/patient_risk.js?v=patient-areas-20261102','/assets/rehab/js/patient_home.js?v=patient-areas-20261102','/assets/rehab/js/patient_center.js?v=patient-filters-20261102'])).then(() => {
    wrapper.rehab_patients = new window.RehabPatients(wrapper);
  });
};
frappe.pages['rehab-patients'].on_page_show = async wrapper => {
  await wrapper.rehab_patients_ready;
  await wrapper.rehab_patients.show();
};

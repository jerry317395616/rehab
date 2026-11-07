frappe.pages['rehab-patient-services'].on_page_load = wrapper => {
  wrapper.rehab_patient_access_ready = frappe.require(['/assets/rehab/css/clinical.css', '/assets/rehab/js/clinical.js'])
    .then(() => frappe.require(['/assets/rehab/js/patient_message_ui.js?v=0.90.0','/assets/rehab/js/patient_access.js?v=menu-data-20261107']))
    .then(() => { wrapper.rehab_patient_access = new window.RehabPatientAccess(wrapper); });
};
frappe.pages['rehab-patient-services'].on_page_show = async wrapper => {
  await wrapper.rehab_patient_access_ready;
  await wrapper.rehab_patient_access.show();
};

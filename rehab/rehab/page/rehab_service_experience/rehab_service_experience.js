frappe.pages['rehab-service-experience'].on_page_load = wrapper => {
  wrapper.rehab_service_experience_ready = frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css','/assets/rehab/css/knowledge.css'])
    .then(() => frappe.require('/assets/rehab/js/service_experience.js'))
    .then(() => { wrapper.rehab_service_experience = new window.RehabServiceExperience(wrapper); });
};
frappe.pages['rehab-service-experience'].on_page_show = async wrapper => {
  await wrapper.rehab_service_experience_ready;
  await wrapper.rehab_service_experience.show();
};

frappe.pages['rehab-screening'].on_page_load = wrapper => {
  wrapper.rehab_screening_ready = frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css','/assets/rehab/css/knowledge.css','/assets/rehab/css/screening.css'])
    .then(() => frappe.require('/assets/rehab/js/screening.js?v=0.153.0'))
    .then(() => frappe.require('/assets/rehab/js/screening_validation.js?v=0.153.0'))
    .then(() => { wrapper.rehab_screening = new window.RehabScreening(wrapper); });
};
frappe.pages['rehab-screening'].on_page_show = async wrapper => { await wrapper.rehab_screening_ready; await wrapper.rehab_screening.show(); };

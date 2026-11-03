frappe.pages['rehab-geriatric-assessment'].on_page_load = wrapper => {
  wrapper.geriatric_ready = frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css','/assets/rehab/css/geriatric.css?v=20261103.css'])
    .then(() => frappe.require('/assets/rehab/js/geriatric.js?v=20261103.js'))
    .then(() => { wrapper.geriatric = new window.RehabGeriatric(wrapper); });
};
frappe.pages['rehab-geriatric-assessment'].on_page_show = async wrapper => { await wrapper.geriatric_ready; await wrapper.geriatric.show(); };

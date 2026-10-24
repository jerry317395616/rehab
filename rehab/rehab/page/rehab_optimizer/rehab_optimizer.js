frappe.pages['rehab-optimizer'].on_page_load = wrapper => {
  wrapper.rehab_optimizer_ready = frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css','/assets/rehab/js/optimizer.js'])
    .then(() => { wrapper.rehab_optimizer = new window.RehabOptimizer(wrapper); });
};
frappe.pages['rehab-optimizer'].on_page_show = async wrapper => { await wrapper.rehab_optimizer_ready; await wrapper.rehab_optimizer.show(); };

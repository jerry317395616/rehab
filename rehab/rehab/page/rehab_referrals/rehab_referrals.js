frappe.pages['rehab-referrals'].on_page_load = wrapper => {
  wrapper.referrals_ready = frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css','/assets/rehab/css/screening.css?v=workspace-20261103.css'])
    .then(() => frappe.require('/assets/rehab/js/referrals.js?v=workspace-20261103.js'))
    .then(() => { wrapper.referrals = new window.RehabReferrals(wrapper); });
};
frappe.pages['rehab-referrals'].on_page_show = async wrapper => { await wrapper.referrals_ready; await wrapper.referrals.show(); };

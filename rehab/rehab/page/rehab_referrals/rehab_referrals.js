frappe.pages['rehab-referrals'].on_page_load = wrapper => {
  wrapper.referrals_ready = frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css'])
    .then(() => frappe.require('/assets/rehab/js/referrals.js?v=20261103'))
    .then(() => { wrapper.referrals = new window.RehabReferrals(wrapper); });
};
frappe.pages['rehab-referrals'].on_page_show = async wrapper => { await wrapper.referrals_ready; await wrapper.referrals.show(); };

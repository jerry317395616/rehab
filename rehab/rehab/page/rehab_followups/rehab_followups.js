frappe.pages['rehab-followups'].on_page_load = wrapper => {
  wrapper.rehab_followups_ready = frappe.require(['/assets/rehab/js/clinical.js', '/assets/rehab/css/clinical.css', '/assets/rehab/js/followups.js?v=0.131.0'])
    .then(() => { wrapper.rehab_followups = new window.RehabFollowups(wrapper); });
};
frappe.pages['rehab-followups'].on_page_show = async wrapper => {
  await wrapper.rehab_followups_ready; await wrapper.rehab_followups.show();
};

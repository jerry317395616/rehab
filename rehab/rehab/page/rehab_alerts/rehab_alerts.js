frappe.pages['rehab-alerts'].on_page_load = wrapper => {
  wrapper.rehab_alerts_ready = frappe.require(['/assets/rehab/js/clinical.js', '/assets/rehab/css/clinical.css'])
    .then(() => frappe.require('/assets/rehab/js/alerts.js?v=0.128.0'))
    .then(() => { wrapper.rehab_alerts = new window.RehabAlerts(wrapper); });
};
frappe.pages['rehab-alerts'].on_page_show = async wrapper => {
  await wrapper.rehab_alerts_ready; await wrapper.rehab_alerts.show();
};

frappe.pages["rehab-analytics"].on_page_load = wrapper => {
  wrapper.rehab_analytics_ready = frappe.require(["/assets/rehab/js/clinical.js", "/assets/rehab/css/clinical.css", "/assets/rehab/css/analytics.css", "/assets/rehab/js/analytics.js?v=0.117.0"])
    .then(() => { wrapper.rehab_analytics = new window.RehabAnalytics(wrapper); });
};
frappe.pages["rehab-analytics"].on_page_show = async wrapper => {
  await wrapper.rehab_analytics_ready; await wrapper.rehab_analytics.show();
};

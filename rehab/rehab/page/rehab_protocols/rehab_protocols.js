frappe.pages['rehab-protocols'].on_page_load = wrapper => {
  wrapper.rehab_protocols_ready = frappe.require(['/assets/rehab/js/clinical.js', '/assets/rehab/css/clinical.css', '/assets/rehab/css/knowledge.css'])
    .then(() => frappe.require('/assets/rehab/js/protocols.js?v=0.86.0'))
    .then(() => { wrapper.rehab_protocols = new window.RehabProtocols(wrapper); });
};
frappe.pages['rehab-protocols'].on_page_show = async wrapper => { await wrapper.rehab_protocols_ready; await wrapper.rehab_protocols.show(); };

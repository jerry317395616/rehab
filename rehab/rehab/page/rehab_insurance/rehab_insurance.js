frappe.pages['rehab-insurance'].on_page_load = wrapper => {
  wrapper.rehab_insurance_ready = frappe.require(['/assets/rehab/css/clinical.css', '/assets/rehab/js/clinical.js'])
    .then(() => frappe.require('/assets/rehab/js/insurance.js?v=0.127.0'))
    .then(() => { wrapper.rehab_insurance = new window.RehabInsurance(wrapper); });
};
frappe.pages['rehab-insurance'].on_page_show = async wrapper => {
  await wrapper.rehab_insurance_ready;
  if (frappe.get_route()[0] === 'rehab-insurance') await wrapper.rehab_insurance.show();
};
frappe.pages['rehab-insurance'].on_page_hide = wrapper => wrapper.rehab_insurance?.hide();

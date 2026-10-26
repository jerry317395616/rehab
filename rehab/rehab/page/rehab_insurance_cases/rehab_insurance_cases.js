frappe.pages['rehab-insurance-cases'].on_page_load = wrapper => {
  wrapper.rehab_insurance_cases_ready = frappe.require(['/assets/rehab/css/clinical.css', '/assets/rehab/js/clinical.js'])
    .then(() => frappe.require(['/assets/rehab/js/insurance_cases.js', '/assets/rehab/js/insurance_coverage.js', '/assets/rehab/js/funding.js', '/assets/rehab/js/insurance_history.js', '/assets/rehab/js/insurance_checks.js']))
    .then(() => { wrapper.rehab_insurance_cases = new window.RehabInsuranceCases(wrapper); });
};
frappe.pages['rehab-insurance-cases'].on_page_show = async wrapper => {
  await wrapper.rehab_insurance_cases_ready;
  if (frappe.get_route()[0] === 'rehab-insurance-cases') await wrapper.rehab_insurance_cases.show();
};
frappe.pages['rehab-insurance-cases'].on_page_hide = wrapper => wrapper.rehab_insurance_cases?.hide();

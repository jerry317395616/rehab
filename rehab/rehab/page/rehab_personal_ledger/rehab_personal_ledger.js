frappe.pages['rehab-personal-ledger'].on_page_load = wrapper => {
  wrapper.rehab_personal_ledger_ready=frappe.require([
    '/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css',
    '/assets/rehab/js/personal_ledger.js?v=0.115.0'
  ]).then(()=>{wrapper.rehab_personal_ledger=new window.RehabPersonalLedger(wrapper);});
};
frappe.pages['rehab-personal-ledger'].on_page_show = async wrapper => {
  await wrapper.rehab_personal_ledger_ready;
  await wrapper.rehab_personal_ledger.show();
};

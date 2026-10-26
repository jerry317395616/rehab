frappe.pages['rehab-insurance-audit'].on_page_load=wrapper=>{
  wrapper.rehab_audit_ready=frappe.require(['/assets/rehab/css/clinical.css','/assets/rehab/js/clinical.js','/assets/rehab/css/insurance_audit.css','/assets/rehab/js/insurance_audit.js']).then(()=>wrapper.rehab_audit=new RehabInsuranceAudit(wrapper));
};
frappe.pages['rehab-insurance-audit'].on_page_show=async wrapper=>{await wrapper.rehab_audit_ready;wrapper.rehab_audit.show();};

frappe.pages['rehab-treatment-workstation'].on_page_load=wrapper=>{
 wrapper.rehab_treatment_ready=frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/medical_ui.css?v=v3outpatient-20261104.css','/assets/rehab/css/treatment_workstation.css?v=v3recovery-20261104a'])
  .then(()=>frappe.require('/assets/rehab/js/medical_ui.js?v=v3-20261103.js'))
  .then(()=>frappe.require('/assets/rehab/js/execution_editor.js?v=v3recovery-20261104a'))
  .then(()=>frappe.require('/assets/rehab/js/execution_signing.js?v=v3recovery-20261104a'))
  .then(()=>frappe.require('/assets/rehab/js/treatment_workstation.js?v=v3recovery-20261104a'))
  .then(()=>{wrapper.rehab_treatment_workstation=new window.RehabTreatmentWorkstation(wrapper);});
};
frappe.pages['rehab-treatment-workstation'].on_page_show=async wrapper=>{await wrapper.rehab_treatment_ready;await wrapper.rehab_treatment_workstation.show();};

frappe.pages['rehab-patient-list'].on_page_load=wrapper=>{
 wrapper.rehab_list_ready=frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/medical_ui.css?v=v3outpatient-20261104.css'])
  .then(()=>frappe.require('/assets/rehab/js/medical_ui.js?v=v3-20261103.js'))
  .then(()=>frappe.require(['/assets/rehab/js/patient_list_views.js?v=v3workstation-20261104.js','/assets/rehab/js/patient_list.js?v=v3workstation-20261104.js']))
  .then(()=>{wrapper.rehab_patient_list=new window.RehabPatientList(wrapper);});
};
frappe.pages['rehab-patient-list'].on_page_show=async wrapper=>{await wrapper.rehab_list_ready;await wrapper.rehab_patient_list.show();};

frappe.pages['rehab-patient-activity'].on_page_load=wrapper=>{
 wrapper.rehab_activity_ready=frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css','/assets/rehab/css/patient_activity.css?v=20261101','/assets/rehab/js/patient_activity.js?v=20261101']).then(()=>{wrapper.rehab_activity=new window.RehabPatientActivity(wrapper);});
};
frappe.pages['rehab-patient-activity'].on_page_show=async wrapper=>{await wrapper.rehab_activity_ready;await wrapper.rehab_activity.show();};

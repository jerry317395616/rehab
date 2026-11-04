frappe.pages['rehab-handoffs'].on_page_load=wrapper=>{
 wrapper.rehab_handoffs_ready=frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/medical_ui.css?v=v3outpatient-20261104.css','/assets/rehab/css/interruption_workspace.css?v=v3-20261104e','/assets/rehab/css/transfer_workspace.css?v=v3diagnostics-20261104a','/assets/rehab/css/schedule_change_workspace.css?v=v3booking-20261104a'])
 .then(()=>frappe.require('/assets/rehab/js/medical_ui.js?v=v3-20261103.js'))
 .then(()=>frappe.require('/assets/rehab/js/transfer_workspace.js?v=v3diagnostics-20261104a'))
 .then(()=>frappe.require('/assets/rehab/js/schedule_change_workspace.js?v=v3booking-20261104a'))
 .then(()=>frappe.require('/assets/rehab/js/interruption_workspace.js?v=v3booking-20261104a'))
 .then(()=>{wrapper.rehab_handoffs=new window.RehabInterruptionWorkspace(wrapper);});
};
frappe.pages['rehab-handoffs'].on_page_show=async wrapper=>{await wrapper.rehab_handoffs_ready;await wrapper.rehab_handoffs.show();};

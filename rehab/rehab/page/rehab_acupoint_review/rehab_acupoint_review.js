frappe.pages['rehab-acupoint-review'].on_page_load=wrapper=>{
 wrapper.acupoint_review_ready=frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css'])
 .then(()=>frappe.require(['/assets/rehab/js/acupoint_review_ui.js?v=0.74.0','/assets/rehab/js/acupoint_review_workbench.js?v=0.74.0']))
 .then(()=>{wrapper.acupoint_review=new window.RehabAcupointReviewWorkbench(wrapper);});
};
frappe.pages['rehab-acupoint-review'].on_page_show=async wrapper=>{await wrapper.acupoint_review_ready;await wrapper.acupoint_review.show();};

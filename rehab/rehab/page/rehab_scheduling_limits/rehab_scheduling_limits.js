frappe.pages['rehab-scheduling-limits'].on_page_load=wrapper=>{
  wrapper.rehab_limits_ready=frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css'])
    .then(()=>frappe.require(['/assets/rehab/js/cross_order_limits.js?v=0.95.0','/assets/rehab/css/cross_order_limits.css?v=0.95.0']))
    .then(()=>{wrapper.rehab_limits=new window.RehabSchedulingLimits(wrapper);});
};
frappe.pages['rehab-scheduling-limits'].on_page_show=async wrapper=>{await wrapper.rehab_limits_ready;await wrapper.rehab_limits.show();};
frappe.pages['rehab-scheduling-limits'].on_page_hide=wrapper=>wrapper.rehab_limits?.hide();

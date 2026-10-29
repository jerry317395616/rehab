frappe.pages['rehab-brand-designer'].on_page_load=wrapper=>{
 wrapper.brand_ready=frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css'])
  .then(()=>frappe.require(['/assets/rehab/js/brand_designer.js?v=0.97.0','/assets/rehab/css/brand_designer.css?v=0.97.0']))
  .then(()=>{wrapper.brand_designer=new window.RehabBrandDesigner(wrapper);});
};
frappe.pages['rehab-brand-designer'].on_page_show=async wrapper=>{await wrapper.brand_ready;await wrapper.brand_designer.show();};

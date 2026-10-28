frappe.pages['rehab-quality-data'].on_page_load=wrapper=>{
 wrapper.quality_data_ready=frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css','/assets/rehab/css/knowledge.css','/assets/rehab/css/screening.css'])
 .then(()=>frappe.require('/assets/rehab/js/quality_data.js?v=0.82.0')).then(()=>{wrapper.quality_data=new window.RehabQualityData(wrapper);});
};
frappe.pages['rehab-quality-data'].on_page_show=async wrapper=>{await wrapper.quality_data_ready;await wrapper.quality_data.show();};

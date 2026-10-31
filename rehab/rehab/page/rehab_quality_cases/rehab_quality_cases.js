frappe.pages['rehab-quality-cases'].on_page_load=wrapper=>{
 wrapper.quality_cases_ready=frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css','/assets/rehab/css/knowledge.css','/assets/rehab/css/screening.css','/assets/rehab/css/quality_case_batch.css?v=0.82.0'])
 .then(()=>frappe.require(['/assets/rehab/js/quality_diagnosis.js?v=0.79.0','/assets/rehab/js/quality_scale.js?v=0.86.0','/assets/rehab/js/quality_case_batch.js?v=0.140.0','/assets/rehab/js/quality_cases.js?v=0.128.0'])).then(()=>{wrapper.quality_cases=new window.RehabQualityCases(wrapper);});
};
frappe.pages['rehab-quality-cases'].on_page_show=async wrapper=>{await wrapper.quality_cases_ready;await wrapper.quality_cases.show();};

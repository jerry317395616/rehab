frappe.pages['rehab-analysis'].on_page_load=wrapper=>{
 wrapper.rehab_analysis_ready=frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css?v=0.101.0','/assets/rehab/css/knowledge.css','/assets/rehab/css/screening.css'])
  .then(()=>frappe.require('/assets/rehab/js/analysis.js?v=0.101.0')).then(()=>{wrapper.rehab_analysis=new window.RehabAnalysis(wrapper);});
};
frappe.pages['rehab-analysis'].on_page_show=async wrapper=>{await wrapper.rehab_analysis_ready;await wrapper.rehab_analysis.show();};

frappe.pages['rehab-analysis'].on_page_load=wrapper=>{
 wrapper.rehab_analysis_ready=frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css','/assets/rehab/css/quality_clues_101.css','/assets/rehab/css/knowledge.css','/assets/rehab/css/screening.css'])
  .then(()=>frappe.require('/assets/rehab/js/quality_exchange.js?v=0.120.0')).then(()=>frappe.require('/assets/rehab/js/quality_national_ui.js?v=0.143.0')).then(()=>frappe.require('/assets/rehab/js/quality_manual_source_ui.js?v=0.108.0')).then(()=>frappe.require('/assets/rehab/js/analysis.js?v=screening-risk-20261103')).then(()=>{wrapper.rehab_analysis=new window.RehabAnalysis(wrapper);});
};
frappe.pages['rehab-analysis'].on_page_show=async wrapper=>{await wrapper.rehab_analysis_ready;await wrapper.rehab_analysis.show();};

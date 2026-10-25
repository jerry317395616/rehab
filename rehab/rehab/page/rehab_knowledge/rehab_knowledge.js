frappe.pages['rehab-knowledge'].on_page_load=wrapper=>{
  wrapper.rehab_knowledge_ready=frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css','/assets/rehab/css/knowledge.css','/assets/rehab/js/knowledge_view.js'])
    .then(()=>frappe.require('/assets/rehab/js/knowledge.js'))
    .then(()=>{wrapper.rehab_knowledge=new window.RehabKnowledge(wrapper);});
};
frappe.pages['rehab-knowledge'].on_page_show=async wrapper=>{await wrapper.rehab_knowledge_ready;await wrapper.rehab_knowledge.show();};

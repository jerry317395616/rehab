frappe.pages['rehab-knowledge'].on_page_load=wrapper=>{
  $(wrapper).off('hide.rehabKnowledge').on('hide.rehabKnowledge',event=>{
    if(event.target===wrapper)frappe.pages['rehab-knowledge'].on_page_hide(wrapper);
  });
  wrapper.rehab_knowledge_ready=frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css','/assets/rehab/css/knowledge.css','/assets/rehab/js/knowledge_view.js'])
    .then(()=>frappe.require('/assets/rehab/js/knowledge.js?v=0.155.0'))
    .then(()=>frappe.require('/assets/rehab/js/knowledge_import.js?v=0.155.0'))
    .then(()=>{wrapper.rehab_knowledge=new window.RehabKnowledge(wrapper);});
};
frappe.pages['rehab-knowledge'].on_page_show=async wrapper=>{
  const visit=wrapper.rehab_knowledge_visit=(wrapper.rehab_knowledge_visit||0)+1;
  await wrapper.rehab_knowledge_ready;
  if(visit===wrapper.rehab_knowledge_visit)await wrapper.rehab_knowledge.show();
};
frappe.pages['rehab-knowledge'].on_page_hide=wrapper=>{
  wrapper.rehab_knowledge_visit=(wrapper.rehab_knowledge_visit||0)+1;
  wrapper.rehab_knowledge?.hide();
};

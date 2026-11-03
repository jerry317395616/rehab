frappe.pages['rehab-menu-admin'].on_page_load=wrapper=>{
  wrapper.rehab_menu_ready=frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css'])
    .then(()=>frappe.require(['/assets/rehab/js/menu_catalog.js?v=v3-20261103.js','/assets/rehab/js/menu_guide.js?v=20261103b.js']))
    .then(()=>{wrapper.rehab_menu_guide=new window.RehabMenuGuide(wrapper);});
};
frappe.pages['rehab-menu-admin'].on_page_show=async wrapper=>{await wrapper.rehab_menu_ready;wrapper.rehab_menu_guide.show();};

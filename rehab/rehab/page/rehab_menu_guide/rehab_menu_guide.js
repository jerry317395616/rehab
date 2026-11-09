frappe.pages['rehab-menu-guide'].on_page_load=wrapper=>{
  wrapper.rehab_menu_ready=frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css'])
    .then(()=>frappe.require(['/assets/rehab/js/menu_catalog.js?v=v3-20261103.js','/assets/rehab/js/menu_guide.js?v=20261103b.js']))
    .then(()=>{wrapper.rehab_menu_guide=new window.RehabMenuGuide(wrapper);});
};
frappe.pages['rehab-menu-guide'].on_page_show=async wrapper=>{
  const route=frappe.get_route();
  const menu=/^v3-01-(01|02|03)$/.exec(route[1]||'')?.[1];
  if(menu){
    if(menu==='01'){frappe.set_route('rehab-workbench');return;}
  }
  await wrapper.rehab_menu_ready;
  wrapper.rehab_menu_guide.show();
};

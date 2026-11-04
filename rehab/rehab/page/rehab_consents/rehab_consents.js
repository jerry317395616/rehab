frappe.pages['rehab-consents'].on_page_load=function(wrapper){
 const page=frappe.ui.make_app_page({parent:wrapper,title:'知情同意与多方签署',single_column:true});
 wrapper.consent_ready=new Promise(resolve=>frappe.require(['/assets/rehab/css/consent.css','/assets/rehab/js/consent_document.js?v=v3execution-20261104a'],()=>frappe.require('/assets/rehab/js/consent_admin.js?v=v3execution-20261104b',()=>{wrapper.consent_admin=new window.RehabConsentAdmin(page.main[0]);resolve();})));
};
frappe.pages['rehab-consents'].on_page_show=async function(wrapper){await wrapper.consent_ready;await wrapper.consent_admin.activate();};
frappe.pages['rehab-consents'].on_page_hide=function(wrapper){wrapper.consent_admin?.deactivate();};

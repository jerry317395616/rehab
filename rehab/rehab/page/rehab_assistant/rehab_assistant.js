frappe.pages['rehab-assistant'].on_page_load=wrapper=>{
 wrapper.rehab_ai_ready=frappe.require(['/assets/rehab/css/assistant.css','/assets/rehab/js/clinical.js','/assets/rehab/js/assistant_ui.js?v=menu-feedback-20261107']).then(()=>{const page=frappe.ui.make_app_page({parent:wrapper,title:'康复AI助手',single_column:true}),host=document.createElement('div');host.className='rai-page';page.body.append(host);wrapper.rehab_assistant=new window.RehabAssistant(host,{fullPage:true});return wrapper.rehab_assistant.ready;});
};
frappe.pages['rehab-assistant'].on_page_show=async wrapper=>{await wrapper.rehab_ai_ready;};

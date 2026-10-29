frappe.pages['rehab-video-editor'].on_page_load=wrapper=>{
 wrapper.rehab_video_ready=frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css'])
  .then(()=>frappe.require(['/assets/rehab/js/video_editor.js?v=0.96.0','/assets/rehab/css/video_editor.css?v=0.96.0']))
  .then(()=>{wrapper.rehab_video_editor=new window.RehabVideoEditor(wrapper);});
};
frappe.pages['rehab-video-editor'].on_page_show=async wrapper=>{await wrapper.rehab_video_ready;await wrapper.rehab_video_editor.show();};
frappe.pages['rehab-video-editor'].on_page_hide=wrapper=>wrapper.rehab_video_editor?.hide();

frappe.pages['rehab-live-center'].on_page_load=function(wrapper){
  const page=frappe.ui.make_app_page({parent:wrapper,title:'直播课程管理',single_column:true});
  wrapper.live_ready=new Promise(resolve=>frappe.require(['/assets/rehab/css/live.css','/assets/rehab/vendor/hls/hls.light.min.js'],()=>frappe.require('/assets/rehab/js/live_player.js',()=>frappe.require('/assets/rehab/js/live_admin.js',()=>{wrapper.live_admin=new window.RehabLiveAdmin(page.main[0]);resolve();}))));
};
frappe.pages['rehab-live-center'].on_page_show=async function(wrapper){await wrapper.live_ready;await wrapper.live_admin.activate();};

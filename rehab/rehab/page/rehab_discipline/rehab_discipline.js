frappe.pages['rehab-discipline'].on_page_load=function(wrapper){
 const page=frappe.ui.make_app_page({parent:wrapper,title:'学科运营',single_column:true});
 frappe.router.on('change',()=>{if(frappe.get_route()[0]!=='rehab-discipline')for(const video of wrapper.querySelectorAll('video')){video.pause();video.removeAttribute('src');video.load();}});
 wrapper.discipline_ready=frappe.require(['/assets/rehab/css/discipline.css','/assets/rehab/js/discipline.js?v=0.96.0']).then(()=>{wrapper.discipline=new window.RehabDiscipline(page.main[0]);return wrapper.discipline.ready;});
};
frappe.pages['rehab-discipline'].on_page_show=async wrapper=>{await wrapper.discipline_ready;const work=frappe.get_route()[1];if(work)await wrapper.discipline.openWork(work);};
frappe.pages['rehab-discipline'].on_page_hide=wrapper=>{for(const video of wrapper.querySelectorAll('video')){video.pause();video.removeAttribute('src');video.load();}};

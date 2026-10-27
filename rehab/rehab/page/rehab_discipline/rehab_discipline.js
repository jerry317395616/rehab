frappe.pages['rehab-discipline'].on_page_load=function(wrapper){
 const page=frappe.ui.make_app_page({parent:wrapper,title:'学科运营',single_column:true});
 frappe.require(['/assets/rehab/css/discipline.css','/assets/rehab/js/discipline.js'],()=>{wrapper.discipline=new window.RehabDiscipline(page.main[0]);});
};

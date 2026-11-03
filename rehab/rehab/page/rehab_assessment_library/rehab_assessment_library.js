frappe.pages['rehab-assessment-library'].on_page_load=wrapper=>{
  wrapper.rehab_profile_ready=frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css'])
    .then(()=>frappe.require(['/assets/rehab/js/assessment_profiles.js?v=library-20261103.js','/assets/rehab/css/assessment_profiles.css?v=library-20261103.css']))
    .then(()=>{wrapper.rehab_profile=new window.RehabAssessmentProfiles(wrapper);});
};
frappe.pages['rehab-assessment-library'].on_page_show=async wrapper=>{await wrapper.rehab_profile_ready;await wrapper.rehab_profile.show();};
frappe.pages['rehab-assessment-library'].on_page_hide=wrapper=>wrapper.rehab_profile?.hide();

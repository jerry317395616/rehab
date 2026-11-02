frappe.pages["rehab-courses"].on_page_load = wrapper => {
  wrapper.rehab_courses_ready = frappe.require(["/assets/rehab/js/clinical.js", "/assets/rehab/css/clinical.css", "/assets/rehab/js/course_workbench.js?v=patient-courses-20261102", "/assets/rehab/css/course_workbench.css"])
    .then(() => { wrapper.rehab_courses = new window.RehabCourseWorkbench(wrapper); });
};
frappe.pages["rehab-courses"].on_page_show = async wrapper => {
  await wrapper.rehab_courses_ready; await wrapper.rehab_courses.show();
};

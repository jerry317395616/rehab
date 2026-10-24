frappe.pages["rehab-courses"].on_page_load = wrapper => {
  wrapper.rehab_courses_ready = frappe.require(["/assets/rehab/js/clinical.js", "/assets/rehab/css/clinical.css", "/assets/rehab/js/course.js"])
    .then(() => { wrapper.rehab_courses = new window.RehabCourses(wrapper); });
};
frappe.pages["rehab-courses"].on_page_show = async wrapper => {
  await wrapper.rehab_courses_ready; await wrapper.rehab_courses.show();
};

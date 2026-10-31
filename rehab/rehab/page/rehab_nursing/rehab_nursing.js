frappe.pages["rehab-nursing"].on_page_load = (wrapper) => {
  wrapper.rehab_nursing_ready = frappe
    .require([
      "/assets/rehab/js/clinical.js",
      "/assets/rehab/css/clinical.css",
      "/assets/rehab/js/care.js",
      "/assets/rehab/js/nursing_print.js",
      "/assets/rehab/js/nursing_tools.js?v=archive-v4-20261031",
      "/assets/rehab/js/care_workbench.js",
      "/assets/rehab/css/care_workbench.css",
      "/assets/rehab/js/nursing_workbench.js",
      "/assets/rehab/css/nursing_workbench.css",
    ])
    .then(() => {
      wrapper.rehab_nursing = new window.RehabNursingWorkbench(wrapper);
    });
};
frappe.pages["rehab-nursing"].on_page_show = async (wrapper) => {
  await wrapper.rehab_nursing_ready;
  await wrapper.rehab_nursing.show();
};

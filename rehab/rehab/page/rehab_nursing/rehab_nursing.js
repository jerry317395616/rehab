frappe.pages["rehab-nursing"].on_page_load = (wrapper) => {
  wrapper.rehab_nursing_ready = frappe
    .require([
      "/assets/rehab/js/clinical.js",
      "/assets/rehab/css/clinical.css",
      "/assets/rehab/js/care.js",
      "/assets/rehab/js/nursing_print.js",
      "/assets/rehab/js/nursing_tools.js",
    ])
    .then(() => {
      wrapper.rehab_nursing = new window.RehabCare(wrapper, true);
    });
};
frappe.pages["rehab-nursing"].on_page_show = async (wrapper) => {
  await wrapper.rehab_nursing_ready;
  await wrapper.rehab_nursing.show();
};

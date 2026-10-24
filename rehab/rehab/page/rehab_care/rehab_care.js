frappe.pages["rehab-care"].on_page_load = (wrapper) => {
  wrapper.rehab_care_ready = frappe
    .require([
      "/assets/rehab/js/clinical.js",
      "/assets/rehab/css/clinical.css",
      "/assets/rehab/js/care.js",
      "/assets/rehab/js/nursing_print.js",
    ])
    .then(() => {
      wrapper.rehab_care = new window.RehabCare(wrapper);
    });
};
frappe.pages["rehab-care"].on_page_show = async (wrapper) => {
  await wrapper.rehab_care_ready;
  await wrapper.rehab_care.show();
};

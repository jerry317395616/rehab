frappe.pages["rehab-equipment"].on_page_load = wrapper => {
  wrapper.rehab_equipment_ready = frappe.require(["/assets/rehab/js/clinical.js", "/assets/rehab/css/clinical.css", "/assets/rehab/css/equipment.css", "/assets/rehab/js/equipment.js"])
    .then(() => frappe.require(["/assets/rehab/css/equipment_workbench.css", "/assets/rehab/js/equipment_workbench.js"]))
    .then(() => { wrapper.rehab_equipment = new window.RehabEquipmentWorkbench(wrapper); });
};
frappe.pages["rehab-equipment"].on_page_show = async wrapper => {
  await wrapper.rehab_equipment_ready; await wrapper.rehab_equipment.show();
};

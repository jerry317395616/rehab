frappe.pages['rehab-resource-board'].on_page_load = wrapper => {
  wrapper.rehab_resource_board_ready = frappe.require(['/assets/rehab/js/clinical.js','/assets/rehab/css/clinical.css','/assets/rehab/js/resource_board.js','/assets/rehab/css/resource_board.css'])
    .then(() => { wrapper.rehab_resource_board = new window.RehabResourceBoard(wrapper); });
};
frappe.pages['rehab-resource-board'].on_page_show = async wrapper => { await wrapper.rehab_resource_board_ready; await wrapper.rehab_resource_board.show(); };
frappe.pages['rehab-resource-board'].on_page_hide = wrapper => { wrapper.rehab_resource_board?.hide(); };

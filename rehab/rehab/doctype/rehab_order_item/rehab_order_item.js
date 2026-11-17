frappe.ui.form.on('Rehab Order Item', {
  setup(frm) {
    frm.set_query('order_type', () => ({ filters: { disabled: 0 } }));
    frm.set_query('order_category', () => ({
      filters: { order_type: frm.doc.order_type || '', disabled: 0 },
    }));
  },
  order_type(frm) {
    frm.set_value('order_category', '');
  },
});

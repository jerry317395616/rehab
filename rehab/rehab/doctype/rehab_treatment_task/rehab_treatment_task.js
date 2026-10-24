frappe.ui.form.on("Rehab Treatment Task", {
	refresh(frm) {
		frm.disable_save();
		frm.add_custom_button("打开治疗排程", () => frappe.set_route("rehab-schedule", frm.doc.name));
	}
});

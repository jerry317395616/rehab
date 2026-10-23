/* Copyright (c) 2026. See license.txt for license details. */
frappe.ui.form.on("Rehab Assessment Task", {
	refresh(frm) {
		frm.disable_form();
		frm.page.set_primary_action("打开评估工作台", () => {
			frappe.route_options = {};
			if (frm.doc.patient) frappe.route_options.patient = frm.doc.patient;
			if (!frm.is_new()) frappe.route_options.task = frm.doc.name;
			frappe.set_route("rehab-assessments");
		});
	},
});

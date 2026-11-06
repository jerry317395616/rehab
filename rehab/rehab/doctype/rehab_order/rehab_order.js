/* Copyright (c) 2026. See license.txt for license details. */

(() => {
	const clinical_fields = [
		"patient", "company", "care_setting", "clinical_department", "therapy_type",
		"sessions_planned", "start_date", "end_date", "frequency", "clinical_notes",
		"clinical_reviewer", "assigned_therapist", "order_term", "inpatient_record",'patient_encounter','prescription_json',
	];
	const has_role = (role) => frappe.user.has_role(role);
	const is_administrator = () => frappe.session.user === "Administrator";
	const is_manager = () => is_administrator() || has_role("Rehab Manager");
	const intro = {
		Draft: ["草稿可编辑。提交前请确认患者、治疗项目与指定临床审核人；提交后临床内容锁定。", "blue"],
		"Pending Review": ["等待指定临床医生确认。当前医嘱尚未授权，不能用于治疗或计费。", "blue"],
		"Awaiting Signature": ["临床确认已完成。CA 服务尚未配置，签章验证通过前不能用于治疗或计费。", "orange"],
		Authorized: ["医嘱已授权。治疗与计费时，系统仍会校验签章、医嘱内容及患者、项目等信息。", "green"],
		Rejected: ["医嘱已退回并锁定，请查看审核意见。需要调整方案时，请新建医嘱。", "red"],
		Cancelled: ["医嘱已取消，不能继续用于治疗或计费。", "gray"],
	};

	function saved(frm) {
		if (frm.is_new() || frm.is_dirty()) {
			frappe.msgprint({ title: "请先保存", message: "请先保存当前医嘱，再执行流程操作。", indicator: "orange" });
			return false;
		}
		return !frm.rehab_action_pending;
	}

	async function transition(frm, method, args, message) {
		if (!saved(frm)) return;
		frm.rehab_action_pending = true;
		try {
			if(window.RehabInsuranceAction)await window.RehabInsuranceAction.guardMethod(`rehab.api.${method}`,{name:frm.doc.name,...args});
			await frappe.call({
				method: `rehab.api.${method}`,
				args: { name: frm.doc.name, ...args },
				freeze: true,
				freeze_message: message,
			});
			await frm.reload_doc();
			frappe.show_alert({ message: "医嘱状态已更新", indicator: "green" });
		} catch (_error) {
			// Frappe displays the server's validation or permission message.
		} finally {
			frm.rehab_action_pending = false;
		}
	}

	function reason_dialog(frm, { title, label, required, action, method, args }) {
		if (!saved(frm)) return;
		const dialog = new frappe.ui.Dialog({
			title,
			fields: [{ fieldname: "reason", fieldtype: "Small Text", label, reqd: required }],
			primary_action_label: action,
			primary_action(values) {
				const reason = (values.reason || "").trim();
				if (required && !reason) {
					frappe.msgprint("请填写具体原因。");
					return;
				}
				dialog.hide();
				transition(frm, method, { ...args, [method === "cancel_order" ? "reason" : "comment"]: reason }, "正在更新医嘱…");
			},
		});
		dialog.show();
	}

	async function show_events(frm) {
		const dialog = new frappe.ui.Dialog({
			title: "医嘱流程记录",
			size: "large",
			fields: [{ fieldname: "events", fieldtype: "HTML" }],
		});
		const wrapper = dialog.fields_dict.events.$wrapper.get(0);
		wrapper.textContent = "正在读取流程记录…";
		dialog.show();
		try {
			const response = await frappe.call({
				method: "rehab.api.get_order_events",
				args: { name: frm.doc.name },
				type: "GET",
			});
			const rows = response.message;
			if (!Array.isArray(rows)) throw new Error("Invalid event response");
			if (!rows.length) {
				wrapper.textContent = "尚无流程变更记录。提交、审核或取消操作后，可在此查看记录。";
				return;
			}
			const status_names = {
				Draft: "草稿", "Pending Review": "待临床确认", "Awaiting Signature": "待 CA 签章",
				Authorized: "已授权", Rejected: "已退回", Cancelled: "已取消",
			};
			const action_names = { Submitted: "提交确认", Accepted: "临床确认", Rejected: "退回", Cancelled: "取消" };
			const table = document.createElement("table");
			table.className = "table table-bordered table-condensed";
			const thead = document.createElement("thead");
			const head_row = document.createElement("tr");
			for (const label of ["时间", "操作", "操作人", "状态变更", "说明"]) {
				const cell = document.createElement("th");
				cell.textContent = label;
				cell.scope = "col";
				head_row.append(cell);
			}
			thead.append(head_row);
			const tbody = document.createElement("tbody");
			for (const event of rows) {
				const row = document.createElement("tr");
				const values = [
					event.event_time ? frappe.datetime.str_to_user(event.event_time) : "—",
					action_names[event.action] || event.action || "—",
					event.actor || "—",
					`${status_names[event.from_status] || event.from_status || "—"} → ${status_names[event.to_status] || event.to_status || "—"}`,
					event.comment || "—",
				];
				for (const value of values) {
					const cell = document.createElement("td");
					cell.textContent = value;
					cell.style.overflowWrap = "anywhere";
					cell.style.whiteSpace = "pre-wrap";
					row.append(cell);
				}
				tbody.append(row);
			}
			table.append(thead, tbody);
			wrapper.style.overflowX = "auto";
			wrapper.replaceChildren(table);
		} catch (_error) {
			wrapper.textContent = "暂时无法读取流程记录，请检查访问权限或稍后重试。";
		}
	}

	frappe.ui.form.on("Rehab Order", {
		setup(frm) {
			frm.set_query("therapy_type", () => ({filters:{disabled:0,rehab_catalog_disabled:0}}));
			frm.set_query("inpatient_record", () => ({filters:{patient:frm.doc.patient,company:frm.doc.company,status:["in",["Admitted","Discharge Scheduled"]]}}));
			frm.set_query("patient_encounter", () => ({filters:{patient:frm.doc.patient,company:frm.doc.company,docstatus:['!=',2]}}));
		},
		patient(frm) { if ((frm.doc.status || "Draft") === "Draft") {if(frm.doc.inpatient_record)frm.set_value("inpatient_record", null);if(frm.doc.patient_encounter)frm.set_value("patient_encounter", null);if(frm.doc.prescription_json)frm.set_value('prescription_json',null);} },
		company(frm) { if ((frm.doc.status || "Draft") === "Draft") {if(frm.doc.inpatient_record)frm.set_value("inpatient_record", null);if(frm.doc.patient_encounter)frm.set_value("patient_encounter", null);if(frm.doc.prescription_json)frm.set_value('prescription_json',null);} },
		therapy_type(frm) {if((frm.doc.status || 'Draft')==='Draft'&&frm.doc.prescription_json)frm.set_value('prescription_json',null);},
		prescription_json(frm) {window.rehab_prescription?.render(frm);},
		care_setting(frm) { if ((frm.doc.status || "Draft") === "Draft") {if(frm.doc.care_setting === "Outpatient" && frm.doc.inpatient_record)frm.set_value("inpatient_record", null);if(frm.doc.care_setting !== "Outpatient" && frm.doc.patient_encounter)frm.set_value("patient_encounter", null);} },
		async refresh(frm) {
			await frappe.require('/assets/rehab/js/prescription_editor.js?v=archive-v4-20261031');window.rehab_prescription.render(frm);
			const status = frm.doc.status || "Draft";
			for (const field of clinical_fields) {
				frm.set_df_property(field, "read_only", status !== "Draft");
			}
			const [message, color] = intro[status] || ["流程状态由服务器维护。", "blue"];
			frm.set_intro(`${message}<br>流程状态、审核结果与签章凭证由服务器维护。`, color);
			frm.add_custom_button("康复工作台", () => frappe.set_route("rehab-workbench"));
			if (frm.is_new()) return;
			frm.add_custom_button("流程记录", () => show_events(frm));
			frm.add_custom_button("知情同意与签署", () => { frappe.route_options = {source_doctype:"Rehab Order",source_name:frm.doc.name,patient:frm.doc.patient,company:frm.doc.company}; frappe.set_route("rehab-consents"); });
			frm.add_custom_button("疗程与节点评估", () => frappe.set_route("rehab-courses", frm.doc.name));
			frm.add_custom_button("护理医嘱查询", () => { frappe.route_options = {rehab_order:frm.doc.name}; frappe.set_route("rehab-nursing"); });
			if (frm.doc.order_term === "Long Term" && ['rehab-order-v2','rehab-order-v3','rehab-order-v4'].includes(frm.doc.content_schema)) {
				frappe.require("/assets/rehab/js/nursing_print.js").then(() => {
					if (frm.doc.order_term !== "Long Term" || !['rehab-order-v2','rehab-order-v3','rehab-order-v4'].includes(frm.doc.content_schema)) return;
					frm.add_custom_button("打印长期医嘱", () => { if(saved(frm)) window.rehab_nursing_print.openSheet([frm.doc.name]); });
				});
			}

			const owns_order = frm.doc.requested_by === frappe.session.user;
			const can_submit = is_manager() || (owns_order && has_role("Rehab Physician"));
			if (status === "Draft" && can_submit) {
				frm.add_custom_button("提交临床确认", () => {
					if (!saved(frm)) return;
					frappe.confirm("提交后临床内容将锁定，并交由指定医生确认。是否提交？", () => {
						transition(frm, "submit_order", {}, "正在提交临床确认…");
					});
				}, "医嘱操作");
			}
			const assigned_reviewer = frm.doc.clinical_reviewer === frappe.session.user;
			const can_review = assigned_reviewer && (is_administrator() || has_role("Rehab Clinical Reviewer"));
			if (status === "Pending Review" && can_review) {
				frm.add_custom_button("确认医嘱", () => reason_dialog(frm, {
					title: "临床确认 · 确认后进入待 CA 签章",
					label: "审核意见（选填）", required: false, action: "确认并等待签章",
					method: "review_order", args: { decision: "accept" },
				}), "医嘱操作");
				frm.add_custom_button("退回医嘱", () => reason_dialog(frm, {
					title: "退回医嘱", label: "退回原因", required: true, action: "确认退回",
					method: "review_order", args: { decision: "reject" },
				}), "医嘱操作");
			}
			if (status === "Awaiting Signature" && (is_manager() || owns_order || assigned_reviewer)) {
				frm.add_custom_button("请求 CA 签章", () => {
					transition(frm, "request_signature", {}, "正在检查 CA 接入状态…");
				}, "医嘱操作");
			}
			if (!["Rejected", "Cancelled"].includes(status) && (is_manager() || owns_order)) {
				frm.add_custom_button("取消医嘱", () => reason_dialog(frm, {
					title: "取消医嘱", label: "取消原因", required: true, action: "确认取消",
					method: "cancel_order", args: {},
				}), "医嘱操作");
			}
		},
	});
})();

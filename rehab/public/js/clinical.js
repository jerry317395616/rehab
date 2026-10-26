/* Copyright (c) 2026. See license.txt for license details. */
(() => {
	if (window.rehab_clinical) return;
	const userNames = new Map();
	const userName = (value, empty = "—") => {
		if (!value) return empty;
		const name = userNames.get(value) || frappe.boot?.user_info?.[value]?.fullname;
		if (name && name !== value) return name;
		if (value === "Administrator") return "系统管理员";
		if (value === "Guest") return "访客";
		return name && !name.includes("@") ? name : "未设置姓名";
	};
	const registerUserNames = (names = {}) => {
		Object.entries(names).forEach(([id, name]) => userNames.set(id, name));
	};
	const el = (tag, className = "", text) => {
		const result = document.createElement(tag);
		result.className = className;
		if (text !== undefined && text !== null) result.textContent = String(text);
		return result;
	};
	const button = (label, handler, primary = false) => {
		const result = el("button", `btn btn-${primary ? "primary" : "default"} btn-sm`, label);
		result.type = "button";
		result.addEventListener("click", handler);
		return result;
	};
	const field = (label, { type = "text", value = "", options, placeholder = "" } = {}) => {
		const wrap = el("label", "rc-field");
		wrap.append(el("span", "rc-label", label));
		const input = el(options ? "select" : type === "textarea" ? "textarea" : "input", "form-control");
		input.setAttribute("aria-label", label);
		if (options) {
			for (const item of options) {
				const option = el("option", "", typeof item === "string" ? item : item.label);
				option.value = typeof item === "string" ? item : item.value;
				input.append(option);
			}
		} else if (type !== "textarea") input.type = type;
		input.value = value;
		input.placeholder = placeholder;
		wrap.append(input);
		return { wrap, input };
	};
	const linkField = (label, doctype, value = "") => {
		const wrap = el("div", "rc-field");
		const control = frappe.ui.form.make_control({
			parent: wrap, render_input: true,
			df: { fieldtype: "Link", fieldname: `rc_${doctype.toLowerCase().replaceAll(" ", "_")}`, label, options: doctype },
		});
		control.$input.attr("aria-label", label);
		const ready = value ? Promise.resolve(control.set_value(value)) : Promise.resolve();
		return { wrap, control, ready, get: () => control.get_value() || "" };
	};
	const notice = (text, error = false) => {
		const result = el("div", `rc-notice${error ? " rc-error" : ""}`, text);
		result.setAttribute("role", error ? "alert" : "status");
		return result;
	};
	const errorMessage = (error) => {
		const response = error?.responseJSON || error;
		try {
			const messages = JSON.parse(response?._server_messages || "[]");
			if (messages.length) {
				const message = typeof messages[0] === "string" ? JSON.parse(messages[0]) : messages[0];
				if (message?.message) return String(message.message);
			}
		} catch (_) { /* Preserve a plain-text error without interpreting server markup. */ }
		return error?.message || response?.exception?.split(": ").slice(1).join(": ") || "请求未完成，请检查网络或权限后重试。当前输入仍保留。";
	};
	const api = async (method, args = {}) => {
		if(window.RehabInsuranceAction)await window.RehabInsuranceAction.guardMethod(method,args);
		const response = await frappe.call({ method, args, type: "POST", silent: true });
		if (response.exc || response.message === undefined) throw new Error("服务器返回无效结果，请刷新后重试。");
		registerUserNames(response._rehab_user_names);
		return response.message;
	};
	const labels = {
		Assigned: "待评估", "In Progress": "评估中", Completed: "已归档", Cancelled: "已取消",
		Initial: "初期", Interim: "中期", Final: "末期", Outpatient: "门诊", Inpatient: "住院", Bedside: "床旁",
		Draft: "草稿", "Pending Review": "待临床确认", "Awaiting Signature": "待 CA 签章",
		Authorized: "已授权", Rejected: "已退回", Open: "进行中", Closed: "已关闭",
		Physician: "医师", Therapist: "治疗师", Nurse: "护士", Sum: "总和", Average: "平均值",
		Verified: "核对一致", Mismatch: "核对不符", Submitted: "已归档",
		Active: "进行中", Terminated: "已终止",
	};
	const label = (value) => labels[value] || value || "—";
	const badge = (value) => el("span", `rc-badge ${["Completed", "Authorized"].includes(value) ? "rc-badge-green" : value === "Cancelled" ? "rc-badge-muted" : ""}`, label(value));
	const open = (doctype, name) => frappe.set_route("Form", doctype, name);
	const link = (text, doctype, name) => {
		const result = button(text || name, () => open(doctype, name));
		result.className = "rc-link";
		return result;
	};
	const table = (columns, rows, render) => {
		const wrap = el("div", "rc-table-scroll");
		const result = el("table", "rc-table");
		const head = el("thead");
		const header = el("tr");
		columns.forEach((column) => header.append(el("th", "", column)));
		head.append(header);
		const body = el("tbody");
		rows.forEach((row, index) => {
			const tr = el("tr");
			render(row, index).forEach((value) => {
				const td = el("td");
				if (value instanceof Node) td.append(value);
				else td.textContent = value === undefined || value === null || value === "" ? "—" : String(value);
				tr.append(td);
			});
			body.append(tr);
		});
		result.append(head, body);
		wrap.append(result);
		return wrap;
	};
	const pairs = (items) => {
		const result = el("dl", "rc-pairs");
		for (const [key, value] of items) {
			const pair = el("div");
			pair.append(el("dt", "", key), el("dd", "", value === 0 ? 0 : value || "—"));
			result.append(pair);
		}
		return result;
	};
	const panel = (title, description) => {
		const root = el("section", "rc-panel");
		const head = el("div", "rc-panel-head");
		const copy = el("div");
		copy.append(el("h3", "", title));
		if (description) copy.append(el("p", "rc-muted", description));
		head.append(copy);
		const body = el("div", "rc-panel-body");
		root.append(head, body);
		return { root, head, body };
	};
	const patientContext = (pageName) => {
		const route = frappe.get_route();
		const index = route.indexOf(pageName);
		const patient = (index >= 0 ? route[index + 1] : "") || frappe.route_options?.patient || "";
		if (frappe.route_options?.patient) {
			delete frappe.route_options.patient;
			if (!Object.keys(frappe.route_options).length) frappe.route_options = null;
		}
		return patient;
	};
	const prescriptionText = value => {
		if(!value)return '历史医嘱未包含结构化规则；新增治疗和收费前须重新开立结构化医嘱并完成临床确认和签章。';
		const findings={Clear:'未见风险',Precaution:'需注意',Contraindicated:'存在禁忌',Unknown:'尚未核实'};
		return `已签署治疗规则：每次 ${value.duration_min}–${value.duration_max} 分钟；${value.period_kind==='Rolling'?'滚动':'固定日历'} ${value.period_days} 天最多 ${value.period_limit} 次；上次结束后间隔至少 ${value.gap_minutes} 分钟；${value.equipment==='Required'?'必须使用设备':'设备非必需'}。\n临床核对：${value.risk.assessed_at}。\n${value.risk.checks.map(r=>`${r.label}：${findings[r.result]}；${r.finding || '未记录额外发现'}`).join('\n')}\n注意及处置方案：${value.risk.precautions || '—'}`;
	};
	window.rehab_clinical = { el, button, field, linkField, notice, errorMessage, api, label, badge, open, link, table, pairs, panel, patientContext,prescriptionText,userName,registerUserNames };
})();

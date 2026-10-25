/* Copyright (c) 2026. See license.txt for license details. */
(() => {
	class RehabPatients {
		constructor(wrapper) {
			this.C = window.rehab_clinical;
			this.page = frappe.ui.make_app_page({ parent: wrapper, title: "康复患者中心", single_column: true });
			this.root = this.C.el("div", "rehab-clinical");
			this.page.body.append(this.root);
			this.page.set_secondary_action("刷新", () => this.refresh(), "refresh");
			this.page_number = 1;
			this.list_request = 0;
			this.detail_request = 0;
			this.selected_patient = "";
			this.build();
		}

		build() {
			const C = this.C;
			const hero = C.el("section", "rc-hero");
			const copy = C.el("div");
			copy.append(C.el("p", "rc-eyebrow", "中医康复 · 患者全程"), C.el("h2", "", "围绕患者，串联康复诊疗"), C.el("p", "", "查看档案、医嘱、评估与执行记录，按当前账号的权限呈现各项业务。"));
			hero.append(copy);
			this.root.append(hero);
			const filters = C.el("form", "rc-toolbar");
			this.search = C.field("患者姓名或编号", { placeholder: "搜索患者" });
			this.care = C.field("诊疗场景", { options: [{ value: "", label: "全部场景" }, ...["Outpatient", "Inpatient", "Bedside"].map((value) => ({ value, label: C.label(value) }))] });
			this.department = C.linkField("科室", "Medical Department");
			this.status = C.field("医嘱状态", { options: [{ value: "", label: "全部状态" }, ...["Draft", "Pending Review", "Awaiting Signature", "Authorized", "Rejected", "Cancelled"].map((value) => ({ value, label: C.label(value) }))] });
			this.query_button = C.button("查询", () => this.searchPatients(), true);
			filters.append(this.search.wrap, this.care.wrap, this.department.wrap, this.status.wrap, this.query_button, C.button("重置", () => {
				this.search.input.value = "";
				this.care.input.value = "";
				this.department.control.set_value("");
				this.status.input.value = "";
				this.searchPatients();
			}));
			filters.addEventListener("submit", (event) => { event.preventDefault(); this.searchPatients(); });
			this.root.append(filters);
			this.notice = C.el("div");
			this.root.append(this.notice);
			const columns = C.el("div", "rc-columns");
			this.list_panel = C.panel("患者列表", "科室、场景和状态筛选基于可见康复业务");
			this.list_panel.body.style.padding = "0";
			this.list = C.el("div", "rc-list");
			this.pager = C.el("div", "rc-pager");
			this.list_panel.body.append(this.list, this.pager);
			this.detail = C.el("div", "rc-stack");
			const empty = C.el("div", "rc-detail-empty");
			empty.append(C.el("h3", "", "选择一位患者"), C.el("p", "rc-muted", "左侧选择患者后，即可查看四个业务板块。"));
			this.detail.append(empty);
			columns.append(this.list_panel.root, this.detail);
			this.root.append(columns);
		}

		show() {
			const patient = this.C.patientContext("rehab-patients");
			this.loadList();
			if (patient) this.selectPatient(patient, false);
		}

		refresh() {
			this.loadList();
			if (this.selected_patient) this.selectPatient(this.selected_patient, false);
		}

		searchPatients() { this.page_number = 1; this.loadList(); }

		async loadList() {
			const C = this.C;
			const request = ++this.list_request;
			this.query_button.disabled = true;
			this.pager.querySelectorAll("button").forEach((button) => { button.disabled = true; });
			this.notice.replaceChildren(C.notice("正在读取患者列表…"));
			try {
				const data = await C.api("rehab.clinical_api.get_patient_list", {
					search: this.search.input.value.trim(), care_setting: this.care.input.value,
					department: this.department.get(), order_status: this.status.input.value, page: this.page_number,
				});
				if (request !== this.list_request) return;
				this.notice.replaceChildren();
				this.list.replaceChildren();
				for (const patient of data.patients) {
					const row = C.button("", () => this.selectPatient(patient.name));
					row.className = "rc-patient-row";
					row.dataset.patient = patient.name;
					row.setAttribute("aria-pressed", String(patient.name === this.selected_patient));
					const title = C.el("div", "rc-row-title");
					title.append(C.el("span", "", patient.patient_name || patient.name));
					if (patient.latest_order_status) title.append(C.badge(patient.latest_order_status));
					row.append(title, C.el("div", "rc-row-meta", [patient.name, patient.sex, patient.dob].filter(Boolean).join(" · ")));
					if (patient.care_setting || patient.department) row.append(C.el("div", "rc-row-meta", [patient.care_setting ? C.label(patient.care_setting) : "", patient.department].filter(Boolean).join(" · ")));
					this.list.append(row);
				}
				if (!data.patients.length) this.list.append(C.el("div", "rc-empty", "当前筛选条件下没有可见患者。"));
				this.pager.replaceChildren(C.el("span", "", `共 ${data.total} 位 · 第 ${data.page} 页`));
				const actions = C.el("div", "rc-actions");
				const previous = C.button("上一页", () => { this.page_number -= 1; this.loadList(); });
				const next = C.button("下一页", () => { this.page_number += 1; this.loadList(); });
				previous.disabled = data.page <= 1;
				next.disabled = !data.has_more;
				actions.append(previous, next);
				this.pager.append(actions);
			} catch (error) {
				if (request === this.list_request) {
					this.notice.replaceChildren(C.notice(C.errorMessage(error), true));
					this.list.replaceChildren(C.el("div", "rc-empty", "患者列表未加载，请重试。"));
					this.pager.replaceChildren();
				}
			} finally { if (request === this.list_request) this.query_button.disabled = false; }
		}

		async selectPatient(patient, updateRoute = true) {
			if (updateRoute) {
				frappe.set_route("rehab-patients", patient);
				return;
			}
			const C = this.C;
			const request = ++this.detail_request;
			this.selected_patient = patient;
			for (const row of this.list.querySelectorAll("[data-patient]")) row.setAttribute("aria-pressed", String(row.dataset.patient === patient));
			this.detail.replaceChildren(C.notice("正在读取患者诊疗资料…"));
			try {
				const data = await C.api("rehab.clinical_api.get_patient_overview", { patient });
				if (request !== this.detail_request) return;
				this.renderDetail(data);
			} catch (error) {
				if (request === this.detail_request) this.detail.replaceChildren(C.notice(C.errorMessage(error), true));
			}
		}

		renderDetail(data) {
			const C = this.C;
			const patient = data.patient;
			this.detail.replaceChildren();
			const profile = C.panel("01 · 患者档案", `${patient.patient_name || patient.name} · ${patient.name}`);
			const actions = C.el("div", "rc-actions");
			actions.append(C.button("打开档案", () => C.open("Patient", patient.name)));
			actions.append(C.button("康复随访", () => { frappe.route_options = {patient:patient.name}; frappe.set_route('rehab-followups'); }));
			if (data.capabilities.can_create_order) actions.append(C.button("新建医嘱", () => frappe.new_doc("Rehab Order", { patient: patient.name })));
			if (data.capabilities.can_assign_assessment) actions.append(C.button("安排评估", () => {
				frappe.route_options = { patient: patient.name, assign_assessment: 1 };
				frappe.set_route("rehab-assessments");
			}, true));
			profile.head.append(actions);
			profile.body.append(C.pairs([
				["性别", patient.sex], ["出生日期", patient.dob], ["血型", patient.blood_group],
				["手机", patient.mobile], ["邮箱", patient.email], ["住院状态", patient.inpatient_status],
			]));
			this.detail.append(profile.root);
			const orders = C.panel("02 · 医嘱与治疗计划", "原生治疗计划与康复医嘱共用患者资料");
			orders.body.append(this.records("康复医嘱", data.sections.orders, (row) => ({ title: row.therapy_type || row.name, status: row.status, meta: [row.name, row.start_date, row.care_setting && C.label(row.care_setting), row.clinical_department, row.sessions_planned != null ? `计划 ${row.sessions_planned} 次` : ""] })));
			orders.body.append(this.records("治疗计划", data.sections.plans, (row) => ({ title: row.name, status: row.status, meta: [row.start_date, row.practitioner_name, `已完成 ${row.total_sessions_completed ?? "—"} / ${row.total_sessions ?? "—"} 次`] })));
			const evaluations = C.panel("03 · 评估与治疗执行", "区分康复评估任务、原生评估及实际治疗记录");
			evaluations.head.append(C.button("治疗排程", () => { frappe.route_options = { patient: patient.name }; frappe.set_route("rehab-schedule"); }));
			evaluations.head.append(C.button("评估工作台", () => {
				frappe.route_options = { patient: patient.name };
				frappe.set_route("rehab-assessments");
			}));
			evaluations.body.append(this.records("康复评估任务", data.sections.assessments, (row) => ({ title: row.assessment_template, status: row.status, meta: [C.label(row.stage), row.due_date && `到期 ${row.due_date}`, C.userName(row.assigned_to), row.status === "Completed" ? `得分 ${row.total_score}` : row.status === "In Progress" ? `暂计 ${row.total_score}` : ""], action: () => { frappe.route_options = { patient: patient.name, task: row.name }; frappe.set_route("rehab-assessments"); } })));
			evaluations.body.append(this.records("原生患者评估", data.sections.native_assessments, (row) => ({ title: row.assessment_template, meta: [row.assessment_datetime, row.total_score_obtained != null ? `得分 ${row.total_score_obtained}${row.total_score != null ? ` / ${row.total_score}` : ""}` : "", row.docstatus === 1 ? "已提交" : row.docstatus === 2 ? "已取消" : "草稿"] })));
			evaluations.body.append(this.records("治疗执行记录", data.sections.therapy_sessions, (row) => ({ title: row.therapy_type || row.name, meta: [row.start_date, row.start_time, row.practitioner, row.docstatus === 1 ? "已提交" : row.docstatus === 2 ? "已取消" : "草稿"] })));
			const notes = C.panel("04 · 临床记录", "查看临床文书和护理任务的原始记录");
			notes.body.append(this.records("临床文书", data.sections.clinical_notes, (row) => ({ title: row.clinical_note_type || row.name, meta: [row.posting_date, row.practitioner] })));
			notes.body.append(this.records("护理任务", data.sections.nursing_tasks, (row) => ({ title: row.title || row.name, status: row.status, meta: [row.date, C.userName(row.user)] })));
			notes.body.append(this.records("中医与康复护理执行记录", data.sections.clinical_records, (row) => ({ title: row.therapy_type, status: row.status, meta: [row.kind === "TCM" ? "中医治疗" : "康复护理", row.actual_end, C.userName(row.recorded_by)], action: () => frappe.set_route("rehab-care", row.treatment_task, row.name) })));
			notes.body.append(this.records("康复护理核对与执行", data.sections.rehab_nursing, (row) => ({ title: row.therapy_type, status: row.status, meta: [row.due_at, C.userName(row.assigned_to), row.completed_at], action: () => frappe.set_route("rehab-nursing", row.treatment_task) })));
			notes.body.append(this.records("疗程与关键节点评估", data.sections.care_courses, (row) => ({ title: row.therapy_type, status: row.status, meta: [`本疗程 ${row.session_count} 次`, `建档前已完成 ${row.baseline_completed_count} 次`, row.activated_at, row.closed_at], action: () => frappe.set_route("rehab-courses", row.rehab_order) })));
			notes.body.append(this.records("出院康复随访", data.sections.followups, row => ({title:row.title, status:row.status, meta:[row.followup_type,row.starts_on,`规则版本 ${row.revision}`,row.closed_at], action:()=>frappe.set_route('rehab-followups','plan',row.name)})));
			this.detail.append(orders.root, evaluations.root, notes.root);
		}

		records(title, section, describe) {
			const C = this.C;
			const result = C.el("section", "rc-section");
			result.append(C.el("h4", "", title));
			if (!section.accessible) {
				result.append(C.notice("当前账号无权查看此类记录。"));
				return result;
			}
			if (!section.rows.length) result.append(C.el("p", "rc-muted", "暂无可见记录。"));
			for (const row of section.rows) {
				const info = describe(row);
				const record = C.el("div", "rc-record");
				const top = C.el("div", "rc-record-top");
				const open = info.action ? C.button(info.title || row.name, info.action) : C.link(info.title || row.name, section.doctype, row.name);
				open.className = "rc-link";
				top.append(open);
				if (info.status) top.append(C.badge(info.status));
				record.append(top, C.el("div", "rc-row-meta", info.meta.filter((value) => value !== undefined && value !== null && value !== "").join(" · ")));
				result.append(record);
			}
			if (section.truncated) {
				result.append(C.el("p", "rc-muted", "当前仅显示最近记录。"));
				result.append(C.button("查看全部记录", () => frappe.set_route("List", section.doctype, { patient: this.selected_patient })));
			}
			return result;
		}
	}
	frappe.pages["rehab-patients"].on_page_load = (wrapper) => {
		wrapper.rehab_patients_ready = frappe.require(["/assets/rehab/js/clinical.js", "/assets/rehab/css/clinical.css"]).then(() => {
			wrapper.rehab_patients = new RehabPatients(wrapper);
		});
	};
	frappe.pages["rehab-patients"].on_page_show = async (wrapper) => {
		await wrapper.rehab_patients_ready;
		wrapper.rehab_patients.show();
	};
})();

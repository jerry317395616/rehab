/* Copyright (c) 2026. See license.txt for license details. */
(() => {
	class RehabAssessments {
		constructor(wrapper) {
			this.C = window.rehab_clinical;
			this.page = frappe.ui.make_app_page({ parent: wrapper, title: "康复评估工作台", single_column: true });
			this.root = this.C.el("div", "rehab-clinical");
			this.page.body.append(this.root);
			this.page.set_secondary_action("刷新", () => this.refresh(), "refresh");
			this.page_number = 1;
			this.list_request = 0;
			this.detail_request = 0;
			this.selected_task = "";
			this.dirty = false;
			this.pending = false;
			this.build();
			window.addEventListener("beforeunload", (event) => {
				if (this.dirty) { event.preventDefault(); event.returnValue = ""; }
			});
		}

		build() {
			const C = this.C;
			const hero = C.el("section", "rc-hero");
			const copy = C.el("div");
			copy.append(C.el("p", "rc-eyebrow", "中医康复 · 阶段评估"), C.el("h2", "", "让评估有安排、有记录、可比较"), C.el("p", "", "分派初、中、末期评估，按照量表快照录入评分，并对照同一版本的历史结果。"));
			this.assign_button = C.button("批量安排评估", () => this.startAssignment(), true);
			this.assign_button.hidden = true;
			hero.append(copy, this.assign_button);
			this.root.append(hero);
			const filters = C.el("form", "rc-toolbar");
			this.patient_filter = C.linkField("患者", "Patient");
			this.status_filter = C.field("任务状态", { options: [{ value: "", label: "全部状态" }, ...["Assigned", "In Progress", "Completed", "Cancelled"].map((value) => ({ value, label: C.label(value) }))] });
			this.stage_filter = C.field("评估阶段", { options: [{ value: "", label: "全部阶段" }, ...["Initial", "Interim", "Final"].map((value) => ({ value, label: C.label(value) }))] });
			this.search_filter = C.field("关键词", { placeholder: "量表、患者姓名或任务编号" });
			this.query_button = C.button("查询", () => this.search(), true);
			filters.append(this.patient_filter.wrap, this.status_filter.wrap, this.stage_filter.wrap, this.search_filter.wrap, this.query_button, C.button("重置", () => {
				this.patient_filter.control.set_value("");
				this.status_filter.input.value = "";
				this.stage_filter.input.value = "";
				this.search_filter.input.value = "";
				this.search();
			}));
			filters.addEventListener("submit", (event) => { event.preventDefault(); this.search(); });
			this.root.append(filters);
			this.notice = C.el("div");
			this.root.append(this.notice);
			const columns = C.el("div", "rc-columns");
			this.list_panel = C.panel("评估任务", "仅显示当前账号可以查看的任务");
			this.list_panel.body.style.padding = "0";
			this.list = C.el("div", "rc-list");
			this.pager = C.el("div", "rc-pager");
			this.list_panel.body.append(this.list, this.pager);
			this.detail = C.el("div", "rc-stack");
			const empty = C.el("div", "rc-detail-empty");
			empty.append(C.el("h3", "", "选择评估任务"), C.el("p", "rc-muted", "从左侧进入评估，或为患者批量安排量表。"));
			this.detail.append(empty);
			columns.append(this.list_panel.root, this.detail);
			this.root.append(columns);
		}

		async show() {
			const options = { ...(frappe.route_options || {}) };
			const patient = this.C.patientContext("rehab-assessments");
			if (frappe.route_options) {
				delete frappe.route_options.task;
				delete frappe.route_options.assign_assessment;
				if (!Object.keys(frappe.route_options).length) frappe.route_options = null;
			}
			if (patient && patient !== this.patient_filter.get()) {
				if (!(await this.discard())) return;
				await this.patient_filter.control.set_value(patient);
				if (!options.task && !options.assign_assessment) {
					++this.detail_request;
					this.selected_task = "";
					this.detail.replaceChildren(this.C.notice("已切换患者，请选择该患者的评估任务。"));
				}
			}
			await this.loadList();
			if (options.task) await this.loadTask(options.task);
			else if (options.assign_assessment && this.can_assign) await this.startAssignment();
		}

		async discard() {
			if (this.pending) return false;
			if (!this.dirty) return true;
			return new Promise((resolve) => frappe.confirm("当前修改尚未保存，是否放弃这些修改？", () => { this.dirty = false; resolve(true); }, () => resolve(false)));
		}

		markDirty() {
			this.dirty = true;
			if (this.dirty_label) this.dirty_label.textContent = "有未保存修改";
		}

		async refresh() {
			if (!(await this.discard())) return;
			await this.loadList();
			if (this.selected_task) await this.loadTask(this.selected_task);
		}

		search() { this.page_number = 1; this.loadList(); }

		async loadList() {
			const C = this.C;
			const request = ++this.list_request;
			this.query_button.disabled = true;
			this.pager.querySelectorAll("button").forEach((button) => { button.disabled = true; });
			this.notice.replaceChildren(C.notice("正在读取评估任务…"));
			try {
				const data = await C.api("rehab.assessment_api.get_workbench", {
					patient: this.patient_filter.get(), status: this.status_filter.input.value,
					stage: this.stage_filter.input.value, search: this.search_filter.input.value.trim(), page: this.page_number,
				});
				if (request !== this.list_request) return;
				this.notice.replaceChildren();
				this.can_assign = data.can_assign;
				this.assign_button.hidden = !data.can_assign;
				this.list.replaceChildren();
				for (const task of data.tasks) {
					const row = C.button("", () => this.loadTask(task.name));
					row.className = "rc-task-row";
					row.dataset.task = task.name;
					row.setAttribute("aria-pressed", String(this.selected_task === task.name));
					const title = C.el("div", "rc-row-title");
					title.append(C.el("span", "", task.patient_name || task.patient), C.badge(task.status));
					row.append(title, C.el("div", "rc-row-meta", `${task.assessment_template} · ${C.label(task.stage)}`), C.el("div", "rc-row-meta", `到期 ${task.due_date} · ${C.userName(task.assigned_to)}`));
					this.list.append(row);
				}
				if (!data.tasks.length) this.list.append(C.el("div", "rc-empty", "当前筛选条件下暂无可见评估任务。"));
				this.pager.replaceChildren(C.el("span", "", `共 ${data.total} 项 · 第 ${data.page} 页`));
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
					this.list.replaceChildren(C.el("div", "rc-empty", "评估任务未加载，请重试。"));
					this.pager.replaceChildren();
				}
			} finally { if (request === this.list_request) this.query_button.disabled = false; }
		}

		async loadTask(name) {
			if (!(await this.discard())) return;
			const C = this.C;
			const request = ++this.detail_request;
			this.selected_task = name;
			this.detail.replaceChildren(C.notice("正在读取评估记录…"));
			for (const row of this.list.querySelectorAll("[data-task]")) row.setAttribute("aria-pressed", String(row.dataset.task === name));
			try {
				const data = await C.api("rehab.assessment_api.get_task", { name });
				if (request === this.detail_request) this.renderTask(data);
			} catch (error) {
				if (request === this.detail_request) this.detail.replaceChildren(C.notice(C.errorMessage(error), true));
			}
		}

		async startAssignment() {
			if (!this.can_assign || !(await this.discard())) return;
			const request = ++this.detail_request;
			this.selected_task = "";
			this.task_data = null;
			const C = this.C;
			this.detail.replaceChildren();
			const panel = C.panel("批量安排评估", "每个量表单独匹配角色与执行人，一次最多安排 30 项。派工后保存本次量表版本。" );
			this.assignment_patient = C.linkField("患者", "Patient", this.patient_filter.get());
			const first = C.el("div", "rc-toolbar");
			first.append(this.assignment_patient.wrap, C.button("读取可用量表与人员", () => this.loadAssignmentOptions(), true));
			panel.body.append(first);
			this.assignment_notice = C.el("div");
			this.assignment_body = C.el("div");
			panel.body.append(this.assignment_notice, this.assignment_body);
			this.detail.append(panel.root);
			await this.assignment_patient.ready;
			if (request !== this.detail_request) return;
			if (this.assignment_patient.get()) await this.loadAssignmentOptions();
		}

		async loadAssignmentOptions() {
			if (this.pending) return;
			const C = this.C;
			const patient = this.assignment_patient.get();
			if (!patient) { this.assignment_notice.replaceChildren(C.notice("请先选择患者。", true)); return; }
			if (!(await this.discard())) return;
			const request = ++this.detail_request;
			this.assignment_notice.replaceChildren(C.notice("正在查询可用量表和执行人员…"));
			try {
				const data = await C.api("rehab.assessment_api.get_assignment_options", { patient });
				if (request !== this.detail_request) return;
				this.assignment_notice.replaceChildren();
				if (!data.can_assign) throw new Error("当前账号不能安排评估任务。");
				this.renderAssignment(data, patient);
			} catch (error) {
				if (request === this.detail_request) {
					this.assignment_notice.replaceChildren(C.notice(C.errorMessage(error), true));
					this.assignment_body.replaceChildren();
				}
			}
		}

		renderAssignment(data, patient) {
			const C = this.C;
			this.assignment_body.replaceChildren();
			this.assignment_loaded_patient = patient;
			this.assignment_request = null;
			const choices = (rows, label) => [{ value: "", label }, ...rows.map((row) => ({ value: row.name, label: row.name }))];
			const fields = C.el("div", "rc-form-grid");
			this.assignment_fields = {
				company: C.field("机构 *", { options: choices(data.companies, "选择机构") }),
				department: C.field("科室 *", { options: choices(data.departments, "选择科室") }),
				care_setting: C.field("诊疗场景 *", { options: ["Outpatient", "Inpatient", "Bedside"].map((value) => ({ value, label: C.label(value) })), value: "Outpatient" }),
				stage: C.field("评估阶段 *", { options: ["Initial", "Interim", "Final"].map((value) => ({ value, label: C.label(value) })), value: "Initial" }),
				due_date: C.field("到期日期 *", { type: "date", value: frappe.datetime.get_today() }),
				remarks: C.field("派工备注", { type: "textarea", placeholder: "记录此次评估安排的补充说明" }),
			};
			for (const item of Object.values(this.assignment_fields)) {
				fields.append(item.wrap);
				item.input.addEventListener("input", () => this.markDirty());
			}
			this.assignment_fields.remarks.wrap.classList.add("rc-form-wide");
			if (data.companies.length === 1) this.assignment_fields.company.input.value = data.companies[0].name;
			if (data.departments.length === 1) this.assignment_fields.department.input.value = data.departments[0].name;
			this.assignment_body.append(fields);
			const templates = C.el("section", "rc-section");
			templates.style.marginTop = "22px";
			templates.append(C.el("h4", "", "选择量表并指定执行人"));
			this.assignment_rows = [];
			const roleLabels = { "Rehab Physician": "康复医师", "Rehab Therapist": "康复治疗师", "Rehab Nurse": "康复护士" };
			for (const template of data.templates) {
				const row = C.el("div", "rc-assignment-row");
				const checked = C.el("input");
				checked.type = "checkbox";
				checked.setAttribute("aria-label", `选择 ${template.name}`);
				const content = C.el("div", "rc-assignment-content");
				content.append(C.el("strong", "", template.name), C.el("p", "rc-muted", `${template.parameter_count} 个评分项 · 单项分值范围 ${template.scale_min}～${template.scale_max}`));
				const options = C.el("div", "rc-assignment-options");
				const role = C.field("执行角色", { options: Object.entries(roleLabels).map(([value, label]) => ({ value, label })), value: "Rehab Therapist" });
				const assignee = C.field("执行人", { options: [] });
				const fill = () => {
					const previous = assignee.input.value;
					assignee.input.replaceChildren();
					const empty = C.el("option", "", "请选择执行人"); empty.value = ""; assignee.input.append(empty);
					for (const person of data.assignees.filter((person) => person.role === role.input.value)) {
						const option = C.el("option", "", person.full_name || C.userName(person.name));
						option.value = person.name;
						assignee.input.append(option);
					}
					if (data.assignees.some((person) => person.name === previous && person.role === role.input.value)) assignee.input.value = previous;
				};
				fill();
				options.append(role.wrap, assignee.wrap);
				options.hidden = true;
				checked.addEventListener("change", () => { options.hidden = !checked.checked; this.markDirty(); });
				role.input.addEventListener("change", () => { fill(); this.markDirty(); });
				assignee.input.addEventListener("change", () => this.markDirty());
				content.append(options);
				row.append(checked, content);
				templates.append(row);
				this.assignment_rows.push({ template: template.name, checked, role: role.input, assignee: assignee.input });
			}
			if (!data.templates.length) templates.append(C.notice("没有可用的标准评分量表。请先配置包含有效整数分值范围的患者评估模板。"));
			if (!data.assignees.length) templates.append(C.notice("当前患者没有可分派的执行人员。请检查人员角色及患者、机构读取权限。"));
			this.assignment_body.append(templates);
			const actions = C.el("div", "rc-actions");
			actions.style.marginTop = "20px";
			const assign = C.button("确认派工", () => this.assign(), true);
			assign.disabled = !data.templates.length || !data.assignees.length || !data.companies.length || !data.departments.length;
			this.dirty_label = C.el("span", "rc-dirty");
			actions.append(assign, this.dirty_label);
			this.assignment_body.append(actions);
		}

		async writing(action, target) {
			if (this.pending) return;
			this.pending = true;
			const controls = [...this.root.querySelectorAll("button,input,select,textarea")].map((element) => [element, element.disabled]);
			controls.forEach(([element]) => { element.disabled = true; });
			target.replaceChildren(this.C.notice("正在保存，请稍候…"));
			try { await action(); }
			catch (error) { target.replaceChildren(this.C.notice(this.C.errorMessage(error), true)); }
			finally {
				this.pending = false;
				controls.forEach(([element, disabled]) => { element.disabled = disabled; });
			}
		}

		async assign() {
			const C = this.C;
			const target = this.assignment_notice;
			await this.writing(async () => {
				const patient = this.assignment_patient.get();
				if (patient !== this.assignment_loaded_patient) throw new Error("患者已更改，请重新读取该患者的可用量表与人员。");
				const args = { patient };
				for (const [name, control] of Object.entries(this.assignment_fields)) args[name] = control.input.value.trim();
				for (const [name, label] of [["company", "机构"], ["department", "科室"], ["due_date", "到期日期"]]) if (!args[name]) throw new Error(`请填写${label}。`);
				args.assignments = this.assignment_rows.filter((row) => row.checked.checked).map((row) => ({ template: row.template, role: row.role.value, assignee: row.assignee.value }));
				if (!args.assignments.length || args.assignments.length > 30) throw new Error("每次请选择 1 至 30 个评估量表。");
				if (args.assignments.some((row) => !row.assignee)) throw new Error("请为每个已选量表指定执行人。");
				const fingerprint = JSON.stringify(args);
				if (!this.assignment_request || this.assignment_request.fingerprint !== fingerprint) this.assignment_request = { fingerprint, id: crypto.randomUUID() };
				const data = await C.api("rehab.assessment_api.assign_assessments", { ...args, assignments: JSON.stringify(args.assignments), request_id: this.assignment_request.id });
				this.dirty = false;
				await this.loadList();
				this.assignment_body.replaceChildren(C.notice(`已安排 ${data.tasks.length} 项评估任务${data.reused ? "（已恢复上次请求结果）" : ""}。`));
				this.assignment_notice.replaceChildren();
				for (const task of data.tasks) this.assignment_body.append(C.button(`${task.assessment_template} · 查看任务`, () => this.loadTask(task.name)));
			}, target);
		}

		renderTask(data) {
			const C = this.C;
			const task = data.task;
			this.task_data = data;
			this.dirty = false;
			this.detail.replaceChildren();
			const info = C.panel(task.assessment_template, `${task.patient_name || task.patient} · ${task.name}`);
			info.head.append(C.badge(task.status));
			info.body.append(C.pairs([
				["评估阶段", C.label(task.stage)], ["到期日期", task.due_date], ["诊疗场景", C.label(task.care_setting)],
				["机构 / 科室", [task.company, task.department].filter(Boolean).join(" / ")], ["执行人", C.userName(task.assigned_to)], ["派工人", C.userName(task.assigned_by)],
				["派工备注", task.remarks], ["量表版本", task.template_digest.slice(0, 12)], ["归档时间", task.submitted_at],
			]));
			info.body.append(C.notice(task.status === "Completed" ? "此评估已在系统内归档并冻结。CA 电子签章尚未接入，此记录不表示已经完成 CA 签名。" : "提交后完成系统内归档并冻结评分。CA 电子签章尚未接入。"));
			if (task.status === "Cancelled") info.body.append(C.notice(`取消原因：${task.cancel_reason || "—"}`));
			this.detail.append(info.root);
			this.task_notice = C.el("div");
			this.detail.append(this.task_notice);
			const scores = C.panel("量表评分", "按照派工时保存的项目与分值范围填写；空白表示尚未作答。" );
			if (task.template_description) scores.body.append(C.el("p", "rc-frozen", task.template_description));
			this.score_controls = [];
			scores.body.append(C.table(["评分项目", "评分说明", "分值范围", "本次得分"], task.responses, (response) => {
				const input = C.el("input", "form-control rc-score-input");
				input.type = "number";
				input.step = "1";
				input.min = response.minimum_score;
				input.max = response.maximum_score;
				input.value = response.answered ? response.score : "";
				input.disabled = !data.capabilities.can_edit;
				input.setAttribute("aria-label", `${response.parameter} 得分`);
				input.addEventListener("input", () => { this.markDirty(); this.preview(); });
				this.score_controls.push({ input, response });
				return [response.parameter, C.el("div", "rc-score-help", response.description || "—"), `${response.minimum_score}～${response.maximum_score}`, input];
			}));
			this.total = C.el("div", "rc-score-total");
			scores.body.append(this.total);
			this.detail.append(scores.root);
			const conclusion = C.panel("评估结论与建议", "话术仅帮助记录，由评估执行人确认内容。系统不生成临床结论。" );
			this.conclusion = C.field("评估结论 *", { type: "textarea", value: task.conclusion || "" });
			this.recommendations = C.field("后续建议", { type: "textarea", value: task.recommendations || "" });
			this.conclusion.input.disabled = !data.capabilities.can_edit;
			this.recommendations.input.disabled = !data.capabilities.can_edit;
			this.conclusion.input.addEventListener("input", () => this.markDirty());
			this.recommendations.input.addEventListener("input", () => this.markDirty());
			conclusion.body.append(this.conclusion.wrap);
			this.renderPhrases(conclusion.body, data, "Conclusion", this.conclusion.input);
			conclusion.body.append(this.recommendations.wrap);
			this.renderPhrases(conclusion.body, data, "Recommendation", this.recommendations.input);
			const actions = C.el("div", "rc-actions");
			actions.style.marginTop = "18px";
			if (data.capabilities.can_edit) actions.append(C.button("保存草稿", () => this.save(false)));
			if (data.capabilities.can_submit) actions.append(C.button("提交并归档", () => this.confirmSubmit(), true));
			if (data.capabilities.can_cancel) actions.append(C.button("取消任务", () => this.cancel()));
			if (task.status === "Completed") actions.append(C.button("按评估结果推荐治疗方案", () => frappe.set_route("rehab-protocols", "recommend", task.name)));
			this.dirty_label = C.el("span", "rc-dirty");
			actions.append(this.dirty_label);
			conclusion.body.append(actions);
			if (!data.capabilities.can_edit && ["Assigned", "In Progress"].includes(task.status)) conclusion.body.append(C.notice("仅指定执行人可录入、保存和提交此评估。"));
			this.detail.append(conclusion.root);
			this.preview();
			const comparison = C.panel("同版本历史比较", "只比较同一患者、同一量表版本的已归档结果，不跨版本计算变化。" );
			comparison.head.append(C.button("读取历史比较", () => this.loadComparison(comparison.body, task)));
			comparison.body.append(C.el("p", "rc-muted", "点击读取后显示各阶段评分和历史结论。"));
			this.detail.append(comparison.root);
		}

		renderPhrases(container, data, kind, input) {
			if (!data.capabilities.can_edit) return;
			const C = this.C;
			const phrases = C.el("div", "rc-phrases");
			for (const phrase of data.phrases.filter((phrase) => phrase.kind === kind)) {
				phrases.append(C.button(phrase.title, () => {
					input.value = [input.value.trim(), phrase.content].filter(Boolean).join("\n");
					this.markDirty();
				}));
			}
			if (phrases.childElementCount) container.append(phrases);
		}

		preview() {
			let total = 0;
			let answered = 0;
			let invalid = false;
			for (const { input, response } of this.score_controls) {
				if (input.value === "") continue;
				const number = Number(input.value);
				if (!Number.isInteger(number) || number < response.minimum_score || number > response.maximum_score) { invalid = true; continue; }
				total += number; answered += 1;
			}
			this.total.replaceChildren(this.C.el("strong", "", invalid ? "—" : total), this.C.el("span", "rc-muted", `${invalid ? "请检查超出范围或非整数的评分" : "分 · 自动合计"} · 已作答 ${answered}/${this.score_controls.length}`));
		}

		responses(complete) {
			return this.score_controls.map(({ input, response }) => {
				if (input.value === "") {
					if (complete) throw new Error(`请完成评分：${response.parameter}`);
					return { idx: response.idx, answered: 0, score: null };
				}
				const value = Number(input.value);
				if (!Number.isInteger(value) || value < response.minimum_score || value > response.maximum_score) throw new Error(`${response.parameter} 必须为 ${response.minimum_score}～${response.maximum_score} 之间的整数。`);
				return { idx: response.idx, answered: 1, score: value };
			});
		}

		confirmSubmit() {
			if (this.pending) return;
			frappe.confirm("提交后，评分、结论和建议将冻结并归档。本操作是系统内归档，CA 电子签章尚未接入。确认提交？", () => this.save(true));
		}

		async save(submit) {
			const C = this.C;
			const target = this.task_notice;
			await this.writing(async () => {
				const responses = this.responses(submit);
				const conclusion = this.conclusion.input.value.trim();
				if (submit && !conclusion) throw new Error("提交前请填写评估结论。");
				const data = await C.api(`rehab.assessment_api.${submit ? "submit_assessment" : "save_assessment"}`, {
					name: this.task_data.task.name, responses: JSON.stringify(responses), conclusion,
					recommendations: this.recommendations.input.value.trim(), expected_modified: this.task_data.task.modified,
				});
				await this.loadList();
				this.renderTask(data);
				this.task_notice.replaceChildren(C.notice(submit ? "评估已归档，评分与结论已冻结。" : "草稿已保存。"));
			}, target);
		}

		cancel() {
			if (this.pending) return;
			const dialog = new frappe.ui.Dialog({
				title: "取消评估任务", fields: [{ fieldname: "reason", fieldtype: "Small Text", label: "取消原因", reqd: 1 }],
				primary_action_label: "确认取消", primary_action: async ({ reason }) => {
					if (this.pending) return;
					const target = dialog_notice;
					dialog.get_primary_btn().prop("disabled", true);
					await this.writing(async () => {
						const data = await this.C.api("rehab.assessment_api.cancel_task", { name: this.task_data.task.name, reason, expected_modified: this.task_data.task.modified });
						await this.loadList();
						dialog.hide();
						this.renderTask(data);
						this.task_notice.replaceChildren(this.C.notice("任务已取消，原因已记录。"));
					}, target);
					dialog.get_primary_btn().prop("disabled", false);
				},
			});
			const dialog_notice = this.C.el("div", "rehab-clinical");
			dialog.$body[0].append(dialog_notice);
			dialog.show();
		}

		async loadComparison(container, task) {
			const C = this.C;
			if (container.dataset.loading === "1") return;
			container.dataset.loading = "1";
			container.replaceChildren(C.notice("正在读取已归档的评估历史…"));
			try {
				const data = await C.api("rehab.assessment_api.get_comparison", { patient: task.patient, template: task.assessment_template });
				container.replaceChildren();
				if (!data.groups.length) container.append(C.notice("此患者尚无该量表的可见归档结果。"));
				for (const group of data.groups) {
					const section = C.el("section", "rc-section");
					section.append(C.el("h4", "", `版本 ${group.template_digest.slice(0, 12)}${group.template_digest === task.template_digest ? " · 当前版本" : ""}`));
					section.append(C.table(["阶段", "归档时间", "总分", "评估人"], group.records, (record) => [C.label(record.stage), record.submitted_at, record.total_score, C.userName(record.submitted_by)]));
					section.append(C.table(["评分项目", ...group.records.map((record) => `${C.label(record.stage)} · ${String(record.submitted_at).slice(0, 10)}`)], group.parameters, (parameter) => [parameter.parameter, ...group.records.map((record) => {
						const response = record.responses.find((response) => response.idx === parameter.idx);
						return response?.answered ? response.score : "—";
					})]));
					for (const record of group.records) {
						const narrative = C.el("div", "rc-record");
						narrative.append(C.el("div", "rc-row-title", `${C.label(record.stage)} · ${record.submitted_at}`), C.el("p", "rc-frozen", `结论：${record.conclusion || "—"}\n建议：${record.recommendations || "—"}`));
						section.append(narrative);
					}
					container.append(section);
				}
			} catch (error) { container.replaceChildren(C.notice(C.errorMessage(error), true)); }
			finally { container.dataset.loading = "0"; }
		}
	}
	frappe.pages["rehab-assessments"].on_page_load = (wrapper) => {
		wrapper.rehab_assessments_ready = frappe.require(["/assets/rehab/js/clinical.js", "/assets/rehab/css/clinical.css"]).then(() => {
			wrapper.rehab_assessments = new RehabAssessments(wrapper);
		});
	};
	frappe.pages["rehab-assessments"].on_page_show = async (wrapper) => {
		await wrapper.rehab_assessments_ready;
		wrapper.rehab_assessments.show();
	};
})();

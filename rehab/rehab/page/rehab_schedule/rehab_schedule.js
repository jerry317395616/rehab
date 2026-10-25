/* Treatment planning and execution tasks; the server controls every transition. */
(() => {
	const states = { Scheduled: "已排程", Accepted: "已接单", Completed: "已完成", "Not Completed": "未完成", Cancelled: "已取消" };
	const actions = { schedule: "创建排程", accept: "接单", complete: "关联治疗完成", not_completed: "登记未完成", cancel: "取消任务", reschedule: "调整排程", transfer: "转派" };
	class RehabSchedule {
		constructor(wrapper) {
			this.C = window.rehab_clinical;
			this.page = frappe.ui.make_app_page({ parent: wrapper, title: "康复治疗排程", single_column: true });
			this.root = this.C.el("div", "rehab-clinical");
			this.page.body.append(this.root);
			this.page.set_secondary_action("刷新", () => this.load(), "refresh");
			this.page_number = 1; this.sequence = 0; this.detail_sequence = 0; this.busy = false;
			this.build();
		}
		build() {
			const C = this.C;
			const hero = C.el("section", "rc-hero");
			const copy = C.el("div");
			copy.append(C.el("p", "rc-eyebrow", "中医康复 · 治疗协同"), C.el("h2", "", "安排治疗，核对每一项资源"),
				C.el("p", "", "按治疗师、场地、设备和项目查看任务。时间均使用站点本地时间；接单须通过临床确认和 CA 验签。"));
			hero.append(copy); this.root.append(hero);
			const filters = C.el("form", "rc-toolbar");
			this.date = C.field("治疗日期", { type: "date", value: frappe.datetime.get_today() });
			this.patient = C.linkField("患者", "Patient");
			this.status = C.field("任务状态", { options: [{ value: "", label: "全部状态" }, ...Object.entries(states).map(([value, label]) => ({ value, label }))] });
			this.company = C.linkField("机构", "Company"); this.department = C.linkField("科室", "Medical Department"); this.area = C.linkField("治疗区域", "Rehab Treatment Area");
			this.group = C.field("分组方式", { value: "assigned_to", options: [{ value: "assigned_to", label: "治疗师" }, { value: "therapy_team", label: "治疗组" }, { value: "area", label: "区域" }, { value: "room", label: "治疗场地" }, { value: "equipment", label: "治疗设备" }, { value: "therapy_type", label: "治疗项目" }] });
			this.search = C.button("查询", () => { this.page_number = 1; this.load(); }, true);
			filters.append(this.date.wrap, this.company.wrap, this.department.wrap, this.area.wrap, this.patient.wrap, this.status.wrap, this.group.wrap, this.search);
			filters.addEventListener("submit", (event) => { event.preventDefault(); this.page_number = 1; this.load(); });
			this.root.append(filters);
			this.notice = C.el("div"); this.tools = C.el("div", "rc-actions"); this.groups = C.el("div", "rc-schedule-groups");
			this.list = C.el("div", "rc-schedule-grid"); this.pager = C.el("div", "rc-pager"); this.detail = C.el("div", "rc-stack");
			this.root.append(this.notice, this.tools, this.groups, this.list, this.pager, this.detail);
		}
		async show() {
			const route = frappe.get_route();
			const index = route.indexOf("rehab-schedule");
			const task = index >= 0 ? route[index + 1] : "";
			if (frappe.route_options?.patient) {
				await this.patient.control.set_value(frappe.route_options.patient);
				delete frappe.route_options.patient;
			}
			this.load();
			if (task) this.open(task);
			else { this.detail_sequence += 1; this.detail.replaceChildren(); }
		}
		async load() {
			const C = this.C, request = ++this.sequence;
			this.search.disabled = true;
			this.notice.replaceChildren(C.notice("正在读取治疗任务…"));
			try {
				const data = await C.api("rehab.scheduling_api.get_board", { date: this.date.input.value, company:this.company.get(), department:this.department.get(), area:this.area.get(), patient: this.patient.get(), status: this.status.input.value, group_by: this.group.input.value, page: this.page_number });
				if (request !== this.sequence) return;
				this.notice.replaceChildren(); this.tools.replaceChildren(); this.list.replaceChildren(); this.groups.replaceChildren();
				if (data.can_plan) this.tools.append(C.button("新增治疗排程", () => this.plan(), true), C.button("多医嘱联合排程", () => frappe.set_route("rehab-optimizer")));
				this.tools.append(C.button("区域运营大屏", () => frappe.set_route("rehab-resource-board")));
				if (data.can_manage_resources) this.tools.append(C.button("维护场地与设备", () => frappe.set_route("List", "Rehab Resource")), C.button("维护资质与班次", () => frappe.set_route("List", "Rehab Staff Shift")));
				for (const group of data.groups) {
					const card=C.el('div','rc-group-progress'),label=`${group.label || group[data.group_by] || "未指定"} · ${group.total} 项 · 已完成 ${group.completed}/${group.planned}（${group.completion_percent}%）`;
					const bar=C.el('progress');bar.max=100;bar.value=group.completion_percent;bar.setAttribute('aria-label',label);
					card.append(C.el('span','',label),bar);this.groups.append(card);
				}
				for (const task of data.tasks) {
					const card = C.panel(task.patient_name || task.patient, `${task.therapy_type} · ${task.rehab_order}`);
					card.head.append(C.el("span", "rc-badge", states[task.status]));
					card.body.append(C.pairs([["治疗时间", `${task.starts_at} 至 ${String(task.ends_at).slice(11, 16)}`], ["治疗师", C.userName(task.assigned_to)], ["接单人员", C.userName(task.accepted_by, '尚未接单')], ["治疗组", task.team_label], ["区域", task.area_label], ["当前床位", task.current_admission?.bed_name || task.current_admission?.message], ["场地", task.room_label || task.room], ["设备", task.equipment_label || task.equipment]]), C.button("查看任务", () => frappe.set_route("rehab-schedule", task.name)));
					if(task.current_admission)card.body.append(C.el('p','rc-muted','床位为当前原生住院信息，非历史治疗快照。'));
					this.list.append(card.root);
				}
				if (!data.tasks.length) this.list.append(C.notice("当前条件下没有可见治疗任务。可先维护资源及班次，再为已提交医嘱安排治疗。"));
				const prev = C.button("上一页", () => { if (this.page_number > 1) { this.page_number--; this.load(); } });
				const next = C.button("下一页", () => { if (data.has_more) { this.page_number++; this.load(); } });
				prev.disabled = data.page <= 1; next.disabled = !data.has_more;
				this.pager.replaceChildren(C.el("span", "", `共 ${data.total} 项 · 第 ${data.page} 页`), prev, next);
			} catch (error) {
				if (request === this.sequence) { this.notice.replaceChildren(C.notice(C.errorMessage(error), true)); this.list.replaceChildren(); this.groups.replaceChildren(); this.pager.replaceChildren(); }
			} finally { if (request === this.sequence) this.search.disabled = false; }
		}
		async open(name) {
			const C = this.C, request = ++this.detail_sequence;
			this.detail.replaceChildren(C.notice("正在读取任务详情…"));
			try {
				const data = await C.api("rehab.scheduling_api.get_task", { name });
				if (request !== this.detail_sequence) return;
				this.task_data = data; this.detail.replaceChildren();
				const task = data.task, caps = data.capabilities;
				const panel = C.panel("治疗任务详情", `${task.patient_name} · ${task.therapy_type} · ${states[task.status]}`);
				panel.body.append(C.pairs([["任务编号", task.name], ["患者", task.patient], ["治疗师", C.userName(task.assigned_to)], ["开始", task.starts_at], ["结束", task.ends_at], ["场地", task.room_label || task.room], ["设备", task.equipment_label || task.equipment], ["已提交治疗记录", task.therapy_session], ["关闭原因", task.close_reason]]));
				panel.body.append(C.notice(`医嘱注意事项：${task.clinical_notes_snapshot || "—"}`));
				panel.body.append(C.notice(C.prescriptionText(task.prescription)));
				if (task.notes) panel.body.append(C.el("p", "rc-frozen", `排程备注：${task.notes}`));
				const buttons = C.el("div", "rc-actions");
				buttons.append(C.button("中医专项记录", () => frappe.set_route("rehab-care", task.name)), C.button("康复护理", () => frappe.set_route("rehab-nursing", task.name)));
				if (caps.can_accept) buttons.append(C.button("接单", () => this.action("accept"), true));
				if (caps.can_complete) buttons.append(C.button("关联治疗记录并完成", () => this.action("complete"), true));
				if (caps.can_not_complete) buttons.append(C.button("登记未完成", () => this.action("not_completed")));
				if (caps.can_reschedule) buttons.append(C.button("调整时间或资源", () => this.plan(task)));
				if (caps.can_transfer) buttons.append(C.button("转派", () => this.transfer()));
				if (caps.can_cancel) buttons.append(C.button("取消任务", () => this.action("cancel")));
				panel.body.append(buttons); this.detail.append(panel.root);
				const history = C.panel("操作留痕", "转派和改期保留操作前后信息。后续转派仅针对已排定任务，不改写已签署医嘱。" );
				history.body.append(C.table(["操作", "人员", "时间", "状态", "原因", "变更"], data.events, (event) => [actions[event.action] || event.action, C.userName(event.actor), event.event_time, `${states[event.from_status] || "创建"} → ${states[event.to_status]}`, event.reason, this.eventChange(event)]));
				this.detail.append(history.root);
			} catch (error) { if (request === this.detail_sequence) this.detail.replaceChildren(C.notice(C.errorMessage(error), true)); }
		}
		eventChange(event) {
			try {
				const before = JSON.parse(event.before_snapshot || "{}"), after = JSON.parse(event.after_snapshot || "{}");
				return ["assigned_to", "starts_at", "ends_at", "room", "equipment"].filter((key) => before[key] !== after[key]).map((key) => `${key === "assigned_to" ? C.userName(before[key]) : before[key] || "—"} → ${key === "assigned_to" ? C.userName(after[key]) : after[key] || "—"}`).join("；");
			} catch (_) { return "—"; }
		}
		modal(title) {
			const dialog = new frappe.ui.Dialog({ title, size: "large" });
			const body = this.C.el("div", "rehab-clinical rc-stack"), notice = this.C.el("div");
			dialog.$body[0].append(body); body.append(notice); dialog.show();
			return { dialog, body, notice };
		}
		async write(dialog, notice, method, args) {
			if (this.busy) return false;
			this.busy = true; dialog.get_primary_btn().prop("disabled", true);
			notice.replaceChildren(this.C.notice("正在保存，请稍候…"));
			try {
				await this.C.api(`rehab.scheduling_api.${method}`, args);
				dialog.hide(); await this.load();
				if (this.task_data) await this.open(this.task_data.task.name);
				return true;
			} catch (error) { notice.replaceChildren(this.C.notice(this.C.errorMessage(error), true)); return false; }
			finally { this.busy = false; dialog.get_primary_btn().prop("disabled", false); }
		}
		plan(task = null) {
			const C = this.C, { dialog, body, notice } = this.modal(task ? "调整治疗排程" : "新增治疗排程");
			const order = C.linkField("康复医嘱", "Rehab Order", task?.rehab_order || "");
			const options = C.el("div", "rc-stack");
			body.append(order.wrap, C.button("读取医嘱与资源", () => load()), options);
			let values = null, sequence = 0;
			const request_id = `schedule_${crypto.randomUUID().replaceAll("-", "")}`;
			const localInput = (value) => String(value || "").slice(0, 16).replace(" ", "T");
			const load = async () => {
				const current = ++sequence, selected_order = order.get(); values = null;
				options.replaceChildren(); notice.replaceChildren(C.notice("正在读取医嘱与资源…"));
				try {
					if (!selected_order) throw new Error("请先选择康复医嘱。");
					const data = await C.api("rehab.scheduling_api.get_planning_options", { rehab_order: selected_order });
					if (current !== sequence || order.get() !== selected_order) return;
					const choices = (items, label) => [{ value: "", label: "请选择" }, ...items.map((item) => ({ value: item.name, label: label(item) }))];
					const team = C.field("治疗组（可选）", {value:task?.therapy_team || "",options:choices(data.teams || [], item=>item.team_name)});
					const therapist = C.field("执行治疗师", { value: task?.assigned_to || "", options: choices(data.therapists, (item) => item.full_name || C.userName(item.name)) });
					if (task) therapist.input.disabled = true;
					const room = C.field("治疗场地", { value: task?.room || "", options: choices(data.resources.filter((item) => item.resource_type === "Room"), (item) => item.resource_name) });
					const equipment = C.field("治疗设备（可选）", { value: task?.equipment || "", options: choices(data.resources.filter((item) => item.resource_type === "Equipment"), (item) => item.resource_name) });
					const day = this.date.input.value || frappe.datetime.get_today();
					const start = C.field("开始时间", { type: "datetime-local", value: localInput(task?.starts_at || `${day} 09:00`) });
					const end = C.field("结束时间／建议搜索截止", { type: "datetime-local", value: localInput(task?.ends_at || `${day} 09:30`) });
					const notes = C.field(task ? "改期原因" : "排程备注", { type: "textarea" });
					const confirm = C.field("已核对医嘱注意事项、患者风险与执行资源", { type: "checkbox" });
					const grid = C.el("div", "rc-filter-grid"); grid.append(team.wrap, therapist.wrap, room.wrap, equipment.wrap, start.wrap, end.wrap);
					options.append(C.notice(`${data.order.patient_name} · ${data.order.therapy_type} · ${C.label(data.order.status)}\n注意事项：${data.order.clinical_notes}\n时区：${data.timezone}`), grid, notes.wrap, confirm.wrap);
					options.append(C.notice(C.prescriptionText(data.prescription)));
					values = { selected_order, team, therapist, room, equipment, start, end, notes, confirm };
					if (!task) {
						const duration = C.field("建议治疗时长（分钟）", { type: "number", value: data.prescription ? (data.prescription.duration_min===data.prescription.duration_max ? data.prescription.duration_min : '') : 30 });
						const suggested = C.el("div", "rc-actions");
						options.append(duration.wrap, C.button("查找可用时段", async () => {
							const context = values; if (!context) return;
							suggested.replaceChildren(C.notice("正在匹配可用时段…"));
							try {
								const result = await C.api("rehab.scheduling_api.suggest_slots", { rehab_order: context.selected_order, assigned_to: therapist.input.value, therapy_team:team.input.value, starts_at: start.input.value, ends_at: end.input.value, duration: duration.input.value, room: room.input.value, equipment: equipment.input.value });
								if (values !== context) return;
								suggested.replaceChildren(C.notice(result.slots.length ? "点击时段回填；保存时将再次检查占用。" : "当前范围无可用时段，请检查班次、资源或扩大时间范围。"));
								for (const slot of result.slots) suggested.append(C.button(`${slot.starts_at}～${slot.ends_at.slice(11, 16)}`, () => { start.input.value = localInput(slot.starts_at); end.input.value = localInput(slot.ends_at); }));
							} catch (error) { suggested.replaceChildren(C.notice(C.errorMessage(error), true)); }
						}), suggested);
					}
					notice.replaceChildren();
				} catch (error) { if (current === sequence) notice.replaceChildren(C.notice(C.errorMessage(error), true)); }
			};
			dialog.set_primary_action(task ? "保存调整" : "保存排程", async () => {
				if (!values || order.get() !== values.selected_order) { notice.replaceChildren(C.notice("请先读取当前医嘱与资源。", true)); return; }
				const v = values;
				await this.write(dialog, notice, task ? "reschedule" : "schedule", {
					...(task ? { name: task.name, expected_modified: task.modified, reason: v.notes.input.value } : { rehab_order: v.selected_order, assigned_to: v.therapist.input.value, request_id, notes: v.notes.input.value }),
					starts_at: v.start.input.value, ends_at: v.end.input.value, room: v.room.input.value,
					equipment: v.equipment.input.value, therapy_team:v.team.input.value, risk_acknowledged: v.confirm.input.checked ? 1 : 0,
				});
			});
			if (task) order.ready.then(() => load());
		}
		action(action) {
			const task = this.task_data.task, C = this.C;
			const { dialog, body, notice } = this.modal(actions[action]);
			const reason = C.field("原因／说明", { type: "textarea" });
			const session = action === "complete" ? C.linkField("已提交原生治疗记录", "Therapy Session") : null;
			body.append(C.notice(action === "accept" ? "接单前，系统会再次校验指定执行人、临床确认与 CA 签章状态。" : action === "complete" ? "关联真实已提交治疗记录后关闭任务。本操作不会自动收费。" : "操作将保留执行人、时间和原因。"), reason.wrap);
			if (session) body.append(session.wrap);
			dialog.set_primary_action("确认", () => this.write(dialog, notice, "change_task", { name: task.name, expected_modified: task.modified, action, reason: reason.input.value, therapy_session: session?.get() }));
		}
		async transfer() {
			const task = this.task_data.task, C = this.C;
			const { dialog, body, notice } = this.modal("转派治疗任务");
			let options;
			try { options = await C.api("rehab.scheduling_api.get_transfer_options", { name: task.name }); }
			catch (error) { notice.replaceChildren(C.notice(C.errorMessage(error), true)); return; }
			const user = C.field("新的治疗师", { options: [{ value: "", label: "请选择" }, ...options.therapists.map((item) => ({ value: item.name, label: item.full_name || C.userName(item.name) }))] });
			const mode = C.field("转派范围", { value: "single", options: [{ value: "single", label: "仅本次任务" }, ...(this.task_data.capabilities.can_reschedule ? [{ value: "remaining", label: "本医嘱该人员后续已排定任务" }] : [])] });
			const reason = C.field("转派原因", { type: "textarea" });
			const team=options.can_change_team ? C.field("调整治疗组",{value:"__keep",options:[{value:"__keep",label:"保留各任务原治疗组"},{value:"",label:"改为个人派工"},...(options.teams || []).map(item=>({value:item.name,label:item.team_name}))]}) : null;
			body.append(C.notice("新治疗师须具备对应项目班次，且时间无冲突。转派后需重新接单；后续任务转派不修改医嘱。"), user.wrap, mode.wrap, reason.wrap);
			if(team)body.append(team.wrap);
			dialog.set_primary_action("确认转派", () => this.write(dialog, notice, "transfer", { name: task.name, expected_modified: task.modified, assigned_to: user.input.value, mode: mode.input.value, reason: reason.input.value, ...(team && team.input.value!=="__keep" ? {therapy_team:team.input.value}:{}) }));
		}
	}
	frappe.pages["rehab-schedule"].on_page_load = (wrapper) => {
		wrapper.rehab_schedule_ready = frappe.require(["/assets/rehab/js/clinical.js", "/assets/rehab/css/clinical.css"]).then(() => { wrapper.rehab_schedule = new RehabSchedule(wrapper); });
	};
	frappe.pages["rehab-schedule"].on_page_show = async (wrapper) => { await wrapper.rehab_schedule_ready; wrapper.rehab_schedule.show(); };
})();

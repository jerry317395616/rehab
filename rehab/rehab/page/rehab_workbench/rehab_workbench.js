/* Copyright (c) 2026. See license.txt for license details. */

(() => {
	const status_labels = {
		Draft: "草稿",
		"Pending Review": "待临床确认",
		"Awaiting Signature": "待 CA 签章",
		Authorized: "已授权",
		Rejected: "已退回",
		Cancelled: "已取消",
	};
	const status_tones = {
		Draft: "neutral",
		"Pending Review": "blue",
		"Awaiting Signature": "amber",
		Authorized: "green",
		Rejected: "red",
		Cancelled: "neutral",
	};
	const metrics = [
		{ key: "draft", status: "Draft", label: "待完善草稿", hint: "补全诊疗信息并提交", tone: "neutral" },
		{ key: "pending_review", status: "Pending Review", label: "待临床确认", hint: "由指定临床医生审核", tone: "blue" },
		{ key: "awaiting_signature", status: "Awaiting Signature", label: "待 CA 签章", hint: "签章验证后方可授权", tone: "amber" },
		{ key: "authorized", status: "Authorized", label: "已授权医嘱", hint: "治疗与计费仍受服务端校验", tone: "green" },
	];
	const node = (tag, class_name, text) => {
		const element = document.createElement(tag);
		if (class_name) element.className = class_name;
		if (text !== undefined) element.textContent = text;
		return element;
	};
	const button = (label, class_name, handler) => {
		const element = node("button", class_name, label);
		element.type = "button";
		element.addEventListener("click", handler);
		return element;
	};
	const open_orders = (status) => {
		frappe.set_route("List", "Rehab Order", status ? { status } : {});
	};

	class RehabWorkbench {
		constructor(wrapper) {
			this.wrapper = wrapper;
			this.page = frappe.ui.make_app_page({
				parent: wrapper,
				title: "康复工作台",
				single_column: true,
			});
			this.last_loaded = 0;
			this.data = null;
			this.active_status = "";
			this.query = "";
			this.visible = false;
			this.page.set_secondary_action({label: "刷新", short_label: "刷新"}, () => this.refresh(true)).attr("aria-label", "刷新");
			this.root = node("div", "rehab-workbench");
			this.page.body.append(this.root);
			this.build();
			frappe.require("/assets/rehab/css/rehab.css");
			$(wrapper).on("hide", () => this.hide());
			document.addEventListener("visibilitychange", () => {
				if (!document.hidden && this.visible) this.refresh();
			});
			frappe.realtime?.on("rehab_order_changed", () => {
				if (this.visible) this.refresh(true);
			});
			frappe.realtime?.on("rehab_tasks_changed", () => {
				if (this.visible) this.refresh(true);
			});
		}

		build() {
			const hero = node("section", "rehab-hero");
			const hero_copy = node("div", "rehab-hero-copy");
			hero_copy.append(node("p", "rehab-eyebrow", "中医康复 · 诊疗协同"));
			hero_copy.append(node("h2", "", "衔接患者评估与治疗准备"));
			hero_copy.append(node("p", "rehab-lead", "查看患者档案、办理评估任务，跟进医嘱确认与授权。"));
			const phase = node("div", "rehab-phase");
			phase.append(node("span", "rehab-phase-label", "诊疗协同"));
			phase.append(node("strong", "", "患者 · 评估 · 医嘱"));
			phase.append(node("span", "rehab-phase-note", "按权限查看与办理"));
			hero.append(hero_copy, phase);
			this.root.append(hero);
			const shortcuts = node("nav", "rehab-clinical-shortcuts");
			shortcuts.setAttribute("aria-label", "临床工作入口");
			shortcuts.append(button("患者中心 →", "btn btn-default", () => frappe.set_route("rehab-patients")),
				button("评估工作台 →", "btn btn-primary", () => frappe.set_route("rehab-assessments")),
				button("治疗排程 →", "btn btn-default", () => frappe.set_route("rehab-schedule")),
				button("中医治疗记录 →", "btn btn-default", () => frappe.set_route("rehab-care")),
				button("疗程与节点评估 →", "btn btn-default", () => frappe.set_route("rehab-courses")),
				button("康复护理 →", "btn btn-default", () => frappe.set_route("rehab-nursing")),
				button("康复随访 →", "btn btn-default", () => frappe.set_route("rehab-followups")),
				button("预警中心 →", "btn btn-default", () => frappe.set_route("rehab-alerts")),
				button("康复知识库 →", "btn btn-default", () => frappe.set_route("rehab-knowledge")),
				button("方案推荐与合并医嘱 →", "btn btn-default", () => frappe.set_route("rehab-protocols")),
				button("早期康复筛查 →", "btn btn-default", () => frappe.set_route("rehab-screening")),
				button("统计与质控 →", "btn btn-default", () => frappe.set_route("rehab-analysis")));
			this.root.append(shortcuts);

			this.load_notice = node("div", "rehab-load-notice", "正在读取工作台数据…");
			this.load_notice.setAttribute("role", "status");
			this.load_notice.setAttribute("aria-live", "polite");
			this.root.append(this.load_notice);
			this.personal = node("section", "rehab-personal");
			this.root.append(this.personal);
			this.activity = node("section", "rehab-activity");
			this.root.append(this.activity);
			this.stats = node("section", "rehab-stats");
			this.stats.setAttribute("aria-label", "医嘱状态统计");
			this.metric_values = {};
			for (const metric of metrics) {
				const card = button("", `rehab-stat rehab-tone-${metric.tone}`, () => open_orders(metric.status));
				card.setAttribute("aria-label", `${metric.label}，查看医嘱列表`);
				card.append(node("span", "rehab-stat-label", metric.label));
				const value = node("strong", "rehab-stat-value", "—");
				card.append(value, node("span", "rehab-stat-hint", metric.hint));
				this.metric_values[metric.key] = value;
				this.stats.append(card);
			}
			this.root.append(this.stats);

			const layout = node("div", "rehab-layout");
			const orders = node("section", "rehab-panel rehab-orders");
			const header = node("div", "rehab-panel-head");
			const title = node("div");
			title.append(node("h3", "", "最近更新的医嘱"));
			this.rows_hint = node("p", "rehab-muted", "显示当前账号有权查看的医嘱");
			title.append(this.rows_hint);
			header.append(title, button("全部医嘱 ↗", "rehab-text-button", () => open_orders()));
			orders.append(header);
			const filters = node("div", "rehab-filters");
			const search_label = node("label", "rehab-search");
			search_label.append(node("span", "rehab-sr-only", "搜索最近医嘱"));
			this.search = node("input", "form-control");
			this.search.type = "search";
			this.search.placeholder = "搜索当前列表：患者、医嘱或项目";
			this.search.autocomplete = "off";
			this.search.addEventListener("input", () => {
				this.query = this.search.value.trim().toLocaleLowerCase();
				this.render_orders();
			});
			search_label.append(this.search);
			const status_label = node("label", "rehab-filter-label");
			status_label.append(node("span", "rehab-sr-only", "筛选最近医嘱状态"));
			this.status_filter = node("select", "form-control");
			for (const [value, label] of [["", "全部状态"], ...Object.entries(status_labels)]) {
				const option = node("option", "", label);
				option.value = value;
				this.status_filter.append(option);
			}
			this.status_filter.addEventListener("change", () => {
				this.active_status = this.status_filter.value;
				this.render_orders();
			});
			status_label.append(this.status_filter);
			filters.append(search_label, status_label);
			orders.append(filters);
			this.order_content = node("div", "rehab-order-content");
			orders.append(this.order_content);
			const footer = node("div", "rehab-panel-foot");
			footer.append(node("span", "", "统计与列表按账号权限展示"));
			this.updated = node("span", "", "等待首次更新");
			footer.append(this.updated);
			orders.append(footer);

			const aside = node("aside", "rehab-aside");
			const pathway = node("section", "rehab-panel rehab-pathway");
			pathway.append(node("h3", "", "医嘱授权流程"));
			const steps = node("ol", "rehab-steps");
			const step_details = [
				["起草医嘱", "选择患者、治疗项目与指定临床审核人。"],
				["临床确认", "指定医生确认内容；提交后临床内容锁定。"],
				["CA 签章验证", "接入真实签章服务后，验证身份与医嘱内容。"],
				["授权治疗与计费", "授权有效且患者、项目等信息一致时方可继续。"],
			];
			step_details.forEach(([label, detail], index) => {
				const step = node("li", index === 2 ? "rehab-step-pending" : "");
				step.append(node("span", "rehab-step-number", String(index + 1)));
				const copy = node("div");
				copy.append(node("strong", "", label), node("p", "", detail));
				step.append(copy);
				steps.append(step);
			});
			pathway.append(steps);
			this.integrations = node("section", "rehab-panel rehab-integrations");
			this.integrations.append(node("h3", "", "院内系统接入"));
			this.integration_content = node("div");
			this.integrations.append(this.integration_content);
			aside.append(pathway, this.integrations);
			layout.append(orders, aside);
			this.root.append(layout);
		}

		show() {
			this.visible = true;
			this.refresh(true);
			if (!this.timer) {
				this.timer = window.setInterval(() => {
					if (!document.hidden) this.refresh();
				}, 60000);
			}
		}

		hide() {
			this.visible = false;
			window.clearInterval(this.timer);
			this.timer = null;
		}

		async refresh(force = false) {
			if (this.loading || (!force && Date.now() - this.last_loaded < 30000)) return;
			this.loading = true;
			this.root.setAttribute("aria-busy", "true");
			this.load_notice.hidden = false;
			this.load_notice.classList.remove("rehab-load-error");
			this.load_notice.textContent = this.data ? "正在更新医嘱状态…" : "正在读取工作台数据…";
			try {
				await frappe.require("/assets/rehab/js/clinical.js");
				const [dashboard, personal] = await Promise.allSettled([window.rehab_clinical.api("rehab.api.get_dashboard"), window.rehab_clinical.api("rehab.task_reminder_api.get_my_tasks")]);
				if (dashboard.status !== "fulfilled") throw dashboard.reason;
				const data = dashboard.value;
				data.personal_tasks = personal.status === "fulfilled" ? personal.value : null;
				if (!data || !data.counts || !Array.isArray(data.orders)) throw new Error("Invalid dashboard response");
				this.data = data;
				this.last_loaded = Date.now();
				this.render();
				this.load_notice.hidden = true;
			} catch (_error) {
				this.data = null;
				this.last_loaded = 0;
				this.page.clear_primary_action();
				for (const value of Object.values(this.metric_values)) value.textContent = "不可用";
				this.activity.replaceChildren();
				this.updated.textContent = "当前资料未能核对";
				this.rows_hint.textContent = "当前医嘱列表与计数不可用";
				this.personal.replaceChildren(node("p", "rehab-muted", "本人任务暂不可用，请刷新并核对当前权限。"));
				this.load_notice.classList.add("rehab-load-error");
				this.load_notice.textContent = "暂时无法读取工作台。请检查网络和访问权限后，点击刷新重试。";
				this.render_empty("暂时无法加载医嘱", "连接恢复后点击右上角刷新。", false);
			} finally {
				this.loading = false;
				this.root.setAttribute("aria-busy", "false");
			}
		}

		render() {
			for (const metric of metrics) {
				const value = this.data.counts[metric.key];
				this.metric_values[metric.key].textContent = typeof value === "number" && Number.isFinite(value) ? value.toLocaleString() : "不可用";
			}
			if (this.data.capabilities?.can_create) {
				this.page.set_primary_action({label: "新建康复医嘱", short_label: "新建医嘱"}, () => frappe.new_doc("Rehab Order")).attr("aria-label", "新建康复医嘱");
			} else {
				this.page.clear_primary_action();
			}
			this.updated.textContent = `更新于 ${new Date(this.last_loaded).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })}`;
			this.render_orders();
			this.render_integrations();
			this.render_personal();
			this.render_activity();
		}

		render_personal() {
			this.personal.replaceChildren();
			const data = this.data.personal_tasks;
			const box = node("section", "rehab-panel rehab-activity-panel");
			box.append(node("h3", "", "我的今日任务与工作量"));
			box.append(button("查看本人历史工作台账", "btn btn-default btn-sm", () => frappe.set_route("rehab-personal-ledger")));
			if (!data) {
				box.append(node("p", "rehab-muted", "本人任务暂不可用，请刷新并核对当前权限。"));
				this.personal.append(box); return;
			}
			box.append(node("p", "rehab-muted", `仅本人当前授权范围，按医院时间 ${data.timezone}；临床确认不代表 CA 签章；治疗按任务办结时间，护理只计实际执行，随访完成按已归档节点，均不等同薪酬绩效。`));
			const groups = [["reviews", "临床确认", "已确认或退回"], ["assessments", "评估", "已归档"], ["treatments", "治疗", "已办结任务"], ["nursing", "护理", "已实际执行"], ["followups", "随访", "已完成节点"]];
			let shown = 0;
			for (const [kind, title, completed] of groups) {
				const group = data[kind];
				if (!group || group.applicable === false) continue;
				shown++;
				const part = node("section", "rehab-personal-group");
				part.append(node("h4", "", `我的${title}`));
				if (!group.available) {
					part.append(node("p", "rehab-muted", group.reason || "当前任务数量不可用。"));
				} else {
					part.append(node("p", "rehab-muted", `${kind === "reviews" ? "今日提交待确认" : "今日待处理"} ${group.today_count} 项 · 全部待处理 ${group.count} 项 · 今日${completed} ${group.completed_today === null ? "不可用" : group.completed_today + " 项"}${kind === "followups" ? ` · 逾期 ${group.overdue_count} 项` : ""}`));
					for (const row of group.rows.slice(0, 3)) {
						const when = kind === "reviews" ? (row.submitted_at || "提交时间不可用") : kind === "assessments" ? row.due_date : kind === "nursing" ? row.due_at : kind === "followups" ? row.due_on : row.starts_at;
						const text = `${row.patient_name || "患者姓名不可用"} · ${kind === "assessments" ? "评估" : kind === "followups" ? row.node_label : row.therapy_type} · ${when}${kind === "followups" && !row.source_valid ? " · 出院来源待核对" : ""}`;
						part.append(button(text, "btn btn-default btn-sm", () => {
							if (kind === "reviews") frappe.set_route("Form", "Rehab Order", row.name);
							else if (kind === "assessments") { frappe.route_options = {patient: row.patient, task: row.name}; frappe.set_route("rehab-assessments"); }
							else if (kind === "nursing") frappe.set_route("rehab-nursing", "nursing-task", row.name);
							else if (kind === "followups") frappe.set_route("rehab-followups", "task", row.name);
							else frappe.set_route("rehab-schedule", row.name);
						}));
					}
					if (!group.rows.length) part.append(node("p", "rehab-muted", "当前没有待处理任务。"));
					if (group.count > 3) part.append(node("p", "rehab-muted", "显示最早的 3 项，其余请打开对应工作台。"));
				}
				box.append(part);
			}
			if (!shown) box.append(node("p", "rehab-muted", "当前账号没有需要个人处理的临床确认、评估、治疗、护理或随访角色。"));
			box.append(node("p", "rehab-muted", `核对时间 ${data.as_of}`));
			this.personal.append(box);
		}

		render_activity() {
			this.activity.replaceChildren();
			const activity = this.data.activity;
			if (!activity) return;
			const cards = node("div", "rehab-stats rehab-activity-stats");
			for (const [key, label] of [["completed_assessments_today", "今日评估归档"],
				["therapy_sessions_today", "今日治疗完成"], ["pending_assessments", "待办评估"],
				["overdue_assessments", "评估逾期"]]) {
				const card = node("div", "rehab-stat");
				const value = activity.counts[key];
				const reason = key === "therapy_sessions_today" ? activity.availability_reasons?.therapy_sessions : activity.availability_reasons?.assessments;
				card.append(node("span", "rehab-stat-label", label),
					node("strong", "rehab-stat-value", value === null ? "—" : String(value)),
					node("span", "rehab-stat-hint", value === null ? (reason || "当前数据不可用") : `统计日期 ${activity.date}`));
				cards.append(card);
			}
			const inCare = activity.native_plan_patients;
			if (inCare) {
				const card = node("div", "rehab-stat");
				card.append(node("span", "rehab-stat-label", "进行中原生治疗计划患者"),
					node("strong", "rehab-stat-value", inCare.count === null ? "—" : String(inCare.count)),
					node("span", "rehab-stat-hint", inCare.reason));
				cards.append(card);
			}
			this.activity.append(cards);
			const layout = node("div", "rehab-activity-layout");
			const trendPanel = node("section", "rehab-panel rehab-activity-panel");
			trendPanel.append(node("h3", "", "近 7 天业务走势"), node("p", "rehab-muted", "评估按归档日、治疗按已提交记录的治疗日统计；仅显示有权查看的数据。"));
			const chart = node("div", "rehab-trend-bars");
			const values = activity.trend.flatMap(day => [day.assessments, day.therapy_sessions]).filter(value => value !== null);
			const maximum = Math.max(1, ...values);
			for (const day of activity.trend) {
				const column = node("div", "rehab-trend-day");
				column.setAttribute("aria-label", `${day.date}，评估 ${day.assessments ?? "不可用"}，治疗 ${day.therapy_sessions ?? "不可用"}`);
				const bars = node("div", "rehab-trend-pair");
				for (const [key, tone, label] of [["assessments", "assessment", "评估"], ["therapy_sessions", "therapy", "治疗"]]) {
					if (day[key] === null) continue;
					const bar = node("div", `rehab-trend-bar rehab-trend-${tone}`);
					bar.style.height = `${Math.max(1, day[key] / maximum * 100)}%`;
					bar.title = `${day.date} ${label}：${day[key]}`;
					bar.append(node("span", "", String(day[key])));
					bars.append(bar);
				}
				column.append(bars, node("span", "rehab-trend-date", day.date.slice(5)));
				chart.append(column);
			}
			trendPanel.append(chart, node("p", "rehab-trend-legend", "● 绿色：评估归档　● 蓝色：治疗完成"));
			const ranking = node("section", "rehab-panel rehab-activity-panel");
			ranking.append(node("h3", "", "近 7 天评估工作量"), node("p", "rehab-muted", "按执行人归档份数统计，最多显示 10 人。"));
			if (!activity.availability.assessments) ranking.append(node("p", "rehab-muted", activity.availability_reasons?.assessments || "评估统计当前不可用。"));
			else if (!activity.ranking.length) ranking.append(node("p", "rehab-muted", "近 7 天暂无可见的已归档评估。"));
			else {
				const list = node("ol", "rehab-workload-list");
				for (const row of activity.ranking) {
					const item = node("li");
					item.append(node("span", "", window.rehab_clinical.userName(row.assigned_to)), node("strong", "", `${row.completed} 份`));
					list.append(item);
				}
				ranking.append(list);
			}
			const physician = node("section", "rehab-panel rehab-activity-panel");
			physician.append(node("h3", "", "近 7 天医师评估工作量"), node("p", "rehab-muted", "按医师角色执行并归档的评估份数统计，最多显示 10 人；不代表医师全部工作量或绩效。"));
			const physicianData = activity.physician_assessments;
			if (!physicianData?.available) physician.append(node("p", "rehab-muted", physicianData?.reason || "医师评估统计当前不可用。"));
			else if (!physicianData.rows.length) physician.append(node("p", "rehab-muted", "近 7 天暂无可见的医师评估归档。"));
			else {
				const list = node("ol", "rehab-workload-list");
				for (const row of physicianData.rows) {
					const item = node("li");
					item.append(node("span", "", window.rehab_clinical.userName(row.assigned_to)), node("strong", "", `${row.completed} 份`));
					list.append(item);
				}
				physician.append(list);
			}
			const reviews = node("section", "rehab-panel rehab-activity-panel");
			reviews.append(node("h3", "", "近 7 天医嘱临床签收工作量"), node("p", "rehab-muted", "按可见医嘱的临床确认和退回事件统计，按两项合计排序，最多显示 10 人；不代表医师全部工作量或绩效。"));
			const reviewData = activity.clinical_review_workload;
			if (!reviewData?.available) reviews.append(node("p", "rehab-muted", reviewData?.reason || "当前账号无法读取签收工作量。"));
			else if (!reviewData.rows.length) reviews.append(node("p", "rehab-muted", "近 7 天暂无可见的临床签收事件。"));
			else {
				const list = node("ol", "rehab-workload-list");
				for (const row of reviewData.rows) {
					const item = node("li");
					item.append(node("span", "", window.rehab_clinical.userName(row.actor)), node("strong", "", `确认 ${row.accepted} · 退回 ${row.rejected}`));
					list.append(item);
				}
				reviews.append(list);
			}
			layout.append(trendPanel, ranking, physician, reviews);
			this.activity.append(layout);
		}

		render_orders() {
			if (!this.data) return;
			if (this.data.orders_available === false) {
				this.rows_hint.textContent = "当前医嘱列表与计数不可用";
				this.render_empty("医嘱信息暂不可用", this.data.orders_reason || "请核对当前资料权限。", false);
				return;
			}
			const orders = this.data.orders.filter((order) => {
				const status_matches = !this.active_status || order.status === this.active_status;
				const text = [order.name, order.patient, order.patient_name, order.therapy_type].filter(Boolean).join(" ").toLocaleLowerCase();
				return status_matches && (!this.query || text.includes(this.query));
			});
			this.rows_hint.textContent = `最近 ${this.data.orders.length} 条可见医嘱 · 当前显示 ${orders.length} 条`;
			this.order_content.replaceChildren();
			if (!orders.length) {
				const filtered = Boolean(this.query || this.active_status);
				const can_create = Boolean(this.data.capabilities?.can_create);
				this.render_empty(
					filtered ? "当前列表中没有匹配的医嘱" : can_create ? "开始第一份康复医嘱" : "暂无可见康复医嘱",
					filtered ? "调整搜索或状态筛选，也可前往全部医嘱查询历史记录。" : can_create ? "创建后，医嘱会依次进入临床确认和签章验证流程。这里仅显示你有权查看的真实记录。" : "这里显示当前账号有权查看的真实记录。医嘱创建并分配相应权限后，将出现在此处。",
					!filtered
				);
				return;
			}
			const table = node("table", "rehab-table");
			const thead = node("thead");
			const header = node("tr");
			for (const label of ["患者 / 医嘱", "治疗项目", "状态", "临床审核人", "最近更新"]) {
				const th = node("th", "", label);
				th.scope = "col";
				header.append(th);
			}
			thead.append(header);
			const tbody = node("tbody");
			for (const order of orders) {
				const row = node("tr");
				const identity = node("td", "rehab-order-identity");
				identity.dataset.label = "患者 / 医嘱";
				const link = node("a", "rehab-order-link", order.patient_name || order.patient || "未填写患者");
				link.href = frappe.utils.get_form_link("Rehab Order", order.name);
				identity.append(link, node("span", "rehab-order-number", order.name));
				const therapy = node("td", "", order.therapy_type || "未填写治疗项目");
				therapy.dataset.label = "治疗项目";
				const state = node("td");
				state.dataset.label = "状态";
				state.append(node("span", `rehab-status rehab-tone-${status_tones[order.status] || "neutral"}`, status_labels[order.status] || order.status || "未知状态"));
				const reviewer = node("td", "rehab-reviewer", window.rehab_clinical.userName(order.clinical_reviewer, "未指定"));
				reviewer.dataset.label = "临床审核人";
				const modified = node("td", "rehab-modified", order.modified ? frappe.datetime.str_to_user(order.modified) : "—");
				modified.dataset.label = "最近更新";
				row.append(identity, therapy, state, reviewer, modified);
				tbody.append(row);
			}
			table.append(thead, tbody);
			this.order_content.append(table);
		}

		render_empty(title, detail, allow_create) {
			this.order_content.replaceChildren();
			const empty = node("div", "rehab-empty");
			empty.append(node("span", "rehab-empty-mark", "+"), node("h4", "", title), node("p", "", detail));
			if (allow_create && this.data?.capabilities?.can_create) {
				empty.append(button("新建康复医嘱", "btn btn-default btn-sm", () => frappe.new_doc("Rehab Order")));
			} else if (this.data && (this.query || this.active_status)) {
				empty.append(button("清除筛选", "btn btn-default btn-sm", () => {
					this.query = "";
					this.active_status = "";
					this.search.value = "";
					this.status_filter.value = "";
					this.render_orders();
				}));
			}
			this.order_content.append(empty);
		}

		render_integrations() {
			this.integration_content.replaceChildren();
			for (const [key, label] of [["his", "HIS 院内系统"], ["ca", "CA 电子签章"]]) {
				const status = this.data.integrations?.[key]?.status;
				const row = node("div", "rehab-integration-row");
				row.append(node("span", "", label));
				row.append(node("span", "rehab-status rehab-tone-amber", status === "not_configured" ? "待厂商接入" : "接入状态待核验"));
				this.integration_content.append(row);
			}
			this.integration_content.append(node("p", "rehab-integration-note", "院内厂商尚未确定，当前预留接口。真实 CA 验证接通前，未验证医嘱不能用于治疗或计费。"));
		}
	}

	frappe.pages["rehab-workbench"].on_page_load = (wrapper) => {
		wrapper.rehab_workbench = new RehabWorkbench(wrapper);
	};
	frappe.pages["rehab-workbench"].on_page_show = (wrapper) => {
		wrapper.rehab_workbench?.show();
	};
})();

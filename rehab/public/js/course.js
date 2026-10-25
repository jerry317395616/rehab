/* Course nodes and observations; clinical writes only through controlled APIs. */
(() => {
  if (window.RehabCourses) return;
  const states = { Draft: "草稿", Active: "进行中", Completed: "已完成", Terminated: "已终止", Submitted: "已归档", Cancelled: "已取消" };
  const stages = { Initial: "开始前", Interim: "中途", Final: "结束后" };
  const roles = { "Rehab Physician": "康复医生", "Rehab Therapist": "治疗师", "Rehab Nurse": "护士" };
  const painMethods = { NRS: "NRS 0–10 分", Other: "其他院内评估方法", Unable: "无法评估" };
  const local = value => String(value || "").slice(0, 19).replace(" ", "T");
  class RehabCourses {
    constructor(wrapper) {
      this.C = window.rehab_clinical; this.seq = 0; this.busy = false;
      this.page = frappe.ui.make_app_page({ parent: wrapper, title: "疗程与节点评估", single_column: true });
      const C = this.C; this.root = C.el("div", "rehab-clinical rc-stack"); this.page.body.append(this.root);
      const hero = C.panel("逐节点评估，留存疗程变化", "设置开始前、中途和结束后节点；记录实际生命体征、疼痛及疗效。");
      hero.body.append(C.notice("必需节点未完成时不能继续相应执行或完成疗程。节点评估不替代医嘱 CA 签章，不自动产生治疗或收费。"));
      const toolbar = C.el("form", "rc-toolbar"); this.order = C.linkField("疗程康复医嘱", "Rehab Order");
      toolbar.append(this.order.wrap, C.button("读取医嘱疗程", () => this.load(this.order.get()), true));
      toolbar.addEventListener("submit", e => { e.preventDefault(); this.load(this.order.get()); });
      this.message = C.el("div"); this.content = C.el("div", "rc-stack"); this.editor = C.el("div", "rc-stack");
      this.root.append(hero.root, toolbar, this.message, this.content, this.editor);
    }
    async show() {
      const route = frappe.get_route(), index = route.indexOf("rehab-courses"), order = route[index + 1];
      if (order) { await this.order.control.set_value(order); await this.load(order); }
    }
    async perform(fn) {
      if (this.busy) return; this.busy = true; this.root.setAttribute("aria-busy", "true");
      try { this.ensureOrder(); await fn(); this.message.replaceChildren(); }
      catch (e) { this.message.replaceChildren(this.C.notice(this.C.errorMessage(e), true)); }
      finally { this.busy = false; this.root.removeAttribute("aria-busy"); }
    }
    ensureOrder() {
      if (!this.data || this.order.get() !== this.data.order.name) throw new Error("医嘱选择已变化，请先重新读取医嘱及患者信息。");
    }
    async load(order, selected) {
      if (!order) { this.message.replaceChildren(this.C.notice("请先选择已有康复医嘱。")); return; }
      const seq = ++this.seq, C = this.C;
      this.content.replaceChildren(C.notice("正在读取疗程与节点…")); this.editor.replaceChildren();
      try {
        const [data, options] = await Promise.all([C.api("rehab.course_api.get_context", { rehab_order: order }), C.api("rehab.course_api.get_options", { rehab_order: order })]);
        if (seq !== this.seq) return; this.data = data; this.options = options; this.selected = selected;
        this.content.replaceChildren();
        const p = C.panel(`${data.order.patient_name || data.order.patient} · ${data.order.therapy_type}`, `${data.order.name} · ${C.label(data.order.status)} · 计划 ${data.order.sessions_planned} 次`);
        p.body.append(C.pairs([["患者", data.order.patient], ["机构", data.order.company]]), C.button("查看医嘱", () => C.open("Rehab Order", data.order.name)),
          C.button("全部疗程记录", () => frappe.set_route("List", "Rehab Care Course", { rehab_order: data.order.name })));
        if (data.courses.length === 50) p.body.append(C.notice("此页显示最近 50 个疗程，较早记录可通过全部疗程记录分页查询。"));
        this.content.append(p.root);
        if (options.can_plan && options.is_tcm_project && ["Pending Review", "Awaiting Signature", "Authorized"].includes(data.order.status) && !data.courses.some(r => ["Draft", "Active"].includes(r.course.status)) && options.remaining_sessions > 0)
          p.body.append(C.button("建立疗程草稿", () => this.plan(), true));
        if (!data.courses.length) { this.content.append(C.notice(!options.is_tcm_project ? "该项目尚未纳入已发布的中医专项记录管理，请先由院内审核项目表单。" : data.order.status === "Draft" ? "请先提交并冻结医嘱内容，再建立疗程。" : "该医嘱尚无疗程。由康复医生或管理者建立节点草稿，再由临床审核角色确认启用。")); return; }
        for (const value of data.courses) this.renderCourse(value);
      } catch (e) { if (seq === this.seq) this.content.replaceChildren(C.notice(C.errorMessage(e), true)); }
    }
    renderCourse(value) {
      const C = this.C, d = value.course, p = C.panel(`${states[d.status]} · ${d.name}`, `本疗程 ${value.progress.completed} / ${d.session_count} 次已闭合治疗；建档前已完成 ${d.baseline_completed_count} 次`);
      p.body.append(C.pairs([["临床审核人", C.userName(d.activated_by)], ["启用时间", d.activated_at], ["接续说明", d.continuation_reason], ["节点设置依据", d.clinical_reference], ["尚未闭合执行", d.current_task], ["疗程总结或终止原因", d.close_reason]]));
      const actions = C.el("div", "rc-actions");
      if (value.capabilities.can_edit) actions.append(C.button("编辑疗程节点", () => this.plan(value)));
      if (value.capabilities.can_activate) actions.append(C.button("审核并启用疗程", () => this.reason(value, "activate_course", "疗程审核说明", "确认节点位置、执行人、必填观察项及依据后启用；启用后节点不可改写。"), true));
      if (value.capabilities.can_close) actions.append(C.button("完成疗程", () => this.reason(value, "close_course", "疗程总结", "将核对计划次数和所有必需节点评估；完成后冻结疗程。", "complete")));
      if ((value.capabilities.can_activate || value.capabilities.can_close)) actions.append(C.button("终止疗程", () => this.reason(value, "close_course", "终止原因", "终止将保留未完成节点及全部记录，不计为完成。", "terminate")));
      actions.append(C.button("查看节点变化", () => this.compare(d.name)), C.button("流程留痕", () => this.events(d.name)));
      p.body.append(actions);
      const nodes = C.el("div", "rc-schedule-grid");
      for (const node of value.nodes) {
        const state = value.node_states[node.node_key], card = C.panel(node.node_label, `${stages[node.stage]} · ${node.stage === "Final" ? "第 " + node.session_number + " 次治疗后" : "第 " + node.session_number + " 次治疗前"}`);
        const req = node.required_vitals.map(k => this.options.vitals.find(v => v.key === k)?.label || k);
        card.body.append(C.pairs([["指定评估人", `${C.userName(node.assigned_to)} · ${roles[node.assigned_role]}`], ["必填生命体征", req.join("、") || "按实际情况采集"], ["疼痛评估", node.require_pain ? "必须明确记录" : "按实际情况采集"], ["必需量表", node.assessment_template || "未指定"], ["节点状态", state.complete ? "已归档" : state.ready ? "已到达，待完成" : "等待治疗进度"]]));
        for (const item of value.evaluations.filter(e => e.node_key === node.node_key)) card.body.append(C.button(`${states[item.status]} · ${item.name}`, () => this.openEvaluation(item.name)));
        if (state.can_evaluate && state.ready) card.body.append(C.button("填写节点评估", () => this.perform(async () => {
          const result = await C.api("rehab.course_api.create_evaluation", { care_course: d.name, node_key: node.node_key }); await this.renderEvaluation(result);
        }), true));
        nodes.append(card.root);
      }
      p.body.append(nodes); this.content.append(p.root);
    }
    async plan(existing) {
      const C = this.C, options = this.options, d = existing?.course, box = C.panel(d ? "编辑疗程节点草稿" : "建立疗程节点草稿", "开始前和结束后节点必须保留；可增加中途节点、指定评估人及必填观察项。");
      this.editor.replaceChildren(box.root); const reference = C.field("疗程节点设置依据", { type: "textarea", value: d?.clinical_reference || "" });
      const continuation = C.field("接续疗程说明", { type: "textarea", value: d?.continuation_reason || "" });
      box.body.append(C.notice(`按当前剩余 ${options.remaining_sessions} 次治疗设置本疗程。已有 ${options.baseline_completed} 次完成记录保持原样，接续建档不会补写历史节点。`), reference.wrap);
      if (options.baseline_completed > 0) box.body.append(continuation.wrap);
      const rows = C.el("div", "rc-stack"), controls = [];
      const add = node => {
        const p = C.panel(node.node_label || "中途疗效评估"), grid = C.el("div", "rc-filter-grid"), label = C.field("节点名称", { value: node.node_label || "中途疗效评估" });
        const number = C.field("节点治疗序号", { type: "number", value: node.stage === "Final" ? options.remaining_sessions : node.session_number });
        number.input.min = node.stage === "Initial" ? "1" : "2"; number.input.max = String(options.remaining_sessions); number.input.step = "1";
        if (node.stage !== "Interim") number.input.readOnly = true;
        const actor = C.field("节点评估人及角色", { value: JSON.stringify([node.assigned_to, node.assigned_role]), options: [{ value: "", label: "请选择" }, ...options.assignees.map(r => ({ value: JSON.stringify([r.name, r.role]), label: `${r.full_name || C.userName(r.name)} · ${roles[r.role]}` }))] });
        const template = C.field("节点必需量表（可选）", { value: node.assessment_template || "", options: [{ value: "", label: "不指定量表" }, ...options.templates.map(r => r.name)] });
        grid.append(label.wrap, number.wrap, actor.wrap, template.wrap); p.body.append(C.notice(`${stages[node.stage]}：${node.stage === "Final" ? "最后一次治疗完成后评估" : "继续相应次序治疗前评估"}`), grid);
        const choices = C.el("div", "rc-actions"), required = {};
        for (const v of options.vitals) { const f = this.check("节点必填" + v.label, node.required_vitals.includes(v.key)); required[v.key] = f.input; choices.append(f.wrap); }
        const pain = this.check("节点必须明确疼痛评估", !!node.require_pain); choices.append(pain.wrap); p.body.append(choices);
        const entry = { p, node, label, number, actor, template, required, pain }; controls.push(entry); rows.append(p.root);
        if (node.stage === "Interim") p.body.append(C.button("移除此中途节点", () => { controls.splice(controls.indexOf(entry), 1); p.root.remove(); }));
      };
      for (const node of existing?.nodes || options.default_nodes) add(node);
      box.body.append(rows);
      if (options.remaining_sessions >= 2) box.body.append(C.button("添加中途节点", () => add({ ...options.default_nodes[0], node_label: "中途疗效评估", stage: "Interim", session_number: 2 })));
      box.body.append(C.button("保存疗程草稿", () => this.perform(async () => {
        const nodes = controls.map(r => { const [assigned_to, assigned_role] = r.actor.input.value ? JSON.parse(r.actor.input.value) : ["", ""]; return { node_label: r.label.input.value, stage: r.node.stage, session_number: Number(r.number.input.value), assigned_to, assigned_role, required_vitals: Object.entries(r.required).filter(([, input]) => input.checked).map(([key]) => key), require_pain: r.pain.input.checked ? 1 : 0, assessment_template: r.template.input.value }; });
        const args = { nodes, clinical_reference: reference.input.value, continuation_reason: continuation.input.value, ...(d ? { name: d.name, expected_modified: d.modified } : { rehab_order: this.data.order.name, request_id: request }) };
        await C.api("rehab.course_api." + (d ? "save_course" : "create_course"), args); await this.load(this.data.order.name);
      }), true));
      const request = crypto.randomUUID(); box.root.scrollIntoView({ block: "start" });
    }
    check(label, checked) { const f = this.C.field(label, { type: "checkbox" }); f.input.classList.remove("form-control"); f.wrap.classList.add("rc-report-choice"); f.wrap.prepend(f.input); f.input.checked = checked; return f; }
    reason(value, method, label, notice, action) {
      const C = this.C, dialog = new frappe.ui.Dialog({ title: label }), body = C.el("div", "rc-stack"), note = C.field(label, { type: "textarea" }), error = C.el("div");
      body.append(C.notice(notice), note.wrap, error); dialog.$body.append(body); dialog.set_primary_action("确认", async () => {
        dialog.disable_primary_action();
        try { this.ensureOrder(); await C.api("rehab.course_api." + method, { name: value.course.name, expected_modified: value.course.modified, ...(action ? { action, reason: note.input.value } : { review_note: note.input.value }) }); dialog.hide(); await this.load(this.data.order.name); }
        catch (e) { error.replaceChildren(C.notice(C.errorMessage(e), true)); }
        finally { dialog.enable_primary_action(); }
      }); dialog.show();
    }
    async openEvaluation(name) { return this.perform(async () => this.renderEvaluation(await this.C.api("rehab.course_api.get_evaluation", { name }))); }
    async renderEvaluation(result) {
      const C = this.C, d = result.evaluation, node = result.node, editable = result.can_edit, box = C.panel(`${node.node_label} · ${states[d.status]}`, `${d.name} · ${C.userName(d.recorded_by)}`), grid = C.el("div", "rc-form-grid");
      this.editor.replaceChildren(box.root);
      box.body.append(C.notice(`观察时间按站点时区 ${this.options.timezone} 填写。空值不代表零或正常；其他疼痛方法和无法评估须说明，不自动换算。`));
      const observed = C.field("节点实际观察时间", { type: "datetime-local", value: local(d.observed_at) }); observed.input.step = "1"; grid.append(observed.wrap);
      const vitals = {};
      for (const v of this.options.vitals) { const f = C.field(`${v.label}（${v.unit}）${node.required_vitals.includes(v.key) ? " *" : ""}`, { type: "number", value: result.observations.vitals[v.key] ?? "" }); f.input.step = "any"; vitals[v.key] = f; grid.append(f.wrap); }
      const pain = result.observations.pain, method = C.field("疼痛评估方法", { value: pain?.method || "", options: [{ value: "", label: "请选择" }, ...Object.entries(painMethods).map(([value, label]) => ({ value, label }))] });
      const score = C.field("NRS 疼痛评分", { type: "number", value: pain?.score ?? "" }); score.input.min = "0"; score.input.max = "10"; score.input.step = "1";
      const location = C.field("疼痛部位或范围", { value: pain?.location || "" }), description = C.field("其他方法及结果或无法评估原因", { type: "textarea", value: pain?.description || "" });
      const updatePain = clear => { score.wrap.hidden = method.input.value !== "NRS"; if (clear && method.input.value !== "NRS") score.input.value = ""; }; method.input.addEventListener("change", () => updatePain(true)); updatePain(false);
      grid.append(method.wrap, score.wrap, location.wrap, description.wrap);
      const assessment = C.linkField("已归档节点量表评估", "Rehab Assessment Task", d.assessment_task || "");
      assessment.control.get_query = () => ({ filters: { patient: d.patient, company: d.company, stage: node.stage, status: "Completed", docstatus: 1, ...(node.assessment_template ? { assessment_template: node.assessment_template } : {}) } });
      if (node.assessment_template) box.body.append(C.notice("该节点必须关联已归档量表：" + node.assessment_template));
      const summary = C.field("节点评估与疗效结论 *", { type: "textarea", value: d.clinical_summary || "" }), adverse = C.field("节点是否发现不良事件 *", { value: d.adverse_event || "", options: [{ value: "", label: "请选择" }, { value: "No", label: "未发现" }, { value: "Yes", label: "发现，须填写处置" }] }), notes = C.field("节点不良事件经过与处置", { type: "textarea", value: d.adverse_notes || "" });
      grid.append(assessment.wrap, summary.wrap, adverse.wrap, notes.wrap); box.body.append(grid);
      await assessment.ready;
      const fields = [observed, ...Object.values(vitals), method, score, location, description, summary, adverse, notes];
      for (const f of fields) f.input.disabled = !editable; assessment.control.df.read_only = !editable; assessment.control.refresh();
      if (!editable) box.body.append(C.notice(`归档时间：${d.submitted_at || "—"}。多方签章尚未接通，系统内冻结不代表医院最终签章归档。`));
      else {
        const save = submit => this.perform(async () => {
          const observations = { vitals: Object.fromEntries(Object.entries(vitals).map(([key, f]) => [key, f.input.value])), pain: method.input.value ? { method: method.input.value, score: method.input.value === "NRS" ? score.input.value : null, location: location.input.value, description: description.input.value } : null };
          const value = await C.api("rehab.course_api.save_evaluation", { name: d.name, expected_modified: d.modified, observations, observed_at: observed.input.value || null, clinical_summary: summary.input.value, adverse_event: adverse.input.value, adverse_notes: notes.input.value, assessment_task: assessment.get() || null, submit: submit ? 1 : 0 });
          await this.load(this.data.order.name); await this.renderEvaluation(value);
        });
        const buttons = C.el("div", "rc-actions"); buttons.append(C.button("保存节点评估草稿", () => save(false)), C.button("确认并归档节点评估", () => frappe.confirm("确认实际观察、疗效结论及节点来源后归档；归档内容将冻结。", () => save(true)), true), C.button("取消节点评估草稿", () => {
          frappe.prompt([{ fieldname: "reason", label: "取消原因", fieldtype: "Small Text", reqd: 1 }], values => this.perform(async () => { await C.api("rehab.course_api.cancel_evaluation", { name: d.name, expected_modified: d.modified, reason: values.reason }); await this.load(this.data.order.name); }), "取消节点评估草稿");
        })); box.body.append(buttons);
      }
      box.root.scrollIntoView({ block: "start" });
    }
    async compare(course) { return this.perform(async () => {
      const C = this.C, data = await C.api("rehab.course_api.get_comparison", { care_course: course }), box = C.panel("疗程节点评估变化", data.basis);
      const rows = data.points.map(r => [r.node_label, r.observed_at, r.pain ? (r.pain.method === "NRS" ? String(r.pain.score) : painMethods[r.pain.method]) : "未记录", data.vitals.filter(v => r.vitals[v.key] !== null).map(v => `${v.label} ${r.vitals[v.key]} ${v.unit}`).join("；"), r.clinical_summary, r.adverse_event === "Yes" ? "发现" : "未发现"]);
      box.body.append(rows.length ? C.table(["节点", "观察时间", "疼痛评估", "生命体征", "疗效结论", "不良事件"], rows, row => row) : C.notice("尚无已归档节点评估。")); this.editor.replaceChildren(box.root); box.root.scrollIntoView({ block: "start" });
    }); }
    async events(course) { return this.perform(async () => {
      const C = this.C, data = await C.api("rehab.course_api.get_events", { care_course: course }), box = C.panel("疗程流程留痕");
      const actions = { course_create: "建立疗程", course_draft: "保存节点草稿", course_activate: "临床审核启用", course_hold: "开始本次执行", course_release: "释放执行位置", course_complete: "完成疗程", course_terminate: "终止疗程", evaluation_create: "建立节点评估", evaluation_save: "保存评估草稿", evaluation_submit: "确认节点评估", evaluation_cancel: "取消评估草稿" };
      box.body.append(C.button("全部流程留痕", () => frappe.set_route("List", "Rehab Course Event", { care_course: course })));
      if (data.events.length === 500) box.body.append(C.notice("此页显示前 500 项留痕，后续记录可通过全部流程留痕分页查询。"));
      box.body.append(C.table(["操作", "人员", "时间", "说明", "节点评估"], data.events.map(r => [actions[r.action] || "疗程操作", C.userName(r.actor), r.event_time, r.reason, r.evaluation]), row => row)); this.editor.replaceChildren(box.root); box.root.scrollIntoView({ block: "start" });
    }); }
  }
  window.RehabCourses = RehabCourses;
})();

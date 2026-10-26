/* Rehab asset operations retain native financial ownership and permissions. */
(() => {
  if (window.RehabEquipment) return;
  const text = { Active: "启用", Retired: "已停用", Open: "待复核", Released: "已解除", Cancelled: "已取消", Passed: "合格", Failed: "不合格", Fault: "故障", Inspection: "巡检异常", Maintenance: "计划维保", Administrative: "行政停用", Scheduled: "已排程", Accepted: "已接单", Completed: "已完成", "Not Completed": "未完成", Planned: "待维保", Overdue: "已逾期", Pending: "待维修" };
  const assetStates = { Submitted: "已提交", Draft: "草稿", Cancelled: "已取消", "Partially Depreciated": "部分折旧", "Fully Depreciated": "已提足折旧", Sold: "已出售", Scrapped: "已报废", "In Maintenance": "维保中", "Out of Order": "故障", Issue: "已领用", Receipt: "已归还", Capitalized: "已资本化", "Work In Progress": "在建" };
  const label = v => text[v] || v || "—";
  const local = v => String(v || "").slice(0, 19).replace(" ", "T");
  class RehabEquipment {
    constructor(wrapper) {
      this.C = window.rehab_clinical; this.seq = 0; this.pageNo = 1; this.busy = false;
      const C = this.C;
      this.page = frappe.ui.make_app_page({ parent: wrapper, title: "设备与巡检", single_column: true });
      this.root = C.el("div", "rehab-clinical rehab-equipment rc-stack"); this.page.body.append(this.root);
      const intro = C.panel("设备状态与治疗排程联动", "管理康复设备巡检、故障及计划停用，追踪实际使用情况。");
      intro.body.append(C.notice("资产入库、维修、维保、流转和报废使用 ERPNext 原生业务与权限。巡检清单为可配置初稿，须由医院按设备说明及院内规程确定。"));
      this.selection = C.linkField("康复设备资源", "Rehab Resource");
      this.selection.control.get_query = () => ({ filters: { resource_type: "Equipment" } });
      const toolbar = C.el("div", "rc-toolbar"); toolbar.append(this.selection.wrap, C.button("读取设备", () => this.load(this.selection.get()), true), C.button("设备列表", () => this.board()), C.button("新增排程设备", () => frappe.new_doc("Rehab Resource", { resource_type: "Equipment" })));
      this.message = C.el("div"); this.body = C.el("div", "rc-stack"); this.editor = C.el("div", "rc-stack");
      this.root.append(intro.root, toolbar, this.message, this.body, this.editor);
    }
    async show() {
      const route = frappe.get_route(), i = route.indexOf("rehab-equipment"), name = route[i + 1];
      if (name) { await this.selection.control.set_value(name); await this.load(name); }
      else await this.board();
    }
    ensure(name) {
      if (!this.data || this.data.resource.name !== name || this.selection.get() !== name) throw new Error("设备选择已变化，请重新读取设备后操作。");
    }
    async perform(name, fn) {
      if (this.busy) return;
      this.busy = true; this.root.setAttribute("aria-busy", "true");
      try { this.ensure(name); this.message.replaceChildren(); await fn(); return true; }
      catch (e) { this.message.replaceChildren(this.C.notice(this.C.errorMessage(e), true)); return false; }
      finally { this.busy = false; this.root.removeAttribute("aria-busy"); }
    }
    async board(page = 1, filters) {
      const C = this.C, seq = ++this.seq; this.data = null; this.editor.replaceChildren();
      this.body.replaceChildren(C.notice("正在读取设备状态…"));
      try {
        const v = await C.api("rehab.equipment_api.get_board", { page, ...(filters || {}) }); if (seq !== this.seq) return;
        this.pageNo = page; this.body.replaceChildren();
        const p = C.panel("设备可用性", `${v.starts_at} 至 ${v.ends_at} · 第 ${page} 页`);
        const company = C.linkField("机构", "Company", filters?.company || ""), department = C.linkField("科室", "Medical Department", filters?.department || "");
        const start = C.field("检查开始", { type: "datetime-local", value: local(v.starts_at) }), end = C.field("检查结束", { type: "datetime-local", value: local(v.ends_at) });
        const values = () => ({ company: company.get(), department: department.get(), starts_at: start.input.value, ends_at: end.input.value });
        const bar = C.el("div", "rc-toolbar"); bar.append(company.wrap, department.wrap, start.wrap, end.wrap, C.button("检查所选时段", () => this.board(1, values()), true)); p.body.append(bar);
        if (!v.rows.length) p.body.append(C.notice("当前权限及筛选范围内没有康复设备，请先由管理者建立设备资源。"));
        else p.body.append(C.table(["设备", "机构 / 科室", "排程状态", "资产关联", "提示", "操作"], v.rows, row => [row.resource_name, `${row.company} / ${row.department}`, row.available ? "可用" : "不可用", row.asset_linked ? "已关联" : "未关联", row.reasons.join("；"), C.button("设备详情", async () => { await this.selection.control.set_value(row.name); await this.load(row.name); })]));
        const nav = C.el("div", "rc-actions"); if (page > 1) nav.append(C.button("上一页", () => this.board(page - 1, values()))); if (v.has_more) nav.append(C.button("下一页", () => this.board(page + 1, values()))); p.body.append(nav); this.body.append(p.root);
      } catch (e) { if (seq === this.seq) this.body.replaceChildren(C.notice(C.errorMessage(e), true)); }
    }
    async load(name) {
      if (!name) { this.message.replaceChildren(this.C.notice("请选择康复设备资源。")); return; }
      const C = this.C, seq = ++this.seq; this.editor.replaceChildren(); this.body.replaceChildren(C.notice("正在读取设备档案…"));
      try {
        const data = await C.api("rehab.equipment_api.get_context", { name }); if (seq !== this.seq) return;
        this.data = data; this.body.replaceChildren(); this.render();
      } catch (e) { if (seq === this.seq) this.body.replaceChildren(C.notice(C.errorMessage(e), true)); }
    }
    render() {
      const C = this.C, d = this.data, r = d.resource, name = r.name;
      const p = C.panel(r.resource_name, `${r.company} · ${r.department} · ${name}`);
      p.body.append(C.notice(d.availability.available ? "未来 30 分钟设备可用。实际排程和执行将再次检查对应时段。" : d.availability.reasons.join("；"), !d.availability.available));
      p.body.append(C.button("排程资源资料", () => C.open("Rehab Resource", name)), C.button("巡检与停用事件", () => frappe.set_route("List", "Rehab Equipment Event", { resource: name })));
      if (d.can_report) p.body.append(C.button("登记故障或停用", () => this.hold()));
      if (d.can_manage && !d.availability.asset_linked) p.body.append(C.button("关联原生资产", () => this.bind()));
      this.body.append(p.root);
      const a = C.panel("原生资产与生命周期", d.native_basis);
      if (d.asset) {
        a.body.append(C.pairs([["资产", d.asset.asset_name || d.asset.name], ["资产状态", assetStates[d.asset.status] || d.asset.status], ["购置日期", d.asset.purchase_date], ["可用日期", d.asset.available_for_use_date], ["处置日期", d.asset.disposal_date], ["存放地点", d.asset.location], ["供应商", d.asset.supplier]]), C.button("打开原生资产", () => C.open("Asset", d.asset.name)));
        for (const [key, dt, title] of [["purchase_receipt", "Purchase Receipt", "采购入库单"], ["purchase_invoice", "Purchase Invoice", "采购发票"]]) if (d.asset[key]) a.body.append(C.button(title, () => C.open(dt, d.asset[key])));
        for (const [key, dt, title, cols, render] of [
          ["repairs", "Asset Repair", "维修记录", ["记录", "故障时间", "完成时间", "状态"], row => [C.link(row.name, "Asset Repair", row.name), row.failure_date, row.completion_date, label(row.repair_status)]],
          ["maintenance", "Asset Maintenance Log", "维保与校准", ["记录", "到期日", "完成日", "状态"], row => [C.link(row.name, "Asset Maintenance Log", row.name), row.due_date, row.completion_date, label(row.maintenance_status)]]
        ]) {
          const value = d[key]; a.body.append(C.el("h4", "", title));
          if (!value?.readable) a.body.append(C.notice("当前账号未获此类原生记录的读取权限。"));
          else { a.body.append(C.table(cols, value.rows, render), C.button(`全部${title}`, () => frappe.set_route("List", dt, { [dt === "Asset Repair" ? "asset" : "asset_name"]: d.asset.name }))); if (value.has_more) a.body.append(C.notice("此处显示最近 30 条，全部记录可分页查询。")); }
        }
      } else a.body.append(C.notice(d.availability.asset_linked ? "设备已关联资产，当前账号未获资产明细读取权限。" : "此设备尚未关联原生资产。已有治疗历史的资源不能补写资产归属，须新建设备资源。"));
      this.body.append(a.root);
      const plans = C.panel("巡检计划", "到期未完成合格巡检将阻止相关时段排程和执行。清单版本及检查结果留档。");
      if (d.can_manage) plans.body.append(C.button("新增巡检计划", () => this.plan(), true));
      for (const plan of d.plans) {
        const item = C.panel(`${plan.plan_title} · ${label(plan.status)}`, `责任人 ${C.userName(plan.assigned_to)} · 每 ${plan.interval_days} 天 · 下次应检 ${plan.next_due}`);
        item.body.append(C.pairs([["规范依据", plan.reference]]));
        if (plan.can_inspect) item.body.append(C.button("登记巡检", () => this.inspect(plan), true));
        if (d.can_manage && plan.status === "Active") item.body.append(C.button("停用计划", () => this.reasonDialog("停用巡检计划", async value => this.perform(name, async () => { await C.api("rehab.equipment_api.retire_plan", { name: plan.name, expected_modified: plan.modified, reason: value.reason }); await this.load(name); }), false)));
        plans.body.append(item.root);
      }
      plans.body.append(C.button("全部巡检计划", () => frappe.set_route("List", "Rehab Equipment Plan", { resource: name })));
      if (d.plans.length === 50) plans.body.append(C.notice("此处显示最近 50 个计划，请在全部巡检计划中查询更早记录。"));
      this.body.append(plans.root);
      const holds = C.panel("故障与停用留痕", "故障解除须经管理者复核；巡检不合格须先完成同计划的合格复检。原预约保留，须另外改期或处理。");
      holds.body.append(C.table(["类型", "开始", "有效结束", "状态", "原因", "处理"], d.holds, row => [label(row.hold_type), row.starts_at, row.effective_end, label(row.status), row.reason,
        d.can_manage && row.status === "Open" ? C.button("复核关闭", () => this.close(row)) : row.resolution]));
      holds.body.append(C.button("全部停用记录", () => frappe.set_route("List", "Rehab Equipment Hold", { resource: name })));
      this.body.append(holds.root);
      const records = C.panel("巡检记录", "展示最近 30 条，完整记录可分页查询。");
      records.body.append(C.table(["实际巡检时间", "巡检人", "结果", "查看"], d.inspections, row => [row.performed_at, C.userName(row.performed_by), label(row.result), C.button("逐项结果", () => this.viewInspection(row.name))]), C.button("全部巡检记录", () => frappe.set_route("List", "Rehab Equipment Inspection", { resource: name })));
      this.body.append(records.root);
      const report = C.panel("设备使用统计", "按预约占用及实际完成分别统计，遵守治疗任务与原生治疗记录权限。");
      const start = C.field("统计开始", { type: "datetime-local", value: `${frappe.datetime.get_today().slice(0, 7)}-01T00:00` }), end = C.field("统计结束（不含）", { type: "datetime-local", value: local(frappe.datetime.now_datetime()) });
      this.reportBody = C.el("div", "rc-stack"); const toolbar = C.el("div", "rc-toolbar"); toolbar.append(start.wrap, end.wrap, C.button("查询使用统计", () => this.perform(name, async () => this.usage(await C.api("rehab.equipment_api.get_usage", { name, starts_at: start.input.value, ends_at: end.input.value }))), true));
      report.body.append(toolbar, C.button("运营与设备效益分析", () => { frappe.route_options = { company: name ? this.data.resource.company : "", equipment: name }; frappe.set_route("rehab-analytics"); }), this.reportBody); this.body.append(report.root);
    }
    dialog(title, fields, submit) {
      const dialog = new frappe.ui.Dialog({ title, fields, primary_action_label: "确认保存", primary_action: async values => { await submit(values); } }); dialog.show(); return dialog;
    }
    reasonDialog(title, submit, reference = true) {
      let dialog; dialog = this.dialog(title, [{ fieldname: "reason", fieldtype: "Small Text", label: "处理说明", reqd: 1 }, ...(reference ? [{ fieldname: "reference", fieldtype: "Small Text", label: "修复复核依据", reqd: 1 }] : [])], async v => { if (await submit(v) !== false) dialog.hide(); }); return dialog;
    }
    bind() {
      const d = this.data, name = d.resource.name, C = this.C; let dialog;
      dialog = this.dialog("关联原生资产", [{ fieldname: "asset", label: "已提交原生资产", fieldtype: "Link", options: "Asset", reqd: 1, get_query: () => ({ filters: { company: d.resource.company, docstatus: 1 } }) }], v => this.perform(name, async () => { await C.api("rehab.equipment_api.bind_asset", { name, expected_modified: d.resource.modified, asset: v.asset }); dialog.hide(); await this.load(name); }));
    }
    plan() {
      const d = this.data, name = d.resource.name, C = this.C; let dialog;
      dialog = this.dialog("新增设备巡检计划", [
        { fieldname: "title", label: "计划名称", fieldtype: "Data", reqd: 1 }, { fieldname: "first_due", label: "首次应检日期", fieldtype: "Date", default: frappe.datetime.get_today(), reqd: 1 },
        { fieldname: "days", label: "巡检间隔天数", fieldtype: "Int", default: 1, reqd: 1 }, { fieldname: "assigned_to", label: "巡检责任人", fieldtype: "Link", options: "User", reqd: 1 },
        { fieldname: "checklist", label: "巡检清单（每行一项，按院内规程调整）", fieldtype: "Small Text", default: d.checklist_draft.map(r => r.label).join("\n"), reqd: 1 },
        { fieldname: "reference", label: "院内巡检规范及设备说明依据", fieldtype: "Small Text", reqd: 1 }
      ], v => this.perform(name, async () => { await C.api("rehab.equipment_api.create_plan", { name, plan_title: v.title, first_due: v.first_due, interval_days: v.days, assigned_to: v.assigned_to, checklist_items: JSON.stringify(v.checklist.split(/\r?\n/).map(s => s.trim()).filter(Boolean).map(label => ({ label }))), reference: v.reference }); dialog.hide(); await this.load(name); }));
    }
    inspect(plan) {
      const C = this.C, name = this.data.resource.name; this.editor.replaceChildren();
      const p = C.panel(`登记巡检 · ${plan.plan_title}`, plan.reference), schema = JSON.parse(plan.schema_json), fields = [], requestId = crypto.randomUUID();
      for (const row of schema) {
        const choice = C.field(row.label, { options: [{ value: "", label: "请选择" }, { value: "Pass", label: "合格" }, { value: "Fail", label: "不合格" }, { value: "NA", label: "不适用" }] }), note = C.field(`${row.label}说明`, { type: "textarea", placeholder: "不合格或不适用须填写原因" });
        fields.push({ key: row.key, choice, note }); p.body.append(choice.wrap, note.wrap);
      }
      const notes = C.field("巡检补充说明", { type: "textarea" }); p.body.append(notes.wrap, C.button("归档本次巡检", () => this.perform(name, async () => {
        await C.api("rehab.equipment_api.inspect", { name: plan.name, request_id: requestId, answers_json: JSON.stringify(Object.fromEntries(fields.map(row => [row.key, { result: row.choice.input.value, note: row.note.input.value }]))), notes: notes.input.value }); await this.load(name);
      }), true), C.button("收起", () => this.editor.replaceChildren())); this.editor.append(p.root); p.root.scrollIntoView({ behavior: "smooth", block: "start" });
    }
    hold() {
      const C = this.C, d = this.data, name = d.resource.name; let dialog;
      dialog = this.dialog("登记故障或计划停用", [
        { fieldname: "kind", label: "类型", fieldtype: "Select", options: d.can_manage ? "Fault\nMaintenance\nAdministrative" : "Fault", default: "Fault", reqd: 1 },
        { fieldname: "start", label: "停用开始（故障可留空取当前时间）", fieldtype: "Datetime" }, { fieldname: "end", label: "计划结束（故障须留空）", fieldtype: "Datetime" }, { fieldname: "reason", label: "原因与发现情况", fieldtype: "Small Text", reqd: 1 }
      ], v => this.perform(name, async () => { const result = await C.api("rehab.equipment_api.report_hold", { name, hold_type: v.kind, starts_at: v.start, until_at: v.end, reason: v.reason }); dialog.hide(); await this.load(name); if (result.affected.length) this.message.replaceChildren(C.notice(`存在 ${result.affected.length}${result.affected.length === 30 ? " 条以上" : " 条"}当前可见未关闭预约受影响，请到治疗排程逐项处理。`)); }));
    }
    close(row) {
      const C = this.C, name = this.data.resource.name; let dialog;
      dialog = this.dialog("设备停用复核", [
        { fieldname: "resolution", label: "处理复核说明", fieldtype: "Small Text", reqd: 1 }, { fieldname: "reference", label: "修复、复检或取消依据", fieldtype: "Small Text", reqd: 1 },
        ...(row.hold_type === "Maintenance" || row.hold_type === "Administrative" ? [{ fieldname: "cancel", label: "取消尚未开始的计划", fieldtype: "Check" }] : [])
      ], v => this.perform(name, async () => { await C.api("rehab.equipment_api.close_hold", { name: row.name, expected_modified: row.modified, resolution: v.resolution, reference: v.reference, cancel: v.cancel || 0 }); dialog.hide(); await this.load(name); }));
    }
    async viewInspection(id) {
      const C = this.C, name = this.data.resource.name;
      await this.perform(name, async () => {
        const v = await C.api("rehab.equipment_api.get_inspection", { name: id });
        const p = C.panel(`${label(v.result)} · ${v.performed_at}`, `巡检人 ${C.userName(v.performed_by)} · ${v.name}`), schema = JSON.parse(v.schema_snapshot), answers = JSON.parse(v.answers_json);
        p.body.append(C.table(["巡检项目", "结果", "说明"], schema, row => [row.label, { Pass: "合格", Fail: "不合格", NA: "不适用" }[answers[row.key].result], answers[row.key].note]), C.pairs([["补充说明", v.notes]]), C.button("收起", () => this.editor.replaceChildren())); this.editor.replaceChildren(p.root); p.root.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    }
    usage(v) {
      const C = this.C; this.reportBody.replaceChildren(C.notice(v.basis), C.table(["预约状态", "任务数", "时段占用分钟"], v.reservations, row => [label(row.status), row.count, Number(row.minutes || 0).toFixed(1)]));
      this.reportBody.append(v.actual ? C.pairs([["实际完成次数", v.actual.count], ["实际治疗分钟", v.actual.minutes], ["未记录资产归属的历史次数", v.actual.unattributed_count]]) : C.notice("当前账号无原生治疗记录读取权限，不能展示实际使用统计。"));
      if (v.financial.costs) this.reportBody.append(C.pairs([["已提交维修记录成本", `${v.financial.costs.recorded_repair_cost} ${v.financial.currency}`], ["其中资本化金额", `${v.financial.costs.capitalized_repair_cost} ${v.financial.currency}`]]), C.notice(v.financial.cost_basis));
      this.reportBody.append(C.notice(v.financial.message));
    }
  }
  window.RehabEquipment = RehabEquipment;
})();

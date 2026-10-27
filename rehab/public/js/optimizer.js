/* Whole-plan preview and atomic save. The browser never supplies patient facts. */
(() => {
  if (window.RehabOptimizer) return;
  const states = { Ready: '待保存', Infeasible: '当前条件无完整方案', Unsolved: '尚未取得完整方案', Applied: '已保存排程', Cancelled: '已取消' };
  const local = value => String(value || '').slice(0, 16).replace(' ', 'T');
  class RehabOptimizer {
    constructor(wrapper) {
      this.C = window.rehab_clinical; this.seq = 0; this.busy = false; this.rows = [];
      this.page = frappe.ui.make_app_page({ parent: wrapper, title: '智能排程方案', single_column: true });
      const C = this.C; this.root = C.el('div', 'rehab-clinical rc-stack rc-optimizer'); this.page.body.append(this.root);
      const hero = C.panel('先预览，再保存完整排程', '联合匹配人员资质、治疗组、班次、患者时段与场地设备；可人工调整，保存时再次核对全部安排。');
      hero.body.append(C.notice('运营排程规则不改变医嘱内容。次数、时长和周期须按原医嘱核对；真实临床授权未完成时仍不能接单、治疗或计费。'));
      this.toolbar = C.el('div', 'rc-actions'); this.message = C.el('div'); this.formRoot = C.el('div', 'rc-stack'); this.content = C.el('div', 'rc-stack');
      this.root.append(hero.root, this.toolbar, this.message, this.formRoot, this.content);
    }
    async show() {
      const C = this.C;
      try {
        this.options = await C.api('rehab.optimization_api.get_runs'); this.toolbar.replaceChildren();
        if (this.options.can_plan) this.toolbar.append(C.button('新建排程申请', () => this.form(), true));
        this.toolbar.append(C.button('方案历史', () => this.history(1)), C.button('治疗任务看板', () => frappe.set_route('rehab-schedule')), C.button('分区资源大屏', () => frappe.set_route('rehab-resource-board')));
        const r = frappe.get_route(), i = r.indexOf('rehab-optimizer');
        if (r[i + 1]) await this.load(r[i + 1]); else await this.history(1);
      } catch (e) { this.message.replaceChildren(C.notice(C.errorMessage(e), true)); }
    }
    async perform(fn) {
      if (this.busy) return false;
      this.busy = true; this.root.setAttribute('aria-busy', 'true'); if (this.fieldset) this.fieldset.disabled = true;
      try { this.message.replaceChildren(); await fn(); return true; }
      catch (e) { this.message.replaceChildren(this.C.notice(this.C.errorMessage(e), true)); return false; }
      finally { this.busy = false; this.root.removeAttribute('aria-busy'); if (this.fieldset) this.fieldset.disabled = false; }
    }
    ensure(name) { if (!this.data || this.data.run.name !== name) throw new Error('当前方案已变化，请重新打开后操作。'); }
    async history(page) {
      const C = this.C, seq = ++this.seq; this.formRoot.replaceChildren(); this.content.replaceChildren(C.notice('正在读取方案历史…'));
      try {
        const value = await C.api('rehab.optimization_api.get_runs', { page }); if (seq !== this.seq) return;
        const p = C.panel('排程方案历史', `第 ${page} 页 · 仅显示当前账号有权读取全部医嘱的方案`);
        p.body.append(C.table(['状态', '日期范围', '方式', '生成时间', '查看'], value.runs, row => [states[row.status], `${row.starts_on} 至 ${row.ends_on}`, row.plan_kind === 'Manual adjusted' ? '已人工调整' : '约束求解', row.created_at, C.button('打开方案', () => this.load(row.name))]));
        if (!value.runs.length) p.body.append(C.notice('当前权限范围内没有排程方案。'));
        const nav = C.el('div', 'rc-actions'); if (page > 1) nav.append(C.button('上一页', () => this.history(page - 1))); if (value.has_more) nav.append(C.button('下一页', () => this.history(page + 1))); p.body.append(nav); this.content.replaceChildren(p.root);
      } catch (e) { if (seq === this.seq) this.content.replaceChildren(C.notice(C.errorMessage(e), true)); }
    }
    form() {
      this.seq++; this.data = null; this.pending = null; this.rows = []; const C = this.C; this.content.replaceChildren(); this.formRoot.replaceChildren();
      this.fieldset = C.el('fieldset', 'rc-stack'); const p = C.panel('申请日期与排程目标', `时间使用 ${this.options.timezone}`);
      this.start = C.field('计划开始日期', { type: 'date', value: this.options.today }); this.end = C.field('计划结束日期', { type: 'date', value: frappe.datetime.add_days(this.options.today, 6) });
      this.begin = C.field('每日开始', { type: 'time', value: '08:00' }); this.finish = C.field('每日结束', { type: 'time', value: '18:00' });
      this.grid = C.field('排程步长', { value: '15', options: ['5', '10', '15', '30', '60'].map(value => ({ value, label: value + ' 分钟' })) });
      this.mode = C.field('排程目标', { value:'Earliest', options: [{ value: 'Earliest', label: '优先尽早' }, { value: 'Balanced', label: '尽早并均衡负荷' }] });
      this.seconds = C.field('求解时限（秒）', { type: 'number', value: 10 });
      const bar = C.el('div', 'rc-toolbar'); bar.append(this.start.wrap, this.end.wrap, this.begin.wrap, this.finish.wrap, this.grid.wrap, this.mode.wrap, this.seconds.wrap); p.body.append(bar);
      this.days = Array.from({ length: 7 }, (_, i) => { const f = C.field('允许' + ['星期一', '星期二', '星期三', '星期四', '星期五', '星期六', '星期日'][i], { type: 'checkbox' }); f.input.checked = true; return f; });
      const days = C.el('div', 'rc-actions'); this.days.forEach(f => days.append(f.wrap)); p.body.append(days);
      this.rowRoot = C.el('div', 'rc-stack'); const tools = C.el('div', 'rc-actions'); tools.append(C.button('添加康复医嘱', () => this.addRow()), C.button('生成完整排程预览', () => this.compute(), true));
      this.fieldset.append(p.root, this.rowRoot, tools); this.formRoot.append(this.fieldset); this.addRow();
    }
    multiple(label, values) {
      const C = this.C, field = C.field(label, { options: values }); field.input.multiple = true; field.input.size = Math.min(5, Math.max(2, values.length)); field.input.value = '';
      return { ...field, get: () => [...field.input.selectedOptions].map(o => o.value) };
    }
    addRow() {
      if (this.rows.length >= 30) return;
      const C = this.C, row = { seq: 0 }, p = C.panel('选择康复医嘱', '逐项读取并核对注意事项；候选池留空时使用当前可见的全部符合条件资源。');
      row.root = p.root; row.order = C.linkField('申请康复医嘱', 'Rehab Order'); row.info = C.el('div', 'rc-stack');
      const head = C.el('div', 'rc-toolbar'); head.append(row.order.wrap, C.button('读取医嘱与资源', () => this.readOrder(row), true), C.button('移除此医嘱', () => { if (this.busy) return; row.seq++; this.rows = this.rows.filter(r => r !== row); row.root.remove(); }));
      p.body.append(head, row.info); this.rows.push(row); this.rowRoot.append(p.root);
    }
    async readOrder(row) {
      const C = this.C, name = row.order.get(), seq = ++row.seq; if (!name) return;
      row.info.replaceChildren(C.notice('正在读取医嘱及候选资源…'));
      try {
        const v = await C.api('rehab.optimization_api.get_order_options', { rehab_order: name }); if (seq !== row.seq || row.order.get() !== name || !this.rows.includes(row)) return;
        row.loaded = v; row.info.replaceChildren(C.pairs([['患者', v.order.patient_name || v.order.patient], ['治疗项目', v.order.therapy_type], ['剩余可排次数', v.remaining], ['机构', v.order.company], ['科室', v.order.clinical_department]]), C.notice('医嘱注意事项：' + (v.order.clinical_notes || '—')));
        for (const message of v.warnings) row.info.append(C.notice(message));
        for(const a of v.assignment?.history||[])row.info.append(C.notice(a.action==='Clear'?`永久派工第 ${a.revision} 版已解除。`:`自 ${a.effective_from} 开始的任务须沿用永久派工第 ${a.revision} 版的治疗师及治疗组；自动计算仍核验当前权限和资质。`));
        row.count = C.field('本医嘱请求次数', { type: 'number', value: 1 }); row.duration = C.field('本次治疗时长（分钟）', { type: 'number', value: v.default_duration || '' });
        row.priority = C.field('本批运营优先级', { type: 'number', value: 1 }); row.daily = C.field('本医嘱每日最多次数', { type: 'number', value: 1 }); row.gapDays = C.field('相邻治疗最少间隔日', { type: 'number', value: 0 }); row.gapMinutes = C.field('相邻治疗额外间隔分钟', { type: 'number', value: 0 });
        row.mode = C.field('派工方式', { value:'Individual', options: [{ value: 'Individual', label: '个人自动匹配' }, { value: 'Team', label: '团队自动派工' }] });
        row.team = C.field('候选治疗组', { options: [{ value: '', label: '自动选择符合条件的启用治疗组' }, ...v.teams.map(r => ({ value: r.name, label: r.team_name }))] });
        row.therapist = C.field('候选治疗师', { options: [{ value: '', label: '自动匹配有资质班次的人员' }, ...v.therapists.map(r => ({ value: r.name, label: r.full_name || r.name }))] });
        row.rooms = this.multiple('候选场地池（可多选）', v.resources.filter(r => r.resource_type === 'Room').map(r => ({ value: r.name, label: r.resource_name })));
        row.devices = this.multiple('候选设备池（可多选）', v.resources.filter(r => r.resource_type === 'Equipment').map(r => ({ value: r.name, label: r.resource_name })));
        row.need = C.field('本次需要设备', { type: 'checkbox' });row.need.input.checked=v.prescription?.equipment==='Required'; row.ack = C.field('已核对本医嘱注意事项及频次', { type: 'checkbox' });
        if(v.prescription)row.info.append(C.notice(C.prescriptionText(v.prescription)));
        const controls = C.el('div', 'rc-toolbar'); [row.count, row.duration, row.priority, row.daily, row.gapDays, row.gapMinutes, row.mode, row.team, row.therapist, row.rooms, row.devices].forEach(f => controls.append(f.wrap));
        row.info.append(controls, row.need.wrap, row.ack.wrap); row.team.wrap.hidden = true;
        row.mode.input.addEventListener('change', () => { row.team.wrap.hidden = row.mode.input.value !== 'Team'; if (row.mode.input.value === 'Individual') row.team.input.value = ''; });
      } catch (e) { if (seq === row.seq) row.info.replaceChildren(C.notice(C.errorMessage(e), true)); }
    }
    formValues() {
      if (!this.rows.length || this.rows.some(r => !r.loaded || r.order.get() !== r.loaded.order.name)) throw new Error('医嘱选择已变化或尚未读取，请重新读取全部医嘱后计算。');
      return { policy: { starts_on: this.start.input.value, ends_on: this.end.input.value, daily_start: this.begin.input.value, daily_end: this.finish.input.value, weekdays: this.days.flatMap((f, i) => f.input.checked ? [i] : []), grid: this.grid.input.value, mode: this.mode.input.value, seconds: this.seconds.input.value },
        requests: this.rows.map(r => ({ rehab_order: r.loaded.order.name, count: r.count.input.value, duration: r.duration.input.value, priority: r.priority.input.value, assignment_mode: r.mode.input.value, team: r.team.input.value, therapist: r.therapist.input.value, rooms: r.rooms.get(), equipment: r.devices.get(), need_equipment: r.need.input.checked ? 1 : 0, daily_limit: r.daily.input.value, gap_days: r.gapDays.input.value, gap_minutes: r.gapMinutes.input.value, risk_digest: r.loaded.risk_digest, risk_acknowledged: r.ack.input.checked ? 1 : 0 })) };
    }
    async compute() {
      await this.perform(async () => {
        const body = this.formValues(), key = JSON.stringify(body), seq = ++this.seq;
        if (!this.pending || this.pending.key !== key) this.pending = { key, id: crypto.randomUUID() };
        this.content.replaceChildren(this.C.notice('正在联合计算完整方案…此步骤不创建治疗任务。'));
        const value = await this.C.api('rehab.optimization_api.preview', { requests: body.requests, policy: body.policy, request_id: this.pending.id });
        this.pending = null;
        if (seq !== this.seq || JSON.stringify(this.formValues()) !== key) { this.content.replaceChildren(this.C.notice('输入已变化，本次方案已保留在方案历史中，请重新核对后计算。')); return; }
        this.formRoot.replaceChildren(); this.data = value; this.render();
      });
    }
    async load(name) {
      const seq = ++this.seq; this.formRoot.replaceChildren(); this.content.replaceChildren(this.C.notice('正在读取排程方案…'));
      try { const v = await this.C.api('rehab.optimization_api.get_run', { name }); if (seq !== this.seq) return; this.data = v; this.render(); }
      catch (e) { if (seq === this.seq) this.content.replaceChildren(this.C.notice(this.C.errorMessage(e), true)); }
    }
    render() {
      const C = this.C, v = this.data, d = v.run; this.content.replaceChildren();
      const proof = d.plan_kind === 'Manual adjusted' ? '人工调整方案；原始最优性证明不适用于调整后的安排' : v.solver.status === 'OPTIMAL' ? '已证明本次约束范围内最优' : v.solver.status === 'FEASIBLE' ? '已取得完整可行方案，尚未证明最优' : v.solver.status === 'INFEASIBLE' ? '当前约束下不存在完整可行方案' : '时限内尚未取得完整方案';
      const p = C.panel(`${states[d.status]} · ${d.name}`, proof);
      p.body.append(C.notice(v.basis), C.pairs([['机构', d.company], ['日期', `${d.starts_on} 至 ${d.ends_on}`], ['时区', v.timezone], ['求解用时', `${v.solver.seconds || 0} 秒`], ['最优性差距', v.solver.gap === undefined ? '—' : `${(v.solver.gap * 100).toFixed(2)}%（原始方案）`], ['保存时间', d.applied_at]]));
      for (const row of v.diagnostics) p.body.append(C.notice(`${row.rehab_order}：${row.reason}`, true));
      const table=C.table(['患者 / 项目', '时段', '人员 / 治疗组', '场地 / 设备', '操作'], v.assignments, row => [`${row.patient_name}\n${row.therapy_type}`, `${String(row.starts_at).slice(0,10)}\n${String(row.starts_at).slice(11,16)} 至 ${String(row.ends_at).slice(11,16)}`, `${row.assigned_to_label || C.userName(row.assigned_to)}\n${row.team_label || '未分组'}`, `${row.room_label || row.room}\n${row.equipment_label || '不需要设备'}`, v.can_edit ? C.button('手动调整', () => this.adjust(row)) : '—']);
      table.classList.add('rc-optimizer-assignments');p.body.append(table);
      if (v.can_edit) {
        const ack = C.field('已核对全部医嘱、次数、人员、时段及资源，确认一次性保存', { type: 'checkbox' }), feasible = C.field('接受尚未证明最优的可行方案', { type: 'checkbox' });
        p.body.append(ack.wrap); if (v.solver.status === 'FEASIBLE' && d.plan_kind === 'Optimized') p.body.append(feasible.wrap);
        p.body.append(C.button(`保存全部 ${v.assignments.length} 项治疗排程`, () => this.perform(async () => { this.ensure(d.name); const result = await C.api('rehab.optimization_api.apply_run', { name: d.name, expected_modified: d.modified, risk_acknowledged: ack.input.checked ? 1 : 0, accept_feasible: feasible.input.checked ? 1 : 0 }); this.data = result; this.render(); }), true));
      }
      if (this.options.can_plan && !['Applied', 'Cancelled'].includes(d.status)) p.body.append(C.button('取消此方案', () => this.cancel()));
      if (v.tasks.length) p.body.append(C.notice('本方案已保存，以上保留保存时安排；后续改期、转派和执行以当前治疗任务为准。'), C.button('查看已创建治疗任务', () => frappe.set_route('List', 'Rehab Treatment Task', { name: ['in', v.tasks] })));
      this.content.append(p.root);
      if (v.history.length) { const h = C.panel('人工调整留痕', '保留原始算法结果及每次人工调整原因。'); h.body.append(C.table(['时间', '调整人', '原因', '调整项数'], v.history, row => [row.at, C.userName(row.actor), row.reason, row.changes.length])); this.content.append(h.root); }
    }
    async adjust(row) {
      const C = this.C, d = this.data.run;
      try {
        const options = await C.api('rehab.optimization_api.get_order_options', { rehab_order: row.rehab_order }); this.ensure(d.name);
        const dialog = new frappe.ui.Dialog({ title: '手动调整本次安排', primary_action_label: '保存方案调整' });
        const start = C.field('调整后开始', { type: 'datetime-local', value: local(row.starts_at) }), end = C.field('调整后结束', { type: 'datetime-local', value: local(row.ends_at) });
        const user = C.field('调整后治疗师', { options: options.therapists.map(r => ({ value: r.name, label: r.full_name || r.name })), value: row.assigned_to });
        const team = C.field('调整后治疗组', { options: [{ value: '', label: '不指定治疗组' }, ...options.teams.map(r => ({ value: r.name, label: r.team_name }))], value: row.therapy_team || '' });
        const room = C.field('调整后场地', { options: options.resources.filter(r => r.resource_type === 'Room').map(r => ({ value: r.name, label: r.resource_name })), value: row.room });
        const device = C.field('调整后设备', { options: [{ value: '', label: '不需要设备' }, ...options.resources.filter(r => r.resource_type === 'Equipment').map(r => ({ value: r.name, label: r.resource_name }))], value: row.equipment || '' });
        const reason = C.field('人工调整原因', { type: 'textarea' }), notice = C.el('div'); [start, end, user, team, room, device, reason].forEach(f => dialog.$body.append(f.wrap)); dialog.$body.append(notice);
        dialog.set_primary_action('保存方案调整', () => this.perform(async () => { this.ensure(d.name); this.data = await C.api('rehab.optimization_api.adjust_run', { name: d.name, expected_modified: d.modified, reason: reason.input.value, changes: [{ job: row.job, assigned_to: user.input.value, room: room.input.value, equipment: device.input.value || null, therapy_team: team.input.value || null, starts_at: start.input.value, ends_at: end.input.value }] }); dialog.hide(); this.render(); })); dialog.show();
      } catch (e) { this.message.replaceChildren(C.notice(C.errorMessage(e), true)); }
    }
    cancel() {
      const C = this.C, d = this.data.run, dialog = new frappe.ui.Dialog({ title: '取消排程方案', primary_action_label: '确认取消' }); const reason = C.field('取消方案原因', { type: 'textarea' }); dialog.$body.append(reason.wrap);
      dialog.set_primary_action('确认取消', () => this.perform(async () => { this.ensure(d.name); this.data = await C.api('rehab.optimization_api.cancel_run', { name: d.name, expected_modified: d.modified, reason: reason.input.value }); dialog.hide(); this.render(); })); dialog.show();
    }
  }
  window.RehabOptimizer = RehabOptimizer;
})();

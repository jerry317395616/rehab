/* Aggregate-only live operations screen. No patient detail endpoint is called. */
(() => {
  if (window.RehabResourceBoard) return;
  const statuses = { Scheduled: '已排程', Accepted: '已接单', Completed: '已完成', 'Not Completed': '未完成', Cancelled: '已取消' };
  const number = value => Number(value || 0).toLocaleString('zh-CN', { maximumFractionDigits: 1 });
  const time = value => String(value || '').slice(11, 16);
  class RehabResourceBoard {
    constructor(wrapper) {
      this.C = window.rehab_clinical; this.seq = 0; this.active = false; this.paused = false;
      this.page = frappe.ui.make_app_page({ parent: wrapper, title: '分区资源大屏', single_column: true });
      const C = this.C; this.root = C.el('div', 'rehab-clinical rb-board'); this.page.body.append(this.root);
      const header = C.el('header', 'rb-header'); const titles = C.el('div'); titles.append(C.el('p', 'rb-eyebrow', '康复运营 · 授权范围汇总'), C.el('h2', '', '治疗资源与班次总览'));
      this.clock = C.el('div', 'rb-clock'); header.append(titles, this.clock);
      this.filters = C.el('div', 'rc-toolbar rb-filters'); this.message = C.el('div'); this.body = C.el('div', 'rb-content'); this.foot = C.el('p', 'rb-foot');
      this.root.append(header, this.filters, this.message, this.body, this.foot);
      document.addEventListener('visibilitychange', () => {
        if (document.hidden) clearTimeout(this.timer);
        else if (this.active && !this.paused && frappe.get_route()[0] === 'rehab-resource-board') this.load();
      });
    }
    async show() {
      this.active = true; clearTimeout(this.timer);
      {
        try { this.options = await this.C.api('rehab.display_api.get_options'); this.filters.replaceChildren(); this.controls(); }
        catch (e) { this.body.replaceChildren(); this.message.replaceChildren(this.C.notice(this.C.errorMessage(e), true)); return; }
      }
      await this.load();
    }
    hide() { this.active = false; clearTimeout(this.timer); this.seq++; }
    controls() {
      const C = this.C, o = this.options;
      if (o.display_only) {
        this.scope = C.field('展示授权', { options: [{ value: '', label: '请选择展示授权' }, ...o.scopes.map(r => ({ value: r.name, label: r.label }))] });
        if (o.scopes.length === 1) this.scope.input.value = o.scopes[0].name;
        this.filters.append(this.scope.wrap); this.scope.input.addEventListener('change', () => { this.areas(); this.load(); });
      } else {
        this.company = C.field('机构', { options: [{ value: '', label: '请选择机构' }, ...o.companies.map(r => ({ value: r.name, label: r.name }))], value: o.default_company || (o.companies.length === 1 ? o.companies[0].name : '') });
        this.filters.append(this.company.wrap); this.company.input.addEventListener('change', () => { this.areas(); this.load(); });
      }
      this.area = C.field('展示区域', { options: [{ value: '', label: '全部授权区域' }] });
      this.date = C.field('运营日期', { type: 'date', value: o.today }); this.date.input.disabled = o.display_only;
      this.area.input.addEventListener('change', () => this.load()); this.date.input.addEventListener('change', () => this.load());
      this.pause = C.button('暂停自动刷新', () => { this.paused = !this.paused; this.pause.textContent = this.paused ? '恢复自动刷新' : '暂停自动刷新'; if (this.paused) { clearTimeout(this.timer); this.clock.textContent += ' · 已暂停'; } else this.load(); });
      this.filters.append(this.area.wrap, this.date.wrap, C.button('立即刷新', () => this.load(), true), this.pause, C.button('全屏展示', () => this.fullscreen()));
      if (!o.display_only) this.filters.append(C.button('查看治疗排程', () => frappe.set_route('rehab-schedule')));
      if (o.can_configure) for (const [label, dt] of [['区域配置', 'Rehab Treatment Area'], ['治疗组配置', 'Rehab Therapy Team'], ['专用大屏授权', 'Rehab Display Scope']]) this.filters.append(C.button(label, () => frappe.set_route('List', dt)));
      this.areas();
    }
    areas() {
      const rows = this.options.display_only ? (this.options.scopes.find(r => r.name === this.scope.input.value)?.areas || []) : this.options.areas.filter(r => r.company === this.company.input.value).map(r => ({ name: r.name, label: r.display_label }));
      this.area.input.replaceChildren(); for (const row of [{ name: '', label: '全部授权区域' }, ...rows]) { const option = this.C.el('option', '', row.label); option.value = row.name; this.area.input.append(option); }
    }
    args() { return { ...(this.options.display_only ? { scope: this.scope.input.value } : { company: this.company.input.value, date: this.date.input.value }), area: this.area.input.value }; }
    async load() {
      clearTimeout(this.timer); if (!this.active || document.hidden || frappe.get_route()[0] !== 'rehab-resource-board') return;
      const args = this.args(), C = this.C;
      if (!args.scope && !args.company) { this.body.replaceChildren(); this.message.replaceChildren(C.notice(this.options.display_only ? '当前账号尚无可用展示授权，请管理者配置专用账号及区域授权。' : '请选择机构以读取运营汇总。')); return; }
      const seq = ++this.seq;
      try {
        const data = await C.api('rehab.display_api.get_board', args);
        if (seq !== this.seq || !this.active) return;
        this.data = data; this.date.input.value = data.date; this.message.replaceChildren(); this.render(data);
        this.clock.textContent = `${data.date} · ${data.timezone} · 更新 ${String(data.generated_at).slice(11, 19)}${this.paused ? ' · 已暂停' : ' · 每 5 秒刷新'}`;
        if (!this.paused) this.timer = setTimeout(() => this.load(), data.refresh_seconds * 1000);
      } catch (e) {
        if (seq !== this.seq) return;
        this.body.replaceChildren(); this.message.replaceChildren(C.notice(C.errorMessage(e), true));
        this.clock.textContent = '未取得当前授权数据，请核对连接或展示授权。';
        if (!this.paused && Number(e?.status || e?.responseJSON?.http_status_code || 0) !== 403) this.timer = setTimeout(() => this.load(), 15000);
      }
    }
    metric(label, value, accent = '') { const C = this.C, node = C.el('div', `rb-metric ${accent}`); node.append(C.el('span', '', label), C.el('strong', '', number(value))); return node; }
    progress(row) {
      const C = this.C, root = C.el('div', 'rb-progress'); const bar = C.el('progress'); bar.max = 100; bar.value = row.completion_percent; bar.setAttribute('aria-label', `${row.label || '任务'}完成 ${row.completed} / ${row.planned}`);
      root.append(bar, C.el('span', '', `已完成 ${row.completed} / ${row.planned} · 取消 ${row.counts.Cancelled}`)); return root;
    }
    paged(rows, size, label) {
      const pages = Math.max(1, Math.ceil(rows.length / size)), page = pages > 1 ? Math.floor(Date.now() / 15000) % pages : 0;
      return { rows: rows.slice(page * size, (page + 1) * size), note: `${label}共 ${rows.length} 项${pages > 1 ? ` · 第 ${page + 1} / ${pages} 页，每 15 秒轮播` : ''}` };
    }
    render(v) {
      const C = this.C; this.body.replaceChildren();
      const stats = C.el('div', 'rb-metrics');
      for (const [key, label] of Object.entries(statuses)) stats.append(this.metric(label, v.summary.counts[key], key === 'Completed' ? 'rb-good' : key === 'Not Completed' ? 'rb-caution' : ''));
      this.body.append(stats);
      const areaPanel = C.panel('区域任务进度', '完成进度按未取消的已排任务计算；未完成与取消单独保留。'), areaGrid = C.el('div', 'rb-area-grid');
      for (const row of v.areas) { const item = C.el('article', 'rb-area-card'); item.append(C.el('h4', '', row.label), this.progress(row), C.el('p', 'rc-muted', `待接单 ${row.counts.Scheduled} · 已接单 ${row.counts.Accepted} · 未完成 ${row.counts['Not Completed']}`)); areaGrid.append(item); }
      if (!v.areas.length) areaGrid.append(C.notice('尚无已配置的授权区域。'));
      areaPanel.body.append(areaGrid); this.body.append(areaPanel.root);
      if (v.teams.length) {
        const team = C.panel('治疗组进度', '使用已配置的大屏治疗组代号，不显示患者或项目明细。');
        const grid = C.el('div', 'rb-area-grid'); for (const row of v.teams) { const node = C.el('article', 'rb-area-card'); node.append(C.el('h4', '', row.label), this.progress(row)); grid.append(node); } team.body.append(grid); this.body.append(team.root);
      }
      const people = this.paged(v.personnel, 8, '人员'), staff = C.panel('人员负荷与多班次', people.note), grid = C.el('div', 'rb-person-grid');
      for (const row of people.rows) {
        const card = C.el('article', 'rb-person-card'); card.append(C.el('h4', '', row.label));
        const value = row.load_percent === null ? '未记录班次容量' : `${number(row.load_percent)}%`;
        card.append(C.el('strong', row.load_percent >= 90 ? 'rb-high' : 'rb-load', value), C.el('p', '', `本区有效排程 ${number(row.booked_minutes)} 分钟 / 班次 ${number(row.capacity_minutes)} 分钟`));
        const bar = C.el('progress'); bar.max = 100; bar.value = Math.min(100, row.load_percent || 0); bar.setAttribute('aria-label', row.label + '本区计划负荷'); card.append(bar);
        card.append(C.el('p', 'rc-muted', row.shifts.length ? row.shifts.map(s => `${time(s.start)}–${time(s.end)}`).join(' · ') : '当前日期没有可见班次'), this.progress(row)); grid.append(card);
      }
      if (!people.rows.length) grid.append(C.notice('当前区域没有可见任务或班次人员。')); staff.body.append(grid); this.body.append(staff.root);
      const devices = this.paged(v.equipment, 12, '设备'), equipment = C.panel('设备状态与计划使用', devices.note), cards = C.el('div', 'rb-device-grid');
      for (const row of devices.rows) {
        const card = C.el('article', `rb-device-card ${row.available ? 'rb-device-ready' : 'rb-device-blocked'}`);
        card.append(C.el('h4', '', row.label), C.el('strong', '', row.available ? '未发现登记的停用事项' : '当前不可用'), C.el('p', '', `有效排程 ${number(row.booked_minutes)} 分钟 · 完成 ${row.completed} / ${row.planned}`));
        if (row.reasons?.length) card.append(C.el('p', 'rb-reason', row.reasons.join('；'))); cards.append(card);
      }
      if (!devices.rows.length) cards.append(C.notice('当前区域没有配置设备。')); equipment.body.append(cards); this.body.append(equipment.root);
      const room = this.paged(v.rooms, 12, '场地'), rooms = C.panel('场地使用查询', room.note);
      rooms.body.append(C.table(['场地代号', '有效排程分钟', '已完成 / 已排', '状态'], room.rows, r => [r.label, number(r.booked_minutes), `${r.completed} / ${r.planned}`, r.available ? '启用' : '停用'])); this.body.append(rooms.root);
      this.foot.textContent = v.basis;
    }
    async fullscreen() {
      try { if (document.fullscreenElement === this.root) await document.exitFullscreen(); else await this.root.requestFullscreen(); }
      catch (_) { this.message.replaceChildren(this.C.notice('浏览器未能进入全屏，可使用浏览器全屏模式。')); }
    }
  }
  window.RehabResourceBoard = RehabResourceBoard;
})();

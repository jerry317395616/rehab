/* Hospital-maintained insurance configuration. Literal DOM, no policy defaults. */
(() => {
  if (window.RehabInsurance) return;
  const C = window.rehab_clinical, { el, field, button, panel, pairs, table, notice, errorMessage } = C;
  const names = {
    Draft: '草稿', 'Pending Review': '待独立审核', Published: '已发布配置', Verified: '院方已核验', Rejected: '已拒绝', Withdrawn: '已停止使用',
    Order: '开立', Schedule: '排程', Execution: '执行', Billing: '计费', Block: '阻断', Warn: '提示',
    Outpatient: '门诊', Inpatient: '住院', Bedside: '床旁', Session: '每次服务', Minute: '每分钟', InvoiceQuantity: '每单位原生计费数量',
    qualification: '岗位资质', department: '允许科室', max_units: '周期数量上限', max_amount: '周期金额上限', min_gap: '最少服务间隔', combination: '禁止项目组合',
    CalendarDay: '自然日', CalendarWeek: '自然周', CalendarMonth: '自然月', RollingDays: '过去 N×24 小时', Service: '实际服务时间', Posting: '原生过账时间',
    requester: '开立人', reviewer: '临床审核人', therapist: '治疗执行人', All: '具备全部资质', Any: '具备任一资质',
    AllTogether: '同时包含全部所选项目', AnyPair: '包含任意两个所选项目',
    'Policy drafted': '建立目录草稿', 'Credential drafted': '登记资质草稿', 'Draft updated': '修改草稿', 'Review requested': '提交独立审核',
    'Review approve': '审核通过', 'Review reject': '审核拒绝',
    order_total: '医嘱计划总次数上限', max_days: '周期内不同治疗日期上限', RollingCalendarDays: '本日及此前 N−1 个自然日',
    GrossDebits: '正向计费累计（退费不冲减）', NetCharges: '净计费累计（原退费冲减）', NotApplicable: '纯治疗计量，不涉及财务',
    LineNetAmount: '原明细未税净额', InsuranceAmount: '原明细医保承担金额', StartToStart: '开始至开始', EndToStart: '结束至下次开始',
    PerformedServices: '治疗发生（退费不撤销治疗）', GrossBilled: '正向计费发生', NetBilled: '逐治疗发生的净计费数量大于零',
  };
  const label = x => names[x] || x || '—', id = () => crypto.randomUUID().replaceAll('-', '');
  const choices = xs => [{ value: '', label: '请选择' }, ...xs.map(x => ({ value: x, label: label(x) }))];
  const lines = x => x.split('\n').map(v => v.trim()).filter(Boolean);
  const numeric = f => f.input.value === '' ? null : Number(f.input.value);
  const bool = f => f.input.value === '' ? null : f.input.value === 'yes';
  const check = (title, yes) => {
    const f = field(title, { type: 'checkbox' }); f.wrap.classList.add('rc-report-choice'); f.input.checked = yes === true; return f;
  };
  const api = async (method, args = {}) => {
    const response = await fetch('/api/method/rehab.insurance_api.' + method, {
      method: 'POST', credentials: 'same-origin', cache: 'no-store',
      headers: { 'Content-Type': 'application/json', 'X-Frappe-CSRF-Token': frappe.csrf_token }, body: JSON.stringify(args),
    });
    const data = await response.json(); C.registerUserNames(data._rehab_user_names);
    if (!response.ok || data.exc_type || data.message === undefined) throw data;
    return data.message;
  };
  class RehabInsurance {
    constructor(wrapper) {
      this.page = frappe.ui.make_app_page({ parent: wrapper, title: '医保目录与资质核验', single_column: true });
      this.root = el('div', 'rehab-clinical rc-insurance'); this.page.main.append(this.root); this.seq = 0; this.p = 1;
    }
    hide() { this.active = false; this.seq++; }
    current(seq) { return this.active && seq === this.seq && frappe.get_route()[0] === 'rehab-insurance'; }
    go(...parts) {
      this.p = 1; const route = ['rehab-insurance', ...parts];
      if (JSON.stringify(route) === JSON.stringify(frappe.get_route())) this.show(); else frappe.set_route(...route);
    }
    async perform(fn) {
      if (this.busy) return; this.busy = true;
      try { await fn(); } catch (e) { if (this.active) this.message.replaceChildren(notice(errorMessage(e), true)); }
      finally { this.busy = false; if (this.reload) { this.reload = false; this.show(); } }
    }
    async show() {
      if (this.busy) { this.reload = true; return; }
      this.active = true; const seq = ++this.seq; this.message = el('div'); this.body = el('div'); this.root.replaceChildren(this.message, this.body);
      try {
        const options = await api('get_options'); if (!this.current(seq)) return; this.options = options;
        const bar = el('div', 'rc-actions');
        this.companyPicker = this.picker('配置机构', 'Company', this.company || '', null, value => { this.company = value; });
        bar.append(this.companyPicker.wrap, button('目录版本', () => this.go()));
        if (this.options.can_read_credentials) bar.append(button('资质核验档案', () => this.go('credentials')));
        if (this.options.can_create) bar.append(button('新建目录版本', () => this.go('new-policy')), button('登记资质核验', () => this.go('new-credential')));
        this.root.prepend(bar, notice('目录及规则按机构和支付方独立审核。院方发布配置不等于医保联网审批通过。'));
        const [, view, name] = frappe.get_route();
        if (view === 'new-policy' || view === 'new-credential') {
          if (!this.options.can_create) throw Error('当前岗位不能建立配置草稿。'); this.editor(view === 'new-policy' ? 'policy' : 'credential');
        } else if (view === 'policy' || view === 'credential') await this.detail(view, name, seq);
        else await this.list(view === 'credentials' ? 'credential' : 'policy', seq);
      } catch (e) { if (this.current(seq)) this.message.replaceChildren(notice(errorMessage(e), true)); }
    }
    picker(title, kind, initial = '', extra = null, onChange = null) {
      const wrap = el('div', 'rc-source-picker'), f = field(title, { value: initial }), results = el('div'); let page = 1, token = 0;
      const changed = () => { token++; results.replaceChildren(); if (onChange) onChange(f.input.value.trim()); };
      f.input.addEventListener('input', changed);
      const search = async () => {
        const seq = this.seq, ticket = ++token;
        try {
          const data = await api('search_source', { kind, search: f.input.value.trim(), page_number: page, ...(extra ? extra() : {}) });
          if (!this.current(seq) || ticket !== token || !wrap.isConnected) return;
          results.replaceChildren();
          for (const row of data.sources) results.append(button(row.name, () => { f.input.value = row.name; changed(); }));
          if (!data.sources.length) results.append(el('p', 'rc-muted', '当前权限范围内没有匹配来源。'));
          if (page > 1) results.append(button('上一组来源', () => { page--; search(); }));
          if (data.has_more) results.append(button('下一组来源', () => { page++; search(); }));
        } catch (e) { if (this.current(seq) && ticket === token && wrap.isConnected) results.replaceChildren(notice(errorMessage(e), true)); }
      };
      wrap.append(f.wrap, button('查找' + title, () => { page = 1; search(); }), results);
      return { wrap, get: () => f.input.value.trim(), set: v => { f.input.value = v || ''; changed(); } };
    }
    async list(kind, seq) {
      const box = panel(kind === 'policy' ? '院方目录及规则版本' : '院方资质核验档案', '选择机构后查询。目录发布、资质核验均须由另一名具有来源资料权限的人员审核。');
      box.body.append(button('查询本机构', () => { this.company = this.companyPicker.get(); this.p = 1; this.show(); })); this.body.replaceChildren(box.root);
      if (!this.company) { box.body.append(notice('请先查找并选择配置机构。')); return; }
      const data = await api(kind === 'policy' ? 'get_policies' : 'get_credentials', { company: this.company, page_number: this.p });
      if (!this.current(seq)) return;
      const rows = kind === 'policy' ? data.policies : data.credentials;
      box.body.append(table(kind === 'policy' ? ['版本名称', '支付方', '统筹地区', '版本', '状态', '操作'] : ['医务人员', '资质类型', '有效至', '状态', '操作'], rows, r => {
        const actions = el('div', 'rc-actions'); actions.append(button(kind === 'policy' ? '核对版本' : '核对档案', () => this.go(kind, r.name)));
        if (this.options.can_create && kind === 'policy') actions.append(button('用本系列建立二版替代规则', () => this.editor('policy', { document: r, content: { schema: 'rehab-insurance-policy-v2', company: r.company, payor: r.payor, jurisdiction: r.jurisdiction, title: '', source_reference: '', valid_from: '', valid_to: '', review_due_on: '', catalog: [], rules: [], excluded_items: [] } }, true)));
        if (this.options.can_create && ['Pending Review', 'Published', 'Verified'].includes(r.status)) actions.append(button('停止后续使用', () => {
          const reason = field('停止本记录的实际依据', { type: 'textarea' }), area = el('div');
          area.append(reason.wrap, button('确认停止本记录后续使用', () => this.perform(async () => { await api('withdraw_' + kind, { name: r.name, expected_modified: r.modified, reason: reason.input.value }); this.show(); })), button('取消停止操作', () => area.remove())); actions.append(area);
        }));
        return kind === 'policy' ? [r.title, r.payor, r.jurisdiction, r.version, label(r.status), actions] : [r.practitioner, r.qualification_code, r.valid_to, label(r.status), actions];
      }));
      if (!rows.length) box.body.append(notice('当前机构和来源权限范围内没有记录。'));
      if (this.p > 1) box.body.append(button('上一页档案', () => { this.p--; this.show(); }));
      if (data.has_more) box.body.append(button('下一页档案', () => { this.p++; this.show(); }));
    }
    async detail(kind, name, seq) {
      const data = await api('get_' + kind, { name }); if (!this.current(seq)) return;
      const d = data.document, c = data.content, box = panel((c.title || c.practitioner) + ' · ' + label(d.status), d.name);
      this.company = d.company; this.companyPicker.set(d.company);
      box.body.append(pairs([['机构', d.company], ['有效起止', c.valid_from + ' — ' + c.valid_to], ['原生来源与原摘要', data.source_current ? '一致' : '已变化，不能按原摘要批准'],
        ['登记人', C.userName(d.created_by)], ['最近修改人', C.userName(d.last_edited_by)], ['指定审核人', C.userName(d.reviewer)], ['审核时间', d.reviewed_at], ['审核依据', d.review_note], ['停止依据', d.withdraw_reason]]));
      if (kind === 'policy') {
        box.body.append(pairs([['支付方', c.payor], ['统筹地区', c.jurisdiction], ['实际政策依据及版本', c.source_reference], ['院方复核日期', c.review_due_on], ['系列版本', d.version]]),
          pairs([['规则结构', c.schema === 'rehab-insurance-policy-v2' ? '二版：明确治疗与计费口径' : '一版：保留原审核语义'], ['经审核的非康复费用排除物料', c.excluded_items?.join('、') || '无']]),
          table(['目录标识', '原生治疗', '收费物料', '标准编码系统 / 编码', '计量方式', '原计费单位', '适用场景'], c.catalog, r => [r.key, r.therapy_type, r.item_code, r.code_system + ' / ' + r.code_value, label(r.unit_basis) + ' × ' + r.units_per_basis + ' ' + r.unit, r.source_uom || '旧版未定义', r.care_settings.map(label).join('、')]));
        for (const rule of c.rules) {
          const section = el('section', 'rc-record'); section.append(el('h4', '', rule.title), pairs([['规则', rule.key + ' · ' + label(rule.kind)], ['目录项', rule.entries.join('、')], ['环节', rule.stages.map(label).join('、')], ['处理', label(rule.severity)], ...this.rulePairs(rule)])); box.body.append(section);
        }
      } else box.body.append(pairs([['医务人员', c.practitioner], ['院方资质类型', c.qualification_code], ['实际核验档案依据', c.verification_reference]]));
      if (data.can_edit) box.body.append(button('修改草稿', () => this.editor(kind, data)));
      if (this.options.can_create && kind === 'policy') box.body.append(button('复制为新版本草稿', () => this.editor(kind, data, true)));
      if (data.can_submit) {
        const reviewer = field('指定独立审核人账号'), ack = check('已实际核对本版全部来源及依据', false);
        box.body.append(reviewer.wrap, ack.wrap, button('提交指定人员审核', () => this.perform(async () => {
          await api('submit_' + kind, { name: d.name, expected_modified: d.modified, reviewer: reviewer.input.value, confirmed: ack.input.checked }); this.go(kind, d.name);
        }), true));
      }
      if (data.can_review) {
        const reason = field('本次实际审核依据', { type: 'textarea' }), ack = check('我已独立核对原始政策或实际资质档案', false);
        const run = decision => this.perform(async () => { await api('review_' + kind, { name: d.name, expected_modified: d.modified, decision, reason: reason.input.value, confirmed: ack.input.checked }); this.go(kind, d.name); });
        box.body.append(reason.wrap, ack.wrap, button('审核通过并冻结', () => run('approve'), true), button('拒绝本次审核', () => run('reject')));
      }
      if (data.can_withdraw) {
        const reason = field('停止后续使用的实际依据', { type: 'textarea' });
        box.body.append(reason.wrap, button('停止后续使用', () => this.perform(async () => { await api('withdraw_' + kind, { name: d.name, expected_modified: d.modified, reason: reason.input.value }); this.go(kind, d.name); })));
      }
      const history = el('div'); let page = 1;
      const load = () => this.perform(async () => {
        const data = await api('get_' + kind + '_history', { name: d.name, page_number: page }); if (!this.current(seq)) return;
        history.replaceChildren(table(['时间', '操作人', '事件', '原始说明'], data.events, r => [r.event_time, C.userName(r.actor), label(r.action), r.detail]));
        if (page > 1) history.append(button('更近的事件', () => { page--; load(); }));
        if (data.has_more) history.append(button('更早的事件', () => { page++; load(); }));
      });
      box.body.append(button('查询操作历史', load), history); this.body.replaceChildren(box.root);
    }
    rulePairs(rule) {
      const p = rule.params, rows = [];
      if (p.roles) rows.push(['核验岗位', p.roles.map(label).join('、')], ['资质类型', p.codes.join('、')], ['匹配方式', label(p.match)]);
      if (p.departments) rows.push(['允许科室', p.departments.join('、')]);
      if (p.period) rows.push(['统计周期', label(p.period)], ['时间依据', label(p.time_basis)]);
      if (p.week_starts_on !== undefined) rows.push(['自然周起点', '星期' + '一二三四五六日'[p.week_starts_on]]);
      if (p.days !== undefined) rows.push(['滚动天数', p.days]);
      if (p.maximum !== undefined) rows.push(['上限', p.maximum + (p.currency ? ' ' + p.currency : '')]);
      if (p.minutes !== undefined) rows.push(['最少间隔分钟', p.minutes]);
      if (p.include_planned !== undefined) rows.push(['其他计划参与统计', p.include_planned ? '计入' : '不计入']);
      for (const [k, title] of [['financial_basis','计费冲减口径'],['amount_basis','金额口径'],['gap_basis','间隔口径'],['presence_basis','组合发生口径']]) if (p[k]) rows.push([title, label(p[k])]);
      if (p.mode) rows.push(['禁止组合条件', label(p.mode)]); return rows;
    }
    editor(kind, data = null, copy = false) {
      ++this.seq;
      const c = data ? structuredClone(data.content) : { schema: 'rehab-insurance-' + (kind === 'policy' ? 'policy-v2' : 'credential-v1'), company: this.companyPicker.get(), valid_from: '', valid_to: '' };
      const v2 = c.schema === 'rehab-insurance-policy-v2';
      const box = panel(copy ? '建立替代目录新版本' : kind === 'policy' ? '编辑目录及规则草稿' : '登记实际资质核验草稿', '请按实际政策或档案填写。保存草稿不改变患者、医嘱、治疗或费用。'), f = {}, sources = {};
      const put = (key, title, config = {}) => { f[key] = field(title, { value: c[key] || '', ...config }); box.body.append(f[key].wrap); return f[key]; };
      const source = (key, title, dt) => { sources[key] = this.picker(title, dt, c[key] || ''); box.body.append(sources[key].wrap); };
      source('company', '本版机构', 'Company');
      if (kind === 'policy') {
        source('payor', '原生支付方', 'Insurance Payor'); put('title', '本版名称'); put('jurisdiction', '实际医保统筹地区'); put('source_reference', '实际政策文件、版本及核验依据', { type: 'textarea' });
      } else { source('practitioner', '原生医务人员', 'Healthcare Practitioner'); put('qualification_code', '院方资质类型'); put('verification_reference', '实际核验档案依据', { type: 'textarea' }); }
      put('valid_from', '服务或资质有效起始日', { type: 'date' }); put('valid_to', '服务或资质有效截止日', { type: 'date' });
      let catalog = null, rules = null;
      if (kind === 'policy') {
        put('review_due_on', '院方政策复核截止日', { type: 'date' });
        if (v2) put('excluded_items', '经独立审核的非康复费用物料编号（每行一项，可留空）', { type: 'textarea', value: (c.excluded_items || []).join('\n') });
        box.body.append(notice(v2 ? '二版须明确各项统计口径。非康复排除仅用于没有治疗或医嘱引用的历史费用，不能排除仍关联原生治疗的物料。' : '保留一版原审核语义。需要新口径时，请从版本列表建立二版替代规则并重新独立审核。'));
        catalog = this.catalogEditor(box.body, c.catalog || [], v2);
        this.catalogImporter(box.body, c.schema, sources, catalog);
        rules = this.rulesEditor(box.body, c.rules || [], v2);
      }
      if (data) {
        for (const key of kind === 'policy' ? ['company', 'payor'] : ['company', 'practitioner']) {
          sources[key].wrap.querySelector('input').readOnly = true; sources[key].wrap.querySelector('button').disabled = true;
        }
        f[kind === 'policy' ? 'jurisdiction' : 'qualification_code'].input.readOnly = true;
      }
      const request = id(); box.body.append(button('保存本版草稿', () => this.perform(async () => {
        const content = { ...c, ...Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.input.value])), ...Object.fromEntries(Object.entries(sources).map(([k, v]) => [k, v.get()])) };
        if (kind === 'policy') { content.catalog = catalog(); content.rules = rules(); if (v2) content.excluded_items = lines(f.excluded_items.input.value); }
        const updating = data && !copy, args = updating ? { name: data.document.name, expected_modified: data.document.modified, content } : { content, request_id: request, ...(copy ? { previous_policy: data.document.name } : {}) };
        const response = await api((updating ? 'update_' : 'create_') + kind, args); this.company = content.company; this.go(kind, response.document.name);
      }), true), button('返回档案列表', () => this.go(kind === 'policy' ? '' : 'credentials'))); this.body.replaceChildren(box.root);
    }
    catalogEditor(parent, initial, v2 = false) {
      const block = panel('本版治疗与标准编码映射', '目录标识用于本版规则引用；计量方式、单位换算及适用场景均须明确选择。'), list = el('div'), rows = [];
      const add = (v = {}) => {
        const wrap = el('section', 'rc-record'), f = {}, p = {}, r = { wrap, f, p };
        const put = (key, title, config = {}) => { f[key] = field(title, { value: v[key] || '', ...config }); wrap.append(f[key].wrap); };
        put('key', '目录标识', { value: v.key || 'c_' + id() });
        for (const [key, title, dt] of [['therapy_type', '原生治疗项目', 'Therapy Type'], ['item_code', '原生收费物料', 'Item'], ['code_system', '标准编码系统', 'Code System']]) { p[key] = this.picker(title, dt, v[key] || '', null, key === 'code_system' ? () => p.code_value?.set('') : null); wrap.append(p[key].wrap); }
        p.code_value = this.picker('标准编码', 'Code Value', v.code_value || '', () => ({ code_system: p.code_system.get() })); wrap.append(p.code_value.wrap);
        if (v2) { p.source_uom = this.picker('明确的原生计费单位', 'UOM', v.source_uom || ''); wrap.append(p.source_uom.wrap); }
        put('unit', '医保计量单位'); put('unit_basis', '计量依据', { options: choices(['Session', 'Minute', 'InvoiceQuantity']) }); put('units_per_basis', '每单位依据换算医保数量', { placeholder: '按实际政策明确填写十进制值' });
        r.settings = ['Outpatient', 'Inpatient', 'Bedside'].map(x => { const f = check('目录适用：' + label(x), v.care_settings?.includes(x)); wrap.append(f.wrap); return [x, f]; });
        wrap.append(button('移除这项目录', () => { rows.splice(rows.indexOf(r), 1); wrap.remove(); })); rows.push(r); list.append(wrap);
      };
      initial.forEach(add); block.body.append(list, button('增加目录项目', () => add())); parent.append(block.root);
      const read = () => rows.map(r => ({ ...Object.fromEntries(Object.entries(r.f).map(([k, v]) => [k, v.input.value])), ...Object.fromEntries(Object.entries(r.p).map(([k, v]) => [k, v.get()])), care_settings: r.settings.filter(([, f]) => f.input.checked).map(([x]) => x) }));
      read.append = values => values.forEach(add); return read;
    }
    catalogImporter(parent, schema, sources, catalog) {
      const box = panel('批量导入目录映射', '下载本版CSV模板，填写实际系统记录编号。计量依据填写每次服务、每分钟或每单位原生计费数量；适用场景填写门诊、住院或床旁，多项用英文分号分隔。最多1000项、512000字节。');
      const csv = field('目录CSV内容', { type: 'textarea' }), file = field('选择UTF-8目录CSV文件', { type: 'file' }), result = el('div');
      file.input.accept = '.csv,text/csv'; let ticket = 0, preview = null, page = 1;
      const seq = this.seq, scope = () => ({ company: sources.company.get(), payor: sources.payor.get(), schema });
      const stamp = () => JSON.stringify({ ...scope(), content: csv.input.value, existing_catalog: catalog() });
      const apply = button('将已核对目录追加到草稿', () => {
        if (!preview || preview.stamp !== stamp()) { invalidate(); result.replaceChildren(notice('文件、机构、支付方或草稿目录已变化，请重新预检。', true)); return; }
        const rows = preview.data.catalog; catalog.append(rows); csv.input.value = ''; file.input.value = ''; invalidate();
        result.replaceChildren(notice('已将' + rows.length + '项追加到当前页面草稿。请核对规则和实际政策依据，再保存并提交独立审核。'));
      });
      apply.disabled = true;
      const invalidate = () => { ticket++; preview = null; apply.disabled = true; result.replaceChildren(); };
      csv.input.addEventListener('input', invalidate);
      file.input.addEventListener('change', async () => {
        invalidate(); const chosen = file.input.files?.[0], request = ticket;
        try {
          if (!chosen) return;
          if (chosen.size > 512000) throw Error('目录文件不得超过512000字节。');
          const value = new TextDecoder('utf-8', { fatal: true }).decode(await chosen.arrayBuffer());
          if (!this.current(seq) || request !== ticket || !box.root.isConnected) return;
          csv.input.value = value;
        } catch (e) { if (this.current(seq) && request === ticket) result.replaceChildren(notice('无法读取文件：' + errorMessage(e), true)); }
      });
      const draw = () => {
        if (!preview) return;
        const data = preview.data; result.replaceChildren(notice('已核对' + data.count + '项；追加后共' + data.combined_count + '项。' + data.notice),
          table(['目录标识', '治疗项目', '收费物料', '标准编码系统 / 记录', '计量', '原生计费单位', '适用场景'], data.catalog.slice((page - 1) * 20, page * 20), r => [r.key, r.therapy_type, r.item_code, r.code_system + ' / ' + r.code_value, label(r.unit_basis) + ' × ' + r.units_per_basis + ' ' + r.unit, r.source_uom || '一版未定义', r.care_settings.map(label).join('、')]));
        result.append(el('p', 'rc-muted', '第' + page + '/' + Math.ceil(data.count / 20) + '页，共' + data.count + '项，全部已预检。'));
        if (page > 1) result.append(button('上一页导入目录', () => { page--; draw(); }));
        if (page * 20 < data.count) result.append(button('下一页导入目录', () => { page++; draw(); }));
      };
      box.body.append(button('下载本版空白CSV模板', () => this.perform(async () => {
        const data = await api('get_catalog_import_template', { schema }); if (!this.current(seq)) return;
        const url = URL.createObjectURL(new Blob(['\ufeff' + data.csv], { type: 'text/csv;charset=utf-8' })), link = el('a');
        link.href = url; link.download = '康复医保目录映射模板.csv'; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
      })), file.wrap, csv.wrap, button('预检目录及原生来源', () => this.perform(async () => {
        invalidate(); const request = ticket, fingerprint = stamp();
        const data = await api('preview_catalog_import', { ...scope(), content: csv.input.value, existing_catalog: catalog() });
        if (!this.current(seq) || request !== ticket || !box.root.isConnected) return;
        if (fingerprint !== stamp()) { result.replaceChildren(notice('预检期间草稿目录或适用范围已变化，请重新预检。', true)); return; }
        preview = { data, stamp: fingerprint }; page = 1; apply.disabled = false; draw();
      })), result, apply);
      parent.append(box.root);
    }
    rulesEditor(parent, initial, v2 = false) {
      const block = panel('本版校验规则', '每行填写一个目录标识、资质类型或科室编号。全部阈值和周期按实际依据配置，本次拟提交服务始终参与核验。'), list = el('div'), rows = [];
      const add = (v = {}) => {
        const wrap = el('section', 'rc-record'), f = {}, r = { wrap, f }, params = el('div');
        const put = (key, title, config = {}) => { f[key] = field(title, { value: v[key] || '', ...config }); wrap.append(f[key].wrap); };
        put('key', '规则标识', { value: v.key || 'r_' + id() }); put('title', '规则名称'); put('kind', '条件类型', { options: choices(['qualification', 'department', 'max_units', 'max_amount', 'min_gap', 'combination', ...(v2 ? ['order_total', 'max_days'] : [])]) });
        put('entries', '本规则目录标识（每行一项）', { type: 'textarea', value: (v.entries || []).join('\n') }); put('severity', '处理级别', { options: choices(['Block', 'Warn']) });
        r.stages = ['Order', 'Schedule', 'Execution', 'Billing'].map(x => { const f = check('本规则环节：' + label(x), v.stages?.includes(x)); wrap.append(f.wrap); return [x, f]; });
        const draw = p => {
          params.replaceChildren(); const f = {}, kind = r.f.kind.input.value;
          const put = (key, title, config = {}) => { f[key] = field(title, { value: p[key] ?? '', ...config }); params.append(f[key].wrap); };
          const yesno = () => put('include_planned', '其他有效计划是否计入', { options: [{ value: '', label: '请明确选择' }, { value: 'yes', label: '计入' }, { value: 'no', label: '不计入' }], value: p.include_planned === true ? 'yes' : p.include_planned === false ? 'no' : '' });
          let roles = [];
          if (kind === 'qualification') {
            roles = ['requester', 'reviewer', 'therapist'].map(x => { const f = check('核验岗位：' + label(x), p.roles?.includes(x)); params.append(f.wrap); return [x, f]; });
            put('codes', '资质类型（每行一项）', { type: 'textarea', value: (p.codes || []).join('\n') }); put('match', '资质匹配方式', { options: choices(['All', 'Any']) });
          } else if (kind === 'department') put('departments', '允许的原生科室编号（每行一项）', { type: 'textarea', value: (p.departments || []).join('\n') });
          else if (kind === 'order_total') put('maximum', '本医嘱计划总次数上限');
          else if (kind === 'min_gap') { put('minutes', '至少间隔分钟', { type: 'number' }); yesno(); if (v2) put('gap_basis', '间隔起止口径', { options: choices(['StartToStart', 'EndToStart']) }); }
          else if (['max_units', 'max_amount', 'combination', 'max_days'].includes(kind)) {
            put('period', '统计周期', { options: choices(['CalendarDay', 'CalendarWeek', 'CalendarMonth', 'RollingDays', ...(v2 ? ['RollingCalendarDays'] : [])]) });
            put('time_basis', '统计时间依据', { options: choices(kind === 'max_days' ? ['Service'] : ['Service', 'Posting']) }); yesno();
            put('week_starts_on', '自然周起点（仅自然周填写）', { options: [{ value: '', label: '请选择' }, ...[...'一二三四五六日'].map((x, i) => ({ value: String(i), label: '星期' + x }))] });
            put('days', '滚动天数（仅滚动周期填写）', { type: 'number' });
            if (kind === 'combination') put('mode', '禁止组合条件', { options: choices(['AllTogether', 'AnyPair']) });
            else put('maximum', kind === 'max_days' ? '周期内不同治疗日期上限（整数）' : kind === 'max_units' ? '周期医保数量上限' : '周期金额上限', { placeholder: kind === 'max_days' ? '填写正整数' : '填写精确十进制值' });
            if (kind === 'max_amount') put('currency', '原生三位币种编号');
            if (v2) {
              if (kind === 'combination') put('presence_basis', '组合发生依据', { options: choices(['PerformedServices', 'GrossBilled', 'NetBilled']) });
              else if (kind !== 'max_days') put('financial_basis', '退费是否冲减（治疗次数或分钟选不涉及财务）', { options: choices(kind === 'max_amount' ? ['GrossDebits', 'NetCharges'] : ['NotApplicable', 'GrossDebits', 'NetCharges']) });
              if (kind === 'max_amount') put('amount_basis', '原生金额字段口径', { options: choices(['LineNetAmount', 'InsuranceAmount']) });
            }
          }
          r.params = () => {
            const value = Object.fromEntries(Object.entries(f).map(([k, f]) => [k, f.input.value]));
            if (kind === 'qualification') return { codes: lines(value.codes), match: value.match, roles: roles.filter(([, f]) => f.input.checked).map(([x]) => x) };
            if (kind === 'department') return { departments: lines(value.departments) };
            if (kind === 'order_total') return { maximum: value.maximum };
            if (kind === 'min_gap') return { minutes: numeric(f.minutes), include_planned: bool(f.include_planned), ...(v2 ? { gap_basis: value.gap_basis } : {}) };
            if (kind === 'max_days') value.maximum = numeric(f.maximum);
            delete value.week_starts_on; delete value.days;
            if (value.period === 'CalendarWeek') value.week_starts_on = numeric(f.week_starts_on);
            if (['RollingDays', 'RollingCalendarDays'].includes(value.period)) value.days = numeric(f.days);
            if (f.include_planned) value.include_planned = bool(f.include_planned); return value;
          };
        };
        draw(v.params || {}); f.kind.input.addEventListener('change', () => draw({}));
        wrap.append(params, button('移除这条规则', () => { rows.splice(rows.indexOf(r), 1); wrap.remove(); })); rows.push(r); list.append(wrap);
      };
      initial.forEach(add); block.body.append(list, button('增加校验规则', () => add())); parent.append(block.root);
      return () => rows.map(r => ({ ...Object.fromEntries(Object.entries(r.f).map(([k, f]) => [k, k === 'entries' ? lines(f.input.value) : f.input.value])), stages: r.stages.filter(([, f]) => f.input.checked).map(([x]) => x), params: r.params() }));
    }
  }
  window.RehabInsurance = RehabInsurance;
})();

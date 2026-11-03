/* 02-01-02 / G-13. Personal column order and filters never store patient rows. */
(() => {
  if (window.RehabPatientListViews) return;
  const SORTS = [
    { value: 'appointment_time', label: '预约时段 从早到晚' },
    { value: 'department_entered', label: '实际入科时间 从近到远' },
    { value: 'bed', label: '科室 → 床号' },
    { value: 'admitted_at', label: '实际入院时间 从近到远' },
    { value: 'name', label: '患者姓名' },
  ];
  class PatientListViews {
    constructor(owner) {
      this.owner = owner;
      this.U = owner.U;
      this.schemas = {};
      this.selections = {};
      this.loaded = new Set();
    }
    normalize(selection, schema) {
      const known = new Set(schema.map(x => x.key));
      const lead = schema.filter(x => x.anchor === 'start').map(x => x.key);
      const end = schema.filter(x => x.anchor === 'end').map(x => x.key);
      const value = selection || schema.filter(x => x.default).map(x => x.key);
      return [...lead, ...[...new Set(value)].filter(x => known.has(x) && !lead.includes(x) && !end.includes(x)), ...end];
    }
    setSchema(mode, schema) {
      if (!Array.isArray(schema)) return;
      this.schemas[mode] = schema;
      this.selections[mode] = this.normalize(this.selections[mode], schema);
    }
    sortOptions(mode = this.owner.mode) {
      const keys = new Set((this.schemas[mode] || []).map(x => x.key));
      const fields = { appointment_time:'slots', department_entered: 'entered_at', bed: 'bed', admitted_at: 'admitted_at', name: 'patient' };
      return SORTS.filter(x => keys.has(fields[x.value]));
    }
    columns(mode = this.owner.mode) {
      return this.normalize(this.selections[mode], this.schemas[mode] || []);
    }
    async load(mode = this.owner.mode, sort = true) {
      const data = await this.owner.call('get_preferences', { mode });
      this.schemas[mode] = data.schema;
      this.selections[mode] = this.normalize(data.columns, data.schema);
      this.loaded.add(mode);
      this.defaults ||= {};
      this.defaults[mode] = data.sort_options?.[0]?.value || 'name';
      if (sort && this.owner.mode === mode) this.owner.filters.sort_by = data.sort_by;
      return data;
    }
    async applySaved(name, dialog) {
      const owner = this.owner;
      const view = await owner.call('activate_view', { name });
      owner.mode = view.mode;
      owner.filters = view.filters;
      this.selections[view.mode] = view.columns;
      this.loaded.add(view.mode);
      owner.pageNo = 1;
      owner.selected = '';
      dialog.finish();
      owner.syncQuick();
      await owner.load();
    }
    patientCell(row) {
      const { E } = this.U;
      const box = E('div');
      box.append(E('strong', '', row.patient_name), E('small', '', row.name));
      if (this.owner.mode === 'bedside' && row.encounter_key) box.append(E('small', '', row.encounter_key.slice(3)));
      return box;
    }
    status(row) {
      if (row.list_status === 'paused') return [row.status_scopes?.join('、') || '治疗暂停', 'amber'];
      if (row.list_status === 'ended') return ['疗程已结束', 'muted'];
      if (this.owner.mode === 'discharge_pending') return ['出院待处理', 'amber'];
      return row.encounter_unverified ? ['待核对', 'amber'] : ['在治业务', ''];
    }
    followupLabel(row) {
      const values = row.followup_status;
      if (values == null) return ['未获授权', 'muted'];
      if (!values.length) return ['暂无可见计划', 'amber'];
      if (values.includes('Active')) return ['进行中', ''];
      if (values.includes('Draft')) return ['待确认', 'amber'];
      if (values.includes('Closed')) return ['已闭环', 'green'];
      return ['已终止', 'muted'];
    }
    cell(key, row) {
      const owner = this.owner, { E, button, badge } = this.U;
      const visit = row.encounter, bed = visit?.bed?.bed_name;
      const tasks = row.today_tasks || [];
      switch (key) {
        case 'patient': return this.patientCell(row);
        case 'encounter': {
          const value = E('div', '', visit?.name || row.encounter_reference?.name || row.outpatient_source?.appointment || '请选择本次就诊');
          if (!row.encounter_key && row.outpatient_source?.appointment) value.append(E('small','','预约来源 · 接诊待核对'));
          if (row.episode_name) value.append(E('small', '', row.episode_title || row.episode_name));
          return value;
        }
        case 'location': return (visit?.department || '科室待核对') + ' / ' + (bed || '床位未记录');
        case 'setting': return !visit ? '就诊待核对' : visit.kind === 'Patient Encounter' ? '门诊 / —' : '住院 / ' + (bed || '床位未记录');
        case 'team': return row.team_names?.join('、') || '未指定可见团队';
        case 'course_status': return badge(...this.status(row));
        case 'discharged_at': return visit?.ends_at?.slice(0, 10) || '—';
        case 'episodes': return row.episodes?.map(x => x.name + ' / ' + (x.status === 'Closed' ? '已结束' : '进行中')).join('、') || '未关联疗程';
        case 'followup_status': return badge(...this.followupLabel(row));
        case 'slots': {
          const box=E('div','',row.appointment_slot?.label||'无原生预约');
          if(tasks.length)box.append(E('small','','治疗 '+tasks.map(x=>x.starts_at.slice(11,16)+'–'+x.ends_at.slice(11,16)).join('、')));
          return box;
        }
        case 'project': return [...new Set([row.appointment_project,...tasks.map(x=>x.therapy_type)].filter(Boolean))].join('、')||'项目未记录';
        case 'checkin': return badge(row.appointment_status || '无预约签到记录', 'amber');
        case 'tasks': return row.today_tasks === null ? '未获授权' : tasks.map(x => x.starts_at.slice(11, 16) + ' ' + x.therapy_type).join('、') || '当日暂无安排';
        case 'order_status': return badge(tasks.length && tasks.every(x => x.order_status === '已确认') ? '已确认' : '待核对', 'amber');
        case 'department': return visit?.department || row.outpatient_source?.department || '—';
        case 'bed': return bed || '未记录';
        case 'entered_at': return row.entered_at?.slice(0, 19) || '未登记';
        case 'admitted_at': return visit?.kind === 'Inpatient Record' ? visit.starts_at?.slice(0, 19) || '未记录' : '—';
        case 'sex': return ({ Male: '男', Female: '女', Other: '其他' })[row.sex] || row.sex || '未记录';
        case 'age': return row.age == null ? '未记录' : row.age + '岁';
        case 'last_assessment': return row.last_assessment?.slice(0, 19) || '暂无可见评估';
        case 'pending_tasks': return row.pending_tasks == null ? '未获授权' : String(row.pending_tasks);
        case 'actions': {
          const actions = E('div', 'rv-actions');
          const open = button(owner.mode === 'history' ? '历史档案' : owner.mode === 'outpatient' ? '查看安排' : owner.mode === 'bedside' ? '查看任务' : '全景档案', event => {
            event.stopPropagation();
            if (owner.mode==='bedside')owner.bedside(row);
            else if (owner.mode==='outpatient') owner.schedule(row);
            else owner.openArchive(row);
          });
          open.className = 'rv-link';open.disabled=row.schedule_available===false;open.title=row.schedule_notice||'';
          actions.append(open);
          if(owner.mode==='outpatient'&&row.outpatient_source?.appointment){const native=button('查看预约',event=>{event.stopPropagation();frappe.set_route('Form','Patient Appointment',row.outpatient_source.appointment);});native.className='rv-link';actions.append(native);}
          if (owner.mode === 'history') {
            const follow = button('转入院后随访', event => { event.stopPropagation(); owner.followup(row); });
            follow.className = 'rv-link'; follow.disabled = !visit; actions.append(follow);
          }
          return actions;
        }
        default: return '—';
      }
    }
    renderTable() {
      const owner = this.owner, { E, button } = this.U, data = owner.data;
      this.setSchema(owner.mode, data.column_schema);
      const schema = this.schemas[owner.mode] || [], keys = this.columns();
      const table = E('table', 'rv-table'), head = E('thead'), headers = E('tr'), body = E('tbody');
      for (const key of keys) {
        const th = E('th', '', schema.find(x => x.key === key).label);
        th.dataset.column = key; headers.append(th);
      }
      head.append(headers); table.append(head);
      for (const row of data.rows) {
        const tr = E('tr'), identity = row.row_key || row.name;
        tr.dataset.patient = row.name; tr.dataset.rowKey = identity; tr.tabIndex = 0;
        tr.setAttribute('aria-selected', String(identity === owner.selected));
        const select = () => {
          owner.selected = identity;
          for (const item of body.children) item.setAttribute('aria-selected', String(item.dataset.rowKey === identity));
          owner.renderAside(); owner.renderActions();
        };
        tr.addEventListener('click', select);
        tr.addEventListener('keydown', event => {
          if (event.target === tr && ['Enter', ' '].includes(event.key)) { event.preventDefault(); select(); }
        });
        for (const key of keys) {
          const td = E('td'), value = this.cell(key, row); td.dataset.column = key;
          if (value instanceof Node) td.append(value); else td.textContent = value;
          tr.append(td);
        }
        body.append(tr);
      }
      table.append(body); owner.results.body.append(table);
      const pager = E('div', 'rv-pager'), actions = E('div', 'rv-actions');
      const previous = button('上一页', () => { owner.pageNo--; owner.load(); });
      const next = button('下一页', () => { owner.pageNo++; owner.load(); });
      previous.disabled = data.page <= 1; next.disabled = !data.has_more;
      actions.append(previous, next);
      const unit = owner.mode === 'history' ? '次出院就诊' : owner.mode === 'outpatient' ? '条门诊接诊 / 预约' : owner.filters.status === 'ended' ? '个已结束疗程' : '条患者就诊';
      pager.append(E('span', '', `共 ${data.total} ${unit} · 第 ${data.page} 页`), actions);
      owner.results.body.append(pager);
      owner.results.body.scrollLeft = owner.tableScrollLeft || 0;
    }
    async openColumns() {
      const owner = this.owner, U = this.U, { E, button } = U, mode = owner.mode;
      const d = U.dialog('列表列设置与个人视图');
      d.body.append(U.notice('正在核对当前岗位可见列…'));
      try {
        const preferences = await owner.call('get_preferences', { mode });
        if (!d.root.isConnected || owner.mode !== mode) { d.finish(); return; }
        const schema = preferences.schema;
        let selected = this.normalize(this.selections[mode] || preferences.columns, schema);
        const message = E('div'), settings = U.card('可见列'), grid = E('div', 'rv-grid');
        const choicesForSort = preferences.sort_options || this.sortOptions(mode);
        const currentSort = choicesForSort.some(x => x.value === owner.filters.sort_by) ? owner.filters.sort_by : preferences.sort_by;
        const name = U.field('视图名称'), sort = U.field('排序字段', { options: choicesForSort, value: currentSort });
        name.input.required = true; name.input.maxLength = 60;
        const core = U.field('核心识别列', { value: schema.filter(x => x.anchor === 'start').map(x => x.label).join('、'), readonly: true });
        const fixed = U.field('固定列', { value: core.input.value, readonly: true });
        const choices = E('div'), choicesGrid = E('div', 'rv-column-choices'); choices.append(E('p', 'rv-caption', '业务列'), choicesGrid);
        grid.append(core.root, choices, sort.root, fixed.root, name.root); settings.body.append(grid);
        const order = U.card('已选列顺序'), orderBody = E('div'), preview = U.card('列顺序预览'); order.body.append(orderBody);
        const announcement = E('p', 'rv-caption'); announcement.setAttribute('aria-live', 'polite');
        const scope = U.card('保存范围');
        scope.body.append(U.pairs([['适用账号', '当前用户'], ['生效页面', '患者列表'], ['权限边界', '仅保存本人偏好；字段和患者权限仍由当前岗位决定。']]));
        d.body.replaceChildren(message, settings.root, order.root, preview.root, scope.root, announcement);
        const showError = error => { message.replaceChildren(U.notice(owner.C.errorMessage(error), true)); message.scrollIntoView({ block: 'nearest' }); };
        const busy = value => { d.setBusy(value); d.body.inert = value; };
        const move = (key, to) => {
          const from = selected.indexOf(key);
          if (from < 0 || to < 0 || to >= selected.length || schema.find(x => x.key === key)?.required || schema.find(x => x.key === selected[to])?.required) return;
          selected.splice(from, 1); selected.splice(to, 0, key); render();
          announcement.textContent = schema.find(x => x.key === key).label + '已移至第' + (selected.indexOf(key) + 1) + '列';
        };
        const render = () => {
          choicesGrid.replaceChildren(); orderBody.replaceChildren(); preview.body.replaceChildren();
          for (const item of schema) {
            const label = E('label', 'rv-column-choice'), input = E('input');
            input.type = 'checkbox'; input.checked = selected.includes(item.key); input.disabled = item.required;
            input.setAttribute('aria-label', '显示' + item.label);
            input.addEventListener('change', () => {
              selected = input.checked ? [...selected.slice(0, -1), item.key, selected.at(-1)] : selected.filter(x => x !== item.key);
              selected = this.normalize(selected, schema); render();
            });
            label.append(input, E('span', '', item.label));
            if (item.required) label.append(U.badge('固定', 'muted'));
            choicesGrid.append(label);
          }
          for (const [index, key] of selected.entries()) {
            const item = schema.find(x => x.key === key), row = E('div', 'rv-column-order'), actions = E('div', 'rv-actions');
            row.dataset.column = key; row.draggable = !item.required;
            row.append(E('span', 'rv-column-position', String(index + 1)), E('span', 'rv-column-title', item.label));
            if (item.required) actions.append(U.badge('固定', 'muted'));
            else {
              for (const [delta, text] of [[-1, '上移'], [1, '下移']]) {
                const b = button(text, () => { move(key, selected.indexOf(key) + delta); orderBody.querySelector(`[data-column="${key}"] button:not(:disabled)`)?.focus(); });
                b.setAttribute('aria-label', text + item.label);
                b.disabled = !selected[index + delta] || !!schema.find(x => x.key === selected[index + delta])?.required;
                actions.append(b);
              }
              row.addEventListener('dragstart', event => event.dataTransfer.setData('text/plain', key));
              row.addEventListener('dragover', event => event.preventDefault());
              row.addEventListener('drop', event => { event.preventDefault(); move(event.dataTransfer.getData('text/plain'), selected.indexOf(key)); });
            }
            row.append(actions); orderBody.append(row);
          }
          const table = E('table', 'rv-table'), header = E('tr');
          for (const key of selected) header.append(E('th', '', schema.find(x => x.key === key).label));
          table.append(header); const scroll = E('div', 'rv-table-wrap'); scroll.append(table); preview.body.append(scroll);
        };
        render();
        d.track(() => JSON.stringify({ selected, sort: sort.input.value, name: name.input.value }));
        d.actions.append(button('保存视图', async () => {
          try {
            busy(true);
            await owner.call('save_view', { name: name.input.value, values: { ...owner.filters, sort_by: sort.input.value }, mode, column_ids: selected });
            this.schemas[mode] = schema; this.selections[mode] = selected; owner.filters.sort_by = sort.input.value;
            d.finish(); await owner.load();
          } catch (error) { if (d.root.isConnected) { busy(false); showError(error); } }
        }, true), button('恢复默认', async () => {
          try {
            busy(true);
            const restored = await owner.call('reset_columns', { mode, sort_by: owner.filters.sort_by });
            this.schemas[mode] = restored.schema; this.selections[mode] = restored.columns;
            d.finish(); await owner.load();
          } catch (error) { if (d.root.isConnected) { busy(false); showError(error); } }
        }), button('取消', d.requestClose));
      } catch (error) {
        if (d.root.isConnected) d.body.replaceChildren(U.notice(owner.C.errorMessage(error), true));
      }
    }
  }
  window.RehabPatientListViews = PatientListViews;
})();

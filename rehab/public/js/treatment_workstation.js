/* V3 task workspace. Receipt never supplies an actual treatment start. */
(() => {
  if (window.RehabTreatmentWorkstation) return;
  const TABS = [['', '全部任务'], ['pending', '待领取'], ['accepted', '待执行'], ['running', '执行中'], ['completed', '已完成'], ['unfinished', '未完成或中断']];
  class Workstation {
    constructor(wrapper) {
      this.U = window.RehabMedicalUI; this.C = window.rehab_clinical;
      this.page = frappe.ui.make_app_page({ parent: wrapper, title: '治疗工作站', single_column: true });
      this.root = this.U.E('div', 'rv-page rv-treatment-workstation'); this.page.main.append(this.root);
      this.seq = 0; this.context = {}; this.tab = ''; this.pageNo = 1; this.selected = ''; this.notes = new Map();
      this.build(); this.page.set_secondary_action('刷新', () => this.editor ? this.editor.leave('refresh') : this.show(), 'refresh');
      const widgets = () => document.body.classList.toggle('rehab-v3-treatment-active', frappe.get_route().includes('rehab-treatment-workstation'));
      frappe.router?.on('change', widgets); widgets();
      for (const [label, selector] of [['任务与预警', '.rt-dock'], ['康复助手', '.rai-dock']]) this.page.add_menu_item?.(label, () => document.querySelector(selector)?.click());
      document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && this.mode !== 'queue' && frappe.get_route().includes('rehab-treatment-workstation') && !document.querySelector('dialog[open]')) { event.preventDefault(); this.back(); }
      });
      window.addEventListener('beforeunload', event => { if (frappe.get_route().includes('rehab-treatment-workstation') && this.dirty()) { event.preventDefault(); event.returnValue = ''; } });
    }
    call(method, args = {}) { return this.C.api('rehab.treatment_workstation_api.' + method, args); }
    build() {
      const U = this.U, E = U.E;
      const heading = E('header', 'rv-heading'), copy = E('div'); copy.append(E('p', 'rv-breadcrumb', '治疗管理 / 治疗工作站'));
      this.title = E('h2', '', '我的治疗任务工作区'); copy.append(this.title); heading.append(copy, U.button('返回列表', () => this.back()));
      this.root.append(heading); this.message = E('div'); this.root.append(this.message);
      this.queue = E('div', 'rv-ws-queue'); this.tabs = E('nav', 'rv-tabs'); this.tabs.setAttribute('role', 'tablist'); this.tabs.setAttribute('aria-label', '治疗任务状态');
      this.tabButtons = {};
      for (const [key, label] of TABS) { const b = U.button(label, () => { this.tab = key; this.pageNo = 1; this.load(); }); b.className = 'rv-tab'; b.setAttribute('role', 'tab'); this.tabs.append(b); this.tabButtons[key] = b; }
      this.queue.append(this.tabs); const form = E('form', 'rv-filter');
      this.date = U.field('日期', { type: 'date' });
      this.scope = U.field('责任人', { options: [{ value: '', label: '按当前岗位' }, { value: 'mine', label: '本人责任任务' }, { value: 'visible', label: '岗位可见任务' }] });
      this.project = U.link('项目', 'Therapy Type');
      form.append(this.date.root, this.scope.root, this.project.root, U.button('查询', () => { this.pageNo = 1; this.load(); }, true), U.button('重置', async () => {
        this.tab = ''; this.pageNo = 1; this.scope.input.value = ''; await this.project.control.set_value(''); this.load();
      })); form.addEventListener('submit', event => { event.preventDefault(); this.pageNo = 1; this.load(); }); this.queue.append(form);
      this.limits = E('div', 'rv-ws-limits'); this.queue.append(this.limits);
      const workspace = E('div', 'rv-workspace'); this.results = U.card('责任治疗任务'); this.results.body.className = 'rv-table-wrap'; this.aside = U.card('当前责任与状态'); this.aside.root.classList.add('rv-aside');
      workspace.append(this.results.root, this.aside.root); this.queue.append(workspace); this.root.append(this.queue);
      this.detail = E('div', 'rv-ws-detail'); this.detail.hidden = true; this.root.append(this.detail);
      const footer = E('footer', 'rv-footer'); this.footerNote = E('span', 'rv-caption', '数据范围：当前岗位授权'); this.actions = E('div', 'rv-actions'); footer.append(this.footerNote, this.actions); this.root.append(footer);
    }
    query() { return { date: this.date.input.value || null, scope: this.scope.input.value, therapy_type: this.project.get(), tab: this.tab, page: this.pageNo, ...this.context }; }
    async show() {
      const account=frappe.session?.user||'';if(this.editorAccount!==undefined&&this.editorAccount!==account){this.editor?.detach(true);this.editor=null;this.executionDraftMemory?.clear();this.notes.clear();this.context={};this.pendingExecution=this.pendingOnsite=null;this.detailData=null;this.executionInputs=null;this.onsiteDirty=false;}this.editorAccount=account;
      const route = frappe.get_route(), index = route.indexOf('rehab-treatment-workstation'), id = route[index + 1], mode = route[index + 2] || 'verify';
      const opts = frappe.route_options || {}, entered = Object.hasOwn(opts, 'rehab_ws_patient');
      if (entered) {
        this.context = { patient: opts.rehab_ws_patient || '', encounter_key: opts.rehab_ws_encounter || '', episode: opts.rehab_ws_episode || '', care_setting: opts.rehab_ws_bedside ? 'Bedside' : '' };
        this.returnToList = !!opts.rehab_ws_return; this.date.input.value = opts.rehab_ws_date || ''; this.pageNo = 1; this.tab = ''; this.selected = '';
        // Keep the original read scope. A physician's read-only visit entry must
        // not silently become an empty "my therapist tasks" query.
        this.scope.input.value = 'visible'; this.project.control.set_value('');
        for (const key of Object.keys(opts)) if (key.startsWith('rehab_ws_')) delete opts[key];
      } else if (!id) { this.context = {}; this.returnToList = false; }
      if (id && id !== 'queue') await this.open(id, ['claim', 'verify', 'bedside', 'risk', 'mismatch','start','running','end','interrupt','recorded','recovery','signing','completion'].includes(mode) ? mode : 'verify');
      else await this.load();
    }
    async load() {
      this.editor?.detach();this.editor=null;this.signing=null;
      const own = ++this.seq, U = this.U; this.mode = 'queue'; this.detailData = null; this.claimNote = null;
      this.title.textContent = '我的治疗任务工作区'; this.queue.hidden = false; this.detail.hidden = true; this.message.replaceChildren(); this.actions.replaceChildren();
      this.root.setAttribute('aria-busy', 'true'); this.results.body.replaceChildren(U.notice('正在读取当前授权治疗任务…'));
      for (const [key, button] of Object.entries(this.tabButtons)) button.setAttribute('aria-selected', String(key === this.tab));
      try {
        const data = await this.call('get_tasks', this.query()); if (own !== this.seq) return;
        this.data = data; this.date.input.value = data.date; this.scope.input.value = data.scope;
        this.scope.input.querySelector('[value="mine"]').textContent = data.current_user_name + '（本人）';
        if (!data.rows.some(row => row.name === this.selected)) this.selected = data.rows[0]?.name || '';
        this.render();
      } catch (error) { if (own === this.seq) { this.data = null; this.results.body.replaceChildren(); this.aside.body.replaceChildren(); this.message.replaceChildren(U.notice(this.C.errorMessage(error), true)); } }
      finally { if (own === this.seq) this.root.removeAttribute('aria-busy'); }
    }
    row() { return this.data?.rows.find(row => row.name === this.selected); }
    go(row, mode) { if (row) frappe.set_route('rehab-treatment-workstation', row.name, mode); }
    render() {
      const U = this.U, E = U.E, data = this.data;
      this.limits.replaceChildren();
      if (this.context.patient) { this.limits.append(U.notice('当前患者：' + this.context.patient + ' · 本次就诊：' + this.context.encounter_key.slice(3) + (this.context.episode ? ' · 疗程：' + this.context.episode : ''))); this.limits.append(U.button('清除患者限定', () => { this.context = {}; this.pageNo = 1; this.load(); })); }
      this.results.head.querySelector('h3').textContent = data.scope === 'mine' ? data.current_user_name + '责任任务' : '当前岗位可见治疗任务';
      this.results.body.replaceChildren();
      if (!data.rows.length) {
        const empty = E('div', 'rv-empty'); empty.append(E('h3', '', '当前条件下暂无治疗任务'), E('p', 'rv-caption', this.tab === 'running' ? '仅实际开始流水确认后才能列入执行中；领取任务和临床草稿不能替代实际开始。' : '请核对日期、责任范围及项目；清单仅包含当前账号可读取的任务。')); this.results.body.append(empty);
      } else {
        const table = E('table', 'rv-table'), head = E('thead'), tr = E('tr'), body = E('tbody');
        for (const label of ['任务', '患者', '时间 / 项目', '医嘱', '状态', '操作']) tr.append(E('th', '', label)); head.append(tr); table.append(head);
        for (const row of data.rows) {
          const r = E('tr'); r.dataset.task = row.name; r.tabIndex = 0; r.setAttribute('aria-selected', String(row.name === this.selected));
          const select = () => { this.selected = row.name; for (const n of body.children) n.setAttribute('aria-selected', String(n.dataset.task === row.name)); this.renderAside(); this.renderActions(); };
          r.addEventListener('click', select); r.addEventListener('keydown', event => { if (event.target === r && ['Enter', ' '].includes(event.key)) { event.preventDefault(); select(); } });
          const patient = E('div'); patient.append(E('strong', '', row.patient_name), E('small', '', row.patient));
          const project = E('div', '', row.starts_at.slice(11, 16) + ' / ' + row.therapy_type); project.append(E('small', '', row.assigned_to_name));
          const order = E('div'); order.append(U.badge(row.execution?.order_ready ? '当前条件通过' : row.execution?.label || '待核验', row.execution?.order_ready ? 'green' : 'amber'));
          const actions = E('div', 'rv-actions'); const label = row.status === 'Scheduled' && row.own ? '领取' : row.tcm?.state === 'published' ? '专科记录' : '查看任务';
          const action = U.button(label, event => { event.stopPropagation(); this.selected = row.name; if (label === '专科记录') this.specialty(row); else this.go(row, row.status === 'Scheduled' && row.own ? 'claim' : 'verify'); }); action.className = 'rv-link'; actions.append(action);
          for (const value of [row.name, patient, project, order, U.badge(row.state_label, row.state === 'completed' ? 'green' : 'amber'), actions]) { const cell = E('td'); if (value instanceof Node) cell.append(value); else cell.textContent = value; r.append(cell); }
          body.append(r);
        }
        table.append(body); this.results.body.append(table);
      }
      const pager = E('div', 'rv-pager'), nav = E('div', 'rv-actions'); const prev = U.button('上一页', () => { this.pageNo--; this.load(); }), next = U.button('下一页', () => { this.pageNo++; this.load(); });
      prev.disabled = data.page <= 1; next.disabled = !data.has_more; nav.append(prev, next); pager.append(E('span', '', `共 ${data.total} 项任务 · 第 ${data.page} 页`), nav); this.results.body.append(pager);
      this.footerNote.textContent = '数据范围：当前岗位授权 · 医院时间 ' + data.timezone; this.renderAside(); this.renderActions();
    }
    renderAside() {
      this.aside.body.replaceChildren(this.U.pairs([['登录人员', this.data.current_user_name], ['本人任务', '以当前分派责任为准；代班须先完成有效派工'], ['中医项目', '使用对应专科表单入口'], ['到达状态', '与执行状态分别记录'], ['费用', '执行、签署与费用状态分别跟踪'], ['数据更新', this.data.now.slice(0, 19)]]));
    }
    renderActions() {
      const U = this.U, row = this.row(); this.actions.replaceChildren();
      for (const [label, mode] of [['领取任务', 'claim'], ['执行前核验', 'verify'], ['床旁移动执行', 'bedside']]) {
        const button = U.button(label, () => this.go(row, mode), mode === 'verify'); button.disabled = !row || mode === 'bedside' && row.care_setting !== 'Bedside' || mode === 'claim' && (!row.own || row.status !== 'Scheduled'); this.actions.append(button);
      }
      const specialty = U.button('中医专科记录', () => this.specialty(row)); specialty.disabled = !row || row.tcm?.state !== 'published'; this.actions.append(specialty);
      if (this.returnToList) this.actions.append(U.button('返回患者列表', () => frappe.set_route('rehab-patient-list')));
    }
    async open(name, mode) {
      this.editor?.detach();this.editor=null;this.signing=null;
      this.executionUncertain=null;
      const own = ++this.seq, U = this.U; this.mode = mode; this.currentTask = name; this.detailData = null; this.queue.hidden = true; this.detail.hidden = false;
      this.message.replaceChildren(); this.actions.replaceChildren(); this.root.setAttribute('aria-busy', 'true'); this.detail.replaceChildren(U.notice('正在核对患者、就诊与任务来源…'));
      this.title.textContent = mode === 'claim' ? '任务领取与责任确认' : mode === 'bedside' ? '移动床旁执行核验' : '治疗前患者任务二次核对';
      try {
        const data = await this.call('get_task', { name, patient: this.context.patient || '', encounter_key: this.context.encounter_key || '', episode: this.context.episode || '', bedside: mode === 'bedside' ? 1 : 0 });
        if (own !== this.seq) return;
        if (data.episode && data.task.status !== 'Scheduled') {
          try { data.onsite = await this.C.api('rehab.onsite_api.get_state', { name, episode: data.episode }); }
          catch (error) { data.onsite = { reason: this.C.errorMessage(error), history: [] }; }
        }
        if(data.task.status!=='Scheduled'){
          try{data.execution_state=await this.C.api('rehab.execution_api.get_execution',{name});const run=data.execution_state.execution;if(run){data.episode=run.episode;if(data.execution_state.draft?.status==='Prepared')this.mode='recovery';else if(run.status!=='Running'&&['end','interrupt'].includes(mode))this.mode=run.status==='Ended'?'signing':'recorded';else if(!['end','interrupt','recorded','recovery','signing','completion'].includes(mode))this.mode=run.status==='Running'?'running':run.status==='Ended'?'signing':'recorded';}}
          catch(error){data.execution_state={reason:this.C.errorMessage(error)};}
        }
        if(data.execution_state?.execution?.status==='Ended'&&['signing','completion','recovery'].includes(this.mode)){
          try{data.execution_document_state=await this.C.api('rehab.execution_document_api.get_state',{name});if(this.mode==='completion'&&!data.execution_document_state.can_result)this.mode='signing';}
          catch(error){data.execution_document_state={reason:this.C.errorMessage(error)};if(this.mode!=='recovery')this.mode='signing';}
        }
        if(this.mode==='recovery'&&data.execution_state?.can_query_request&&data.execution_state.draft?.status==='Consumed'){
          try{data.execution_recovery_receipt=await this.C.api('rehab.execution_draft_api.query_request',{name,method:'finish',request_id:data.execution_state.draft.submission_id});}
          catch(error){data.execution_recovery_reason=this.C.errorMessage(error);}
        }
        if (own !== this.seq) return; this.detailData = data; this.selected = name; this.onsiteDirty = false; this.pendingOnsite = null; this.renderDetail();
      } catch (error) { if (own === this.seq) { this.detail.replaceChildren(U.notice(this.C.errorMessage(error), true)); this.actions.append(U.button('返回任务', () => this.back())); } }
      finally { if (own === this.seq) this.root.removeAttribute('aria-busy'); }
    }
    renderDetail() {
      const U = this.U, E = U.E, data = this.detailData, task = data.task, mode = this.mode;
      const historical = ['Completed', 'Not Completed', 'Cancelled'].includes(task.status);
      if (historical && mode !== 'claim') this.title.textContent = mode === 'bedside' ? '床旁任务历史详情' : '治疗任务历史详情';
      else if(mode==='risk')this.title.textContent='风险注意事项与授权确认';
      else if(mode==='mismatch')this.title.textContent='现场身份不一致，已阻断';
      if(['start','running','end','interrupt','recorded','recovery','signing','completion'].includes(mode))this.title.textContent=({start:'开始治疗与实际开始时间',running:'治疗进行中与观察记录',end:'实际结束执行量与患者反应',interrupt:'中断治疗与现场交接事实',recorded:'实际执行记录与独立签署状态',recovery:'重复提交与网络恢复结果核对',signing:'治疗师签名与患者确认',completion:'执行完成与费用独立状态'})[mode];
      const executionView=['start','running','end','interrupt','recorded','recovery','signing','completion'].includes(mode);this.executionAside=null;this.signing=null;
      this.detail.replaceChildren(); this.claimNote = null;
      const identity = E('section', 'rv-ws-identity'), avatar = E('span', 'rv-ws-avatar', (data.identity.patient_name || '患').replace('【演示】', '').slice(0, 1));
      const person = E('div'); person.append(E('strong', '', data.identity.patient_name), E('small', '', data.identity.patient));
      identity.append(avatar, person, U.pairs([['当前就诊', data.visit.name || '关联待核对']]), U.pairs([['康复疗程', data.episode || (data.episodes.length > 1 ? '多个关联疗程，请核对' : '尚无可见明确关联')]]), U.button('查看全景档案', () => this.archive(data))); this.detail.append(identity);
      const grid = E('div', 'rv-grid'); const source = U.card(mode === 'claim' ? '拟领取任务' : mode === 'bedside' ? '床旁任务' : '患者与任务来源');
      source.body.append(U.pairs([['任务', task.name], ['患者', data.identity.patient_name + ' · ' + data.identity.patient], ['项目', task.therapy_type], ['责任团队', task.team_label || '未记录可见团队'], ['计划时间', String(task.starts_at).slice(0, 16) + ' — ' + String(task.ends_at).slice(11, 16)], ['当前责任', data.responsible_name], ['病区 / 床位', (data.visit.department || '病区待核对') + ' / ' + (data.visit.bed || '床位未记录')]]));
      const check = U.card(mode === 'claim' ? '领取资格' : historical ? '历史任务状态' : '执行前逐项核对'); const facts = historical ? [
        ['原任务责任人',data.responsible_name],['任务状态',({'Completed':'已完成','Not Completed':'未完成','Cancelled':'已取消'})[task.status]],['医嘱来源',task.rehab_order],['签署与费用','各自核对原始记录，不由任务状态推断']
      ] : [
        ['本人岗位资质', data.qualification.passed ? '当前核验通过，提交时重新核验' : data.qualification.reason],
        ['患者范围', '当前任务及原始患者权限已核对'], ['排程责任', data.responsible_name],
        ['任务状态', data.execution_state?.execution?({Running:'执行中',Ended:'实际结束已登记，临床提交及签署分别核对',Interrupted:'已中断，待异常交接'})[data.execution_state.execution.status]:({ Scheduled: '待领取', Accepted: '已接单，实际开始尚须另行登记', Completed: '已完成任务', 'Not Completed': '未完成', Cancelled: '已取消' })[task.status]],
        ['医嘱', task.execution?.order_ready ? '当前医嘱条件通过' : task.execution?.reason || '来源待核验']
      ];
      if(executionView){
        source.root.querySelector('h3').textContent=mode==='start'?'开始前摘要':'原始任务';check.root.querySelector('h3').textContent=mode==='start'?'开始条件':'独立业务状态';
        check.body.append(U.pairs(mode==='start'?[
          ['任务已领取',task.status==='Accepted'?'已领取，开始时重核':'未领取'],['身份二次核验',data.onsite?.identity?.checked_at||'未通过'],['风险与注意事项',data.onsite?.risk_check?.checked_at||'未通过'],['医嘱仍有效',task.execution?.order_ready?'当前条件通过，保存时重核':task.execution?.reason||'待核对'],['无重复执行',data.execution_state?.execution?'已有执行':'确认保存时核对']
        ]:[['执行登记',data.execution_state?.execution?.status==='Running'?'进行中':'已保存实际停止事实'],['临床文书','提交结果需独立核对'],['治疗师签名','以本人验签证据为准'],['患者确认','以本人确认或院内合规例外记录为准'],['费用','本次登记不生成费用']]));
        if(mode==='start'){grid.append(source.root,check.root);this.detail.append(grid);}else this.executionAside=check.root;
      }else{check.body.append(U.pairs(facts));grid.append(source.root,check.root);this.detail.append(grid);}
      if (mode === 'claim') {
        const notes = U.card('领取备注'), fields = E('div', 'rv-grid');
        const actor = U.field('执行人', { value: data.current_user_name, readonly: true }), method = U.field('领取方式', { value: '本人责任接单', readonly: true }); fields.append(actor.root, method.root);
        this.claimNote = U.field('交接说明', { type: 'textarea', value: this.notes.get(task.name) || '' }); this.claimNote.input.readOnly=!data.qualification.available||task.status!=='Scheduled';this.claimNote.root.classList.add('rv-wide'); fields.append(this.claimNote.root); notes.body.append(fields); this.detail.append(notes.root);
        this.claimNote.input.addEventListener('input', () => this.notes.set(task.name, this.claimNote.input.value));
      } else if(['signing','completion'].includes(mode)) {this.signing=new window.RehabExecutionSigning(this,data);this.signing.render();
      } else if (historical&&mode!=='recovery') {
        const history=U.card('原任务记录');history.body.append(U.pairs([['领取时间',task.accepted_at?String(task.accepted_at).slice(0,19):'原任务未记录'],['原生治疗记录',task.therapy_session||'原任务未关联记录'],['关闭时间',task.closed_at?String(task.closed_at).slice(0,19):'原任务未记录'],['关闭原因',task.close_reason||'原任务未记录']]));
        this.detail.append(history.root,U.notice('历史任务只读查看。现场身份核验、实际执行时间、签署和费用状态以各自原始记录为准，本页不补造历史核验。'));
        if(data.execution_state?.execution){const before=this.mode;this.mode='recorded';this.renderExecution(data);this.mode=before;}
      } else if(['start','running','end','interrupt','recorded','recovery'].includes(mode))this.renderExecution(data);
      else this.renderOnsite(data);
      this.actions.replaceChildren();
      if (mode === 'claim') { const claim = U.button('确认领取', () => this.claim(), true); claim.disabled = !data.capabilities.can_accept; claim.title = task.execution?.reason || data.qualification.reason; this.actions.append(claim); }
      else if (task.status === 'Scheduled') this.actions.append(U.button('进入领取确认', () => this.go({ name: task.name }, 'claim'), true));
      else if(this.signing)this.signing.renderActions();
      else if(mode==='recovery'&&this.editor)this.editor.renderActions();
      else if(!historical){if(['start','running','end','interrupt','recorded','recovery'].includes(mode))this.executionActions(data);else this.onsiteActions(data);}
      if(!executionView)this.actions.append(U.button('查看医嘱来源', () => frappe.set_route('Form', 'Rehab Order', task.rehab_order)), U.button('取消', () => this.back()));
      if (data.task.tcm?.state === 'published') this.actions.append(U.button('中医专科记录', () => this.specialty({ name: task.name, tcm: task.tcm })));
      this.footerNote.textContent = mode === 'claim' ? '当前操作保留领取人、时间和交接说明；领取不代表开始治疗' : historical ? '历史任务只读；执行、签署、归档及费用分别核对' : '现场核验与实际开始分别留痕；核验不触发治疗、签署或计费';
      if(data.execution_state?.execution)this.footerNote.textContent='实际执行以本次流水为准；临床提交、签署、归档及费用分别核对';
    }
    renderOnsite(data) {
      const U=this.U,E=U.E,state=data.onsite||{},card=U.card(this.mode==='risk'?'本次风险核验':'核验记录');
      this.onsiteInputs={};this.riskInputs=[];
      if(!data.episode){
        card.body.append(U.notice('请明确选择本次任务已关联的康复疗程；没有有效关联时，请在全景档案先核对。',true));
        const choices=(data.episodes||[]).filter(x=>x.status==='Active');
        if(choices.length){const select=U.field('本次康复疗程',{options:[{value:'',label:'请选择'},...choices.map(x=>({value:x.name,label:x.title+' · '+x.name}))]});card.body.append(select.root,U.button('使用所选疗程',()=>{if(!select.input.value)return;this.context={...this.context,patient:data.identity.patient,encounter_key:data.visit.key,episode:select.input.value};this.open(data.task.name,this.mode);}));}
        this.detail.append(card.root);return;
      }
      if(state.reason)card.body.append(U.notice(state.reason,true));
      if(this.mode==='mismatch') {
        card.body.append(U.notice('本次输入与任务身份不一致或就诊码无效。已保存阻断记录，未登记身份核验通过。请重新核对患者、就诊、疗程与任务。',true));
      } else if(this.mode==='risk') {
        if(state.risk&&state.identity){
          const risk=state.risk;
          card.body.append(U.pairs([['风险评估时间',risk.assessed_at],['过敏来源',risk.allergies],['医嘱注意事项',risk.precautions||'未另列注意事项'],['身份核验',state.identity.checked_at+' · '+state.identity.actor_name]]));
          for(const item of risk.checks){const input=this.onsiteField(item.label+' · '+({'Clear':'已核清','Precaution':'需注意','Contraindicated':'禁忌','Unknown':'未核实'})[item.result],'checkbox');input.input.dataset.key=item.key;input.input.checked=!!state.risk_check;input.input.disabled=!!state.risk_check;this.riskInputs.push(input.input);card.body.append(input.root,E('p','rv-caption',item.finding||'来源未填写说明'));}
          const clear=this.onsiteField('已当面核实过敏及注意事项，现场无新增未处理风险','checkbox');clear.input.checked=!!state.risk_check;clear.input.disabled=!!state.risk_check;this.onsiteInputs.clear=clear;card.body.append(clear.root);
          if(state.risk_check)card.body.append(U.notice('风险核验已保存：'+state.risk_check.checked_at+'。实际开始仍须独立登记，当前尚未开始治疗。'));
        } else card.body.append(U.notice('须先完成当前有效的身份核验，才能读取并确认本次风险。'));
      } else {
        if(state.identity)card.body.append(U.notice('当前身份核验有效：'+state.identity.checked_at+' · '+state.identity.actor_name+'；有效至 '+state.identity.expires_at));
        card.body.append(U.notice('就诊码须由本系统当前签发；任务条码不能替代患者身份。人工核验须当面核对姓名及患者编号，并核对本次就诊、疗程和项目。'));
        const grid=E('div','rv-grid'),method=this.onsiteField('核验方式','text',[{value:'Manual',label:'人工 + 当面核对'},{value:'Code',label:'就诊码 + 当面核对'}]);this.onsiteInputs.method=method;grid.append(method.root);
        const manual=E('div','rv-grid rv-wide');for(const [key,label] of [['patient_id','患者编号'],['patient_name','患者姓名'],['encounter','本次就诊标识（含 ip: 或 pe:）'],['task_id','治疗任务编号'],['episode_id','康复疗程编号']]){const field=this.onsiteField(label);this.onsiteInputs[key]=field;manual.append(field.root);}
        const code=this.onsiteField('扫描或输入本系统就诊码');this.onsiteInputs.code=code;code.root.classList.add('rv-wide');code.root.hidden=true;grid.append(manual,code.root);
        method.input.addEventListener('change',()=>{manual.hidden=method.input.value!=='Manual';code.root.hidden=method.input.value!=='Code';});
        const face=this.onsiteField('已当面核实患者身份及本次治疗项目','checkbox'),note=this.onsiteField('人工核验依据（人工方式必填，请勿填写他人资料）','textarea');this.onsiteInputs.face=face;this.onsiteInputs.note=note;note.root.classList.add('rv-wide');grid.append(face.root,note.root);card.body.append(grid);
      }
      this.detail.append(card.root);
      if(state.history?.length){const history=U.card('现场核验留痕'),table=E('table','rv-table'),head=E('thead'),tr=E('tr'),body=E('tbody');for(const label of ['类型','时间','人员','说明'])tr.append(E('th','',label));head.append(tr);table.append(head);for(const row of state.history){const r=E('tr');for(const value of [({Identity:'身份一致',Mismatch:'不一致 / 码无效，已阻断',Risk:'风险逐项确认'})[row.kind],row.checked_at,row.actor_name,row.note||'已保存原始核验依据'])r.append(E('td','',value));body.append(r);}table.append(body);history.body.classList.add('rv-table-wrap');history.body.append(table);this.detail.append(history.root);}
    }
    onsiteField(label,type='text',options=null){const field=this.U.field(label,{type,options});if(type==='checkbox')field.root.classList.add('rv-ws-check');for(const event of ['input','change'])field.input.addEventListener(event,()=>this.onsiteDirty=true);return field;}
    onsiteActions(data){
      const U=this.U,state=data.onsite||{},name=data.task.name;
      if(this.mode==='mismatch'){this.actions.append(U.button('记录后重新核验',()=>this.open(name,'verify'),true));return;}
      if(this.mode==='risk'){
        const save=U.button('确认并准备开始',()=>state.risk_check?this.onsiteBack('start'):this.onsiteSave('confirm_risk',{identity_check:state.identity?.name,keys:this.riskInputs.filter(x=>x.checked).map(x=>x.dataset.key),onsite_clear:this.onsiteInputs.clear?.input.checked?1:0},'start'),true);save.disabled=!state.risk||!state.identity;this.actions.append(save,U.button('返回身份核验',()=>this.onsiteBack('verify')));return;
      }
      const save=U.button('保存身份核验',()=>{const f=this.onsiteInputs,args={method:f.method.input.value,face_confirmed:f.face.input.checked?1:0,note:f.note.input.value};for(const k of ['patient_id','patient_name','encounter','task_id','episode_id','code'])args[k]=f[k].input.value;this.onsiteSave('verify_identity',args,'risk');},true);save.disabled=!state.clinical_ready;
      const risk=U.button('继续风险核验',()=>this.onsiteBack('risk'));risk.disabled=!state.identity;
      const mismatch=U.button('身份不一致',()=>this.onsiteSave('verify_identity',{method:'Mismatch'},'mismatch'));mismatch.disabled=!state.can_verify;
      this.actions.append(save,risk,U.button('重新扫描',()=>this.onsiteBack('verify')),mismatch);
    }
    onsiteBack(mode){if(this.editor){this.editor.leave(mode);return;}if(this.onsiteDirty){const d=this.U.dialog('未保存现场核验',{drawer:false});d.body.append(this.U.notice('输入尚未保存。放弃后返回；已保存核验记录持续保留。'));d.actions.append(this.U.button('继续编辑',d.finish),this.U.button('放弃输入并返回',()=>{d.finish();this.open(this.currentTask,mode);}));}else this.open(this.currentTask,mode);}
    async onsiteSave(method,args,next){
      if(this.busy)return;const data=this.detailData,U=this.U,payload={name:data.task.name,episode:data.episode,expected_modified:data.task.modified,...args},signature=JSON.stringify([method,payload]);
      if(!this.pendingOnsite||this.pendingOnsite.signature!==signature)this.pendingOnsite={signature,id:crypto.randomUUID()};
      this.busy=true;this.detail.inert=true;const buttons=[...this.actions.querySelectorAll('button')].map(button=>[button,button.disabled]);for(const [button] of buttons)button.disabled=true;
      try{const value=await this.C.api('rehab.onsite_api.'+method,{...payload,request_id:this.pendingOnsite.id});this.onsiteDirty=false;await this.open(data.task.name,value.matched?next:'mismatch');this.message.replaceChildren(U.notice(value.matched?'现场核验已保存；尚未登记实际开始治疗。':'身份不一致或就诊码无效，已留痕并阻断。',!value.matched));}
      catch(error){this.message.replaceChildren(U.notice(this.C.errorMessage(error)+' 保存结果不明确时，请先核对核验记录。',true),U.button('核对核验结果',()=>this.onsiteBack(this.mode)));}
      finally{this.busy=false;this.detail.inert=false;for(const [button,disabled] of buttons)if(button.isConnected)button.disabled=disabled;}
    }
    renderExecution(data){
      const U=this.U,E=U.E,state=data.execution_state||{},run=state.execution,card=U.card(this.mode==='start'?'开始登记':this.mode==='running'?'本次实际执行':'执行完成记录');this.executionInputs={};
      if(this.executionAside){const layout=E('div','rv-workspace');layout.append(card.root,this.executionAside);this.executionAside.classList.add('rv-aside');this.detail.append(layout);}else this.detail.append(card.root);
      if(state.reason)card.body.append(U.notice(state.reason,true));
      if(run&&['end','interrupt','recovery'].includes(this.mode)){
        if(window.RehabExecutionEditor)this.editor=new window.RehabExecutionEditor(this,data,card);
        else card.body.append(U.notice('结束登记组件尚未加载，请保留当前页面并刷新后核对。',true));return;
      }
      if(this.mode==='start'){
        const fields=E('div','rv-grid');for(const [label,value]of [['实际开始',data.onsite?.server_now||'确认时取医院当前时间'],['开始方式','现场开始'],['设备会话','以已对接设备的独立回执为准']])fields.append(U.field(label,{value,readonly:true}).root);
        const location=this.onsiteField('实际执行地点'),confirmed=this.onsiteField('已确认患者、项目及实际执行地点，可以开始本次治疗','checkbox');this.executionInputs={location,confirmed};fields.append(location.root);card.body.append(fields,confirmed.root,U.notice('按下确认后登记医院实际开始及录入时间。计划时间不会自动成为实际开始。'));
      }else if(run){
        const fields=E('div','rv-grid');for(const [label,value]of [['执行流水',run.name],['实际开始',String(run.actual_start).slice(0,19)],['实际结束',run.actual_end?String(run.actual_end).slice(0,19):this.mode==='running'?'尚未登记':'确认时取医院当前时间'],['实际执行人',run.actor_name],['实际地点',run.actual_location],['关联医嘱',run.rehab_order]])fields.append(U.field(label,{value,readonly:true}).root);card.body.append(fields,U.notice(({Running:'执行中',Ended:'已登记结束 · 待临床提交',Interrupted:'已中断 · 待异常交接'})[run.status]));
        if(run.clinical_notice)card.body.append(U.notice(run.clinical_notice,true));
        if(this.mode==='running'){
          const content=this.onsiteField('本次过程观察','textarea');this.executionInputs={content};content.input.disabled=!state.can_record;card.body.append(content.root,U.notice('仅保存实际观察。计划时长到达不会自动结束治疗；结束和中断需明确登记。'));
        }else if(['end','interrupt'].includes(this.mode)){
          const grid=E('div','rv-grid'),amount=this.onsiteField('实际完成量','number'),unit=this.onsiteField('实际量单位','text',(state.units||[]).map(x=>({value:x,label:x}))),result=this.onsiteField(this.mode==='interrupt'?'中断经过、处置及待交接事项':'本次实际执行结果','textarea'),reaction=this.onsiteField('患者反应','textarea');
          this.executionInputs={amount,unit,result,reaction};for(const field of [amount,unit,result,reaction])grid.append(field.root);card.body.append(grid,U.notice('确认保存时记录医院当前时间为本次结束或中断时间。实际量须按本次真实完成情况填写；尚未发生的内容不能代填。'));
        }else{
          card.body.append(U.pairs([['实际完成量',run.amount+' '+run.unit],['本次结果 / 中断经过',run.result],['患者反应',run.reaction],['结束登记方式',({Recorded:'本人补录实际时间',Now:'现场确认结束'})[run.end_time_source]||'原记录未标明登记方式'],['结束录入时间',run.ended_recorded_at||'原记录未提供'],['实际时间补录说明',run.end_entry_reason||(run.end_time_source==='Now'?'不适用':'原记录未提供')],['临床提交与签署','另按原临床记录及本人签署流程核对'],['费用状态','本次登记不生成费用']]));
        }
        if(state.observations?.length){const history=U.card('过程观察留痕');for(const row of state.observations)history.body.append(U.pairs([['时间 / 人员',row.observed_at+' · '+row.actor_name],['观察',row.content]]));this.detail.append(history.root);}
      }else card.body.append(U.notice('尚无已保存的实际开始，请先完成现场核验。',true));
    }
    executionActions(data){
      const U=this.U,state=data.execution_state||{},run=state.execution;
      if(['end','interrupt','recovery'].includes(this.mode)){this.editor?.renderActions();return;}
      if(this.mode==='start'){
        const start=U.button('确认开始治疗',()=>this.executionSave('start',{episode:data.episode,expected_modified:data.task.modified,identity_check:data.onsite?.identity?.name,risk_check:data.onsite?.risk_check?.name,actual_location:this.executionInputs.location.input.value,location_confirmed:this.executionInputs.confirmed.input.checked?1:0},'running'),true);start.disabled=!data.onsite?.identity||!data.onsite?.risk_check;this.actions.append(start,U.button('返回风险核验',()=>this.onsiteBack('risk')));return;
      }
      if(run?.status==='Running'&&state.can_record){
        if(this.mode==='running')this.actions.append(U.button('暂存观察',()=>this.executionSave('observe',{expected_modified:run.modified,content:this.executionInputs.content.input.value},'running'),true),U.button('结束并登记',()=>this.onsiteBack('end')),U.button('中断并交接',()=>{if(this.onsiteDirty){const d=U.dialog('尚有未保存过程观察',{drawer:false});d.body.append(U.notice('请先保存实际过程观察，再进入中断交接；当前输入继续保留。'));d.actions.append(U.button('返回保存观察',d.finish));return;}frappe.set_route('rehab-handoffs',data.task.name,'register');}));
        else if(['end','interrupt'].includes(this.mode))this.actions.append(U.button(this.mode==='interrupt'?'确认中断并保留执行':'提交执行记录',()=>{const f=this.executionInputs;this.executionSave('finish',{expected_modified:run.modified,amount:f.amount.input.value,unit:f.unit.input.value,result:f.result.input.value,reaction:f.reaction.input.value,interrupted:this.mode==='interrupt'?1:0},'recorded');},true),U.button('返回过程',()=>this.onsiteBack('running')));
      }
      if(run?.status==='Ended'){const record=U.button('填写原生治疗记录',()=>{frappe.route_options={rehab_order:run.rehab_order,rehab_treatment_task:run.treatment_task,patient:run.patient,company:run.company,therapy_type:data.task.therapy_type,start_date:String(run.actual_start).slice(0,10),start_time:String(run.actual_start).slice(11),duration:run.duration_minutes};frappe.new_doc('Therapy Session');});record.disabled=!state.can_complete;this.actions.append(record);}
      if(run?.status==='Ended')this.actions.append(U.button('治疗师签名与患者确认',()=>this.open(data.task.name,'signing'),true));
      if(run?.status==='Interrupted')this.actions.append(U.button('中断交接与医师复核',()=>frappe.set_route('rehab-handoffs',data.task.name,'review'),true));
      if(state.draft?.status==='Consumed')this.actions.append(U.button('核对本次提交回执',()=>this.open(data.task.name,'recovery')));
    }
    async executionSave(method,args,next){
      if(this.busy||this.executionUncertain?.data===this.detailData)return;const data=this.detailData,U=this.U,payload={name:data.task.name,...args},signature=JSON.stringify([method,payload]);if(!this.pendingExecution||this.pendingExecution.signature!==signature)this.pendingExecution={signature,id:crypto.randomUUID()};
      this.busy=true;this.detail.inert=true;const buttons=[...this.actions.querySelectorAll('button')].map(button=>[button,button.disabled]);for(const [button]of buttons)button.disabled=true;
      try{const value=await this.C.api('rehab.execution_api.'+method,{...payload,request_id:this.pendingExecution.id});this.onsiteDirty=false;this.pendingExecution=null;await this.open(data.task.name,next);this.message.replaceChildren(U.notice(value.recovered?'已找到原保存结果，未重复登记。':'本次实际执行事实已保存；签署、归档与费用分别处理。'));}
      catch(error){
        if(!error?.exc_type&&!error?.responseJSON?.exc_type){this.executionUncertain={data,method,args,next,id:this.pendingExecution.id,controls:[...this.detail.querySelectorAll('input,select,textarea')].map(el=>[el,el.disabled]),buttons};for(const [el]of this.executionUncertain.controls)el.disabled=true;}
        const id=this.pendingExecution.id;this.message.replaceChildren(U.notice(this.C.errorMessage(error)+' 请保留输入；结果未知时先查询原请求。',true),U.button('查询原执行结果',()=>this.queryExecutionOriginal(data,method,args,next,id)));
      }
      finally{this.busy=false;this.detail.inert=false;for(const [button,disabled]of buttons)if(button.isConnected)button.disabled=this.executionUncertain?.data===data?true:disabled;}
    }
    async queryExecutionOriginal(data,method,args,next,id){
      if(this.busy||this.detailData!==data)return;this.busy=true;
      try{const result=await this.C.api('rehab.execution_draft_api.query_request',{name:data.task.name,method,request_id:id});if(this.detailData!==data)return;
        if(result.status==='Saved'){this.pendingExecution=null;this.onsiteDirty=false;await this.open(data.task.name,next);this.message.replaceChildren(this.U.notice('已找到原请求保存结果，沿用原执行流水，未重复登记。'));}
        else{this.message.replaceChildren(this.U.notice(result.status==='Conflict'?'本任务已有其他已保存执行，请核对原流水。':'本次查询尚未发现原请求保存结果；保留当前内容和原请求标识。',true));
          if(result.can_retry)this.message.append(this.U.button('沿用原请求重试',()=>{const uncertain=this.executionUncertain;for(const [el,disabled]of [...(uncertain?.controls||[]),...(uncertain?.buttons||[])])if(el.isConnected)el.disabled=disabled;this.executionUncertain=null;this.pendingExecution={signature:JSON.stringify([method,{name:data.task.name,...args}]),id};this.executionSave(method,args,next);}));
          if(result.execution)this.message.append(this.U.button('打开原执行流水',()=>this.open(data.task.name,result.execution.status==='Running'?'running':'recorded')));
        }
      }catch(error){if(this.detailData===data)this.message.replaceChildren(this.U.notice(this.C.errorMessage(error)+' 尚未确认原结果，请保留当前页面。',true),this.U.button('查询原执行结果',()=>this.queryExecutionOriginal(data,method,args,next,id)));}
      finally{this.busy=false;}
    }
    async claim() {
      const data = this.detailData, task = data.task, U = this.U; if (this.busy || !data.capabilities.can_accept) return;
      this.busy = true; this.detail.inert = true; for (const button of this.actions.querySelectorAll('button')) button.disabled = true;
      try {
        await this.call('claim', { name: task.name, expected_modified: task.modified, note: this.claimNote.input.value, patient: this.context.patient || data.identity.patient, encounter_key: this.context.encounter_key || data.visit.key || '', episode: data.episode || '' });
        this.notes.delete(task.name); await this.open(task.name, 'verify'); this.message.replaceChildren(U.notice('任务领取已保存。实际开始治疗仍需独立完成身份、风险及现场核验。'));
      } catch (error) {
        this.message.replaceChildren(U.notice(this.C.errorMessage(error) + ' 请先核对当前任务状态，再决定后续操作。', true), U.button('核对领取结果', () => this.open(task.name, 'verify')));
      } finally { this.busy = false; this.detail.inert = false; if (this.mode === 'claim' && this.detailData === data) this.renderDetail(); }
    }
    dirty() { return !!(this.mode === 'claim' && this.claimNote?.input.value||this.onsiteDirty||this.editor?.dirty()||this.editor?.pending); }
    back() {
      if (this.busy) return;
      if(this.editor){this.editor.leave('queue');return;}
      if (this.dirty()) {
        const d = this.U.dialog('离开当前核验', { drawer: false }); d.body.append(this.U.notice('当前输入尚未提交。可以继续编辑，或放弃本次输入返回任务。'));
        d.actions.append(this.U.button('继续编辑', d.finish), this.U.button('放弃说明并返回', () => { this.notes.delete(this.currentTask); d.finish(); frappe.set_route('rehab-treatment-workstation', 'queue'); })); return;
      }
      if (this.mode !== 'queue') frappe.set_route('rehab-treatment-workstation', 'queue'); else frappe.set_route('rehab-patient-list');
    }
    archive(data) { frappe.route_options = { rehab_list_patient: data.identity.patient, rehab_list_encounter: data.visit.key || 'all', ...(data.episode ? { rehab_list_episode: data.episode } : {}) }; frappe.set_route('rehab-patients', data.identity.patient, 'overview'); }
    specialty(row) { if (row?.tcm?.state === 'published') frappe.set_route('rehab-care', row.name); }
  }
  window.RehabTreatmentWorkstation = Workstation;
})();

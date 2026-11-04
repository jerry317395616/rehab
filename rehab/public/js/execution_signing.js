(() => {
  'use strict';
  class ExecutionSigning {
    constructor(app, data) { this.app = app; this.data = data; this.U = app.U; this.state = data.execution_document_state || {}; }
    openDocument() {
      const doc = this.state.document;
      if (doc?.can_open) frappe.set_route('rehab-consents', 'case', doc.name);
    }
    bindDocument() { frappe.set_route('rehab-consents', 'execution', this.data.execution_state.execution.name); }
    patientInfo() {
      const U = this.U, d = U.dialog('患者本人确认', { drawer: false });
      d.body.append(U.notice('患者须使用医院核对并授权的本人账号，阅读本版本文书后确认或拒绝。工作人员不能代患者签名。'),
        U.pairs([['患者', this.data.identity.patient_name], ['文书', this.state.document?.name || '尚未绑定'], ['文书摘要', this.state.document?.snapshot_digest || '尚未生成固定版本']]));
      d.actions.append(U.button('已了解', d.finish));
    }
    render() {
      const U = this.U, E = U.E, s = this.state, current = s.document, run = this.data.execution_state.execution;
      if (!s.source) { this.app.detail.append(U.notice(s.reason || '待签文书来源尚未核对，请重新读取。', true)); return; }
      const src = current?.source || s.source, execution = src.execution || {}, summary = U.card('待签执行摘要');
      const patientName=current?.patient_name||this.data.identity.patient_name,actorName=current?.parties?.find(p=>p.party==='Therapist')?.name||s.actor_name;
      const unboundLabel=({Missing:'尚未绑定固定版本',Restricted:'文书需独立权限核对',Stale:'关联来源已变化',Ambiguous:'多份文书关联需核对',Legacy:'原任务旧版文书需核对'})[s.binding_status]||(s.can_create?'尚未绑定固定版本':'文书关联待核对');
      const paper = E('article', 'rv-ws-document');
      paper.append(E('p', 'rv-caption', src.company), E('h3', '', '待签执行摘要'),
        E('p', 'rv-caption', current ? '文书：' + current.name + ' / 模板 V' + current.version + ' · ' + ({ Open: '待本人采集', Collected: '已收齐采集，未验签', Declined: '已拒绝', Withdrawn: '已撤回', Cancelled: '已关闭' }[current.status] || '待核对') : '文书：'+unboundLabel+' · 实际结束已登记 · 费用独立核对'),
        E('hr'), E('p', '', '任务 ' + src.treatment_task + '；执行 ' + src.name + '；医嘱 ' + src.rehab_order + '。'),
        E('p', '', '患者 ' + patientName + '；' + src.therapy_type + '；实际 ' + execution.actual_start + ' 至 ' + execution.actual_end + '；完成 ' + execution.amount + ' ' + execution.unit + '。'),
        E('p', '', '执行者 ' + actorName + '；地点 ' + execution.actual_location + '。'),
        E('p', '', '实际执行结果：' + execution.result), E('p', '', '患者反应：' + execution.reaction));
      if (execution.end_entry_reason) paper.append(E('p', '', '实际时间补录说明：' + execution.end_entry_reason));
      for (const row of src.observations || []) paper.append(E('p', '', '过程观察 ' + row.observed_at + '：' + row.content));
      if (current) paper.append(E('h4', '', current.title), E('p', 'rv-ws-preserve', current.body), E('p', 'rv-caption', '文书摘要：' + current.snapshot_digest));
      summary.body.append(paper); this.app.detail.append(summary.root);
      if (s.reason) this.app.detail.append(U.notice(s.reason, true));
      const signatures = U.card('签署与确认'), table = E('table', 'rv-table'), header = E('tr'), body = E('tbody');
      for (const label of ['角色', '人员', '方式', '当前状态', '操作']) header.append(E('th', '', label));
      const head = E('thead'); head.append(header); table.append(head);
      const parties = current?.parties || [
        { party: 'Therapist', role: '执行治疗师', name: s.actor_name, method: '本人签署', status: unboundLabel },
        { party: 'Patient', role: '患者确认', name: this.data.identity.patient_name, method: '患者本人确认', status: unboundLabel }
      ];
      for (const p of parties) {
        const row = E('tr');
        for (const value of [p.role, p.name, p.method]) row.append(E('td', '', value));
        const status = E('td'); status.append(U.badge(p.status, 'amber')); row.append(status);
        const action = E('td');
        if (current?.can_open) {
          if (p.own) action.append(U.button('本人签署', () => this.openDocument()));
          else if (p.party === 'Patient') action.append(U.button('本人确认要求', () => this.patientInfo()));
          else action.append(E('span', 'rv-caption', '由该人员本人办理'));
        } else action.append(E('span', 'rv-caption', '绑定固定版本后办理'));
        row.append(action); body.append(row);
      }
      table.append(body); const scroll = E('div', 'rv-table-wrap'); scroll.append(table); signatures.body.append(scroll); this.app.detail.append(signatures.root);
      const axes = U.card('独立业务状态');
      axes.body.append(U.pairs([['实际执行', '实际结束已登记 · ' + run.name], ['临床文书', current ? current.name + ' / 模板 V' + current.version : '尚未绑定待签文书'],
        ['验签', 'CA尚未接入；采集记录不等于已验证签名'], ['归档', s.archive?.label || '归档回执待核对'], ['费用', s.fee?.label || '费用结果待独立核对']]));
      for (const r of s.native_records || []) axes.body.append(U.button(r.status + ' · ' + r.name, () => frappe.set_route('Form', 'Therapy Session', r.name)));
      for (const bill of s.local_bills || []) axes.body.append(U.button('本地收费单 · ' + bill.name + ' · ' + bill.status, () => frappe.set_route('Form', 'Sales Invoice', bill.name)));
      axes.body.append(U.notice('本地收费单、HIS收费回执和归档回执分别核对。查询及跳转不会重建执行或发送收费。')); this.app.detail.append(axes.root);
    }
    renderActions() {
      const U = this.U, s = this.state, doc = s.document;
      if (s.can_create) this.app.actions.append(U.button('绑定待签文书', () => this.bindDocument(), true));
      const sign = U.button('进入本人签署', () => this.openDocument(), !s.can_create);
      sign.disabled = !doc?.can_open || !doc.fresh || !doc.current_party || doc.status !== 'Open'; sign.title = s.reason || ''; this.app.actions.append(sign);
      const result = U.button('签署后查看结果', () => this.app.open(this.data.task.name, 'completion'));
      result.disabled = !s.can_result; result.title = s.reason || '须完成当前文书的必需签署及验证。'; this.app.actions.append(result,
        U.button('重新核对状态', () => this.app.open(this.data.task.name, 'signing')),
        U.button('返回记录', () => this.app.open(this.data.task.name, 'recorded')),
        U.button('返回我的任务', () => this.app.back()));
    }
  }
  window.RehabExecutionSigning = ExecutionSigning;
})();

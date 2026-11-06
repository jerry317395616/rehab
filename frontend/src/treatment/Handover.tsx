import { Card, Checkbox, Form, Input, InputNumber, Select, Space, Tabs, Typography } from 'antd';
import { useState } from 'react';
import type { Row } from '../services/types';
import {
  Button,
  ClinicalDate,
  ClinicalDrawer,
  CompactTable,
  EvidenceTimeline,
  Loading,
  Notice,
  PaginationBar,
  PreviewEvidence,
  type Props,
  QueryBar,
  RecordIdentity,
  required,
  State,
  stamp,
  T,
  TaskFacts,
  TextAreaField,
  useTreatmentPage,
} from './Support';

export function Handover(ctx: Props) {
  const p = useTreatmentPage('04', ctx);
  const { c, current } = p;
  const [pane, setPane] = useState('');
  const [preview, setPreview] = useState<Row>();
  const [selection, setSelection] = useState<Row>();
  const [interruptDraft, setInterruptDraft] = useState<Row>();
  const [form] = Form.useForm();
  const task = current?.task;
  const interruption = current?.interruption;
  const transfers: Row[] = current?.transfers || (current?.transfer ? [current.transfer] : []);
  const transfer = transfers.find((v) => v.request?.name === p.selectedTransfer) || transfers[0];
  const close = () => {
    setPane('');
    setPreview(undefined);
    c.setDirty(false);
  };
  const start = async (kind: string) => {
    form.resetFields();
    setPreview(undefined);
    setSelection(undefined);
    if (['single', 'future'].includes(kind)) {
      const data = await T('preview', { menu: '04', action: 'transfer_options', data: { name: task?.name } });
      setSelection(data);
      form.setFieldsValue({
        mode: kind === 'single' ? 'single' : 'remaining',
        range_scope: kind === 'single' ? 'order' : 'episode-project',
        episode: ctx.episode || data.episodes?.[0]?.name,
        effective_from: task?.starts_at,
      });
    }
    if (kind === 'interrupt') {
      setInterruptDraft(current?.interrupt_draft);
      form.setFieldsValue(current?.interrupt_draft?.content || { time_mode: 'Now' });
    }
    if (kind === 'makeup') {
      setSelection(await T('preview', { menu: '04', action: 'makeup_options', data: { name: task?.name } }));
      form.setFieldValue('rehab_order', task?.rehab_order);
    }
    if (kind === 'cancel') {
      const data = await T('preview', { menu: '04', action: 'change_options', data: { name: task?.name } });
      setSelection(data);
      form.setFieldsValue({ episode: ctx.episode || data.episodes?.[0]?.name });
    }
    setPane(kind);
  };
  const transferData = async () => {
    const v = await form.validateFields();
    return {
      name: task?.name,
      expected_modified: task?.modified,
      assigned_to: v.assigned_to,
      episode: v.episode,
      mode: v.mode,
      range_scope: v.range_scope,
      effective_from: v.effective_from || null,
      effective_to: v.effective_to || null,
      therapy_team: v.therapy_team || null,
      expected_assignment_token: selection?.assignment_token || null,
    };
  };
  const saveInterruptionDraft = async () => {
    const result = await c.perform('interrupt_save', {
      name: task?.name,
      expected_modified: interruption?.execution?.modified,
      draft_name: interruptDraft?.name || '',
      draft_modified: interruptDraft?.modified || '',
      content: form.getFieldsValue(true),
    });
    setInterruptDraft(result.record || result);
    c.setDirty(false);
    p.refresh();
  };
  const submit = async () => {
    const v = await form.validateFields();
    if (['single', 'future'].includes(pane)) {
      await c.perform('handover_request', {
        ...(await transferData()),
        preview_token: preview?.preview_token,
        reason: v.reason,
        handoff: v.handoff,
      });
    } else if (pane === 'accept') {
      if (!transfer) throw new Error('请先选择当前交接申请。');
      await T('preview', {
        menu: '04',
        action: 'accept',
        data: { name: transfer.request.name, expected_digest: transfer.request.source_digest, confirmed: 1 },
      });
      await c.perform('handover_accept', {
        name: transfer.request.name,
        expected_digest: transfer.request.source_digest,
        acknowledged: v.acknowledged ? 1 : 0,
      });
    } else if (pane === 'reject') {
      if (!transfer) throw new Error('请先选择当前交接申请。');
      await c.perform('handover_reject', {
        name: transfer.request.name,
        expected_digest: transfer.request.source_digest,
        reason_category: v.reason_category,
        reason: v.reason,
        suggested_at: v.suggested_at || null,
      });
    } else if (pane === 'interrupt') {
      await c.perform('interrupt_submit', {
        name: task?.name,
        draft_name: interruptDraft?.name || '',
        draft_modified: interruptDraft?.modified || '',
        expected_modified: interruption?.execution?.modified,
        receiver: v.receiver,
        reason: v.reason,
        handling: v.handling,
        amount: v.amount,
        unit: v.unit,
        result: v.result,
        reaction: v.reaction,
        time_mode: v.time_mode,
        actual_end: v.actual_end || '',
        entry_reason: v.entry_reason || '',
      });
    } else if (pane === 'receive') {
      await c.perform('interrupt_receive', { name: task?.name, acknowledged: v.acknowledged ? 1 : 0 });
    } else if (pane === 'review') {
      await c.perform('interrupt_review', {
        name: task?.name,
        expected_review: interruption?.review?.name || '',
        decision: v.decision,
        content: v.content,
        acknowledged: v.acknowledged ? 1 : 0,
      });
    } else if (pane === 'handling') {
      await c.perform('interrupt_save_handling', {
        name: task?.name,
        review_event: interruption?.review?.name,
        content: v.content,
      });
    } else if (pane === 'makeup') {
      await c.perform('interrupt_makeup', {
        name: task?.name,
        review_event: interruption?.review?.name,
        rehab_order: v.rehab_order,
        assigned_to: v.assigned_to,
        starts_at: v.starts_at,
        ends_at: v.ends_at,
        room: v.room,
        equipment: v.equipment || null,
        therapy_team: v.therapy_team || null,
        content: v.content,
        risk_acknowledged: v.risk_acknowledged ? 1 : 0,
      });
    } else if (pane === 'cancel') {
      await c.perform('appointment_cancel', {
        name: task?.name,
        expected_modified: task?.modified,
        episode: v.episode,
        next_step: v.next_step,
        reason: v.reason,
        notice_text: v.notice_text || '',
        preview_token: preview?.preview_token,
        acknowledged: v.acknowledged ? 1 : 0,
        targets_confirmed: v.targets_confirmed ? 1 : 0,
      });
    }
    close();
    p.refresh();
  };
  const titles: Record<string, string> = {
    single: '单次任务转派申请',
    future: '长期转派范围与未来任务预览',
    accept: '接收交接与责任确认',
    reject: '拒绝交接并说明',
    interrupt: '执行中断与已发生事实登记',
    receive: '本人接收中断交接',
    review: '中断专业复核',
    handling: '保存后续处理意见',
    makeup: '建立关联补做任务',
    cancel: '取消本次预约影响确认',
  };
  const listRows = p.list.data?.rows || [];
  return (
    <div data-testid="treatment-handover">
      {p.selected ? (
        <Loading busy={p.source.busy} error={p.source.error} retry={p.source.reload}>
          {task && (
            <>
              <RecordIdentity
                record={{
                  ...task,
                  encounter_key: current?.encounter_key || ctx.encounter,
                  patient_episode: current?.patient_episode || ctx.episode,
                }}
              />
              <div className="treatment-support-actions">
                <Button onClick={() => p.open()}>返回交接队列</Button>
                <Button onClick={() => p.refresh()}>刷新状态</Button>
                <Button onClick={() => c.go(`/04/06?task=${encodeURIComponent(task.name)}`)}>
                  查看实际执行
                </Button>
              </div>
              <Notice title="转派由接收人本人确认后生效，原责任和已执行身份持续保留。取消预约、暂停疗程与执行中断分别办理。" />
              <div className="treatment-support-layout">
                <Card title="当前任务与原始医嘱">
                  <TaskFacts task={task} order={current?.order} />
                  <div className="treatment-support-actions">
                    <Button
                      disabled={current?.can_transfer === false}
                      type="primary"
                      onClick={() => start('single')}
                    >
                      发起单次转派
                    </Button>
                    <Button disabled={current?.can_transfer === false} onClick={() => start('future')}>
                      长期转派
                    </Button>
                    <Button disabled={!interruption?.can_register} onClick={() => start('interrupt')}>
                      登记执行中断
                    </Button>
                    <Button
                      onClick={() => c.go(`/04/01?task=${encodeURIComponent(task.name)}&action=reschedule`)}
                    >
                      改约与资源核验
                    </Button>
                    <Button danger disabled={current?.can_cancel === false} onClick={() => start('cancel')}>
                      取消本次预约
                    </Button>
                  </div>
                </Card>
                <Card title="临床对象与责任">
                  <p>患者：{task.patient_name}</p>
                  <p>本次就诊：{current?.encounter_key || ctx.encounter || '—'}</p>
                  <p>康复疗程：{current?.patient_episode || ctx.episode || '—'}</p>
                  <State value={task.status} />
                  <div className="treatment-support-actions">
                    <Button
                      onClick={() =>
                        c.go(
                          `/02/03?p=${encodeURIComponent(task.patient)}&enc=${encodeURIComponent(current?.encounter_key || ctx.encounter)}&ep=${encodeURIComponent(current?.patient_episode || ctx.episode)}`,
                        )
                      }
                    >
                      暂停范围与恢复
                    </Button>
                  </div>
                </Card>
              </div>
              <Tabs
                className="treatment-support-gap"
                items={[
                  {
                    key: 'handoff',
                    label: '交接申请与接收',
                    children: (
                      <Card title="实际交接记录">
                        <CompactTable
                          dataSource={transfers.map((r) => ({ ...r, name: r.request.name }))}
                          columns={[
                            { title: '申请', dataIndex: 'name' },
                            { title: '原责任人', render: (_: any, r: Row) => r.request.from_name },
                            { title: '接收人', render: (_: any, r: Row) => r.request.receiver_name },
                            { title: '状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
                            {
                              title: '操作',
                              render: (_: any, r: Row) => (
                                <Button onClick={() => p.open(task.name, r.name)}>核对交接</Button>
                              ),
                            },
                          ]}
                        />
                        {transfer && (
                          <>
                            <Typography.Title level={5}>
                              {transfer.request.name} · {transfer.request.receiver_name}
                            </Typography.Title>
                            <p className="treatment-support-prose">{transfer.request.reason}</p>
                            <p className="treatment-support-prose">{transfer.request.handoff}</p>
                            {transfer.source_changed && (
                              <Notice
                                warning
                                title="原任务、医嘱或范围已发生变化；接收前须刷新并重新核验。"
                              />
                            )}
                            <PreviewEvidence value={{ tasks: transfer.tasks }} />
                            <div className="treatment-support-actions">
                              <Button
                                type="primary"
                                disabled={!transfer.can_receive || transfer.source_changed}
                                onClick={() => start('accept')}
                              >
                                本人确认接收
                              </Button>
                              <Button disabled={!transfer.can_receive} onClick={() => start('reject')}>
                                拒绝并说明
                              </Button>
                            </div>
                            {transfer.decision && (
                              <EvidenceTimeline
                                rows={[
                                  {
                                    ...transfer.decision,
                                    title:
                                      transfer.decision.decision === 'Accepted' ? '本人确认接收' : '拒绝交接',
                                    event_time: transfer.decision.creation,
                                  },
                                ]}
                              />
                            )}
                          </>
                        )}
                      </Card>
                    ),
                  },
                  {
                    key: 'interrupt',
                    label: '中断复核与后续安排',
                    children: (
                      <Card title="已发生执行事实">
                        {interruption ? (
                          <>
                            <TaskFacts
                              task={task}
                              order={current?.order}
                              extra={[
                                {
                                  key: 'actual',
                                  label: '实际起止',
                                  children: `${stamp(interruption.execution?.actual_start)} → ${stamp(interruption.execution?.actual_end)}`,
                                },
                                {
                                  key: 'amount',
                                  label: '已发生部分量',
                                  children: `${interruption.execution?.amount ?? '—'} ${interruption.execution?.unit || ''}`,
                                },
                              ]}
                            />
                            <p>{interruption.handoff?.reason}</p>
                            <p>{interruption.handoff?.handling}</p>
                            <Notice
                              warning
                              title="未做部分不能补记为已完成。专业复核和补做排程分别留存，新补做任务关联原任务。"
                            />
                            <div className="treatment-support-actions">
                              <Button disabled={!interruption.can_receive} onClick={() => start('receive')}>
                                接收中断交接
                              </Button>
                              <Button disabled={!interruption.can_review} onClick={() => start('review')}>
                                专业复核
                              </Button>
                              <Button
                                disabled={!interruption.can_manage || !interruption.review}
                                onClick={() => start('handling')}
                              >
                                仅保存处理意见
                              </Button>
                              <Button
                                type="primary"
                                disabled={!interruption.can_makeup}
                                onClick={() => start('makeup')}
                              >
                                创建关联补做任务
                              </Button>
                            </div>
                            <EvidenceTimeline rows={interruption.events} />
                            {interruption.makeup_task && (
                              <Button
                                onClick={() =>
                                  c.go(`/04/01?task=${encodeURIComponent(interruption.makeup_task)}`)
                                }
                              >
                                查看补做安排 {interruption.makeup_task}
                              </Button>
                            )}
                          </>
                        ) : (
                          <Notice title="当前任务尚无执行中断事实。" />
                        )}
                      </Card>
                    ),
                  },
                  {
                    key: 'history',
                    label: '责任时间轴',
                    children: (
                      <Card title="责任变化与实际办理证据">
                        <EvidenceTimeline rows={current?.events} />
                      </Card>
                    ),
                  },
                ]}
              />
            </>
          )}
        </Loading>
      ) : (
        <>
          <Tabs
            activeKey={p.view}
            onChange={p.setView}
            items={[
              { key: 'all', label: '待办理' },
              { key: 'mine', label: '待本人接收' },
              { key: 'interrupted', label: '中断复核' },
              { key: 'history', label: '历史记录' },
            ]}
          />
          <QueryBar value={p.filters.search} onSearch={(search) => p.change({ search })}>
            <ClinicalDate
              aria-label="交接日期起"
              value={p.filters.starts_on}
              onChange={(v) => p.change({ starts_on: v })}
            />
            <ClinicalDate
              aria-label="交接日期止"
              value={p.filters.ends_on}
              onChange={(v) => p.change({ ends_on: v })}
            />
            <Button onClick={p.list.reload}>刷新队列</Button>
          </QueryBar>
          <Loading busy={p.list.busy} error={p.list.error} retry={p.list.reload}>
            <Card title="交接与异常处理队列">
              <CompactTable
                dataSource={listRows}
                rowKey={(r: Row) => `${r.kind || 'Task'}|${r.name}|${r.transfer_request || ''}`}
                columns={[
                  { title: '患者', dataIndex: 'patient_name' },
                  {
                    title: '事项 / 原任务',
                    render: (_: any, r: Row) => (
                      <>
                        <div>{r.title || r.kind || r.therapy_type}</div>
                        <Typography.Text type="secondary">
                          {r.task || r.source_task || r.treatment_task || r.name}
                        </Typography.Text>
                      </>
                    ),
                  },
                  {
                    title: '原责任人',
                    render: (_: any, r: Row) =>
                      r.from_name ||
                      r.assigned_name ||
                      r.assigned_to_name ||
                      r.actor_name ||
                      r.responsible_name ||
                      '—',
                  },
                  { title: '接收人', dataIndex: 'receiver_name' },
                  { title: '当前状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
                  {
                    title: '操作',
                    render: (_: any, r: Row) => (
                      <Button
                        type="link"
                        onClick={() =>
                          p.open(
                            r.task || r.source_task || r.treatment_task || r.name,
                            r.transfer_request || (r.request ? r.request.name : ''),
                          )
                        }
                      >
                        查看并办理
                      </Button>
                    ),
                  },
                ]}
              />
              <PaginationBar data={p.list.data} page={p.page} onChange={p.setPage} />
            </Card>
          </Loading>
        </>
      )}
      <ClinicalDrawer
        title={titles[pane] || '交接办理'}
        open={!!pane}
        form={form}
        draft={pane === 'interrupt' ? saveInterruptionDraft : undefined}
        onClose={close}
        footer={
          <Space>
            {pane === 'interrupt' && (
              <Button loading={c.writing} onClick={saveInterruptionDraft}>
                保存过程记录草稿
              </Button>
            )}
            {['single', 'future'].includes(pane) && (
              <Button
                onClick={async () =>
                  setPreview(
                    await T('preview', { menu: '04', action: 'transfer', data: await transferData() }),
                  )
                }
              >
                预览未来任务与冲突
              </Button>
            )}
            {pane === 'cancel' && (
              <Button
                onClick={async () => {
                  const v = await form.validateFields(['episode', 'next_step', 'reason']);
                  setPreview(
                    await T('preview', {
                      menu: '04',
                      action: 'cancel',
                      data: {
                        name: task?.name,
                        expected_modified: task?.modified,
                        episode: v.episode,
                        next_step: v.next_step,
                      },
                    }),
                  );
                }}
              >
                预览取消范围与通知对象
              </Button>
            )}
            <Button
              type="primary"
              danger={pane === 'cancel'}
              loading={c.writing}
              disabled={['single', 'future', 'cancel'].includes(pane) && !preview?.preview_token}
              onClick={submit}
            >
              {pane === 'cancel'
                ? '确认取消本次预约'
                : pane === 'makeup'
                  ? '建立关联新任务'
                  : pane === 'interrupt'
                    ? '提交中断并交接'
                    : '确认提交'}
            </Button>
          </Space>
        }
      >
        <Form
          form={form}
          layout="vertical"
          onValuesChange={(changes) => {
            c.setDirty(true);
            if (
              ['single', 'future'].includes(pane) ||
              (pane === 'cancel' && ('episode' in changes || 'next_step' in changes))
            )
              setPreview(undefined);
          }}
        >
          {['single', 'future'].includes(pane) && (
            <>
              <Notice title="只办理明确选中的患者、疗程、项目和未来任务；接收前保留原责任。" />
              <Form.Item name="mode" hidden>
                <Input />
              </Form.Item>
              <Form.Item name="range_scope" hidden>
                <Input />
              </Form.Item>
              <Form.Item name="episode" label="本次康复疗程" rules={required}>
                <Select
                  options={selection?.episodes?.map((r: Row) => ({
                    value: r.name,
                    label: r.title || r.name,
                  }))}
                />
              </Form.Item>
              <Form.Item name="assigned_to" label="接收治疗师" rules={required}>
                <Select
                  showSearch
                  optionFilterProp="label"
                  options={selection?.therapists?.map((r: Row) => ({
                    value: r.name,
                    label: r.full_name || r.label || r.employee_name || '姓名待核对',
                  }))}
                />
              </Form.Item>
              {pane === 'future' && (
                <div className="treatment-support-form-grid">
                  <Form.Item name="effective_from" label="生效时间" rules={required}>
                    <ClinicalDate time />
                  </Form.Item>
                  <Form.Item name="effective_to" label="范围截止时间">
                    <ClinicalDate time />
                  </Form.Item>
                </div>
              )}
              <TextAreaField name="reason" label="转派原因" />
              <TextAreaField name="handoff" label="风险与交接事项" />
              <PreviewEvidence value={preview} />
            </>
          )}
          {pane === 'accept' && (
            <>
              <Notice
                warning
                title="请逐项核对原任务、风险、已发生事实和时间。提交后再次核验资质及资源，状态变化时停止接收。"
              />
              <PreviewEvidence value={{ tasks: transfer?.tasks }} />
              <Form.Item
                name="acknowledged"
                valuePropName="checked"
                rules={[
                  {
                    validator: (_, v) =>
                      v ? Promise.resolve() : Promise.reject(new Error('请本人阅读并确认')),
                  },
                ]}
              >
                <Checkbox>本人已阅读交接，确认承担所列任务责任</Checkbox>
              </Form.Item>
            </>
          )}
          {pane === 'reject' && (
            <>
              <Form.Item name="reason_category" label="拒绝类别" rules={required}>
                <Select
                  options={['时间冲突', '资质范围不符', '临床条件改变', '其他具体原因'].map((v) => ({
                    value: v,
                    label: v,
                  }))}
                />
              </Form.Item>
              <TextAreaField name="reason" label="具体原因与冲突说明" />
              <Form.Item name="suggested_at" label="建议可用时间">
                <ClinicalDate time />
              </Form.Item>
              <Notice title="拒绝不取消原临床任务，原责任人与组长继续安排。" />
            </>
          )}
          {pane === 'interrupt' && (
            <>
              <Notice warning title="保留实际开始时间和已完成部分；这里只登记事实，不自动允许恢复。" />
              <div className="treatment-support-form-grid">
                <Form.Item name="amount" label="已完成实际量" rules={required}>
                  <InputNumber min={0} />
                </Form.Item>
                <Form.Item name="unit" label="计量单位" rules={required}>
                  <Select
                    options={(interruption?.units || []).map((r: any) =>
                      typeof r === 'string' ? { value: r, label: r } : r,
                    )}
                  />
                </Form.Item>
              </div>
              <TextAreaField name="reason" label="中断原因与事实" />
              <TextAreaField name="result" label="已发生治疗内容" />
              <TextAreaField name="reaction" label="患者实际反应" />
              <TextAreaField name="handling" label="现场处理与待交接事项" />
              <Form.Item name="receiver" label="负责医护接收人" rules={required}>
                <Select options={interruption?.receivers} />
              </Form.Item>
              <Form.Item name="time_mode" label="中断时间口径" rules={required}>
                <Select
                  options={[
                    { value: 'Now', label: '按当前院内时间登记' },
                    { value: 'Recorded', label: '补录实际中断时间' },
                  ]}
                />
              </Form.Item>
              <Form.Item noStyle shouldUpdate>
                {() =>
                  form.getFieldValue('time_mode') !== 'Now' && (
                    <>
                      <Form.Item name="actual_end" label="实际中断时间" rules={required}>
                        <ClinicalDate time />
                      </Form.Item>
                      <TextAreaField name="entry_reason" label="补录原因与原始依据" />
                    </>
                  )
                }
              </Form.Item>
            </>
          )}
          {['receive', 'review'].includes(pane) && (
            <Form.Item
              name="acknowledged"
              valuePropName="checked"
              rules={[
                { validator: (_, v) => (v ? Promise.resolve() : Promise.reject(new Error('须本人确认'))) },
              ]}
            >
              <Checkbox>本人已核对原实际时间、部分量、反应和交接事实</Checkbox>
            </Form.Item>
          )}
          {pane === 'review' && (
            <>
              <Form.Item name="decision" label="专业复核结论" rules={required}>
                <Select
                  options={(
                    current?.interruption_decisions || [
                      { value: 'Hold', label: '暂停并进一步评估' },
                      { value: 'AllowMakeup', label: '允许另建补做任务' },
                      { value: 'NoFurther', label: '本次不再补做' },
                    ]
                  ).map((r: any) => (typeof r === 'string' ? { value: r, label: r } : r))}
                />
              </Form.Item>
              <TextAreaField name="content" label="复核意见及后续依据" />
            </>
          )}
          {pane === 'handling' && <TextAreaField name="content" label="本次后续处理意见" />}
          {pane === 'makeup' && (
            <>
              <Notice title="新任务只安排未来治疗，不补造过去执行。保存时重新核对医嘱、风险、人员资质和资源。" />
              <Form.Item name="rehab_order" label="补做依据医嘱" rules={required}>
                <Input readOnly />
              </Form.Item>
              <Form.Item name="assigned_to" label="治疗师" rules={required}>
                <Select
                  options={selection?.therapists?.map((r: Row) => ({
                    value: r.name,
                    label: r.full_name || r.label || r.employee_name || '姓名待核对',
                  }))}
                />
              </Form.Item>
              <div className="treatment-support-form-grid">
                <Form.Item name="starts_at" label="新任务开始时间" rules={required}>
                  <ClinicalDate time />
                </Form.Item>
                <Form.Item name="ends_at" label="新任务结束时间" rules={required}>
                  <ClinicalDate time />
                </Form.Item>
              </div>
              <Form.Item name="room" label="场地" rules={required}>
                <Select
                  options={selection?.resources
                    ?.filter((r: Row) => r.resource_type === 'Room' || r.kind === 'Room')
                    .map((r: Row) => ({ value: r.name, label: r.resource_name || r.label || r.name }))}
                />
              </Form.Item>
              <Form.Item name="equipment" label="设备">
                <Select
                  allowClear
                  options={selection?.resources
                    ?.filter((r: Row) => r.resource_type === 'Equipment' || r.kind === 'Equipment')
                    .map((r: Row) => ({ value: r.name, label: r.resource_name || r.label || r.name }))}
                />
              </Form.Item>
              <TextAreaField name="content" label="补做依据与处理说明" />
              <Form.Item
                name="risk_acknowledged"
                valuePropName="checked"
                rules={[
                  { validator: (_, v) => (v ? Promise.resolve() : Promise.reject(new Error('请核对风险'))) },
                ]}
              >
                <Checkbox>已按最新医师复核核对补做条件与当前风险</Checkbox>
              </Form.Item>
            </>
          )}
          {pane === 'cancel' && (
            <>
              <Form.Item name="episode" label="本次康复疗程" rules={required}>
                <Select
                  options={selection?.episodes?.map((r: Row) => ({
                    value: r.name,
                    label: r.title || r.name,
                  }))}
                />
              </Form.Item>
              <Form.Item name="next_step" label="取消后的去向" rules={required}>
                <Select
                  options={[
                    { value: 'Replan', label: '待重新排程' },
                    { value: 'MedicalReview', label: '交由医师复核' },
                    { value: 'NoFurther', label: '本次无需再安排' },
                  ]}
                />
              </Form.Item>
              <PreviewEvidence
                value={{
                  ...preview,
                  rows: preview?.impacts?.map((r: Row) => ({
                    name: r.object,
                    before: r.current,
                    after: r.handling,
                  })),
                }}
              />
              {preview?.targets && (
                <Card size="small" title="本次实际通知对象">
                  {preview.targets.map((r: Row) => (
                    <p key={r.user}>
                      {r.name} · {r.role}
                    </p>
                  ))}
                </Card>
              )}
              <TextAreaField name="notice_text" label="通知说明" required={false} />
              <Form.Item
                name="targets_confirmed"
                valuePropName="checked"
                rules={[
                  {
                    validator: (_, v) =>
                      v ? Promise.resolve() : Promise.reject(new Error('请核对通知对象')),
                  },
                ]}
              >
                <Checkbox>已逐项核对本次通知对象</Checkbox>
              </Form.Item>
              <Notice warning title="只取消本次未开始预约，不停止医嘱、不删除历史；已开始执行需办理中断。" />
              <TextAreaField name="reason" label="取消具体原因" />
              <Form.Item
                name="acknowledged"
                valuePropName="checked"
                rules={[
                  { validator: (_, v) => (v ? Promise.resolve() : Promise.reject(new Error('请核对范围'))) },
                ]}
              >
                <Checkbox>已确认仅取消当前预约</Checkbox>
              </Form.Item>
            </>
          )}
        </Form>
      </ClinicalDrawer>
    </div>
  );
}

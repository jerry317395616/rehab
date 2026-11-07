import {
  Card,
  Checkbox,
  Descriptions,
  Form,
  Input,
  InputNumber,
  Select,
  Space,
  Statistic,
  Tabs,
  Tag,
  Typography,
} from 'antd';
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
  ReceiptEvidence,
  RecordIdentity,
  required,
  StaffPicker,
  State,
  stamp,
  T,
  TaskFacts,
  TextAreaField,
  useTreatmentPage,
} from './Support';

const exportFields = [
  { value: 'patient', label: '患者编码' },
  { value: 'patient_name', label: '患者姓名（按权限）' },
  { value: 'task', label: '原任务编号' },
  { value: 'therapy_type', label: '治疗项目' },
  { value: 'actual_start', label: '实际开始时间' },
  { value: 'actual_end', label: '实际结束时间' },
  { value: 'amount', label: '实际量' },
  { value: 'unit', label: '计量单位' },
  { value: 'actor_name', label: '实际执行人' },
  { value: 'status', label: '执行状态' },
  { value: 'reason', label: '未完成原因' },
];
export function Records(ctx: Props) {
  const p = useTreatmentPage('06', ctx);
  const { c, current } = p;
  const [pane, setPane] = useState('');
  const [target, setTarget] = useState<Row>();
  const [preview, setPreview] = useState<Row>();
  const [output, setOutput] = useState<Row>();
  const [tab, setTab] = useState('detail');
  const [form] = Form.useForm();
  const task = current?.task;
  const execution = current?.execution;
  const close = () => {
    setPane('');
    setPreview(undefined);
    setOutput(undefined);
    c.setDirty(false);
  };
  const open = (kind: string, row?: Row) => {
    setPane(kind);
    setTarget(row);
    setPreview(undefined);
    setOutput(undefined);
    form.resetFields();
    if (kind === 'revision') form.setFieldsValue(row?.content || { correct_amount: false });
    if (kind === 'export')
      form.setFieldsValue({
        fields: ['patient', 'task', 'therapy_type', 'actual_start', 'actual_end', 'amount', 'unit', 'status'],
        mask: 'code_only',
      });
  };
  const revisionData = async (validate = true) => {
    const v = validate ? await form.validateFields() : form.getFieldsValue(true);
    return {
      task: task?.name,
      name: target?.name || '',
      expected_modified: target?.modified || '',
      content: {
        reason: v.reason || '',
        facts: v.facts || '',
        occurred_at: v.occurred_at || '',
        supplement: v.supplement || '',
        correct_amount: !!v.correct_amount,
        ...(v.correct_amount ? { amount: v.amount, unit: v.unit } : {}),
      },
    };
  };
  const saveRevision = async () => {
    const r = await c.perform('record_revision_save', await revisionData(false));
    setTarget(r.record || r);
    c.setDirty(false);
    p.refresh();
  };
  const submit = async () => {
    const v = await form.validateFields();
    if (pane === 'revision') {
      const record = target;
      if (!record?.name || !preview?.token) throw new Error('请先保存草稿并核对本次影响。');
      await c.perform('record_revision_submit', {
        name: record.name,
        expected_modified: record.modified,
        reviewer: v.reviewer,
        note: v.note || '',
        token: preview?.token,
      });
    } else if (pane === 'review') {
      await c.perform('record_revision_review', {
        name: target?.name,
        expected_modified: target?.modified,
        decision: v.decision,
        note: v.note,
        token: preview?.token,
      });
    } else if (pane === 'export') {
      setOutput(
        await c.perform('record_export', {
          filters: p.range,
          fields: v.fields,
          purpose: v.purpose,
          mask: v.mask,
          token: preview?.token,
        }),
      );
      c.setDirty(false);
      return;
    }
    close();
    p.refresh();
  };
  const rows = p.list.data?.rows || [];
  return (
    <div data-testid="treatment-records">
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
                <Button onClick={() => p.open()}>返回执行台账</Button>
                <Button onClick={p.refresh}>刷新原记录</Button>
                <Button onClick={() => setTab('timeline')}>执行时间追溯</Button>
                <Button type="primary" onClick={() => open('revision')}>
                  申请补记修订
                </Button>
                <Button onClick={() => setTab('receipts')}>签署与费用证据</Button>
              </div>
              <Notice title="原医嘱版本、实际执行人和实际量只读追溯。补记建立独立版本，原记录、原签名和账务流水持续保留。" />
              <Tabs
                activeKey={tab}
                onChange={setTab}
                items={[
                  {
                    key: 'detail',
                    label: '单次执行详情',
                    children: (
                      <div className="treatment-support-layout">
                        <Card title="原始执行事实">
                          <TaskFacts task={task} order={current?.order} />
                          <Descriptions
                            className="treatment-support-gap"
                            bordered
                            size="small"
                            column={{ xs: 1, sm: 2 }}
                            items={[
                              { key: 'id', label: '执行编号', children: execution?.name || '尚无实际执行' },
                              ...(current?.record_tcm?.category_name
                                ? [
                                    {
                                      key: 'tcm',
                                      label: '中医分类',
                                      children: (
                                        <Tag color="processing">{current.record_tcm.category_name}</Tag>
                                      ),
                                    },
                                  ]
                                : []),
                              {
                                key: 'status',
                                label: '执行状态',
                                children: <State value={execution?.status} />,
                              },
                              { key: 'start', label: '实际开始', children: stamp(execution?.actual_start) },
                              { key: 'end', label: '实际结束', children: stamp(execution?.actual_end) },
                              ...(execution?.medical_template_snapshot
                                ? [
                                    {
                                      key: 'template',
                                      label: '病历模板',
                                      children: `${execution.medical_template_snapshot.title} V${execution.medical_template_snapshot.revision}`,
                                    },
                                  ]
                                : []),
                              {
                                key: 'amount',
                                label: '实际量',
                                children:
                                  execution?.amount === null || execution?.amount === undefined
                                    ? '未登记'
                                    : `${execution.amount} ${execution.unit || ''}`,
                              },
                              { key: 'actor', label: '实际执行人', children: execution?.actor_name || '—' },
                              {
                                key: 'result',
                                label: '执行内容与结果',
                                children: (
                                  <span className="treatment-support-prose">{execution?.result || '—'}</span>
                                ),
                              },
                              {
                                key: 'reaction',
                                label: '患者实际反应',
                                children: (
                                  <span className="treatment-support-prose">
                                    {execution?.reaction || '—'}
                                  </span>
                                ),
                              },
                              {
                                key: 'reason',
                                label: '未完成具体原因',
                                children: current?.reason || execution?.reason || '—',
                              },
                            ]}
                          />
                        </Card>
                        <Card title="关联临床文书">
                          <CompactTable
                            dataSource={current?.records || []}
                            expandable={{
                              expandedRowRender: (r: Row) => (
                                <p className="treatment-support-prose">
                                  {r.content || r.outcome || r.summary || '完整临床正文按原始记录权限调阅。'}
                                </p>
                              ),
                            }}
                            columns={[
                              { title: '文书编号', dataIndex: 'name' },
                              {
                                title: '中医分类',
                                render: (_: unknown, r: Row) => r.tcm?.category_name || '—',
                              },
                              { title: '版本', dataIndex: 'revision' },
                              { title: '状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
                            ]}
                          />
                        </Card>
                      </div>
                    ),
                  },
                  {
                    key: 'timeline',
                    label: '全流程时间',
                    children: (
                      <div className="treatment-support-layout">
                        <Card title="实际发生与录入时间对照">
                          <EvidenceTimeline rows={current?.timeline} />
                        </Card>
                        <Card title="统计时间口径">
                          <Notice
                            title={
                              current?.time_basis ||
                              '默认按实际发生日期统计；录入、复核、签署和回执时间分别保留。'
                            }
                          />
                          <Descriptions
                            size="small"
                            column={1}
                            items={[
                              {
                                key: 'actual',
                                label: '实际发生日',
                                children: execution?.actual_start?.slice(0, 10) || '—',
                              },
                              {
                                key: 'entry',
                                label: '补录依据',
                                children:
                                  execution?.end_entry_reason || execution?.entry_reason || '无补录说明',
                              },
                              {
                                key: 'recorded',
                                label: '录入时间',
                                children: stamp(execution?.ended_recorded_at || execution?.recorded_at),
                              },
                            ]}
                          />
                        </Card>
                      </div>
                    ),
                  },
                  {
                    key: 'revisions',
                    label: '补记与版本链',
                    children: (
                      <Card title="独立补记、复核与重签">
                        <Notice
                          warning
                          title="修订涉及实际量时需关联费用核对；复核通过不等于已完成 CA 签署。"
                        />
                        <CompactTable
                          dataSource={current?.revisions || []}
                          expandable={{
                            expandedRowRender: (r: Row) => (
                              <>
                                <PreviewEvidence value={r.impact} />
                                <AmendmentFacts value={r} />
                                <EvidenceTimeline rows={r.events} />
                              </>
                            ),
                          }}
                          columns={[
                            { title: '补记编号', dataIndex: 'name' },
                            { title: '版本', dataIndex: 'revision' },
                            { title: '原作者', dataIndex: 'author_name' },
                            { title: '复核人', dataIndex: 'reviewer_name' },
                            { title: '状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
                            {
                              title: '操作',
                              render: (_: any, r: Row) => (
                                <Space>
                                  {['Draft', 'Returned'].includes(r.status) && (
                                    <Button
                                      disabled={r.can_edit === false}
                                      onClick={() =>
                                        r.kind === 'LateEntry'
                                          ? c.go(
                                              `/04/03?task=${encodeURIComponent(task.name)}&action=supplement`,
                                            )
                                          : open('revision', r)
                                      }
                                    >
                                      {r.kind === 'LateEntry' ? '补充原补录' : '继续补记'}
                                    </Button>
                                  )}
                                  {r.status === 'Pending Signature' && (
                                    <Button
                                      disabled={r.can_sign === false}
                                      onClick={async () => {
                                        await c.perform('record_signature_request', {
                                          name: r.name,
                                          expected_modified: r.modified,
                                        });
                                        p.refresh();
                                      }}
                                    >
                                      本人签署与验签
                                    </Button>
                                  )}
                                  {r.status === 'Pending Review' && (
                                    <Button
                                      disabled={r.can_review === false}
                                      onClick={async () => {
                                        open('review', r);
                                        setPreview(
                                          await T('preview', {
                                            menu: '06',
                                            action: 'revision',
                                            data: { name: r.name, task: task.name },
                                          }),
                                        );
                                      }}
                                    >
                                      独立复核
                                    </Button>
                                  )}
                                </Space>
                              ),
                            },
                          ]}
                        />
                      </Card>
                    ),
                  },
                  {
                    key: 'receipts',
                    label: '签署归档与费用证据',
                    children: (
                      <Card title="各环节原始回执">
                        <Notice
                          warning
                          title="缺少费用回执不代表未治疗，请核对原流水；查询不会重复计费。未收到签署或归档回执的环节保持待核实。"
                        />
                        <ReceiptEvidence rows={current?.receipts} />
                        <div className="treatment-support-actions">
                          <Button onClick={p.source.reload}>重新查询原回执</Button>
                          <Button
                            onClick={() => c.go(`/03/04?order=${encodeURIComponent(task.rehab_order)}`)}
                          >
                            查看原医嘱与验签
                          </Button>
                        </div>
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
              { key: 'all', label: '执行台账' },
              { key: 'history', label: '历史记录' },
              { key: 'incomplete', label: '未完成统计' },
              { key: 'revisions', label: '补记复核' },
            ]}
          />
          <QueryBar value={p.filters.search} onSearch={(search) => p.change({ search })}>
            <Input.Search
              aria-label="执行人姓名"
              placeholder="执行人姓名"
              allowClear
              style={{ width: 160 }}
              onSearch={(actor_search) => p.change({ actor_search })}
            />
            <Input.Search
              aria-label="治疗项目检索"
              placeholder="治疗项目"
              allowClear
              style={{ width: 180 }}
              onSearch={(therapy_search) => p.change({ therapy_search })}
            />
            <ClinicalDate
              aria-label="实际日期起"
              value={p.filters.starts_on}
              onChange={(v) => p.change({ starts_on: v })}
            />
            <ClinicalDate
              aria-label="实际日期止"
              value={p.filters.ends_on}
              onChange={(v) => p.change({ ends_on: v })}
            />
            <Select
              aria-label="执行统计时间口径"
              value={p.filters.time_basis || 'actual'}
              style={{ width: 150 }}
              options={[
                { value: 'actual', label: '实际发生日期' },
                { value: 'recorded', label: '录入日期' },
              ]}
              onChange={(time_basis) => p.change({ time_basis })}
            />
            <Button onClick={p.list.reload}>刷新</Button>
            <Button onClick={() => open('export')}>授权导出</Button>
          </QueryBar>
          <Loading busy={p.list.busy} error={p.list.error} retry={p.list.reload}>
            {p.view === 'incomplete' && (
              <>
                <div className="treatment-support-metrics">
                  {(p.list.data?.summary || []).map((r: Row) => (
                    <Card size="small" key={r.reason || r.name}>
                      <Statistic title={r.label || r.reason || '原因缺失待补齐'} value={r.count} />
                      <Button type="link" onClick={() => p.change({ reason: r.reason || '__missing__' })}>
                        查看原任务
                      </Button>
                    </Card>
                  ))}
                </div>
                <Notice title="状态与原因分别统计。缺少原因单列待补齐，不自动归入其他；退费不作为未治疗依据。" />
              </>
            )}
            <Card
              title={
                p.view === 'incomplete'
                  ? '未完成任务与原因明细'
                  : p.view === 'revisions'
                    ? '补记复核记录'
                    : '执行记录台账'
              }
              extra={
                <Typography.Text type="secondary">
                  {p.list.data?.time_basis || '按当前授权范围和所选日期查询'}
                </Typography.Text>
              }
            >
              <CompactTable
                dataSource={rows}
                rowKey={(r: Row) => r.record || r.name}
                columns={[
                  {
                    title: '执行 / 原任务',
                    render: (_: any, r: Row) => (
                      <>
                        <div>{r.execution_name || r.name}</div>
                        <Typography.Text type="secondary">{r.treatment_task || r.task}</Typography.Text>
                      </>
                    ),
                  },
                  { title: '患者', dataIndex: 'patient_name' },
                  {
                    title: '项目',
                    render: (_: unknown, row: Row) => (
                      <Space size={4} wrap>
                        {row.therapy_type}
                        {row.tcm?.category_name && <Tag color="processing">{row.tcm.category_name}</Tag>}
                      </Space>
                    ),
                  },
                  {
                    title: '实际时间',
                    render: (_: any, r: Row) => (
                      <>
                        {stamp(r.actual_start)}
                        <br />
                        {stamp(r.actual_end)}
                      </>
                    ),
                  },
                  {
                    title: '实际量',
                    render: (_: any, r: Row) =>
                      r.amount === undefined || r.amount === null ? '—' : `${r.amount} ${r.unit || ''}`,
                  },
                  {
                    title: '执行人',
                    render: (_: any, r: Row) => r.actor_name || r.author_name || r.assigned_name || '—',
                  },
                  { title: '状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
                  ...(p.view === 'incomplete'
                    ? [{ title: '未完成原因', render: (_: any, r: Row) => r.reason || '原因缺失待补齐' }]
                    : []),
                  {
                    title: '操作',
                    render: (_: any, r: Row) => (
                      <Button
                        type="link"
                        onClick={() => {
                          setTab(p.view === 'revisions' ? 'revisions' : 'detail');
                          p.open(r.record || r.treatment_task || r.task || r.source_name || r.name);
                        }}
                      >
                        查看原始记录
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
        title={
          pane === 'export'
            ? '执行台账导出范围与字段确认'
            : pane === 'review'
              ? '补记独立复核与原值对照'
              : '已签执行文书补记与修订'
        }
        open={!!pane}
        form={form}
        onClose={close}
        draft={pane === 'revision' ? saveRevision : undefined}
        footer={
          <Space>
            {pane === 'revision' && (
              <Button loading={c.writing} onClick={saveRevision}>
                保存补记草稿
              </Button>
            )}
            {['revision', 'export'].includes(pane) && !output?.download_url && (
              <Button
                onClick={async () => {
                  let data: Row;
                  if (pane === 'revision') {
                    const r = await c.perform('record_revision_save', await revisionData());
                    const record = r.record || r;
                    setTarget(record);
                    c.setDirty(false);
                    p.refresh();
                    data = { name: record.name, task: task?.name };
                  } else data = { ...(await form.validateFields()), filters: p.range };
                  setPreview(
                    await T('preview', {
                      menu: '06',
                      action: pane === 'revision' ? 'revision' : 'export',
                      data,
                    }),
                  );
                }}
              >
                {pane === 'revision' ? '保存草稿并核对影响' : '核对导出范围'}
              </Button>
            )}
            {output?.download_url ? (
              <Button type="primary" href={output.download_url}>
                下载本次授权文件
              </Button>
            ) : (
              <Button type="primary" loading={c.writing} disabled={!preview?.token} onClick={submit}>
                {pane === 'export' ? '生成导出文件' : pane === 'review' ? '提交复核意见' : '提交补记复核'}
              </Button>
            )}
          </Space>
        }
      >
        <Form
          form={form}
          layout="vertical"
          onValuesChange={() => {
            c.setDirty(true);
            if (pane !== 'review') setPreview(undefined);
          }}
        >
          {pane === 'revision' && (
            <>
              <Notice
                warning
                title="原执行人身份、原签署时间和原签名不会被覆盖；本次补记独立复核并重新签署。"
              />
              <TextAreaField name="reason" label="具体补记原因" />
              <TextAreaField name="facts" label="原始事实与依据" />
              <Form.Item name="occurred_at" label="事实发生时间" rules={required}>
                <ClinicalDate time />
              </Form.Item>
              <TextAreaField name="supplement" label="补记内容" />
              <Form.Item name="correct_amount" valuePropName="checked">
                <Checkbox>申请更正实际量（需关联费用核对）</Checkbox>
              </Form.Item>
              <Form.Item noStyle shouldUpdate>
                {() =>
                  form.getFieldValue('correct_amount') && (
                    <div className="treatment-support-form-grid">
                      <Form.Item
                        name="amount"
                        label={`拟更正实际量（原 ${execution?.amount ?? '—'} ${execution?.unit || ''}）`}
                        rules={required}
                      >
                        <InputNumber min={0} />
                      </Form.Item>
                      <Form.Item name="unit" label="计量单位" rules={required}>
                        <Select
                          options={(current?.units || [execution?.unit].filter(Boolean)).map((v: any) =>
                            typeof v === 'string' ? { value: v, label: v } : v,
                          )}
                        />
                      </Form.Item>
                    </div>
                  )
                }
              </Form.Item>
              <Form.Item name="reviewer" label="独立复核医师" rules={required}>
                <StaffPicker company={task?.company || ''} professional />
              </Form.Item>
              <TextAreaField name="note" label="提交说明" required={false} />
            </>
          )}
          {pane === 'review' && (
            <>
              <AmendmentFacts value={target} />
              <Form.Item name="decision" label="复核结论" rules={required}>
                <Select
                  options={[
                    { value: 'approve', label: '复核通过，进入重新签署' },
                    { value: 'return', label: '退回补充' },
                  ]}
                />
              </Form.Item>
              <TextAreaField name="note" label="具体复核意见" />
            </>
          )}
          {pane === 'export' && (
            <>
              <Notice title="导出固定当前筛选快照，包含统计口径、字段说明与生成时间；下载时重新校验当前权限。" />
              <Descriptions
                bordered
                size="small"
                column={1}
                items={[
                  {
                    key: 'range',
                    label: '日期范围',
                    children: `${p.filters.starts_on || '默认当前业务日'} → ${p.filters.ends_on || p.filters.starts_on || '默认当前业务日'}`,
                  },
                  {
                    key: 'basis',
                    label: '时间口径',
                    children: p.filters.time_basis === 'recorded' ? '录入日期' : '实际发生日期',
                  },
                  { key: 'patient', label: '患者范围', children: ctx.patient || '当前授权及筛选范围' },
                  {
                    key: 'view',
                    label: '当前清单',
                    children:
                      p.view === 'incomplete' ? '未完成明细' : p.view === 'history' ? '历史记录' : '执行台账',
                  },
                ]}
              />
              <Form.Item name="fields" label="输出字段" rules={required}>
                <Checkbox.Group options={exportFields} />
              </Form.Item>
              <Form.Item name="mask" label="身份字段处理" rules={required}>
                <Select
                  options={[
                    { value: 'code_only', label: '仅患者编码' },
                    { value: 'full', label: '姓名与患者编码（需授权）' },
                  ]}
                />
              </Form.Item>
              <TextAreaField name="purpose" label="具体导出用途" />
              <Notice title="本次台账不包含签名证据及敏感附件；这些材料需通过独立授权调阅。" />
            </>
          )}
          <PreviewEvidence value={preview} />
        </Form>
      </ClinicalDrawer>
    </div>
  );
}

function AmendmentFacts({ value }: { value?: Row }) {
  const v = value?.content || {};
  return (
    <Descriptions
      className="treatment-support-gap"
      bordered
      size="small"
      column={1}
      items={
        value?.kind === 'LateEntry'
          ? [
              {
                key: 'actual',
                label: '申报实际起止',
                children: `${stamp(v.actual_start)} → ${stamp(v.actual_end)}`,
              },
              { key: 'amount', label: '申报实际量', children: `${v.amount ?? '—'} ${v.unit || ''}` },
              { key: 'result', label: '实际执行内容', children: v.result },
              { key: 'reaction', label: '患者反应', children: v.reaction },
              { key: 'reason', label: '补录具体原因与依据', children: v.entry_reason },
              { key: 'entry', label: '实际录入时间', children: stamp(v.recorded_at) },
            ]
          : [
              { key: 'reason', label: '补记原因', children: v.reason },
              { key: 'facts', label: '原始事实与依据', children: v.facts },
              { key: 'time', label: '事实发生时间', children: stamp(v.occurred_at) },
              { key: 'text', label: '拟补记内容', children: v.supplement },
              ...(v.correct_amount
                ? [
                    {
                      key: 'amount',
                      label: '实际量变更',
                      children: `原 ${v.original?.amount ?? '—'} ${v.original?.unit || ''} → 拟 ${v.amount ?? '—'} ${v.unit || ''}（待费用核对）`,
                    },
                  ]
                : []),
            ]
      }
    />
  );
}

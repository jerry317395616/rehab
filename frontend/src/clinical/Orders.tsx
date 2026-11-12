import { useLocation } from '@umijs/max';
import {
  Card,
  Checkbox,
  Descriptions,
  Form,
  Input,
  InputNumber,
  Radio,
  Select,
  Space,
  Steps,
  Tabs,
  Timeline,
  Typography,
} from 'antd';
import { useEffect, useState } from 'react';
import { ClinicalDrawer, Loading } from '../patient/shared';
import { api } from '../services/api';
import type { Row } from '../services/types';
import {
  Button,
  C,
  type ClinicalContext,
  ClinicalDate,
  CompactTable,
  Notice,
  PaginationBar,
  QueryBar,
  RecordIdentity,
  required,
  SourcePicker,
  StaffPicker,
  State,
  stamp,
  TextAreaField,
  t,
  useClinical,
  useRemote,
} from './shared';

export function Orders(ctx: ClinicalContext & { options?: Row }) {
  const c = useClinical();
  const location = useLocation();
  const q = new URLSearchParams(location.search);
  const selected = q.get('record') || q.get('order') || '';
  const [view, setView] = useState('all');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [pane, setPane] = useState('');
  const [form] = Form.useForm();
  const [editing, setEditing] = useState<Row>();
  const [check, setCheck] = useState<Row>();
  const [receipt, setReceipt] = useState<Row>();
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new selected record resets its modal context.
  useEffect(() => {
    setPane('');
    form.resetFields();
    setCheck(undefined);
    setReceipt(undefined);
  }, [selected, form]);
  const list = useRemote(
    () =>
      C('queue', {
        menu: '04',
        filters: {
          view,
          patient: ctx.patient,
          encounter: ctx.encounter === 'current' ? '' : ctx.encounter,
          patient_episode: ctx.episode,
          search,
        },
        page,
      }),
    [view, ctx.patient, ctx.encounter, ctx.episode, search, page],
  );
  const source = useRemote(
    () => (selected ? C('detail', { menu: '04', name: selected }) : Promise.resolve(undefined)),
    [selected],
  );
  const current = source.data as Row;
  const draft = current?.draft;
  const catalog = useRemote(() => C('preview', { menu: '04', action: 'catalog', data: {} }), []);
  const assignment = useRemote(
    () =>
      ctx.patient
        ? api<Row>('assessment_workbench_api.get_assignment_context', { patient: ctx.patient })
        : Promise.resolve(undefined),
    [ctx.patient],
  );
  const templates = useRemote(
    () =>
      ctx.options?.context?.company
        ? C('queue', {
            menu: '03',
            filters: { kind: 'PlanTemplate', company: ctx.options.context.company, status: 'Published', selectable: true },
          })
        : Promise.resolve(undefined),
    [ctx.options?.context?.company],
  );
  const canCreate = !!ctx.patient && ctx.encounter !== 'current' && ctx.options?.capabilities.doctor;
  const show = (name: string) => {
    const query = new URLSearchParams(location.search);
    query.delete('order');
    query.set('record', name);
    c.go(`/03/04?${query}`);
  };
  const open = (mode: string, record?: Row) => {
    setPane(mode);
    setEditing(record || draft);
    form.resetFields();
    setCheck(undefined);
    setReceipt(undefined);
  };
  const newDraft = () => {
    open('edit', {});
    form.setFieldsValue({ title: '', items: [] });
  };
  const saveDraft = async () => {
    const values = form.getFieldsValue(true);
    const result = await c.perform('order_save', {
      patient: ctx.patient,
      encounter: ctx.encounter,
      episode: ctx.episode,
      name: editing?.name,
      expected_modified: editing?.modified,
      content: values,
    });
    c.setDirty(false);
    setPane('');
    list.reload();
    show(result.name);
  };
  const reviewOrder = async () => {
    open('review');
    if (draft?.kind === 'AssessmentOrder')
      setCheck(
        await C('preview', { menu: '04', action: 'assessment_confirmation', data: { name: draft.name } }),
      );
  };
  return (
    <div data-testid="clinical-orders">
      {selected && source.error && (
        <Loading busy={false} error={source.error}>
          {null}
        </Loading>
      )}
      <Tabs
        activeKey={view}
        onChange={(v) => {
          setView(v);
          setPage(1);
        }}
        items={[
          { key: 'all', label: '治疗医嘱全状态' },
          { key: 'pending', label: '临床待确认' },
          { key: 'assessments', label: '评估医嘱' },
          { key: 'workspace_drafts', label: '本次开立草稿' },
          { key: 'drafts', label: '原生未提交草稿' },
        ]}
      />
      <QueryBar
        onSearch={(s) => {
          setSearch(s);
          setPage(1);
        }}
      >
        <Button type="primary" disabled={!canCreate} onClick={newDraft}>
          开立医嘱
        </Button>
      </QueryBar>
      {current && (
        <Loading busy={source.busy} error={source.error}>
          {draft ? (
            <Card title={draft.title} className="clinical-gap">
              <RecordIdentity record={draft} />
              {draft.kind === 'OrderDraft' ? (
                <>
                  <Steps
                    current={draft.status === 'Draft' ? 0 : 2}
                    items={[
                      { title: '项目与规则草稿' },
                      { title: '重复核验' },
                      { title: '临床确认与本人签章' },
                    ]}
                  />
                  <DraftItemsTable items={draft.content.items || []} />
                  {draft.content.native_orders && (
                    <CompactTable
                      dataSource={draft.content.native_orders}
                      columns={[
                        { title: '原项目序号', dataIndex: 'index' },
                        { title: '实际业务记录', dataIndex: 'name' },
                        { title: '本次处理', dataIndex: 'action' },
                        {
                          title: '入口',
                          render: (_: any, r: Row) => (
                            <Button
                              type="link"
                              onClick={() =>
                                r.doctype === 'Rehab Assessment Task'
                                  ? c.go(`/03/01?task=${encodeURIComponent(r.name)}`)
                                  : show(r.name)
                              }
                            >
                              查看原业务
                            </Button>
                          ),
                        },
                      ]}
                    />
                  )}
                  <Space wrap className="clinical-gap">
                    {current.can_edit && (
                      <Button danger onClick={() => open('cancel')}>
                        撤销本次开立草稿
                      </Button>
                    )}
                    {current.can_edit && (
                      <>
                        <Button
                          onClick={() => {
                            open('edit', draft);
                            form.setFieldsValue(draft.content);
                          }}
                        >
                          编辑本次草稿
                        </Button>
                        <Button
                          type="primary"
                          onClick={async () => {
                            open('duplicates', draft);
                            setCheck(
                              await C('preview', {
                                menu: '04',
                                action: 'duplicates',
                                data: { name: draft.name, expected_modified: draft.modified },
                              }),
                            );
                          }}
                        >
                          重复医嘱核验与提交预览
                        </Button>
                      </>
                    )}
                  </Space>
                </>
              ) : (
                <>
                  <Descriptions
                    column={2}
                    items={[
                      { key: 'template', label: '评估量表', children: draft.content.item.template },
                      { key: 'stage', label: '阶段', children: t(draft.content.item.stage) },
                      { key: 'role', label: '责任岗位', children: t(draft.content.item.role) },
                      { key: 'deadline', label: '完成期限', children: draft.content.item.due_date },
                      { key: 'reviewer', label: '实际临床主管', children: draft.reviewer_name },
                      { key: 'notes', label: '临床目的', children: draft.content.item.notes },
                    ]}
                  />
                  <Space wrap className="clinical-gap">
                    {current.can_edit && draft.status === 'Returned' && (
                      <Button
                        onClick={async () => {
                          const r = await c.perform('order_revise', {
                            name: draft.name,
                            expected_modified: draft.modified,
                          });
                          show(r.name);
                          list.reload();
                        }}
                      >
                        补充后建立新版本
                      </Button>
                    )}
                    {current.can_review && (
                      <Button type="primary" onClick={reviewOrder}>
                        本人临床确认或退回
                      </Button>
                    )}
                    {draft.status === 'Pending Signature' && (
                      <Button
                        onClick={() =>
                          c.perform('signature_request', {
                            name: draft.name,
                            expected_modified: draft.modified,
                          })
                        }
                      >
                        本人评估医嘱签章
                      </Button>
                    )}
                  </Space>
                  <Notice title="评估医嘱与实际量表任务分别追踪，评估派工不代表治疗已执行或产生治疗费用。" />
                </>
              )}
            </Card>
          ) : (
            <Card title="医嘱原版本与临床确认" className="clinical-gap">
              <RecordIdentity
                record={{
                  patient: current.patient,
                  patient_name: current.patient_name,
                  encounter_key: current.encounter_key,
                  status: current.status,
                }}
              />
              <Descriptions
                column={2}
                items={[
                  { key: 'name', label: '医嘱号', children: current.name },
                  { key: 'project', label: '治疗项目', children: current.therapy_type },
                  {
                    key: 'term',
                    label: '时效类型',
                    children: current.order_term === 'Long Term' ? '长期' : '临时',
                  },
                  { key: 'date', label: '有效期', children: `${current.start_date} 至 ${current.end_date}` },
                  { key: 'amount', label: '计划次数', children: current.sessions_planned },
                  { key: 'writer', label: '开立医师', children: current.requested_by_name },
                  { key: 'reviewer', label: '临床主管', children: current.clinical_reviewer_name },
                  { key: 'reviewed', label: '临床确认时间', children: stamp(current.reviewed_at) },
                  {
                    key: 'ca',
                    label: 'CA签章验证',
                    children: current.signature_verified ? '已验证' : '尚未验证',
                  },
                  { key: 'his', label: 'HIS同步', children: '尚未接通真实厂商' },
                ]}
              />
              <Typography.Paragraph className="clinical-gap">
                临床目的与注意事项：{current.notes}
              </Typography.Paragraph>
              <Notice warning title={current.execution_gate.notice} />
              <Space wrap>
                {current.status === 'Draft' && current.can_cancel && (
                  <Button
                    onClick={async () => {
                      const r = await c.perform('order_edit_original', {
                        name: current.name,
                        expected_modified: current.modified,
                        episode: ctx.episode,
                      });
                      show(r.name);
                      list.reload();
                    }}
                  >
                    编辑原始未提交草稿
                  </Button>
                )}
                {current.can_review && (
                  <Button type="primary" onClick={reviewOrder}>
                    临床确认与退回
                  </Button>
                )}
                {current.status === 'Awaiting Signature' && (
                  <Button
                    onClick={() =>
                      c.perform('signature_request', {
                        doctype: 'Rehab Order',
                        name: current.name,
                        expected_modified: current.modified,
                      })
                    }
                  >
                    本人电子签章
                  </Button>
                )}
                {current.status === 'Rejected' && canCreate && (
                  <Button
                    onClick={() => {
                      newDraft();
                      form.setFieldsValue({
                        title: '退回医嘱补充版本',
                        previous_order: current.name,
                        reason: '',
                        items: [fromNative(current)],
                      });
                    }}
                  >
                    补充后建立新版本
                  </Button>
                )}
                {current.can_stop && (
                  <Button danger onClick={() => open('stop')}>
                    停止范围与影响预览
                  </Button>
                )}
                {current.can_cancel && (
                  <Button danger onClick={() => open('cancel')}>
                    撤销未生效草稿
                  </Button>
                )}
                <Button onClick={() => open('print')}>治疗条码打印</Button>
                <Button onClick={() => open('events')}>医嘱变更链与任务</Button>
                <Button
                  onClick={() =>
                    c.perform('external_query', {
                      doctype: 'Rehab Order',
                      name: current.name,
                      expected_modified: current.modified,
                    })
                  }
                >
                  查询真实接口状态
                </Button>
              </Space>
              <Card size="small" title="执行、设备与计费校验" className="clinical-gap">
                <CompactTable
                  dataSource={[
                    {
                      name: '临床确认',
                      actual: current.execution_gate.clinical_confirmed ? '已确认' : '待确认',
                    },
                    { name: '本人CA签章', actual: current.signature_verified ? '已验证' : '尚未验证' },
                    { name: '治疗执行与设备会话', actual: '受原生执行校验约束' },
                    { name: '实际量与治疗计费', actual: '不以计划次数或签到替代实际完成' },
                  ]}
                  columns={[
                    { title: '核验项目', dataIndex: 'name' },
                    { title: '当前事实', dataIndex: 'actual' },
                  ]}
                />
              </Card>
            </Card>
          )}
        </Loading>
      )}
      <Loading busy={list.busy} error={list.error}>
        <Card title="本次患者与就诊的医嘱清单">
          <CompactTable
            dataSource={list.data?.rows || []}
            columns={[
              { title: '医嘱 / 申请号', dataIndex: 'name' },
              { title: '患者', dataIndex: 'patient_name' },
              { title: '项目 / 名称', render: (_: any, r: Row) => r.therapy_type || r.title },
              {
                title: '有效期',
                render: (_: any, r: Row) =>
                  r.start_date ? `${r.start_date} 至 ${r.end_date || '—'}` : '查看原申请',
              },
              { title: '开立医师', render: (_: any, r: Row) => r.requested_by_name || r.author_name },
              {
                title: '临床状态',
                render: (_: any, r: Row) => <State value={r.stopped ? 'Stopped' : r.status} />,
              },
              { title: '签名', render: (_: any, r: Row) => (r.signature_verified ? '已验证' : '待独立核验') },
              {
                title: '操作',
                render: (_: any, r: Row) => (
                  <Button type="link" onClick={() => show(r.name)}>
                    查看或办理
                  </Button>
                ),
              },
            ]}
          />
          <PaginationBar data={list.data} page={page} onChange={setPage} />
        </Card>
      </Loading>
      <ClinicalDrawer
        title={
          pane === 'edit'
            ? '选择医嘱类型与填写项目规则'
            : pane === 'duplicates'
              ? '重复医嘱核验与提交预览'
              : pane === 'review'
                ? '实际临床主管本人确认'
                : pane === 'stop'
                  ? '停止医嘱的范围与实际影响'
                  : pane === 'cancel'
                    ? '撤销从未生效的医嘱草稿'
                    : pane === 'print'
                      ? '长期医嘱与治疗条码输出'
                      : '医嘱变更链与原任务处置'
        }
        open={!!pane}
        onClose={() => setPane('')}
        form={form}
        draft={pane === 'edit' ? saveDraft : undefined}
        footer={
          <Space>
            {pane === 'edit' && (
              <Button type="primary" onClick={saveDraft} loading={c.writing}>
                保存本次医嘱草稿
              </Button>
            )}
            {['duplicates', 'review', 'stop', 'cancel', 'print'].includes(pane) && !receipt?.download_url && (
              <Button
                type="primary"
                danger={pane === 'stop' || pane === 'cancel'}
                loading={c.writing}
                onClick={async () => {
                  const values = await form.validateFields();
                  let result: Row;
                  if (pane === 'duplicates') {
                    if (!values.confirmed) throw new Error('请先核对逐项目的重复结果。');
                    result = await c.perform('order_submit', {
                      name: draft.name,
                      expected_modified: draft.modified,
                      token: check?.token,
                    });
                  } else if (pane === 'review')
                    result = await c.perform('order_review', {
                      name: draft?.name || current.name,
                      expected_modified: draft?.modified || current.modified,
                      decision: values.decision,
                      note: values.note,
                      token: check?.token,
                    });
                  else if (pane === 'stop') {
                    const data = { name: current.name, expected_modified: current.modified, ...values };
                    if (!check) {
                      setCheck(await C('preview', { menu: '04', action: 'stop', data }));
                      return;
                    }
                    result = await c.perform('order_stop', { ...data, token: check.token });
                  } else if (pane === 'cancel')
                    result = await c.perform('order_cancel', {
                      name: draft?.name || current.name,
                      expected_modified: draft?.modified || current.modified,
                      reason: values.reason,
                    });
                  else {
                    result = await c.perform('order_print', {
                      name: current.name,
                      expected_modified: current.modified,
                      ...values,
                    });
                    setReceipt(result);
                    c.setDirty(false);
                    return;
                  }
                  c.setDirty(false);
                  setPane('');
                  list.reload();
                  source.reload();
                  show(result.name);
                }}
              >
                {' '}
                {pane === 'duplicates'
                  ? '提交临床确认'
                  : pane === 'stop'
                    ? check
                      ? '确认停止范围'
                      : '预览实际影响'
                    : pane === 'review'
                      ? '确认本人处理结论'
                      : pane === 'cancel'
                        ? '确认撤销草稿'
                        : '生成受控打印文件'}{' '}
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
            if (pane !== 'duplicates') setCheck(undefined);
          }}
          disabled={c.writing || !!c.pending}
        >
          {pane === 'edit' && (
            <>
              <Notice title="项目、临床确认、本人签章、同步和实际执行各自留痕。草稿不能执行、驱动设备或计费。" />
              <Form.Item name="title" label="本次开立主题" rules={required}>
                <Input />
              </Form.Item>
              <Form.Item name="previous_order" label="原退回医嘱" hidden>
                <Input />
              </Form.Item>
              {form.getFieldValue('previous_order') && (
                <TextAreaField name="reason" label="退回后实际补充与调整说明" />
              )}
              <Select
                aria-label="引用已发布方案组合"
                allowClear
                placeholder="引用已发布方案为项目草稿"
                options={templates.data?.rows?.map((r: Row) => ({
                  value: r.name,
                  label: `${r.title} · V${r.revision}`,
                }))}
                onChange={async (id) => {
                  if (!id) return;
                  const template = await C('detail', { menu: '03', name: id });
                  form.setFieldsValue({
                    source_template: id,
                    source_template_digest: template.content_digest,
                    items: template.content.items.map((r: Row) => ({
                      kind: 'Treatment',
                      therapy_type: r.therapy_type,
                      sessions: r.sessions,
                      start_date: r.starts_on,
                      end_date: r.ends_on,
                      notes: r.purpose,
                      team: r.team,
                      prescription: { schema: 'rehab-prescription-v1', risk: { checks: [] } },
                      care_setting: ctx.encounter.startsWith('ip:') ? 'Inpatient' : 'Outpatient',
                    })),
                  });
                  c.setDirty(true);
                }}
              />
              <Form.Item name="source_template" hidden>
                <Input />
              </Form.Item>
              <Form.Item name="source_template_digest" hidden>
                <Input />
              </Form.Item>
              <Form.List name="items">
                {(fields, { add, remove }) => (
                  <>
                    {fields.map((f) => (
                      <OrderRow
                        key={f.key}
                        path={f.name}
                        form={form}
                        ctx={ctx}
                        catalog={catalog.data}
                        assignment={assignment.data}
                        onRemove={() => remove(f.name)}
                      />
                    ))}
                    <Space wrap>
                      <Button
                        onClick={() =>
                          add({
                            kind: 'Treatment',
                            prescription: { schema: 'rehab-prescription-v1', risk: { checks: [] } },
                          })
                        }
                      >
                        增加治疗医嘱项目
                      </Button>
                      <Button
                        disabled={!assignment.data?.can_assign}
                        onClick={() => add({ kind: 'Assessment' })}
                      >
                        增加护理 / 治疗评估医嘱
                      </Button>
                    </Space>
                  </>
                )}
              </Form.List>
              <Notice
                warning
                title="组合只引用草稿内容。未核实风险、禁忌或未完成临床确认与签章，均不能放行治疗和计费。"
              />
            </>
          )}
          {pane === 'duplicates' && (
            <>
              <CompactTable
                dataSource={check?.rows || []}
                columns={[
                  { title: '项目', render: (_: any, r: Row) => r.item.therapy_type || r.item.template },
                  {
                    title: '原有记录',
                    render: (_: any, r: Row) =>
                      r.candidates?.map((x: Row) => x.name).join('、') || '未发现匹配未结记录',
                  },
                  {
                    title: '本次处理',
                    render: (_: any, r: Row) =>
                      (
                        ({
                          New: '新建待确认治疗医嘱',
                          Reuse: '明确引用原医嘱',
                          'Reuse Batch Row': '引用本次前一项目',
                          'New Assessment Order': '新建待确认评估医嘱',
                          'Reuse Assessment': '引用原评估责任任务',
                        }) as Row
                      )[r.action] || r.action,
                  },
                ]}
              />
              <Notice title={check?.notice || '正在核对当前版本'} />
              <Form.Item name="confirmed" valuePropName="checked">
                <Checkbox>已逐项目核对复用记录、临床目的与重复开立依据</Checkbox>
              </Form.Item>
            </>
          )}
          {pane === 'review' && (
            <>
              <Notice warning title="仅本次指定临床主管本人可以确认或退回。临床确认不替代本人CA签章。" />
              <Form.Item name="decision" label="本人临床结论" rules={required}>
                <Radio.Group
                  options={[
                    { value: 'accept', label: '接受本版本，进入本人签章' },
                    { value: 'reject', label: '退回开立医师补充' },
                  ]}
                />
              </Form.Item>
              <TextAreaField name="note" label="临床依据与具体补充意见" />
            </>
          )}
          {pane === 'stop' && (
            <>
              <Form.Item name="effective_at" label="拟停止生效时间（医院时间）" rules={required}>
                <ClinicalDate time />
              </Form.Item>
              <Button
                onClick={async () => {
                  const clock = await C('options');
                  form.setFieldValue('effective_at', clock.now);
                  setCheck(undefined);
                }}
              >
                采用当前医院时间
              </Button>
              <TextAreaField name="reason" label="具体停止原因" />
              <TextAreaField name="evidence" label="临床依据与安全交接说明" />
              {check && (
                <>
                  <CompactTable
                    dataSource={check.affected}
                    columns={[
                      { title: '受影响任务', dataIndex: 'name' },
                      { title: '当前状态', dataIndex: 'status', render: t },
                      { title: '原安排', dataIndex: 'starts_at', render: stamp },
                    ]}
                  />
                  <Notice
                    warning={!!check.in_progress.length}
                    title={check.in_progress.length ? '仍有执行中任务，须先完成安全交接。' : check.notice}
                  />
                </>
              )}
            </>
          )}
          {pane === 'cancel' && (
            <>
              <TextAreaField name="reason" label="撤销草稿原因" />
              <Notice warning title="仅未生效且无实际执行或费用的草稿可撤销，原草稿持续保留。" />
            </>
          )}
          {pane === 'print' &&
            (receipt?.download_url ? (
              <>
                <Notice title="条码输出文件已生成，打印次数与重打原因已留痕。" />
                <Button type="primary" href={receipt.download_url}>
                  下载本次治疗条码文件
                </Button>
              </>
            ) : (
              <>
                <Form.Item name="copies" label="打印份数" rules={required}>
                  <InputNumber min={1} max={5} precision={0} />
                </Form.Item>
                <Form.Item name="printer" label="目标打印机" rules={required}>
                  <Input placeholder="填写实际目标打印机，文件生成不代表已打印" />
                </Form.Item>
                <Form.Item name="format" label="输出格式" rules={required}>
                  <Select
                    options={[
                      { value: 'pdf', label: 'PDF 文件' },
                      { value: 'html', label: '打印预览文件' },
                    ]}
                  />
                </Form.Item>
                <Form.Item name="historical" valuePropName="checked">
                  <Checkbox>以历史或未生效标记调阅此版本</Checkbox>
                </Form.Item>
                <TextAreaField name="reason" label="重打原因（重打时必填）" required={false} />
                <Notice
                  warning
                  title="条码只用于定位原医嘱版本，不能证明治疗已经完成；未生效历史单禁止凭此执行。"
                />
              </>
            ))}
        </Form>
        {pane === 'events' && (
          <>
            <Timeline
              items={current?.events?.map((e: Row) => ({
                children: (
                  <>
                    <strong>{e.action}</strong>
                    <div>
                      {stamp(e.event_time)} · {e.comment}
                    </div>
                  </>
                ),
              }))}
            />
            <CompactTable
              dataSource={current?.tasks || []}
              columns={[
                { title: '原任务', dataIndex: 'name' },
                { title: '实际状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
                { title: '原安排', dataIndex: 'starts_at', render: stamp },
                {
                  title: '操作',
                  render: (_: any, r: Row) => (
                    <Button
                      type="link"
                      onClick={() => c.go(`/desk/rehab-handoffs/${encodeURIComponent(r.name)}/change-edit`)}
                    >
                      交接与未执行任务处理
                    </Button>
                  ),
                },
              ]}
            />
            <Notice title="此处只调阅原事实，停嘱与退费分别办理，已完成执行不被覆盖。" />
          </>
        )}
      </ClinicalDrawer>
    </div>
  );
}
function OrderRow({
  path,
  form,
  ctx,
  catalog,
  assignment,
  onRemove,
}: {
  path: number;
  form: any;
  ctx: ClinicalContext & { options?: Row };
  catalog?: Row;
  assignment?: Row;
  onRemove: () => void;
}) {
  const item = Form.useWatch(['items', path], form) || {};
  const company = ctx.options?.context?.company || '';
  const n = (name: string) => [path, name];
  const rx = (name: string) => [path, 'prescription', name];
  return (
    <Card
      className="clinical-editor-card"
      size="small"
      title={`项目 ${path + 1} · ${item.kind === 'Assessment' ? '评估医嘱' : '治疗医嘱'}`}
      extra={<Button onClick={onRemove}>移除此项目</Button>}
    >
      <Form.Item name={n('kind')} hidden>
        <Input />
      </Form.Item>
      {item.kind === 'Assessment' ? (
        <>
          <div className="clinical-form-grid">
            <Form.Item name={n('template')} label="评估量表与冻结规则" rules={required}>
              <Select options={assignment?.templates?.map((r: Row) => ({ value: r.name, label: r.name }))} />
            </Form.Item>
            <Form.Item name={n('stage')} label="评估阶段" rules={required}>
              <Select
                options={['Initial', 'Interim', 'Final'].map((value) => ({ value, label: t(value) }))}
              />
            </Form.Item>
            <Form.Item name={n('assignee')} label="实际评估责任人" rules={required}>
              <StaffPicker company={company} />
            </Form.Item>
            <Form.Item name={n('role')} label="实际责任岗位" rules={required}>
              <Select
                options={['Rehab Physician', 'Rehab Therapist', 'Rehab Nurse'].map((value) => ({
                  value,
                  label: t(value),
                }))}
              />
            </Form.Item>
            <Form.Item name={n('due_date')} label="完成期限" rules={required}>
              <ClinicalDate />
            </Form.Item>
            <Form.Item name={n('clinical_reviewer')} label="实际临床主管" rules={required}>
              <StaffPicker company={company} professional />
            </Form.Item>
          </div>
          <TextAreaField name={n('notes')} label="本次评估临床目的" />
          <Form.Item name={n('reuse_assessment')} valuePropName="checked">
            <Checkbox>如已有同量表同阶段同责任任务，明确引用原任务</Checkbox>
          </Form.Item>
          <Notice title="评估任务派工不代表治疗执行或治疗收费。" />
        </>
      ) : (
        <>
          <div className="clinical-form-grid">
            {!!catalog?.order_items?.length && (
              <Form.Item label="从医嘱项目带入">
                <Select
                  showSearch
                  optionFilterProp="label"
                  value={undefined}
                  placeholder="选择医嘱项目并核对默认值"
                  options={catalog.order_items.map((row: Row) => ({
                    value: row.name,
                    label: `${row.label} · ${row.code}`,
                  }))}
                  onChange={(name) => {
                    const selected = catalog.order_items.find((row: Row) => row.name === name);
                    if (!selected) return;
                    form.setFieldValue(['items', path, 'therapy_type'], selected.therapy_type);
                    form.setFieldValue(['items', path, 'order_item'], selected.order_item || selected.name);
                    if (selected.order_term) form.setFieldValue(['items', path, 'order_term'], selected.order_term);
                    if (selected.sessions) form.setFieldValue(['items', path, 'sessions'], selected.sessions);
                  }}
                />
              </Form.Item>
            )}
            <Form.Item name={n('order_item')} hidden>
              <Input />
            </Form.Item>
            <Form.Item name={n('therapy_type')} label="有效治疗目录项目" rules={required}>
              <Select
                showSearch
                optionFilterProp="label"
                onChange={(therapy) => {
                  const selected = catalog?.order_items?.find((row: Row) =>
                    (row.order_item || row.name) === form.getFieldValue(['items', path, 'order_item']));
                  if (selected && !(selected.therapy_types || [selected.therapy_type]).includes(therapy)) {
                    form.setFieldValue(['items', path, 'order_item'], undefined);
                  }
                }}
                options={catalog?.projects?.filter((r: Row) => {
                  const selected = catalog?.order_items?.find((row: Row) =>
                    (row.order_item || row.name) === item.order_item);
                  return !selected || (selected.therapy_types || [selected.therapy_type]).includes(r.name);
                }).map((r: Row) => ({
                  value: r.name,
                  label: r.therapy_type || r.name,
                }))}
              />
            </Form.Item>
            <Form.Item name={n('care_setting')} label="实际执行场景" rules={required}>
              <Select
                options={(ctx.encounter.startsWith('ip:') ? ['Inpatient', 'Bedside'] : ['Outpatient']).map(
                  (value) => ({
                    value,
                    label: ({ Inpatient: '住院康复', Bedside: '床旁康复', Outpatient: '门诊康复' } as Row)[
                      value
                    ],
                  }),
                )}
              />
            </Form.Item>
            <Form.Item name={n('order_term')} label="医嘱时效类型" rules={required}>
              <Select
                options={[
                  { value: 'Long Term', label: '长期' },
                  { value: 'Temporary', label: '临时' },
                ]}
              />
            </Form.Item>
            <Form.Item name={n('sessions')} label="计划治疗次数" rules={required}>
              <InputNumber min={1} max={10000} precision={0} />
            </Form.Item>
            <Form.Item name={n('start_date')} label="开始日期" rules={required}>
              <ClinicalDate />
            </Form.Item>
            <Form.Item name={n('end_date')} label="结束日期" rules={required}>
              <ClinicalDate />
            </Form.Item>
            <Form.Item name={n('team')} label="实际执行团队" rules={required}>
              <Select
                options={ctx.options?.teams
                  ?.filter((r: Row) => r.company === company)
                  .map((r: Row) => ({ value: r.name, label: r.team_name }))}
              />
            </Form.Item>
            <Form.Item name={n('execution_role')} label="执行岗位" rules={required}>
              <Select
                options={['Rehab Physician', 'Rehab Therapist', 'Rehab Nurse'].map((value) => ({
                  value,
                  label: t(value),
                }))}
              />
            </Form.Item>
            <Form.Item name={n('clinical_reviewer')} label="本次实际临床主管" rules={required}>
              <StaffPicker company={company} professional />
            </Form.Item>
            <Form.Item name={n('assigned_therapist')} label="指定治疗师（如适用）">
              <StaffPicker company={company} />
            </Form.Item>
          </div>
          <Typography.Title level={5}>本次结构化治疗规则</Typography.Title>
          <Form.Item name={rx('schema')} hidden>
            <Input />
          </Form.Item>
          <div className="clinical-form-grid">
            <Form.Item name={rx('duration_min')} label="单次最短分钟" rules={required}>
              <InputNumber min={1} max={720} precision={0} />
            </Form.Item>
            <Form.Item name={rx('duration_max')} label="单次最长分钟" rules={required}>
              <InputNumber min={1} max={720} precision={0} />
            </Form.Item>
            <Form.Item name={rx('period_kind')} label="频次计算方式" rules={required}>
              <Select
                options={[
                  { value: 'Calendar', label: '固定日历周期' },
                  { value: 'Rolling', label: '滚动时间窗' },
                ]}
              />
            </Form.Item>
            <Form.Item name={rx('period_days')} label="每周期天数" rules={required}>
              <InputNumber min={1} max={366} precision={0} />
            </Form.Item>
            <Form.Item name={rx('period_limit')} label="每周期最多次数" rules={required}>
              <InputNumber min={1} max={10000} precision={0} />
            </Form.Item>
            <Form.Item name={rx('gap_minutes')} label="前次结束至下次开始最少间隔分钟" rules={required}>
              <InputNumber min={0} max={527040} precision={0} />
            </Form.Item>
            <Form.Item name={rx('equipment')} label="设备要求" rules={required}>
              <Select
                options={[
                  { value: 'Required', label: '必须使用设备' },
                  { value: 'Optional', label: '设备按实际需要' },
                ]}
              />
            </Form.Item>
          </div>
          <Form.Item name={rx('weekdays')} label="明确允许治疗的星期" rules={required}>
            <Checkbox.Group
              options={['周一', '周二', '周三', '周四', '周五', '周六', '周日'].map((label, value) => ({
                value,
                label,
              }))}
            />
          </Form.Item>
          <TextAreaField name={n('notes')} label="临床目的与注意事项" />
          {item.prescription?.schema === 'rehab-prescription-v2' ? (
            <div className="clinical-gap">
              <Typography.Title level={5}>本次专科处方范围</Typography.Title>
              {[
                { key: 'points', title: '穴位及侧别', left: 'point', leftTitle: '已审核字典词条编号', right: 'side', rightTitle: '侧别' },
                { key: 'device_modes', title: '设备与采集模式', left: 'resource', leftTitle: '已核对设备资源编号', right: 'mode', rightTitle: '已验证模式' },
                { key: 'vr_scenes', title: 'VR场景和难度', left: 'scene', leftTitle: '已审核场景版本编号', right: 'difficulty', rightTitle: '审核难度' },
              ].map((group) => <Form.List key={group.key} name={[...rx('specialty'), group.key]} initialValue={[]}>
                {(entries, { add, remove }) => <>
                  {entries.map((entry) => <Space key={entry.key} align="baseline" wrap>
                    <Form.Item label={group.leftTitle} name={[entry.name, group.left]} rules={required}><Input /></Form.Item>
                    <Form.Item label={group.rightTitle} name={[entry.name, group.right]} rules={required}>
                      {group.right === 'side' ? <Select style={{ width: 120 }} options={[
                        { label: '左侧', value: 'Left' }, { label: '右侧', value: 'Right' }, { label: '中线', value: 'Midline' },
                      ]} /> : <Input />}
                    </Form.Item>
                    <Button onClick={() => remove(entry.name)}>移除此项</Button>
                  </Space>)}
                  <div><Button type="dashed" onClick={() => add()}>添加{group.title}</Button></div>
                </>}
              </Form.List>)}
            </div>
          ) : <Button onClick={() => {
            const value = form.getFieldValue(['items', path, 'prescription']) || {};
            form.setFieldValue(['items', path, 'prescription'], { ...value, schema: 'rehab-prescription-v2',
              specialty: { points: [], device_modes: [], vr_scenes: [] } });
          }}>配置本次专科处方范围</Button>}
          <Typography.Title level={5}>实际临床风险与禁忌核对</Typography.Title>
          <div className="clinical-form-grid">
            <Form.Item
              name={[path, 'prescription', 'risk', 'assessed_at']}
              label="实际风险核对时间"
              rules={required}
            >
              <ClinicalDate time />
            </Form.Item>
            <Form.Item
              name={[path, 'prescription', 'risk', 'disposition']}
              label="临床风险处置结论"
              rules={required}
            >
              <Select
                options={[
                  { value: 'Clear', label: '已逐项核实，无所列阻断' },
                  { value: 'Precautions', label: '有注意事项，按明确处置' },
                  { value: 'Do Not Treat', label: '禁忌或资料未明，暂不治疗' },
                ]}
              />
            </Form.Item>
          </div>
          <Form.List name={[path, 'prescription', 'risk', 'checks']}>
            {(fields, { add, remove }) => (
              <>
                {fields.map((f, i) => (
                  <div className="clinical-form-list" key={f.key}>
                    <Form.Item name={[f.name, 'key']} hidden>
                      <Input />
                    </Form.Item>
                    <Form.Item name={[f.name, 'label']} label={`风险核对项目 ${i + 1}`} rules={required}>
                      <Input />
                    </Form.Item>
                    <Form.Item name={[f.name, 'result']} label="本项实际核对结果" rules={required}>
                      <Select
                        options={[
                          { value: 'Clear', label: '已核实，无本项阻断' },
                          { value: 'Precaution', label: '需注意或采取处置' },
                          { value: 'Contraindicated', label: '存在禁忌' },
                          { value: 'Unknown', label: '尚未核实' },
                        ]}
                      />
                    </Form.Item>
                    <TextAreaField
                      name={[f.name, 'finding']}
                      label="实际发现（非明确无阻断时必填）"
                      required={false}
                    />
                    <Button onClick={() => remove(f.name)}>移除此核对项目</Button>
                  </div>
                ))}
                <Button
                  onClick={() =>
                    add({
                      key: `clinical_check_${Date.now().toString(36)}`,
                      label: '',
                      result: undefined,
                      finding: '',
                    })
                  }
                >
                  增加风险 / 禁忌核对项目
                </Button>
              </>
            )}
          </Form.List>
          <TextAreaField
            name={[path, 'prescription', 'risk', 'precautions']}
            label="明确注意事项及处置方案"
            required={false}
          />
          <Form.Item name={n('reuse_order')} label="明确引用已有医嘱编号（如适用）">
            <ExistingOrder ctx={ctx} />
          </Form.Item>
          <TextAreaField name={n('overlap_reason')} label="存在重叠医嘱仍新开立的临床依据" required={false} />
        </>
      )}
    </Card>
  );
}
function ExistingOrder({
  ctx,
  value,
  onChange,
}: {
  ctx: ClinicalContext;
  value?: string;
  onChange?: (v: string) => void;
}) {
  return (
    <SourcePicker
      {...ctx}
      kind="Rehab Order"
      value={value ? { doctype: 'Rehab Order', name: value } : undefined}
      onChange={(r) => onChange?.(r?.name || '')}
    />
  );
}
function fromNative(value: Row) {
  return {
    kind: 'Treatment',
    care_setting: value.care_setting,
    therapy_type: value.therapy_type,
    order_item: value.order_item,
    sessions: value.sessions_planned,
    start_date: value.start_date,
    end_date: value.end_date,
    order_term: value.order_term,
    clinical_reviewer: value.clinical_reviewer,
    assigned_therapist: value.assigned_therapist,
    notes: value.notes,
    prescription: value.prescription,
  };
}
function DraftItemsTable({ items }: { items: Row[] }) {
  return (
    <CompactTable
      dataSource={items.map((r, i) => ({ ...r, key: i }))}
      rowKey="key"
      columns={[
        { title: '类别', render: (_: any, r: Row) => (r.kind === 'Assessment' ? '评估医嘱' : '治疗医嘱') },
        { title: '项目', render: (_: any, r: Row) => r.therapy_type || r.template },
        {
          title: '计划量 / 阶段',
          render: (_: any, r: Row) => (r.kind === 'Assessment' ? t(r.stage) : r.sessions),
        },
        {
          title: '频次规则',
          render: (_: any, r: Row) =>
            r.prescription
              ? `${r.prescription.period_limit ?? '—'} 次 / ${r.prescription.period_days ?? '—'} 天`
              : '按量表责任任务',
        },
        {
          title: '有效期 / 截止',
          render: (_: any, r: Row) =>
            r.kind === 'Assessment' ? r.due_date : `${r.start_date || '—'} 至 ${r.end_date || '—'}`,
        },
      ]}
    />
  );
}

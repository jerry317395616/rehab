import { useLocation, useModel } from '@umijs/max';
import {
  Card,
  Checkbox,
  Descriptions,
  Form,
  Input,
  InputNumber,
  Select,
  Space,
  Steps,
  Tabs,
  Timeline,
  Typography,
} from 'antd';
import { useEffect, useState } from 'react';
import { ClinicalDrawer, Loading } from '../patient/shared';
import type { Row } from '../services/types';
import { PlanItems } from './Plans';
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

export function Paths(ctx: ClinicalContext & { options?: Row }) {
  const c = useClinical();
  const { initialState } = useModel('@@initialState');
  const location = useLocation();
  const q = new URLSearchParams(location.search);
  const selected = q.get('record') || '';
  const [view, setView] = useState('active');
  const [company, setCompany] = useState('');
  const institution = ctx.options?.context?.company || company || '';
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState('');
  const [pane, setPane] = useState('');
  const [form] = Form.useForm();
  const [template, setTemplate] = useState<Row>();
  const [editing, setEditing] = useState<Row>();
  const [previousTemplate, setPreviousTemplate] = useState('');
  const [check, setCheck] = useState<Row>();
  const [history, setHistory] = useState<Row>();
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new selected record resets its modal context.
  useEffect(() => {
    setPane('');
    form.resetFields();
    setCheck(undefined);
  }, [selected, form]);
  const list = useRemote(
    () =>
      C('queue', {
        menu: '05',
        filters: {
          view,
          company: institution,
          patient: view === 'templates' ? '' : ctx.patient,
          encounter: view === 'templates' ? '' : ctx.encounter === 'current' ? '' : ctx.encounter,
          patient_episode: view === 'templates' ? '' : ctx.episode,
          search,
        },
        page,
      }),
    [view, institution, ctx.patient, ctx.encounter, ctx.episode, search, page],
  );
  const source = useRemote(
    () => (selected ? C('detail', { menu: '05', name: selected }) : Promise.resolve(undefined)),
    [selected],
  );
  const settings = useRemote(
    () =>
      institution
        ? C('preview', { menu: '05', action: 'setting', data: { company: institution } })
        : Promise.resolve(undefined),
    [institution],
  );
  const templates = useRemote(
    () =>
      institution
        ? C('queue', {
            menu: '03',
            filters: { kind: 'PathTemplate', company: institution, status: 'Published', selectable: true },
          })
        : Promise.resolve(undefined),
    [institution],
  );
  const catalog = useRemote(() => C('preview', { menu: '04', action: 'catalog', data: {} }), []);
  const current = source.data;
  const show = (name: string) => {
    const query = new URLSearchParams(location.search);
    query.set('record', name);
    c.go(`/03/05?${query}`);
  };
  const begin = (mode: string) => {
    form.resetFields();
    setCheck(undefined);
    setEditing(undefined);
    setPreviousTemplate('');
    setPane(mode);
  };
  const readyPatient = !!ctx.patient && ctx.encounter !== 'current' && !!ctx.episode;
  const editableTemplate =
    current?.kind === 'PathTemplate' &&
    current.author === initialState?.user &&
    ['Draft', 'Returned'].includes(current.status);
  return (
    <div data-testid="clinical-paths">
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
          { key: 'active', label: '在径患者' },
          { key: 'templates', label: '路径模板与准入条件' },
          { key: 'variance', label: '变异与补充待办' },
          { key: 'exited', label: '已退出完整历史' },
        ]}
      />
      <QueryBar
        onSearch={(s) => {
          setSearch(s);
          setPage(1);
        }}
      >
        <Select
          aria-label="临床路径所属机构"
          placeholder="全部授权机构"
          allowClear
          disabled={!!ctx.options?.context?.company}
          value={institution || undefined}
          onChange={(value) => {
            setCompany(value || '');
            setPage(1);
          }}
          options={ctx.options?.companies?.map((r: Row) => ({ value: r.name, label: r.name }))}
        />
        <Button
          type="primary"
          disabled={!readyPatient || !settings.data?.path_enabled || !ctx.options?.capabilities.doctor}
          onClick={() => begin('enroll')}
        >
          选择路径并入径
        </Button>
        {ctx.options?.capabilities.manager && (
          <Button
            disabled={!institution}
            onClick={() => {
              form.setFieldsValue({ enabled: settings.data?.path_enabled || false, reason: '' });
              setPane('setting');
            }}
          >
            本机构启用范围
          </Button>
        )}
        {view === 'templates' && ctx.options?.capabilities.clinical && (
          <Button
            disabled={!institution}
            onClick={() => {
              begin('template');
              form.setFieldsValue({ items: [], stages: [], admission_conditions: [] });
            }}
          >
            维护路径模板
          </Button>
        )}
      </QueryBar>
      {!settings.data?.path_enabled && (
        <Notice
          warning
          title="本机构临床路径尚未启用。历史记录持续可查；新入径需先确认启用范围及已发布模板。"
        />
      )}
      {current && (
        <Loading busy={source.busy} error={source.error}>
          <Card title={current.title} className="clinical-gap">
            <RecordIdentity record={current} />
            {current.kind === 'Path' && (
              <>
                <Steps
                  className="clinical-stage-track"
                  current={Math.max(
                    0,
                    (current.tasks || []).find((r: Row) => r.actual_status !== 'Completed')?.definition
                      .stage - 1 || 0,
                  )}
                  items={current.content.template_snapshot.stages.map((r: Row) => ({ title: r.title }))}
                />
                <div className="clinical-section-actions">
                  <Button onClick={source.reload}>刷新实际任务进度</Button>
                  {current.status === 'Returned' && current.author === initialState?.user && (
                    <Button
                      onClick={() => {
                        begin('adjust');
                        setEditing(current);
                        form.setFieldsValue(current.content.adjustment);
                      }}
                    >
                      补充退回的路径调整
                    </Button>
                  )}
                  {current.status === 'Pending Review' && current.reviewer === initialState?.user && (
                    <Button
                      type="primary"
                      onClick={() => {
                        begin('path-review');
                        setEditing(current);
                      }}
                    >
                      审核路径调整版本
                    </Button>
                  )}
                  {['Effective', 'In Progress'].includes(current.status) && (
                    <>
                      <Button
                        onClick={() => {
                          begin('variance');
                          setEditing(current);
                        }}
                      >
                        登记路径变异
                      </Button>
                      <Button
                        onClick={() => {
                          begin('adjust');
                          setEditing(current);
                          form.setFieldsValue({ stages: current.content.template_snapshot.stages });
                        }}
                      >
                        路径调整与影响核对
                      </Button>
                      <Button
                        danger
                        onClick={() => {
                          begin('exit');
                          setEditing(current);
                        }}
                      >
                        退出路径与后续方案
                      </Button>
                    </>
                  )}
                  <Button
                    onClick={async () => {
                      setHistory(await C('history', { name: current.name }));
                      setPane('history');
                    }}
                  >
                    完整版本追溯
                  </Button>
                </div>
                <CompactTable
                  dataSource={current.tasks}
                  columns={[
                    { title: '阶段', render: (_: any, r: Row) => r.definition.stage_title },
                    { title: '任务', dataIndex: 'title' },
                    { title: '计划期限', render: (_: any, r: Row) => r.definition.due_on },
                    {
                      title: '实际状态',
                      dataIndex: 'actual_status',
                      render: (v: any) => <State value={v} />,
                    },
                    { title: '证据', render: (_: any, r: Row) => r.evidence?.name || '待关联原始业务' },
                    {
                      title: '操作',
                      render: (_: any, r: Row) => (
                        <Space>
                          <Button
                            type="link"
                            disabled={!['Effective', 'In Progress'].includes(current.status)}
                            onClick={() => {
                              begin('bind');
                              setEditing(r);
                            }}
                          >
                            关联原始记录
                          </Button>
                          <Button
                            type="link"
                            onClick={() =>
                              c.go(
                                `/03/${r.definition.kind === 'assessment' ? '01' : r.definition.kind === 'order' ? '04' : '02'}?p=${encodeURIComponent(current.patient)}&enc=${encodeURIComponent(current.encounter_key)}&ep=${encodeURIComponent(current.patient_episode)}`,
                              )
                            }
                          >
                            进入原业务
                          </Button>
                        </Space>
                      ),
                    },
                  ]}
                />
                <Notice title="阶段状态按关联的实际评估、执行和文书读取，不能手工勾选为已完成。" />
                {!!current.variances?.length && (
                  <Card title="变异、退出与后续安排" size="small">
                    <CompactTable
                      dataSource={current.variances}
                      columns={[
                        { title: '记录', dataIndex: 'title' },
                        { title: '时间', dataIndex: 'creation', render: stamp },
                        {
                          title: '具体依据',
                          render: (_: any, r: Row) => r.content.reason || r.content.followup,
                        },
                        { title: '状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
                      ]}
                    />
                  </Card>
                )}
              </>
            )}
            {current.kind === 'PathTemplate' && (
              <>
                <Descriptions
                  column={2}
                  items={[
                    { key: 'version', label: '版本', children: `V${current.revision}` },
                    { key: 'scope', label: '发布机构', children: current.company },
                    { key: 'reviewer', label: '审核医师', children: current.reviewer_name },
                  ]}
                />
                <Card size="small" title="专业准入与排除条件">
                  <CompactTable
                    dataSource={current.content.admission_conditions || []}
                    columns={[
                      { title: '条件', dataIndex: 'condition' },
                      { title: '核验说明', dataIndex: 'method' },
                    ]}
                  />
                </Card>
                <Space wrap className="clinical-gap">
                  {editableTemplate && (
                    <Button
                      onClick={() => {
                        setEditing(current);
                        form.setFieldsValue(current.content);
                        setPane('template');
                      }}
                    >
                      编辑模板草稿
                    </Button>
                  )}
                  {editableTemplate && (
                    <Button
                      type="primary"
                      onClick={() => {
                        setEditing(current);
                        form.resetFields();
                        setPane('template-submit');
                      }}
                    >
                      提交专业审核
                    </Button>
                  )}
                  {current.status === 'Pending Review' && current.reviewer === initialState?.user && (
                    <Button
                      type="primary"
                      onClick={() => {
                        setEditing(current);
                        form.resetFields();
                        setPane('template-review');
                      }}
                    >
                      审核模板版本
                    </Button>
                  )}
                  {current.status === 'Published' && (
                    <>
                      <Button
                        onClick={() => {
                          begin('template');
                          setPreviousTemplate(current.name);
                          form.setFieldsValue(current.content);
                        }}
                      >
                        建立模板新版本
                      </Button>
                      <Button
                        disabled={!readyPatient || !settings.data?.path_enabled}
                        onClick={() => {
                          begin('enroll');
                          form.setFieldValue('template', current.name);
                          setTemplate(current);
                          form.setFieldValue(
                            'checks',
                            (current.content.admission_conditions || []).map((r: Row) => ({
                              condition: r.condition,
                              confirmed: false,
                              finding: '',
                            })),
                          );
                        }}
                      >
                        按此版本核对入径
                      </Button>
                      <Button
                        danger
                        onClick={() => {
                          setEditing(current);
                          form.resetFields();
                          setPane('template-suspend');
                        }}
                      >
                        停用此版本
                      </Button>
                    </>
                  )}
                </Space>
              </>
            )}
            {['PathVariance', 'PathExit'].includes(current.kind) && (
              <Descriptions
                column={1}
                items={[
                  { key: 'reason', label: '具体原因', children: current.content.reason },
                  { key: 'impact', label: '临床影响', children: current.content.impact },
                  { key: 'time', label: '实际时间', children: stamp(current.content.occurred_at) },
                  { key: 'followup', label: '后续方案', children: current.content.followup },
                  {
                    key: 'unfinished',
                    label: '未结任务处置',
                    children: current.content.unfinished_disposition,
                  },
                ]}
              />
            )}
          </Card>
        </Loading>
      )}
      <Loading busy={list.busy} error={list.error}>
        <Card title={view === 'templates' ? '路径模板与发布状态' : '当前授权路径与历史'}>
          <CompactTable
            dataSource={list.data?.rows || []}
            columns={[
              {
                title: '患者 / 路径',
                render: (_: any, r: Row) => (
                  <>
                    <strong>{r.patient_name || r.title}</strong>
                    <div>{r.patient_name ? r.title : ''}</div>
                  </>
                ),
              },
              { title: '实例 / 模板编号', dataIndex: 'name' },
              { title: '版本', dataIndex: 'revision' },
              { title: '负责医师', dataIndex: 'responsible_name' },
              { title: '状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
              {
                title: '操作',
                render: (_: any, r: Row) => (
                  <Button type="link" onClick={() => show(r.name)}>
                    查看详情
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
          pane === 'enroll'
            ? '患者入径核对与医嘱复用'
            : pane === 'template'
              ? '路径模板与专业准入条件'
              : pane === 'variance'
                ? '路径变异登记'
                : pane === 'adjust'
                  ? '路径调整与未来任务影响'
                  : pane === 'exit'
                    ? '退出路径与后续方案'
                    : pane === 'bind'
                      ? '关联本阶段原始业务'
                      : pane === 'history'
                        ? '完整路径版本与事件'
                        : pane === 'setting'
                          ? '本机构临床路径启用范围'
                          : '模板临床审核'
        }
        open={!!pane}
        onClose={() => setPane('')}
        form={form}
        footer={
          <Space>
            {pane !== 'history' && (
              <Button
                type="primary"
                loading={c.writing}
                onClick={async () => {
                  const values = await form.validateFields();
                  let result: Row;
                  if (pane === 'setting') {
                    result = await c.perform('path_setting', {
                      company: institution,
                      enabled: !!values.enabled,
                      reason: values.reason,
                      expected_modified: settings.data?.modified,
                    });
                    settings.reload();
                  } else if (pane === 'template') {
                    result = await c.perform('template_save', {
                      kind: 'PathTemplate',
                      company: institution,
                      name: editing?.name,
                      expected_modified: editing?.modified,
                      previous: previousTemplate || undefined,
                      content: values,
                    });
                  } else if (pane === 'template-submit') {
                    result = await c.perform('template_submit', {
                      name: editing?.name,
                      expected_modified: editing?.modified,
                      reviewer: values.reviewer,
                      note: values.note || '',
                    });
                  } else if (pane === 'template-review' || pane === 'path-review') {
                    result = await c.perform(pane === 'path-review' ? 'path_review' : 'template_review', {
                      name: editing?.name,
                      expected_modified: editing?.modified,
                      decision: values.decision,
                      note: values.note,
                    });
                  } else if (pane === 'template-suspend') {
                    result = await c.perform('template_suspend', {
                      name: editing?.name,
                      expected_modified: editing?.modified,
                      note: values.note,
                    });
                  } else if (pane === 'enroll') {
                    const data = {
                      patient: ctx.patient,
                      encounter: ctx.encounter,
                      episode: ctx.episode,
                      ...values,
                    };
                    if (!check) {
                      setCheck(await C('preview', { menu: '05', action: 'admission', data }));
                      return;
                    }
                    result = await c.perform('path_enroll', { ...data, token: check.token });
                  } else if (pane === 'variance') {
                    result = await c.perform('path_variance', {
                      name: editing?.name,
                      expected_modified: editing?.modified,
                      content: values,
                    });
                  } else if (pane === 'adjust') {
                    if (!check) {
                      setCheck(
                        await C('preview', {
                          menu: '05',
                          action: 'impact',
                          data: {
                            name: editing?.status === 'Returned' ? editing.previous_record : editing?.name,
                            content: {
                              reason: values.reason,
                              effective_at: values.effective_at,
                              stages: values.stages,
                            },
                          },
                        }),
                      );
                      return;
                    }
                    result = await c.perform('path_adjust', {
                      name: editing?.name,
                      expected_modified: editing?.modified,
                      reviewer: values.reviewer,
                      content: {
                        reason: values.reason,
                        effective_at: values.effective_at,
                        stages: values.stages,
                      },
                      token: check.token,
                    });
                  } else if (pane === 'exit') {
                    result = await c.perform('path_exit', {
                      name: editing?.name,
                      expected_modified: editing?.modified,
                      content: values,
                    });
                  } else {
                    result = await c.perform('path_bind_task', {
                      name: editing?.name,
                      expected_modified: editing?.modified,
                      reference: values.reference,
                    });
                  }
                  c.setDirty(false);
                  setPane('');
                  list.reload();
                  source.reload();
                  templates.reload();
                  if (pane !== 'setting' && pane !== 'bind') show(result.name);
                }}
              >
                {' '}
                {pane === 'enroll'
                  ? check
                    ? '确认入径'
                    : '核对准入与医嘱'
                  : pane === 'adjust'
                    ? check
                      ? '提交调整审核'
                      : '预览实际影响'
                    : pane === 'exit'
                      ? '确认退出并保留历史'
                      : pane === 'template-review'
                        ? '确认专业审核'
                        : '保存本次办理'}{' '}
              </Button>
            )}
            {pane === 'enroll' && check && !check.ready && (
              <Button
                onClick={async () => {
                  const values = form.getFieldsValue(true);
                  const result = await c.perform('path_supplement', {
                    patient: ctx.patient,
                    encounter: ctx.encounter,
                    episode: ctx.episode,
                    ...values,
                    responsible: values.physician,
                    due_on: values.supplement_due,
                    reason: values.clinical_opinion || '按准入阻断清单补充实际资料',
                  });
                  c.setDirty(false);
                  setPane('');
                  show(result.name);
                }}
              >
                登记补充待办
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
            setCheck(undefined);
          }}
        >
          {pane === 'setting' && (
            <>
              <Form.Item name="enabled" valuePropName="checked">
                <Checkbox>启用本机构临床路径新入径功能</Checkbox>
              </Form.Item>
              <TextAreaField name="reason" label="启停依据与机构范围" />
              <Notice title="停用新入径入口不删除既有路径、医嘱或历史。邀请和配置也不扩大患者权限。" />
            </>
          )}
          {pane === 'enroll' && (
            <>
              <Form.Item name="template" label="已发布适用路径版本" rules={required}>
                <Select
                  options={templates.data?.rows?.map((r: Row) => ({
                    value: r.name,
                    label: `${r.title} · V${r.revision}`,
                  }))}
                  onChange={async (id) => {
                    const value = await C('detail', { menu: '05', name: id });
                    setTemplate(value);
                    form.setFieldValue(
                      'checks',
                      value.content.admission_conditions.map((r: Row) => ({
                        condition: r.condition,
                        confirmed: false,
                        finding: '',
                      })),
                    );
                  }}
                />
              </Form.Item>
              <div className="clinical-form-grid">
                <Form.Item name="starts_on" label="入径日期" rules={required}>
                  <ClinicalDate />
                </Form.Item>
                <Form.Item name="physician" label="负责医师" rules={required}>
                  <StaffPicker company={institution} professional />
                </Form.Item>
              </div>
              <Form.List name="checks">
                {(fields) => (
                  <>
                    {fields.map((f, i) => (
                      <div key={f.key} className="clinical-form-list">
                        <Typography.Text strong>
                          {template?.content.admission_conditions[i]?.condition}
                        </Typography.Text>
                        <Form.Item name={[f.name, 'condition']} hidden>
                          <Input />
                        </Form.Item>
                        <Form.Item name={[f.name, 'confirmed']} valuePropName="checked">
                          <Checkbox>已按本次实际临床资料核实</Checkbox>
                        </Form.Item>
                        <TextAreaField name={[f.name, 'finding']} label="核对发现与排除条件依据" />
                      </div>
                    ))}
                  </>
                )}
              </Form.List>
              <TextAreaField name="clinical_opinion" label="临床准入意见" />
              <Form.List name="references">
                {(fields, { add, remove }) => (
                  <>
                    {fields.map((f) => (
                      <div className="clinical-form-list" key={f.key}>
                        <Form.Item name={[f.name, 'task_key']} label="本路径阶段任务" rules={required}>
                          <Select
                            options={template?.content.stages?.flatMap((s: Row, i: number) =>
                              s.tasks.map((r: Row, j: number) => ({
                                value: `${i + 1}:${j + 1}`,
                                label: `${s.title} · ${r.title}`,
                              })),
                            )}
                          />
                        </Form.Item>
                        <Form.Item name={[f.name, 'reference']} label="明确复用已有业务" rules={required}>
                          <SourcePicker {...ctx} />
                        </Form.Item>
                        <Button onClick={() => remove(f.name)}>不引用此项</Button>
                      </div>
                    ))}
                    <Button onClick={() => add({})}>关联已有医嘱或阶段资料</Button>
                  </>
                )}
              </Form.List>
              <Form.Item name="supplement_due" label="资料不足时的补充期限">
                <ClinicalDate time />
              </Form.Item>
              {check && (
                <Notice
                  warning={!check.ready}
                  title={check.ready ? '准入资料已通过当前版本核验，可确认入径。' : check.problems.join('；')}
                />
              )}
            </>
          )}
          {pane === 'template' && (
            <>
              <div className="clinical-form-grid">
                <Form.Item name="title" label="路径模板名称" rules={required}>
                  <Input />
                </Form.Item>
                <Form.Item name="starts_on" label="模板有效开始" rules={required}>
                  <ClinicalDate />
                </Form.Item>
                <Form.Item name="ends_on" label="模板有效结束" rules={required}>
                  <ClinicalDate />
                </Form.Item>
                <Form.Item name="review_on" label="模板复核节点" rules={required}>
                  <ClinicalDate />
                </Form.Item>
              </div>
              <PlanItems form={form} catalog={catalog.data} options={ctx.options} company={institution} />
              <Typography.Title level={5}>专业准入及排除条件</Typography.Title>
              <Form.List name="admission_conditions">
                {(fields, { add, remove }) => (
                  <>
                    {fields.map((f) => (
                      <div className="clinical-form-list" key={f.key}>
                        <TextAreaField name={[f.name, 'condition']} label="必须核实的临床条件" />
                        <TextAreaField name={[f.name, 'method']} label="核验依据与排除说明" />
                        <Button onClick={() => remove(f.name)}>移除此条件</Button>
                      </div>
                    ))}
                    <Button onClick={() => add({})}>增加准入条件</Button>
                  </>
                )}
              </Form.List>
              <StageEditor />
            </>
          )}
          {['template-submit', 'template-review', 'path-review'].includes(pane) && (
            <>
              {pane === 'template-submit' ? (
                <Form.Item name="reviewer" label="另一位专业审核医师" rules={required}>
                  <StaffPicker company={institution} professional />
                </Form.Item>
              ) : (
                <Form.Item name="decision" label="专业审核结论" rules={required}>
                  <Select
                    options={[
                      {
                        value: 'approve',
                        label: pane === 'path-review' ? '批准此路径调整' : '发布此专业版本',
                      },
                      { value: 'return', label: '退回补充' },
                    ]}
                  />
                </Form.Item>
              )}
              <TextAreaField name="note" label="审核或提交意见" />
            </>
          )}
          {pane === 'template-suspend' && <TextAreaField name="note" label="停用原因" />}
          {pane === 'variance' && (
            <>
              <Form.Item name="stage" label="本次实际阶段" rules={required}>
                <Select
                  options={current?.content.template_snapshot.stages.map((s: Row, i: number) => ({
                    value: i + 1,
                    label: s.title,
                  }))}
                />
              </Form.Item>
              <Form.Item name="occurred_at" label="实际发生时间" rules={required}>
                <ClinicalDate time />
              </Form.Item>
              <Form.Item name="category" label="变异类别" rules={required}>
                <Select
                  options={['病情变化', '患者意愿', '资源或时间', '资料补充', '其他临床原因'].map(
                    (value) => ({ value, label: value }),
                  )}
                />
              </Form.Item>
              <TextAreaField name="reason" label="具体变异原因" />
              <TextAreaField name="impact" label="临床影响与处置依据" />
              <Form.Item name="responsible" label="实际责任人" rules={required}>
                <StaffPicker company={institution} />
              </Form.Item>
            </>
          )}
          {pane === 'adjust' && (
            <>
              <Form.Item name="effective_at" label="拟生效时间" rules={required}>
                <ClinicalDate time />
              </Form.Item>
              <TextAreaField name="reason" label="调整依据与具体说明" />
              <Form.Item name="reviewer" label="临床复核医师" rules={required}>
                <StaffPicker company={institution} professional />
              </Form.Item>
              <StageEditor />
              {check && (
                <CompactTable
                  dataSource={check.tasks}
                  columns={[
                    { title: '原阶段任务', dataIndex: 'title' },
                    {
                      title: '实际状态',
                      dataIndex: 'actual_status',
                      render: (v: any) => <State value={v} />,
                    },
                    { title: '原证据', render: (_: any, r: Row) => r.evidence?.name || '待办理' },
                  ]}
                />
              )}
              <Notice warning title="调整仅对未来未完成安排提出新版本；医嘱变化与资源重新排程另行办理。" />
            </>
          )}
          {pane === 'exit' && (
            <>
              <Form.Item name="exit_type" label="退出类型" rules={required}>
                <Select
                  options={[
                    { value: 'Completed', label: '完成退出（需实际必需阶段完成）' },
                    { value: 'Early Exit', label: '中途退出' },
                  ]}
                />
              </Form.Item>
              <Form.Item name="occurred_at" label="实际退出时间" rules={required}>
                <ClinicalDate time />
              </Form.Item>
              <TextAreaField name="reason" label="退出原因与阶段评价" />
              <TextAreaField name="unfinished_disposition" label="未结任务逐项处置" />
              <TextAreaField name="followup" label="后续方案与临床安排" />
              <Notice warning title="退出路径不会结束其他疗程或删除原医嘱、执行、费用与签名。" />
            </>
          )}
          {pane === 'bind' && (
            <>
              <Notice title="仅关联本患者本次就诊的实际业务；完成状态由原业务读取。" />
              <Form.Item name="reference" label="本阶段的原始业务记录" rules={required}>
                <SourcePicker
                  patient={editing?.patient || ctx.patient}
                  encounter={editing?.encounter_key || ctx.encounter}
                  episode={editing?.patient_episode || ctx.episode}
                />
              </Form.Item>
            </>
          )}
        </Form>
        {pane === 'history' && (
          <Timeline
            items={history?.versions?.flatMap((v: Row) =>
              v.events.map((e: Row) => ({
                children: (
                  <>
                    <strong>
                      V{v.revision} · {t(v.status)}
                    </strong>
                    <div>
                      {stamp(e.creation)} · {e.actor_name} · {e.action}
                    </div>
                    <div>{e.note}</div>
                  </>
                ),
              })),
            )}
          />
        )}
      </ClinicalDrawer>
    </div>
  );
}
function StageEditor() {
  return (
    <>
      <Typography.Title level={5}>路径阶段与原始业务完成条件</Typography.Title>
      <Form.List name="stages">
        {(fields, { add, remove }) => (
          <>
            {fields.map((stage) => (
              <Card
                className="clinical-editor-card"
                key={stage.key}
                size="small"
                title={`阶段 ${stage.name + 1}`}
                extra={<Button onClick={() => remove(stage.name)}>移除阶段</Button>}
              >
                <Form.Item name={[stage.name, 'title']} label="阶段名称" rules={required}>
                  <Input />
                </Form.Item>
                <Form.List name={[stage.name, 'tasks']}>
                  {(tasks, { add, remove }) => (
                    <>
                      {tasks.map((task) => (
                        <div className="clinical-form-list" key={task.key}>
                          <div className="clinical-form-grid">
                            <Form.Item name={[task.name, 'title']} label="临床任务名称" rules={required}>
                              <Input />
                            </Form.Item>
                            <Form.Item name={[task.name, 'kind']} label="实际完成来源" rules={required}>
                              <Select
                                options={['assessment', 'order', 'execution', 'document'].map((value) => ({
                                  value,
                                  label: t(value),
                                }))}
                              />
                            </Form.Item>
                            <Form.Item
                              name={[task.name, 'offset_days']}
                              label="入径后第几天完成"
                              rules={required}
                            >
                              <InputNumber min={0} max={366} precision={0} />
                            </Form.Item>
                            <Form.Item name={[task.name, 'required']} valuePropName="checked">
                              <Checkbox>此阶段必需完成</Checkbox>
                            </Form.Item>
                          </div>
                          <Button onClick={() => remove(task.name)}>移除任务</Button>
                        </div>
                      ))}
                      <Button onClick={() => add({ required: true })}>增加阶段任务</Button>
                    </>
                  )}
                </Form.List>
              </Card>
            ))}
            <Button onClick={() => add({ tasks: [] })}>增加路径阶段</Button>
          </>
        )}
      </Form.List>
    </>
  );
}

import { useLocation } from '@umijs/max';
import {
  App,
  Card,
  Descriptions,
  Empty,
  Form,
  Input,
  InputNumber,
  Select,
  Space,
  Tabs,
  Timeline,
  Tree,
  Typography,
} from 'antd';
import { useEffect, useState } from 'react';
import { MedicalTemplateInput, medicalTemplateForSave } from '../components/MedicalTemplateInput';
import { ClinicalDrawer, Loading } from '../patient/shared';
import type { Row } from '../services/types';
import {
  Button,
  C,
  type ClinicalContext,
  ClinicalDate,
  CompactTable,
  EmptyContext,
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

const goalFields = [
  'title',
  'goal_type',
  'parent',
  'description',
  'baseline',
  'method',
  'due_on',
  'responsible',
  'baseline_observation',
  'target',
];
const planFields = [
  'title',
  'starts_on',
  'ends_on',
  'review_on',
  'physician',
  'goals',
  'items',
  'source_template',
  'source_template_digest',
  'reason',
  'clinical_note',
  'admission_conditions',
  'stages',
  'special_arrangement',
];
export function Plans(ctx: ClinicalContext & { options?: Row }) {
  const c = useClinical();
  const { message } = App.useApp();
  const q = new URLSearchParams(useLocation().search);
  const selected = q.get('record') || '';
  const [view, setView] = useState('plans');
  const [company, setCompany] = useState('');
  const institution = ctx.options?.context?.company || company || '';
  const [page, setPage] = useState(1);
  const [goalPage, setGoalPage] = useState(1);
  const [search, setSearch] = useState('');
  const [pane, setPane] = useState('');
  const [editing, setEditing] = useState<Row>();
  const [previous, setPrevious] = useState('');
  const [form] = Form.useForm();
  const [_impact, setImpact] = useState<Row>();
  const [history, setHistory] = useState<Row>();
  const [goal, setGoal] = useState<Row>();
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new selected record resets its modal context.
  useEffect(() => {
    setPane('');
    form.resetFields();
    setPrevious('');
    setImpact(undefined);
  }, [selected, form]);
  const template = view === 'templates';
  const kinds = template ? 'PlanTemplate' : view === 'summaries' ? 'Summary' : 'Plan';
  const list = useRemote(
    () =>
      C('queue', {
        menu: '03',
        filters: {
          kind: kinds,
          company: institution,
          patient: template ? '' : ctx.patient,
          encounter: template ? '' : ctx.encounter === 'current' ? '' : ctx.encounter,
          patient_episode: template ? '' : ctx.episode,
          search,
        },
        page,
      }),
    [kinds, institution, ctx.patient, ctx.encounter, ctx.episode, search, page],
  );
  const goals = useRemote(
    () =>
      ctx.patient && ctx.encounter !== 'current'
        ? C('queue', {
            menu: '03',
            filters: {
              kind: 'Goal',
              patient: ctx.patient,
              encounter: ctx.encounter,
              patient_episode: ctx.episode,
            },
            page: goalPage,
          })
        : Promise.resolve(undefined),
    [ctx.patient, ctx.encounter, ctx.episode, goalPage],
  );
  const detail = useRemote(
    () => (selected ? C('detail', { menu: '03', name: selected }) : Promise.resolve(undefined)),
    [selected],
  );
  const catalog = useRemote(() => C('preview', { menu: '04', action: 'catalog', data: {} }), []);
  const current = detail.data;
  const _active = list.data?.rows.find((r: Row) => r.status === 'Effective');
  const canPatient = !!ctx.patient && ctx.encounter !== 'current' && !!ctx.episode;
  const open = (record: Row) => {
    setEditing(record);
    form.setFieldsValue(record.content || {});
    setPane(record.kind === 'Goal' ? 'goal' : record.kind === 'Summary' ? 'summary' : 'plan');
  };
  const create = (kind: string) => {
    form.resetFields();
    setEditing(undefined);
    setPrevious('');
    setImpact(undefined);
    form.setFieldsValue(kind === 'Goal' ? { goal_type: 'Short Term' } : { items: [], goals: [] });
    setPane(kind === 'Goal' ? 'goal' : kind === 'Summary' ? 'summary' : 'plan');
  };
  const show = (name: string) => {
    const query = new URLSearchParams(q);
    query.set('record', name);
    c.go(`/03/03?${query}`);
  };
  const identity = { patient: ctx.patient, encounter: ctx.encounter, episode: ctx.episode };
  const goalList = goals.data?.rows || [];
  const _long = goalList.filter((r: Row) => r.content?.goal_type === 'Long Term');
  return (
    <div data-testid="clinical-plans">
      {selected && detail.error && (
        <Loading busy={false} error={detail.error}>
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
          { key: 'plans', label: '目标与治疗方案' },
          { key: 'summaries', label: '疗程结束评价与小结' },
          { key: 'templates', label: '已审核方案模板' },
        ]}
      />
      <QueryBar
        onSearch={(s) => {
          setSearch(s);
          setPage(1);
        }}
      >
        <Select
          aria-label="方案模板所属机构"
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
          disabled={!ctx.options?.capabilities.doctor || (!template && !canPatient)}
          onClick={() => {
            if (template && !institution) {
              message.info('请先选择所属机构，再维护方案模板。');
              return;
            }
            create(template ? 'PlanTemplate' : view === 'summaries' ? 'Summary' : 'Plan');
          }}
        >
          {template ? '维护方案模板' : view === 'summaries' ? '建立康复小结' : '创建治疗方案'}
        </Button>
        {!template && view !== 'summaries' && (
          <>
            <Button
              disabled={!canPatient || !ctx.options?.capabilities.doctor}
              onClick={() => create('Goal')}
            >
              新增短长期目标
            </Button>
            <Button
              disabled={!canPatient}
              onClick={() => {
                form.resetFields();
                setPane('copy');
              }}
            >
              选择方案模板
            </Button>
          </>
        )}
      </QueryBar>
      {current && (
        <Card title={current.title} className="clinical-gap">
          <RecordIdentity record={current} />
          <Descriptions
            column={2}
            items={[
              { key: 'v', label: '当前版本', children: `V${current.revision}` },
              { key: 'author', label: '制定人', children: current.author_name },
              { key: 'responsible', label: '责任人', children: current.responsible_name },
              { key: 'reviewer', label: '审核医师', children: current.reviewer_name },
              {
                key: 'date',
                label: '计划周期',
                children: `${current.content.starts_on || '—'} 至 ${current.content.ends_on || '—'}`,
              },
              { key: 'effective', label: '生效时间', children: stamp(current.effective_at) },
            ]}
          />
          <div className="clinical-section-actions">
            {current.can_edit && <Button onClick={() => open(current)}>编辑当前草稿</Button>}
            {['Draft', 'Returned'].includes(current.status) &&
              current.kind !== 'Goal' &&
              current.kind !== 'Summary' && (
                <Button
                  type="primary"
                  onClick={() => {
                    setEditing(current);
                    form.resetFields();
                    setPane('submit');
                  }}
                >
                  提交审核
                </Button>
              )}
            {current.can_review && (
              <Button
                type="primary"
                onClick={async () => {
                  setEditing(current);
                  setImpact(
                    await C('preview', { menu: '03', action: 'impact', data: { name: current.name } }),
                  );
                  form.resetFields();
                  setPane('review');
                }}
              >
                审核与生效核对
              </Button>
            )}
            {current.kind === 'Plan' && current.status === 'Effective' && (
              <Button
                onClick={() => {
                  form.setFieldsValue(Object.fromEntries(planFields.map((k) => [k, current.content[k]])));
                  setEditing(undefined);
                  setPrevious(current.name);
                  setPane('plan');
                }}
              >
                调整方案并建立新版本
              </Button>
            )}
            {current.kind === 'Summary' && current.status === 'Draft' && (
              <Button
                type="primary"
                onClick={async () => {
                  await c.perform('summary_submit', {
                    name: current.name,
                    expected_modified: current.modified,
                  });
                  detail.reload();
                }}
              >
                提交本人签署
              </Button>
            )}
            {current.status === 'Pending Signature' && (
              <Button
                onClick={() =>
                  c.perform('signature_request', { name: current.name, expected_modified: current.modified })
                }
              >
                进入本人签署
              </Button>
            )}
            {current.kind === 'PlanTemplate' && current.status === 'Published' && (
              <Button
                onClick={() => {
                  form.setFieldsValue(Object.fromEntries(planFields.map((k) => [k, current.content[k]])));
                  setEditing(undefined);
                  setPrevious(current.name);
                  setPane('plan');
                }}
              >
                建立模板新版本
              </Button>
            )}
            {current.kind === 'PlanTemplate' && current.status === 'Published' && (
              <Button
                danger
                onClick={() => {
                  setEditing(current);
                  form.resetFields();
                  setPane('suspend');
                }}
              >
                停用此模板版本
              </Button>
            )}
            <Button
              onClick={async () => {
                setHistory(await C('history', { name: current.name }));
                setPane('history');
              }}
            >
              版本与有效范围
            </Button>
          </div>
          {current.content.items && <ProjectTable items={current.content.items} />}
        </Card>
      )}
      {!template && !canPatient && <EmptyContext episode />}
      {!template && view === 'plans' && canPatient && (
        <div className="clinical-columns clinical-gap">
          <Card title="康复目标层级">
            <GoalTree goals={goalList} onSelect={setGoal} />
            <PaginationBar data={goals.data} page={goalPage} onChange={setGoalPage} />
          </Card>
          <Card title={goal?.title || '目标与基线'}>
            {goal ? (
              <GoalRead
                goal={goal}
                onEdit={async () => open(await C('detail', { menu: '03', name: goal.name }))}
                onEvaluate={async () => {
                  setEditing(await C('detail', { menu: '03', name: goal.name }));
                  form.resetFields();
                  setPane('evaluate');
                }}
              />
            ) : (
              <Empty description="选择目标核对基线、评价方式与实际责任人" />
            )}
          </Card>
        </div>
      )}
      <Loading busy={list.busy} error={list.error}>
        <Card
          title={
            template
              ? '方案模板与发布状态'
              : view === 'summaries'
                ? '疗程结束评价与康复小结'
                : '当前与历史治疗方案'
          }
        >
          <CompactTable
            dataSource={list.data?.rows || []}
            columns={[
              {
                title: '名称 / 版本',
                render: (_: any, r: Row) => (
                  <>
                    <strong>{r.title}</strong>
                    <div className="clinical-evidence-label">
                      V{r.revision} · {r.name}
                    </div>
                  </>
                ),
              },
              { title: '患者', dataIndex: 'patient_name' },
              { title: '责任人', dataIndex: 'responsible_name' },
              { title: '审核医师', dataIndex: 'reviewer_name' },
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
          pane === 'goal'
            ? '短长期目标与基线绑定'
            : pane === 'evaluate'
              ? '目标完成评价与证据'
              : pane === 'copy'
                ? '选择已发布方案模板'
                : pane === 'plan'
                  ? template
                    ? '方案模板内容与适用范围'
                    : previous
                      ? '方案调整与未来任务核对'
                      : '项目频次周期与资源配置'
                  : pane === 'summary'
                    ? '疗程结束评价与康复小结'
                    : pane === 'history'
                      ? '版本链与历史有效范围'
                      : pane === 'review'
                        ? '方案审核与生效核对'
                        : pane === 'suspend'
                          ? '停用模板版本'
                          : '提交临床审核'
        }
        open={!!pane}
        onClose={() => setPane('')}
        form={form}
        footer={
          <Space>
            {!['history', 'copy'].includes(pane) && (
              <Button
                type="primary"
                loading={c.writing}
                onClick={async () => {
                  const values = await form.validateFields();
                  let result: Row;
                  if (pane === 'goal') {
                    const content = Object.fromEntries(goalFields.map((k) => [k, values[k] ?? '']));
                    result = await c.perform('goal_save', {
                      ...identity,
                      name: editing?.name,
                      expected_modified: editing?.modified,
                      content,
                    });
                  } else if (pane === 'plan') {
                    const isPlanTemplate =
                      template ||
                      editing?.kind === 'PlanTemplate' ||
                      (previous && current?.kind === 'PlanTemplate');
                    const content = Object.fromEntries(
                      planFields.filter((k) => values[k] !== undefined).map((k) => [k, values[k]]),
                    );
                    result = await c.perform(isPlanTemplate ? 'template_save' : 'plan_save', {
                      ...identity,
                      company: institution,
                      name: editing?.name,
                      expected_modified: editing?.modified,
                      previous: previous || undefined,
                      kind: 'PlanTemplate',
                      ...(!isPlanTemplate && !editing?.name
                        ? { medical_template: medicalTemplateForSave(form, 'clinical_note') }
                        : {}),
                      content,
                    });
                  } else if (pane === 'submit') {
                    let token: string | undefined;
                    if (editing?.previous_record) {
                      const check = await C('preview', {
                        menu: '03',
                        action: 'impact',
                        data: { name: editing.previous_record, content: editing.content },
                      });
                      token = check.token;
                    }
                    result = await c.perform(
                      editing?.kind === 'PlanTemplate' ? 'template_submit' : 'plan_submit',
                      {
                        name: editing?.name,
                        expected_modified: editing?.modified,
                        reviewer: values.reviewer,
                        note: values.note || '',
                        token,
                      },
                    );
                  } else if (pane === 'review') {
                    result = await c.perform(
                      editing?.kind === 'PlanTemplate' ? 'template_review' : 'plan_review',
                      {
                        name: editing?.name,
                        expected_modified: editing?.modified,
                        decision: values.decision,
                        note: values.note,
                      },
                    );
                  } else if (pane === 'evaluate') {
                    result = await c.perform('goal_evaluate', {
                      name: editing?.name,
                      expected_modified: editing?.modified,
                      evaluation: values,
                    });
                  } else if (pane === 'summary') {
                    result = await c.perform('summary_save', {
                      ...identity,
                      name: editing?.name,
                      expected_modified: editing?.modified,
                      content: values,
                    });
                  } else {
                    result = await c.perform('template_suspend', {
                      name: editing?.name,
                      expected_modified: editing?.modified,
                      note: values.note,
                    });
                  }
                  c.setDirty(false);
                  setPane('');
                  list.reload();
                  goals.reload();
                  show(result.name);
                }}
              >
                {' '}
                {pane === 'review'
                  ? '确认审核结论'
                  : pane === 'submit'
                    ? '提交临床审核'
                    : pane === 'evaluate'
                      ? '保存有证据的目标评价'
                      : pane === 'suspend'
                        ? '确认停用'
                        : '保存草稿'}{' '}
              </Button>
            )}
          </Space>
        }
      >
        <Form form={form} layout="vertical" onValuesChange={() => c.setDirty(true)}>
          {pane === 'goal' && (
            <>
              <div className="clinical-form-grid">
                <Form.Item name="title" label="目标名称" rules={required}>
                  <Input maxLength={160} />
                </Form.Item>
                <Form.Item name="goal_type" label="目标类型" rules={required}>
                  <Select
                    options={['Short Term', 'Long Term'].map((value) => ({ value, label: t(value) }))}
                  />
                </Form.Item>
                <Form.Item name="parent" label="上级长期目标">
                  <Select
                    allowClear
                    options={goalList
                      .filter((r: Row) => r.name !== editing?.name)
                      .map((r: Row) => ({ value: r.name, label: r.title }))}
                  />
                </Form.Item>
                <Form.Item name="baseline" label="基线报告版本" rules={required}>
                  <BaselinePicker {...ctx} />
                </Form.Item>
                <Form.Item name="due_on" label="目标期限" rules={required}>
                  <ClinicalDate />
                </Form.Item>
                <Form.Item name="responsible" label="实际责任人" rules={required}>
                  <StaffPicker company={institution} />
                </Form.Item>
              </div>
              <TextAreaField name="description" label="具体目标描述" />
              <TextAreaField name="baseline_observation" label="基线表现" />
              <TextAreaField name="target" label="经临床确认的目标表现" />
              <TextAreaField name="method" label="评价方式" />
              <Notice title="目标值由医师明确确认；系统不以默认分值或治疗次数推断目标达成。" />
            </>
          )}
          {pane === 'plan' && (
            <>
              <div className="clinical-form-grid">
                <Form.Item name="title" label={template ? '方案模板名称' : '方案名称'} rules={required}>
                  <Input maxLength={160} />
                </Form.Item>
                <Form.Item name="physician" label="负责医师" rules={!template ? required : undefined}>
                  <StaffPicker company={institution} professional />
                </Form.Item>
                <Form.Item name="starts_on" label="开始日期" rules={required}>
                  <ClinicalDate />
                </Form.Item>
                <Form.Item name="ends_on" label="结束日期" rules={required}>
                  <ClinicalDate />
                </Form.Item>
                <Form.Item name="review_on" label="复评节点" rules={required}>
                  <ClinicalDate />
                </Form.Item>
                {!template && (
                  <Form.Item name="goals" label="关联本疗程目标">
                    <Select
                      mode="multiple"
                      options={goalList.map((r: Row) => ({ value: r.name, label: r.title }))}
                    />
                  </Form.Item>
                )}
              </div>
              {!template && editing?.kind !== 'PlanTemplate' && (
                <>
                  <MedicalTemplateInput
                    form={form}
                    context={identity}
                    kind="Plan"
                    field="clinical_note"
                    frozen={editing?.content?.medical_template_snapshot}
                    canChoose={!editing?.name}
                    disabled={c.writing || !!c.pending}
                    changed={() => c.setDirty(true)}
                  />
                  <TextAreaField name="clinical_note" label="方案说明" required={false} />
                </>
              )}
              <PlanItems form={form} catalog={catalog.data} options={ctx.options} company={institution} />
              {previous && <TextAreaField name="reason" label="本次调整原因" />}
              <TextAreaField name="special_arrangement" label="特殊安排与资源说明" required={false} />
              <Notice
                warning
                title="方案生效不代替医嘱确认；项目和频次改变后仍须核对医嘱与排程。已完成记录继续关联原版本。"
              />
            </>
          )}
          {pane === 'submit' && (
            <>
              <Form.Item name="reviewer" label="另一位实际临床复核医师" rules={required}>
                <StaffPicker company={editing?.company || institution} professional />
              </Form.Item>
              <TextAreaField name="note" label="提交说明" required={false} />
              <Notice title="提交后冻结当前版本；退回保留具体意见，再提交不覆盖原审核链。" />
            </>
          )}
          {pane === 'review' && (
            <>
              {editing?.content?.items && <ProjectTable items={editing.content.items} />}
              <Notice
                warning
                title="只审核当前方案版本与生效范围；临床医嘱、签章、资源占用和收费仍独立核验。"
              />
              <Form.Item name="decision" label="审核结论" rules={required}>
                <Select
                  options={[
                    { value: 'approve', label: '通过并按明确范围生效' },
                    { value: 'return', label: '退回补充' },
                  ]}
                />
              </Form.Item>
              <TextAreaField name="note" label="实际审核意见" />
            </>
          )}
          {pane === 'evaluate' && (
            <>
              <Form.Item name="observed_at" label="实际评价时间" rules={required}>
                <ClinicalDate time />
              </Form.Item>
              <Form.Item name="outcome" label="目标完成情况" rules={required}>
                <Select
                  options={['Achieved', 'Partially Achieved', 'Not Achieved'].map((value) => ({
                    value,
                    label: t(value),
                  }))}
                />
              </Form.Item>
              <Form.Item name="evidence" label="实际评价证据" rules={required}>
                <SourcePicker {...ctx} />
              </Form.Item>
              <TextAreaField name="observation" label="实际评价发现" />
              <TextAreaField name="reason" label="未达成或部分达成原因" required={false} />
              <TextAreaField name="recommendations" label="后续建议" />
              <Notice title="每项目标分别以原始评估或执行证据评价，不以完成次数代替疗效判断。" />
            </>
          )}
          {pane === 'summary' && (
            <>
              <Form.Item name="title" label="康复小结名称" rules={required}>
                <Input />
              </Form.Item>
              <Form.Item name="evaluated_at" label="结束评价日期" rules={required}>
                <ClinicalDate />
              </Form.Item>
              <TextAreaField name="functional_change" label="有依据的功能变化" />
              <TextAreaField name="goal_evaluation" label="目标完成情况" />
              <TextAreaField name="unfinished" label="未完成与后续安排" />
              <Form.Item name="evidence" label="关联真实评估与执行资料" rules={required}>
                <SourcePicker {...ctx} multiple />
              </Form.Item>
              <Notice
                warning
                title="本次只保存小结草稿。本人签署与归档完成后，再进入疗程结束核对；未结费用继续独立跟踪。"
              />
            </>
          )}
          {pane === 'suspend' && <TextAreaField name="note" label="停用原因与适用范围" />}
        </Form>
        {pane === 'copy' && (
          <PublishedTemplates
            company={institution}
            onSelect={async (name) => {
              const result = await c.perform('plan_copy', { ...identity, template: name });
              setPane('');
              show(result.name);
              list.reload();
            }}
          />
        )}
        {pane === 'history' && (
          <Timeline
            items={history?.versions?.map((v: Row) => ({
              children: (
                <>
                  <strong>
                    V{v.revision} · {v.title}
                  </strong>
                  <div>
                    <State value={v.status} />
                    {stamp(v.effective_at)}
                  </div>
                  {v.events?.map((e: Row) => (
                    <div key={e.name}>
                      {stamp(e.creation)} · {e.actor_name} · {e.action} {e.note}
                    </div>
                  ))}
                </>
              ),
            }))}
          />
        )}
      </ClinicalDrawer>
    </div>
  );
}
export function PlanItems({
  catalog,
  options,
  company,
}: {
  form: any;
  catalog?: Row;
  options?: Row;
  company: string;
}) {
  return (
    <Form.List name="items">
      {(fields, { add, remove }) => (
        <>
          <Typography.Title level={5}>治疗项目、频次周期与资源</Typography.Title>
          {fields.map((f) => (
            <Card
              key={f.key}
              size="small"
              className="clinical-editor-card"
              title={`项目 ${f.name + 1}`}
              extra={<Button onClick={() => remove(f.name)}>移除</Button>}
            >
              <div className="clinical-form-grid">
                <Form.Item name={[f.name, 'therapy_type']} label="治疗项目" rules={required}>
                  <Select
                    showSearch
                    optionFilterProp="label"
                    options={catalog?.projects?.map((r: Row) => ({
                      value: r.name,
                      label: r.therapy_type || r.name,
                    }))}
                  />
                </Form.Item>
                <Form.Item name={[f.name, 'frequency']} label="明确频次" rules={required}>
                  <Input placeholder="由医师明确，不自动推算剂量" />
                </Form.Item>
                <Form.Item name={[f.name, 'sessions']} label="计划次数" rules={required}>
                  <InputNumber min={1} max={10000} precision={0} />
                </Form.Item>
                <Form.Item name={[f.name, 'responsible_role']} label="执行岗位" rules={required}>
                  <Select
                    options={['Rehab Physician', 'Rehab Therapist', 'Rehab Nurse'].map((value) => ({
                      value,
                      label: t(value),
                    }))}
                  />
                </Form.Item>
                <Form.Item name={[f.name, 'team']} label="责任团队" rules={required}>
                  <Select
                    options={options?.teams
                      ?.filter((r: Row) => r.company === company)
                      .map((r: Row) => ({ value: r.name, label: r.team_name }))}
                  />
                </Form.Item>
                <Form.Item name={[f.name, 'review_on']} label="项目复评节点">
                  <ClinicalDate />
                </Form.Item>
                <Form.Item name={[f.name, 'starts_on']} label="项目开始日期" rules={required}>
                  <ClinicalDate />
                </Form.Item>
                <Form.Item name={[f.name, 'ends_on']} label="项目结束日期" rules={required}>
                  <ClinicalDate />
                </Form.Item>
              </div>
              <TextAreaField name={[f.name, 'resource']} label="人员资质、场地与设备要求" />
              <TextAreaField name={[f.name, 'purpose']} label="临床目的" />
            </Card>
          ))}
          <Button onClick={() => add({})}>增加治疗项目</Button>
        </>
      )}
    </Form.List>
  );
}
function GoalTree({ goals, onSelect }: { goals: Row[]; onSelect: (v: Row) => void }) {
  return goals.length ? (
    <Tree
      defaultExpandAll
      treeData={goals
        .filter((r) => !r.content?.parent || !goals.some((p) => p.name === r.content.parent))
        .map((r) => ({
          key: r.name,
          title: r.title,
          children: goals
            .filter((c) => c.content?.parent === r.name)
            .map((c) => ({ key: c.name, title: c.title })),
        }))}
      onSelect={(ids) => {
        const row = goals.find((r) => r.name === ids[0]);
        if (row) onSelect(row);
      }}
    />
  ) : (
    <Empty description="本疗程尚无明确目标" />
  );
}
function GoalRead({ goal, onEdit, onEvaluate }: { goal: Row; onEdit: () => void; onEvaluate: () => void }) {
  const detail = useRemote(() => C('detail', { menu: '03', name: goal.name }), [goal.name]);
  const v = detail.data;
  return (
    <Loading busy={detail.busy} error={detail.error}>
      {v && (
        <>
          <Descriptions
            column={1}
            items={[
              { key: 'type', label: '目标类型', children: t(v.content.goal_type) },
              { key: 'baseline', label: '基线报告', children: v.content.baseline },
              { key: 'method', label: '评价方式', children: v.content.method },
              { key: 'deadline', label: '目标期限', children: v.content.due_on },
              { key: 'staff', label: '责任人', children: v.responsible_name },
              { key: 'evaluation', label: '当前评价', children: t(v.content.evaluation?.outcome) },
            ]}
          />
          <Space wrap>
            <Button onClick={onEdit}>编辑目标</Button>
            <Button onClick={onEvaluate}>有证据的目标评价</Button>
          </Space>
        </>
      )}
    </Loading>
  );
}
function BaselinePicker(ctx: ClinicalContext & { value?: string; onChange?: (v: string) => void }) {
  return (
    <SourcePicker
      {...ctx}
      kind="Rehab Assessment Task"
      value={ctx.value ? { doctype: 'Rehab Assessment Task', name: ctx.value } : undefined}
      onChange={(r) => ctx.onChange?.(r?.name || '')}
    />
  );
}
export function PublishedTemplates({
  company,
  onSelect,
  kind = 'PlanTemplate',
}: {
  company: string;
  onSelect: (name: string) => void;
  kind?: string;
}) {
  const data = useRemote(
    () => C('queue', { menu: '03', filters: { kind, company, status: 'Published' } }),
    [kind, company],
  );
  return (
    <Loading busy={data.busy} error={data.error}>
      <CompactTable
        dataSource={data.data?.rows || []}
        columns={[
          { title: '已发布模板', dataIndex: 'title' },
          { title: '版本', dataIndex: 'revision' },
          { title: '审核医师', dataIndex: 'reviewer_name' },
          {
            title: '操作',
            render: (_: any, r: Row) => (
              <Button type="link" onClick={() => onSelect(r.name)}>
                引用此版本
              </Button>
            ),
          },
        ]}
      />
    </Loading>
  );
}
function ProjectTable({ items }: { items: Row[] }) {
  return (
    <CompactTable
      dataSource={items.map((r, i) => ({ ...r, key: i }))}
      rowKey="key"
      columns={[
        { title: '项目', dataIndex: 'therapy_type' },
        {
          title: '频次与周期',
          render: (_: any, r: Row) => `${r.frequency} · ${r.starts_on || '—'} 至 ${r.ends_on || '—'}`,
        },
        { title: '资源要求', dataIndex: 'resource' },
        { title: '复评节点', dataIndex: 'review_on' },
        { title: '复用原医嘱', dataIndex: 'reuse_order' },
      ]}
    />
  );
}

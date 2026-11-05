import { useLocation, useModel } from '@umijs/max';
import {
  Alert,
  App,
  Card,
  Checkbox,
  Descriptions,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Progress,
  Radio,
  Segmented,
  Select,
  Space,
  Steps,
  Tabs,
  Typography,
} from 'antd';
import { useEffect, useRef, useState } from 'react';
import { Assignments, ClinicalDrawer, Loading, PatientPicker, serializeAssignments } from '../patient/shared';
import { api } from '../services/api';
import type { Row } from '../services/types';
import { clearEncrypted, readEncrypted, saveEncrypted } from './offline';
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
  StaffPicker,
  State,
  stamp,
  TextAreaField,
  t,
  useClinical,
  useRemote,
} from './shared';

const cleanAnswer = (r: Row) => ({
  idx: r.idx,
  state: r.state,
  score: r.state === 'Answered' ? (r.score ?? null) : null,
  reason: r.reason || '',
});
function entry(form: Row) {
  return {
    answers: (form.answers || []).map(cleanAnswer),
    ...Object.fromEntries(
      ['conclusion', 'recommendations', 'problem', 'goal', 'review_on', 'observed_at', 'notes'].map((k) => [
        k,
        form[k] || '',
      ]),
    ),
  };
}

export function Assessment(ctx: ClinicalContext & { options?: Row }) {
  const c = useClinical();
  const { message } = App.useApp();
  const { initialState } = useModel('@@initialState');
  const location = useLocation();
  const query = new URLSearchParams(location.search);
  const selected = query.get('task') || '';
  const [view, setView] = useState('pending');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [chosen, setChosen] = useState<Row[]>([]);
  const [assigning, setAssigning] = useState(false);
  const [assignForm] = Form.useForm();
  const assignPatients = Form.useWatch('patients', assignForm) || [];
  const assignmentOptions = useRemote(
    () =>
      assigning && assignPatients[0]?.patient
        ? api<Row>('assessment_workbench_api.get_assignment_context', { patient: assignPatients[0].patient })
        : Promise.resolve(undefined),
    [assigning, assignPatients[0]?.patient],
  );
  const [assignStep, setAssignStep] = useState(0);
  const [assignmentPreview, setAssignmentPreview] = useState<Row>();
  const [assignmentResult, setAssignmentResult] = useState<Row>();
  const list = useRemote(
    () =>
      C('queue', {
        menu: '01',
        filters: {
          patient: ctx.patient,
          encounter: ctx.encounter === 'current' ? '' : ctx.encounter,
          patient_episode: ctx.episode,
          view,
          search,
        },
        page,
      }),
    [ctx.patient, ctx.encounter, ctx.episode, view, search, page],
  );
  const detail = useRemote(
    () => (selected ? C('detail', { menu: '01', name: selected }) : Promise.resolve(undefined)),
    [selected],
  );
  const [ws, setWs] = useState<Row>();
  const [form] = Form.useForm();
  const [step, setStep] = useState(0);
  const [review, setReview] = useState<Row>();
  const [mode, setMode] = useState('desktop');
  const [question, setQuestion] = useState(0);
  const [offline, setOffline] = useState(!navigator.onLine);
  const [offlineOpen, setOfflineOpen] = useState(false);
  const [phrase, setPhrase] = useState('');
  const [encrypted, setEncrypted] = useState(false);
  const [conflict, setConflict] = useState<Row>();
  const [choices, setChoices] = useState<Row>({});
  const [delegate, setDelegate] = useState(false);
  const [delegateForm] = Form.useForm();
  const [saveState, setSaveState] = useState('尚未修改');
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const revision = useRef(0);
  const meta = useRef<Row>({});
  const base = useRef<Row | undefined>(undefined);
  const saveRef = useRef<() => Promise<void>>(async () => {});
  const values = Form.useWatch([], form) || {};
  const load = async () => {
    const value = await C('detail', { menu: '01', name: selected });
    setWs(value);
    form.setFieldsValue(value.content);
    meta.current = { modified: value.workspace_record?.modified, native_modified: value.task.modified };
    base.current = structuredClone(value.content);
    setStep(
      value.workspace_record?.status === 'Pending Signature' ? 3 : value.task.status === 'Completed' ? 4 : 0,
    );
    setReview(undefined);
  };
  useEffect(() => {
    if (!detail.data) return;
    const value = detail.data;
    setWs(value);
    form.setFieldsValue(value.content);
    meta.current = { modified: value.workspace_record?.modified, native_modified: value.task.modified };
    base.current = structuredClone(value.content);
    setStep(
      value.workspace_record?.status === 'Pending Signature' ? 3 : value.task.status === 'Completed' ? 4 : 0,
    );
    setQuestion(0);
    setReview(undefined);
  }, [detail.data, form]);
  useEffect(() => {
    const update = () => setOffline(!navigator.onLine);
    window.addEventListener('online', update);
    window.addEventListener('offline', update);
    return () => {
      window.removeEventListener('online', update);
      window.removeEventListener('offline', update);
      clearTimeout(timer.current);
    };
  }, []);
  const active =
    !!ws?.workspace_record &&
    ws?.workspace_record?.status === 'Draft' &&
    ['Assigned', 'In Progress'].includes(ws?.task?.status);
  const save = async () => {
    if (!active) return;
    if (!navigator.onLine) {
      setOfflineOpen(true);
      throw new Error('请先加密保存本设备草稿；联网后再核对服务器版本。');
    }
    clearTimeout(timer.current);
    const edit = revision.current;
    setSaveState('正在保存');
    const result = await c.perform('assessment_save', {
      name: selected,
      expected_modified: meta.current.modified,
      native_modified: meta.current.native_modified,
      content: entry(form.getFieldsValue(true)),
    });
    meta.current = { modified: result.modified, native_modified: result.native_modified };
    setSaveState(`草稿已同步 · ${new Date().toLocaleTimeString()}`);
    if (revision.current === edit) {
      c.setDirty(false);
      base.current = structuredClone(entry(form.getFieldsValue(true)));
    }
  };
  saveRef.current = save;
  useEffect(() => {
    if (!active) return;
    c.registerDraft(() => saveRef.current());
    return () => c.registerDraft(undefined);
  }, [active, c.registerDraft]);
  const changed = () => {
    c.setDirty(true);
    revision.current++;
    setReview(undefined);
    setSaveState(offline ? '有未同步修改' : '等待自动暂存');
    clearTimeout(timer.current);
    if (navigator.onLine && active && step < 2)
      timer.current = setTimeout(() => {
        if (!c.writing && !c.pending) saveRef.current().catch(() => {});
      }, 1800);
  };
  const openTask = (row: Row) => {
    const q = new URLSearchParams(location.search);
    q.set('task', row.name);
    c.go(`/03/01?${q}`);
  };
  const closeTask = () => {
    const q = new URLSearchParams(location.search);
    q.delete('task');
    c.go(`/03/01?${q}`);
  };
  const next = async () => {
    await save();
    const check = await C('preview', {
      menu: '01',
      action: 'entry',
      data: { name: selected, content: entry(form.getFieldsValue(true)) },
    });
    setReview(check);
    if (step === 0) {
      if (!check.score.complete || !form.getFieldValue('observed_at')) {
        message.warning('请先处理题项缺失并确认实际评估时间。');
        return;
      }
      setStep(1);
    } else if (check.ready) setStep(2);
    else message.warning('请补齐复核清单中的必需内容。');
  };
  const localSave = async () => {
    if (!ws || !initialState) return;
    await saveEncrypted(initialState.user, selected, phrase, {
      task: selected,
      patient: ws.task.patient,
      encounter: ws.encounter_key,
      template_digest: ws.task.template_digest,
      record_modified: meta.current.modified,
      native_modified: meta.current.native_modified,
      base: base.current,
      content: entry(form.getFieldsValue(true)),
      created_at: new Date().toISOString(),
    });
    setEncrypted(true);
    setOfflineOpen(false);
    setSaveState('本设备加密草稿 · 未同步');
    message.warning('仅保存了本设备加密草稿，尚未同步或提交。');
  };
  const restore = async () => {
    if (!initialState) return;
    const latest = await C('detail', { menu: '01', name: selected });
    const local = await readEncrypted(initialState.user, selected, phrase);
    if (
      local.task !== selected ||
      local.patient !== latest.task.patient ||
      local.encounter !== latest.encounter_key ||
      local.template_digest !== latest.task.template_digest
    )
      throw new Error('本地草稿与当前任务、患者或量表版本不一致。');
    if (!['Draft', 'Returned'].includes(latest.workspace_record?.status))
      throw new Error('服务器内容已冻结，请走修订流程，原密文仍保留。');
    setWs(latest);
    meta.current = { modified: latest.workspace_record.modified, native_modified: latest.task.modified };
    setOfflineOpen(false);
    if (
      local.record_modified !== latest.workspace_record.modified ||
      local.native_modified !== latest.task.modified
    ) {
      setConflict({ local, server: latest.content });
      setChoices({});
    } else {
      form.setFieldsValue(local.content);
      base.current = local.base;
      changed();
      setEncrypted(true);
      message.info('草稿已解锁，尚待在线同步。');
    }
  };
  if (selected)
    return (
      <div data-testid="clinical-assessment-entry">
        <Loading busy={detail.busy} error={detail.error}>
          {ws && ws.task.name === selected && (
            <>
              <RecordIdentity
                record={{
                  patient: ws.task.patient,
                  patient_name: ws.identity?.patient_name,
                  encounter_key: ws.encounter_key,
                  patient_episode: ctx.episode,
                  status: ws.workspace_record?.status || ws.task.status,
                }}
              />
              <Steps
                className="clinical-stage-track"
                current={step}
                responsive
                items={['量表题项', '结论与目标', '提交前复核', '本人签署', '报告与归档'].map((title) => ({
                  title,
                }))}
              />
              <div className="clinical-section-actions">
                <Button onClick={closeTask}>返回任务队列</Button>
                <Segmented
                  value={mode}
                  onChange={(v) => setMode(String(v))}
                  options={[
                    { value: 'desktop', label: '完整量表' },
                    { value: 'bedside', label: '移动床旁' },
                  ]}
                />
                {active && (
                  <Button
                    onClick={() => {
                      delegateForm.setFieldsValue({ responsibilities: ws.content.responsibilities || [] });
                      setDelegate(true);
                    }}
                  >
                    题项岗位与责任
                  </Button>
                )}
                <Button onClick={() => setOfflineOpen(true)}>加密床旁草稿</Button>
              </div>
              {offline && (
                <Alert
                  type="warning"
                  showIcon
                  title="当前离线：只能保存本设备加密草稿，不能提交、签署或宣称同步成功。"
                />
              )}
              <Form
                form={form}
                layout="vertical"
                onValuesChange={(v) => {
                  if (Object.keys(v).some((k) => k !== 'confirmed')) changed();
                }}
                disabled={!active || step >= 3}
              >
                <div className="clinical-columns">
                  <div className="clinical-main">
                    {step === 0 && (
                      <Card
                        title={`${t(ws.task.stage)}评估题项录入`}
                        className="clinical-editor-card"
                        extra={ws.task.template_name_snapshot || ws.task.assessment_template}
                      >
                        {review && review.score?.errors?.length > 0 && (
                          <Alert
                            className="clinical-error-summary"
                            type="error"
                            showIcon
                            title={`请处理 ${review.score.errors.length} 项评分问题`}
                            description={
                              <Space direction="vertical">
                                {review.score.errors.map((r: Row) => (
                                  <Button
                                    type="link"
                                    key={r.idx}
                                    onClick={() => {
                                      setQuestion(r.idx - 1);
                                      document
                                        .getElementById(`clinical-question-${r.idx}`)
                                        ?.scrollIntoView({ behavior: 'smooth', block: 'center' });
                                      form.scrollToField(['answers', r.idx - 1, 'score'], { focus: true });
                                    }}
                                  >
                                    {r.parameter}：{r.message}
                                  </Button>
                                ))}
                              </Space>
                            }
                          />
                        )}
                        <div className={mode === 'desktop' ? 'clinical-question-grid' : ''}>
                          {ws.definition.parameters.map((p: Row, i: number) => {
                            const answer = values.answers?.[i] || ws.content.answers[i];
                            if (mode === 'bedside' && i !== question) return null;
                            const enabled = active && ws.editable_items.includes(p.idx);
                            const error = review?.score?.errors?.find((r: Row) => r.idx === p.idx);
                            return (
                              <div
                                id={`clinical-question-${p.idx}`}
                                className={`clinical-question ${error ? 'clinical-question-error' : ''}`}
                                key={p.idx}
                              >
                                <div className="clinical-question-title">
                                  {p.idx}. {p.parameter}
                                </div>
                                <Typography.Paragraph type="secondary">{p.description}</Typography.Paragraph>
                                <Form.Item name={['answers', i, 'idx']} hidden>
                                  <InputNumber />
                                </Form.Item>
                                <Form.Item name={['answers', i, 'state']} label="记录状态">
                                  <Radio.Group
                                    disabled={!enabled}
                                    onChange={(e) => {
                                      if (e.target.value !== 'Answered')
                                        form.setFieldValue(['answers', i, 'score'], null);
                                      changed();
                                    }}
                                    options={[
                                      { value: 'Unanswered', label: '未评' },
                                      { value: 'Answered', label: '已评' },
                                      { value: 'Unable', label: '无法评估' },
                                    ]}
                                  />
                                </Form.Item>
                                {answer.state === 'Answered' && (
                                  <Form.Item
                                    name={['answers', i, 'score']}
                                    label="本次评分"
                                    rules={required}
                                    validateStatus={error ? 'error' : undefined}
                                    help={error?.message}
                                  >
                                    {p.allowed_scores?.length ? (
                                      <Select
                                        disabled={!enabled}
                                        options={p.allowed_scores.map((o: Row) => ({
                                          value: o.score,
                                          label: `${o.score} 分 · ${o.label}`,
                                        }))}
                                      />
                                    ) : (
                                      <InputNumber
                                        disabled={!enabled}
                                        precision={0}
                                        min={p.minimum_score}
                                        max={p.maximum_score}
                                        style={{ width: '100%' }}
                                      />
                                    )}
                                  </Form.Item>
                                )}
                                {answer.state === 'Unable' && (
                                  <Form.Item
                                    name={['answers', i, 'reason']}
                                    label="无法评估的具体原因"
                                    rules={required}
                                  >
                                    <Input.TextArea disabled={!enabled} rows={2} maxLength={2000} />
                                  </Form.Item>
                                )}
                                {!enabled && (
                                  <Typography.Text type="secondary">
                                    本项由指定岗位人员录入；当前账号只读。
                                  </Typography.Text>
                                )}
                              </div>
                            );
                          })}
                        </div>
                        {mode === 'bedside' && (
                          <Space>
                            <Button disabled={question === 0} onClick={() => setQuestion(question - 1)}>
                              上一项
                            </Button>
                            <span>
                              {question + 1} / {ws.definition.parameters.length}
                            </span>
                            <Button
                              disabled={question >= ws.definition.parameters.length - 1}
                              onClick={async () => {
                                if (navigator.onLine) await save();
                                else await localSave();
                                setQuestion(question + 1);
                              }}
                            >
                              保存并下一项
                            </Button>
                          </Space>
                        )}
                        <TextAreaField name="notes" label="本次观察记录" required={false} />
                      </Card>
                    )}
                    {step === 1 && (
                      <Card title="专业结论与目标关联">
                        <TextAreaField name="problem" label="功能问题" />
                        <TextAreaField name="conclusion" label="专业结论" />
                        <TextAreaField name="recommendations" label="后续建议" />
                        <Form.Item name="goal" label="关联本疗程目标">
                          <GoalPicker {...ctx} />
                        </Form.Item>
                        <Form.Item name="review_on" label="下一复评日期" rules={required}>
                          <ClinicalDate />
                        </Form.Item>
                        <Notice title="专业结论与建议由实际责任人核实；关联目标不自动使治疗方案或医嘱生效。" />
                      </Card>
                    )}
                    {step === 2 && review && (
                      <Card title="提交前完整性复核">
                        <CompactTable
                          dataSource={[
                            {
                              name: '本次量表题项',
                              value: `${review.score.answers.length} 项`,
                              result: review.score.complete ? '通过' : '待补齐',
                            },
                            {
                              name: '实际评估时间',
                              value: form.getFieldValue('observed_at'),
                              result: '已登记',
                            },
                            {
                              name: '专业结论',
                              value: form.getFieldValue('conclusion'),
                              result: review.ready ? '已复核' : '待补齐',
                            },
                            {
                              name: '原量表与规则',
                              value: ws.task.template_name_snapshot || ws.task.assessment_template,
                              result: '冻结版本',
                            },
                          ]}
                          columns={[
                            { title: '核对项目', dataIndex: 'name' },
                            { title: '当前内容', dataIndex: 'value' },
                            { title: '结果', dataIndex: 'result' },
                          ]}
                        />
                        <Notice title="提交后冻结内容并生成待签报告。必需医护签名与正式归档完成前，不显示为正式已签报告。" />
                        <Form.Item name="confirmed" valuePropName="checked">
                          <Checkbox>已核对本次患者、题项、结论及实际评估时间</Checkbox>
                        </Form.Item>
                      </Card>
                    )}
                    {step >= 3 && (
                      <Card title={step === 3 ? '待本人签署的冻结报告' : '内部评估报告与归档情况'}>
                        <Descriptions
                          column={1}
                          items={[
                            { key: 'report', label: '评估任务', children: ws.task.name },
                            { key: 'total', label: '原始总分', children: ws.task.total_score },
                            { key: 'conclusion', label: '专业结论', children: ws.task.conclusion },
                            { key: 'recommendations', label: '后续建议', children: ws.task.recommendations },
                          ]}
                        />
                        <Notice warning title={ws.signature.notice} />
                        <Space wrap>
                          <Button
                            disabled={step !== 3}
                            onClick={async () => {
                              await c.perform('signature_request', {
                                name: ws.workspace_record.name,
                                expected_modified: ws.workspace_record.modified,
                              });
                            }}
                          >
                            进入本人签署
                          </Button>
                          <Button
                            disabled={false}
                            onClick={() => c.go(`/03/02?task=${encodeURIComponent(selected)}`)}
                          >
                            查看报告与版本
                          </Button>
                          <Button
                            disabled={false}
                            onClick={() =>
                              c.go(
                                `/03/03?p=${encodeURIComponent(ws.task.patient)}&enc=${encodeURIComponent(ws.encounter_key)}${ctx.episode ? `&ep=${encodeURIComponent(ctx.episode)}` : ''}`,
                              )
                            }
                          >
                            进入目标与方案
                          </Button>
                        </Space>
                      </Card>
                    )}
                  </div>
                  <aside className="clinical-side">
                    <Card title="录入与计分" className="clinical-sticky-side">
                      <Progress
                        percent={Math.round(
                          ((values.answers || []).filter((r: Row) => r.state === 'Answered').length /
                            ws.definition.parameters.length) *
                            100,
                        )}
                      />
                      <Typography.Title level={3}>
                        {(values.answers || []).every(
                          (r: Row) => r.state === 'Answered' && r.score !== null && r.score !== undefined,
                        )
                          ? (values.answers || []).reduce((n: number, r: Row) => n + Number(r.score), 0)
                          : '—'}
                      </Typography.Title>
                      <Typography.Paragraph type="secondary">
                        仅完整题项显示暂计总分，正式结果由服务器校验。未评、无法评估与零分分别保留。
                      </Typography.Paragraph>
                      <Form.Item name="observed_at" label="实际评估时间（医院时间）" rules={required}>
                        <ClinicalDate time disabled={step >= 2} />
                      </Form.Item>
                      <div className="clinical-evidence-label">
                        责任人：
                        {ws.identity?.practitioner_name ||
                          ws.task.assigned_to_name ||
                          initialState?.full_name}
                        <br />
                        规则版本：{ws.task.score_algorithm}
                        <br />
                        {saveState}
                      </div>
                    </Card>
                    <BaselineCard value={ws.baseline} />
                  </aside>
                </div>
              </Form>
              <div className="clinical-footer">
                {!ws.workspace_record && ws.capabilities.can_edit && (
                  <Button
                    type="primary"
                    onClick={async () => {
                      await c.perform('assessment_start', { name: selected, episode: ctx.episode });
                      await load();
                    }}
                  >
                    开始本次评估
                  </Button>
                )}
                {active && step < 2 && (
                  <>
                    <Button onClick={save} loading={c.writing} disabled={!!c.pending}>
                      暂存草稿
                    </Button>
                    {step > 0 && <Button onClick={() => setStep(step - 1)}>返回题项</Button>}
                    <Button type="primary" onClick={next} loading={c.writing} disabled={!ws.can_conclude}>
                      {step === 0 ? '下一步结论' : '复核提交'}
                    </Button>
                  </>
                )}
                {active && step === 2 && (
                  <>
                    <Button onClick={() => setStep(1)}>返回修改</Button>
                    <Button
                      type="primary"
                      disabled={!values.confirmed || !review?.ready || offline}
                      loading={c.writing}
                      onClick={async () => {
                        if (!review?.ready) throw new Error('请先完成本次完整性复核。');
                        await c.perform('assessment_submit', {
                          name: selected,
                          expected_modified: meta.current.modified,
                          native_modified: meta.current.native_modified,
                          content: entry(form.getFieldsValue(true)),
                          token: review.token,
                        });
                        c.setDirty(false);
                        await load();
                      }}
                    >
                      提交至签署
                    </Button>
                  </>
                )}
              </div>
              <ClinicalDrawer
                title="题项岗位与实际责任"
                open={delegate}
                onClose={() => setDelegate(false)}
                form={delegateForm}
                footer={
                  <Button
                    type="primary"
                    onClick={async () => {
                      const data = await delegateForm.validateFields();
                      await c.perform('assessment_delegate', {
                        name: selected,
                        expected_modified: meta.current.modified,
                        responsibilities: data.responsibilities,
                      });
                      c.setDirty(false);
                      setDelegate(false);
                      await load();
                    }}
                  >
                    确认题项分派
                  </Button>
                }
              >
                <Form form={delegateForm} layout="vertical" onValuesChange={() => c.setDirty(true)}>
                  <Notice title="仅可分派尚未录入的题项，不能代录其他岗位题项；已录内容保持实际记录人。" />
                  <Form.List name="responsibilities">
                    {(fields, { add, remove }) => (
                      <>
                        {fields.map((f) => (
                          <div className="clinical-form-list" key={f.key}>
                            <Form.Item name={[f.name, 'idx']} label="题项" rules={required}>
                              <Select
                                options={ws.definition.parameters.map((p: Row) => ({
                                  value: p.idx,
                                  label: p.parameter,
                                }))}
                              />
                            </Form.Item>
                            <Form.Item name={[f.name, 'user']} label="实际责任人" rules={required}>
                              <StaffPicker company={ws.task.company} />
                            </Form.Item>
                            <Form.Item name={[f.name, 'role']} label="责任岗位" rules={required}>
                              <Select
                                options={['Rehab Physician', 'Rehab Therapist', 'Rehab Nurse'].map(
                                  (value) => ({ value, label: t(value) }),
                                )}
                              />
                            </Form.Item>
                            <Button onClick={() => remove(f.name)}>移除此项</Button>
                          </div>
                        ))}
                        <Button onClick={() => add({})}>添加题项责任</Button>
                      </>
                    )}
                  </Form.List>
                </Form>
              </ClinicalDrawer>
              <Modal
                title="本设备加密床旁草稿"
                open={offlineOpen}
                footer={null}
                onCancel={() => {
                  setOfflineOpen(false);
                  setPhrase('');
                }}
              >
                <Notice
                  warning
                  title="只持久保存加密密文。请使用至少10个字符的独立解锁口令；口令不上传服务器，也不在设备持久保存。"
                />
                <Input.Password
                  aria-label="草稿解锁口令"
                  value={phrase}
                  onChange={(e) => setPhrase(e.target.value)}
                  autoComplete="off"
                />
                <Space wrap className="clinical-gap">
                  <Button type="primary" onClick={localSave}>
                    加密保存本设备草稿
                  </Button>
                  <Button disabled={offline} onClick={restore}>
                    联网核对并解锁草稿
                  </Button>
                  <Button
                    danger
                    onClick={async () => {
                      if (initialState) await clearEncrypted(initialState.user, selected);
                      setEncrypted(false);
                      message.info('本设备此任务密文已清除。');
                    }}
                  >
                    清除此任务密文
                  </Button>
                </Space>
                {encrypted && (
                  <Alert showIcon type="warning" title="有本设备草稿，尚不能视为服务器提交或签署完成。" />
                )}
              </Modal>
              <Modal
                title="逐项处理草稿冲突"
                open={!!conflict}
                width={950}
                onCancel={() => setConflict(undefined)}
                footer={
                  <Space>
                    <Button
                      onClick={() => {
                        form.setFieldsValue(conflict?.server);
                        c.setDirty(false);
                        setConflict(undefined);
                      }}
                    >
                      仅查看服务器
                    </Button>
                    <Button
                      type="primary"
                      onClick={async () => {
                        if (!conflict) throw new Error('请重新核对服务器与本设备草稿。');
                        const result = await c.perform('assessment_merge', {
                          name: selected,
                          expected_modified: meta.current.modified,
                          native_modified: meta.current.native_modified,
                          base_answers: conflict.local.base.answers,
                          base_content: conflict.local.base,
                          content: conflict.local.content,
                          choices,
                        });
                        setConflict(undefined);
                        c.setDirty(false);
                        await load();
                        message.success(result.message);
                      }}
                    >
                      保存合并草稿
                    </Button>
                  </Space>
                }
              >
                <Notice
                  warning
                  title="已签或冻结内容禁止覆盖。两边均修改且不一致的题项，必须明确选择保留来源。"
                />
                {conflict && (
                  <CompactTable
                    dataSource={[
                      ...conflict.local.content.answers.map((r: Row, i: number) => ({
                        idx: r.idx,
                        parameter: ws.definition.parameters[i]?.parameter,
                        server: conflict.server.answers[i],
                        local: r,
                      })),
                      ...[
                        ['conclusion', '专业结论'],
                        ['recommendations', '后续建议'],
                        ['problem', '功能问题'],
                        ['goal', '关联目标'],
                        ['review_on', '复评日期'],
                        ['observed_at', '评估时间'],
                        ['notes', '记录备注'],
                      ].map(([key, label]) => ({
                        idx: key,
                        parameter: label,
                        server: { state: '', reason: conflict.server[key || ''] },
                        local: { state: '', reason: conflict.local.content[key || ''] },
                      })),
                    ]}
                    columns={[
                      { title: '题项', dataIndex: 'parameter' },
                      {
                        title: '服务器',
                        render: (_: any, r: Row) =>
                          `${t(r.server.state)} · ${r.server.score ?? '—'} ${r.server.reason || ''}`,
                      },
                      {
                        title: '本设备',
                        render: (_: any, r: Row) =>
                          `${t(r.local.state)} · ${r.local.score ?? '—'} ${r.local.reason || ''}`,
                      },
                      {
                        title: '本次采用',
                        render: (_: any, r: Row) => (
                          <Select
                            aria-label={`冲突题项${r.idx}`}
                            value={choices[String(r.idx)]}
                            style={{ width: 130 }}
                            options={[
                              { value: 'server', label: '保留服务器' },
                              { value: 'local', label: '保留本设备' },
                            ]}
                            onChange={(v) => setChoices({ ...choices, [String(r.idx)]: v })}
                          />
                        ),
                      },
                    ]}
                  />
                )}
              </Modal>
            </>
          )}
        </Loading>
      </div>
    );
  const openAssignment = () => {
    const patients = chosen.length
      ? Array.from(
          new Map(
            chosen.map((r) => [
              `${r.patient}:${r.encounter_key}`,
              { patient: r.patient, encounter: r.encounter_key, episode: ctx.episode },
            ]),
          ).values(),
        )
      : ctx.patient && ctx.encounter !== 'current'
        ? [{ patient: ctx.patient, encounter: ctx.encounter, episode: ctx.episode }]
        : [];
    assignForm.setFieldsValue({ patients, stage: 'Initial', assignments: [], due_date: '', remarks: '' });
    setAssignmentPreview(undefined);
    setAssignmentResult(undefined);
    setAssignStep(0);
    setAssigning(true);
  };
  return (
    <div data-testid="clinical-assessment-queue">
      <Tabs
        activeKey={view}
        onChange={(v) => {
          setView(v);
          setPage(1);
        }}
        items={[
          ['pending', '待评任务'],
          ['mine', '我的待办'],
          ['signing', '待签署'],
          ['results', '已完成数据'],
          ['all', '全部任务'],
        ].map(([key = '', label = '']) => ({ key, label }))}
      />
      <QueryBar
        onSearch={(s) => {
          setSearch(s);
          setPage(1);
        }}
      >
        <Button type="primary" disabled={!list.data?.can_assign} onClick={openAssignment}>
          批量选择评估
        </Button>
      </QueryBar>
      <Loading busy={list.busy} error={list.error}>
        <Card title="评估任务" extra={chosen.length ? `已选择 ${chosen.length} 项` : undefined}>
          <CompactTable
            rowKey="name"
            rowSelection={{
              selectedRowKeys: chosen.map((r) => r.name),
              onChange: (_: any, rows: Row[]) => setChosen(rows),
            }}
            dataSource={list.data?.rows || []}
            columns={[
              {
                title: '患者 / 就诊',
                render: (_: any, r: Row) => (
                  <>
                    <strong>{r.patient_name}</strong>
                    <div className="clinical-evidence-label">{r.encounter_key || '待核对就诊'}</div>
                  </>
                ),
              },
              { title: '任务号', dataIndex: 'name' },
              { title: '评估量表', dataIndex: 'assessment_template' },
              { title: '阶段', dataIndex: 'stage', render: t },
              { title: '责任人', dataIndex: 'assigned_to_name' },
              { title: '完成时限', dataIndex: 'due_date', render: stamp },
              { title: '状态', dataIndex: 'report_status', render: (v: any) => <State value={v} /> },
              {
                title: '操作',
                render: (_: any, r: Row) => (
                  <Button type="link" onClick={() => openTask(r)}>
                    {r.can_edit ? '开始评估' : '查看任务'}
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
          assignmentResult
            ? '分派结果与失败项'
            : assignStep === 0
              ? '批量选择量表与阶段'
              : '按岗位分派与责任确认'
        }
        open={assigning}
        onClose={() => setAssigning(false)}
        form={assignForm}
        footer={
          <Space>
            {!assignmentResult && (
              <>
                <Button onClick={() => setAssignStep(Math.max(0, assignStep - 1))}>上一步</Button>
                <Button
                  type="primary"
                  loading={c.writing}
                  onClick={async () => {
                    const v = await assignForm.validateFields();
                    const data = {
                      ...v,
                      assignments: serializeAssignments(v.assignments).map((r, i) => ({
                        ...r,
                        due_date: v.assignments[i]?.due_date || v.due_date,
                      })),
                    };
                    if (!assignmentPreview) {
                      const result = await C('preview', { menu: '01', action: 'assignment', data });
                      setAssignmentPreview(result);
                      setAssignStep(1);
                      return;
                    }
                    const result = await c.perform('assessment_assign', {
                      ...data,
                      token: assignmentPreview.token,
                    });
                    setAssignmentResult(result);
                    c.setDirty(false);
                    list.reload();
                  }}
                >
                  {' '}
                  {assignmentPreview ? '确认分派' : '下一步分派'}{' '}
                </Button>
              </>
            )}
          </Space>
        }
      >
        {assignmentResult ? (
          <CompactTable
            dataSource={assignmentResult.results}
            columns={[
              { title: '患者', dataIndex: 'patient' },
              { title: '结果', dataIndex: 'status', render: t },
              {
                title: '任务 / 原因',
                render: (_: any, r: Row) => r.reason || r.tasks?.map((x: Row) => x.name).join('、'),
              },
            ]}
          />
        ) : (
          <Form
            form={assignForm}
            layout="vertical"
            onValuesChange={() => {
              c.setDirty(true);
              setAssignmentPreview(undefined);
            }}
          >
            <Notice title="按当前发布规则派工；已有相同责任任务明确复用，分派与通知结果分别核对。" />
            <Form.List name="patients">
              {(fields, { add, remove }) => (
                <>
                  {fields.map((f) => (
                    <div className="clinical-form-list" key={f.key}>
                      <Form.Item name={[f.name, 'patient']} label="患者" rules={required}>
                        <PatientPicker />
                      </Form.Item>
                      <VisitField form={assignForm} path={['patients', f.name]} />
                      <Button onClick={() => remove(f.name)}>移除此患者</Button>
                    </div>
                  ))}
                  <Button onClick={() => add({})}>增加患者</Button>
                </>
              )}
            </Form.List>
            <div className="clinical-form-grid">
              <Form.Item name="stage" label="评估阶段" rules={required}>
                <Select
                  options={['Initial', 'Interim', 'Final'].map((value) => ({ value, label: t(value) }))}
                />
              </Form.Item>
              <Form.Item name="due_date" label="统一完成时限" rules={required}>
                <ClinicalDate />
              </Form.Item>
            </div>
            <Form.Item name="assignments" label="量表版本、责任岗位与人员" rules={required}>
              <Assignments deadlines options={assignmentOptions.data || {}} />
            </Form.Item>
            <TextAreaField name="remarks" label="派工说明" required={false} />
            {assignmentPreview && (
              <CompactTable
                dataSource={assignmentPreview.rows}
                columns={[
                  { title: '患者', dataIndex: 'patient' },
                  { title: '新建任务', dataIndex: 'new_count' },
                  {
                    title: '已有任务复用',
                    render: (_: any, r: Row) => r.existing?.map((t: Row) => t.name).join('、') || '无',
                  },
                  { title: '核验', render: (_: any, r: Row) => (r.valid ? '通过' : r.reason) },
                ]}
              />
            )}
          </Form>
        )}
      </ClinicalDrawer>
    </div>
  );
}
function VisitField({ form, path }: { form: any; path: (string | number)[] }) {
  const patient = Form.useWatch([...path, 'patient'], form);
  const source = useRemote(
    () => (patient ? api<Row>('patient_v7_api.visits', { patient }, true) : Promise.resolve(undefined)),
    [patient],
  );
  return (
    <Form.Item name={[...path.slice(1), 'encounter']} label="本次就诊" rules={required}>
      <Select
        options={source.data?.visits
          ?.filter((r: Row) => r.source_access !== false && r.status !== 'Discharged')
          .map((r: Row) => ({ value: r.key, label: `${r.name} · ${r.department || ''}` }))}
      />
    </Form.Item>
  );
}
function GoalPicker(ctx: ClinicalContext & { value?: string; onChange?: (v: string) => void }) {
  const source = useRemote(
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
          })
        : Promise.resolve(undefined),
    [ctx.patient, ctx.encounter, ctx.episode],
  );
  return (
    <Select
      allowClear
      value={ctx.value}
      onChange={ctx.onChange}
      options={source.data?.rows.map((r: Row) => ({ value: r.name, label: r.title }))}
    />
  );
}
function BaselineCard({ value }: { value?: Row }) {
  const rows = value?.records || value?.groups?.flatMap((r: Row) => r.records) || [];
  return (
    <Card title="只读初评与同版本基线">
      <Notice title="基线只用于对照，不复制本次题项答案。" />
      {rows.length ? (
        rows.slice(0, 3).map((r: Row) => (
          <Typography.Paragraph key={r.name}>
            {r.name}
            <br />
            {t(r.stage)} · {r.total_score} 分 · {stamp(r.assessed_at)}
          </Typography.Paragraph>
        ))
      ) : (
        <Empty description="尚无同次就诊同版本基线" />
      )}
    </Card>
  );
}

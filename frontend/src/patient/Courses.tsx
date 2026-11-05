import {
  Alert,
  Card,
  DatePicker,
  Descriptions,
  Form,
  Input,
  Select,
  Space,
  Steps,
  Tabs,
  Timeline,
  Typography,
} from 'antd';
import dayjs from 'dayjs';
import { useState } from 'react';
import type { Row } from '../services/types';
import { HoldNotices, StopOrder } from './actions';
import { ChoosePatient } from './Panorama';
import { PatientHeader } from './PatientContext';
import {
  Assignments,
  SafeButton as Button,
  ClinicalDrawer,
  ClinicianPicker,
  CompactTable,
  call,
  Evidence,
  Loading,
  legacy,
  patientURL,
  RequiredConfirm,
  Status,
  serializeAssignments,
  stamp,
  text,
  useClinical,
  useRemote,
} from './shared';

export function Courses({
  patient,
  encounter,
  episode,
}: {
  patient: string;
  encounter: string;
  episode: string;
}) {
  const c = useClinical();
  const [form] = Form.useForm();
  const dimension = Form.useWatch('scope_dimension', form);
  const [pane, setPane] = useState<string>();
  const [stage, setStage] = useState(0);
  const [preview, setPreview] = useState<Row>();
  const [payload, setPayload] = useState<Row>();
  const [hold, setHold] = useState<Row>();
  const [receipt, setReceipt] = useState<Row>();
  const [noticeHold, setNoticeHold] = useState<string>();
  const [section, setSection] = useState('assessments');
  const [source, setSource] = useState('');
  const workspace = useRemote(
    () =>
      patient
        ? call('archive', { patient, encounter, episode: episode || undefined, tab: 'overview' })
        : Promise.resolve(undefined),
    [patient, encounter, episode],
  );
  const options = useRemote(() => call('options'), []);
  const detail = useRemote(
    () => (episode ? call('episode_detail', { name: episode }) : Promise.resolve(undefined)),
    [episode],
  );
  const holds = useRemote(
    () =>
      patient && ['pause', 'resume'].includes(pane || '')
        ? call('hold_options', { patient, encounter: workspace.data?.encounter_key || encounter })
        : Promise.resolve(undefined),
    [patient, encounter, pane],
  );
  const holdRecords = useRemote(
    () =>
      patient && workspace.data?.encounter_key
        ? call('hold_list', { patient, encounter: workspace.data.encounter_key })
        : Promise.resolve(undefined),
    [patient, workspace.data?.encounter_key, receipt?.operation],
  );
  const restoreDraft = async () => {
    if (!pane || !w) return;
    const draft = await call('workspace_draft', { patient, encounter: w.encounter_key, kind: pane });
    if (!draft) return;
    const values = { ...draft.values };
    for (const key of ['starts_on', 'ends_on', 'review_due', 'scope_starts_at', 'scope_ends_at'])
      if (values[key]) values[key] = dayjs(values[key]);
    form.setFieldsValue(values);
    c.setDirty(true);
  };
  const consent = useRemote(
    () =>
      pane === 'consent' && episode
        ? call('episode_consent_sources', { name: episode })
        : Promise.resolve(undefined),
    [pane, episode],
  );
  const assignment = useRemote(
    () => (pane === 'initial' ? call('assignment_options', { patient }) : Promise.resolve(undefined)),
    [pane, patient],
  );
  const candidates = useRemote(
    () =>
      episode && pane === 'link'
        ? call('episode_sources', { name: episode, section })
        : Promise.resolve(undefined),
    [episode, pane, section],
  );
  const closeData = useRemote(
    () =>
      pane === 'close' && episode ? call('close_preview', { name: episode }) : Promise.resolve(undefined),
    [pane, episode],
  );
  if (!patient) return <ChoosePatient title="疗程管理" />;
  const w = workspace.data;
  if (w?.context_required)
    return (
      <>
        <PatientHeader workspace={w} menu="03" />
        <Alert
          showIcon
          type="warning"
          title="请先选择明确且获授权的就诊，再办理本次疗程。"
          description="接诊关联待核对时，不创建疗程或把不同次就诊的业务合并展示。"
        />
      </>
    );

  const ep = detail.data?.episode || w?.episode;
  const all = w?.episodes || [];
  const selectedWorkspace = w ? { ...w, episode: ep } : undefined;
  const open = (kind: string, row?: Row) => {
    form.resetFields();
    setPreview(undefined);
    setPayload(undefined);
    setStage(0);
    setHold(row);
    setPane(kind);
    setSource('');
    if (kind === 'create')
      form.setFieldsValue({ starts_on: dayjs(options.data?.date), encounter_key: w?.encounter_key });
    if (kind === 'initial')
      form.setFieldsValue({ assignments: [{}], due_date: dayjs(options.data?.date).add(2, 'day') });
    if (kind === 'close') form.setFieldsValue({ closed_on: dayjs(options.data?.date) });
    if (kind === 'pause')
      form.setFieldsValue({ scope_starts_at: dayjs(options.data?.now).startOf('minute').add(1, 'minute') });
  };
  const close = () => {
    setPane(undefined);
    c.setDirty(false);
    form.resetFields();
  };
  const saveDraft = async () => {
    if (!pane || !w) return;
    await c.perform('workspace_draft', {
      patient,
      encounter: w.encounter_key,
      menu: '03',
      kind: pane,
      values: serialize(form.getFieldsValue(true)),
    });
    c.setDirty(false);
  };
  const serialize = (v: Row) => {
    const result = { ...v };
    delete result.confirmed;
    for (const key of ['starts_on', 'ends_on', 'review_due'])
      if (result[key]) result[key] = dayjs(result[key]).format('YYYY-MM-DD');
    for (const key of ['scope_starts_at', 'scope_ends_at'])
      if (result[key]) result[key] = dayjs(result[key]).format('YYYY-MM-DD HH:mm:ss');
    return result;
  };
  const submit = async () => {
    if (!w) return;
    const values = await form.validateFields();
    let result: Row;
    if (pane === 'create') {
      result = await c.perform('episode_create', {
        patient,
        encounter_key: values.encounter_key,
        title: values.title,
        responsible_team: values.responsible_team,
        responsible_physician: values.responsible_physician,
        starts_on: values.starts_on.format('YYYY-MM-DD'),
        ends_on: values.ends_on.format('YYYY-MM-DD'),
        indication: values.indication,
      });
      c.setDirty(false);
      setReceipt(result);
      close();
      c.go(`${patientURL('03', patient, values.encounter_key, result.name)}&created=1`);
      return;
    }
    if (pane === 'pause' || pane === 'resume') {
      if (stage === 0) {
        const next = pane === 'pause' ? serialize(values) : {};
        const value = await call('hold_preview', {
          patient,
          encounter: w.encounter_key,
          values: next,
          name: pane === 'resume' ? hold?.name : undefined,
        });
        setPayload(next);
        setPreview(value);
        setStage(1);
        return;
      }
      result = await c.perform(pane === 'pause' ? 'pause' : 'resume', {
        patient,
        encounter: w.encounter_key,
        values: payload || {},
        token: preview?.token,
        ...(pane === 'resume'
          ? { name: hold?.name, expected_modified: hold?.modified, reason: values.reason }
          : {}),
      });
    } else if (pane === 'initial') {
      if (!preview) {
        const next = {
          name: episode,
          assignments: serializeAssignments(values.assignments || []),
          due_date: values.due_date.format('YYYY-MM-DD'),
          remarks: values.remarks || '',
        };
        setPayload(next);
        setPreview(await call('episode_assignment_preview', next));
        return;
      }
      result = await c.perform('episode_assessment_assign', { ...payload, token: preview.token });
    } else if (pane === 'close') {
      result = await c.perform('episode_close', {
        name: episode,
        expected_modified: ep.modified,
        reason: values.reason,
        token: closeData.data?.token,
        closed_on: values.closed_on.format('YYYY-MM-DD'),
        goal_evaluation: values.goal_evaluation,
        future_disposition: values.future_disposition,
      });
    } else if (pane === 'link') {
      result = await c.perform('episode_link', {
        episode,
        section,
        source_name: source,
        evidence: values.evidence || '',
      });
    } else return;
    c.setDirty(false);
    setReceipt(result);
    setPane(undefined);
    detail.reload();
    workspace.reload();
  };
  const tasksColumns = [
    { title: '任务号', dataIndex: 'name' },
    { title: '计划时间', render: (_: any, r: Row) => stamp(r.starts_at) },
    { title: '项目', dataIndex: 'therapy_type' },
    { title: '实际执行人', render: (_: any, r: Row) => r.assigned_to_name || '待核实' },
    { title: '任务状态', render: (_: any, r: Row) => <Status value={r.status} /> },
    ...(pane === 'resume' ? [{ title: '资源核验', dataIndex: 'resource_check' }] : []),
  ];
  return (
    <Loading
      busy={workspace.busy || detail.busy}
      error={workspace.error || detail.error}
      retry={() => {
        workspace.reload();
        detail.reload();
      }}
    >
      {selectedWorkspace && (
        <div data-testid="patient-courses">
          <StopOrder
            open={pane === 'stop'}
            patient={patient}
            encounter={w?.encounter_key || encounter}
            onClose={close}
            onSaved={(r) => {
              setReceipt(r);
              detail.reload();
              workspace.reload();
            }}
          />
          <HoldNotices name={noticeHold} onClose={() => setNoticeHold(undefined)} />
          <PatientHeader workspace={selectedWorkspace} menu="03" />
          {w?.historical && (
            <Alert
              className="patient-section-gap"
              type="info"
              showIcon
              title="当前为已出院就诊，原始历史保持只读；未结疗程可在核对原业务后受控结案，不能恢复在院预约或执行。"
            />
          )}
          {receipt && (
            <Alert
              className="patient-section-gap"
              type="success"
              showIcon
              closable
              title={receipt.message}
              description={
                <>
                  <span>业务编号：{receipt.name || receipt.operation}</span>
                  {receipt.retained && (
                    <CompactTable
                      rows={receipt.retained}
                      columns={[
                        { title: '保留事项', dataIndex: 'label' },
                        { title: '当前状态', dataIndex: 'state' },
                        { title: '责任人', dataIndex: 'responsible' },
                        { title: '后续办理', dataIndex: 'next' },
                      ]}
                    />
                  )}
                  {receipt.affected && (
                    <div>受影响安排 {receipt.affected.length} 条；其他安排继续按原业务执行。</div>
                  )}
                </>
              }
            />
          )}
          {ep && new URLSearchParams(window.location.search).get('created') === '1' && (
            <Alert
              className="patient-section-gap"
              showIcon
              type="success"
              title="疗程已创建，可继续办理本疗程初评"
              description={
                <>
                  <div>
                    {ep.name} · {ep.opened_by_name} · {stamp(ep.opened_at)}
                  </div>
                  <Space wrap>
                    <Button disabled={!options.data?.can_assign} onClick={() => open('initial')}>
                      分派本疗程初评
                    </Button>
                    <Button onClick={() => open('consent')}>知情同意书</Button>
                    <Button
                      onClick={() =>
                        c.go(`${patientURL('02', patient, w?.encounter_key, episode)}&tab=risks`)
                      }
                    >
                      核对诊断与风险
                    </Button>
                  </Space>
                </>
              }
            />
          )}
          {ep ? (
            <>
              <Card className="patient-course-current">
                <Space>
                  <Status value={ep.status} />
                  <Typography.Title level={4} style={{ margin: 0 }}>
                    {ep.name} {ep.title}
                  </Typography.Title>
                </Space>
                <Typography.Paragraph type="secondary">
                  {ep.starts_on || stamp(ep.opened_at)} 至{' '}
                  {ep.ends_on || (ep.closed_at ? stamp(ep.closed_at) : '待确定')}　·　
                  {ep.responsible_physician_name || ep.opened_by_name} /{' '}
                  {ep.responsible_team_name || '未登记团队'}
                </Typography.Paragraph>
              </Card>
              <Card title="疗程进度" className="patient-section-gap">
                <Steps
                  current={ep.status === 'Closed' ? 4 : detail.data?.progress?.initial ? 2 : 1}
                  items={[
                    { title: '创建疗程', description: stamp(ep.opened_at) },
                    {
                      title: '初期评估',
                      description: detail.data?.progress?.initial ? '已归档' : '待完成 / 待关联',
                    },
                    {
                      title: '方案与治疗',
                      description: `${detail.data?.progress?.completed ?? '待核对'} 次实际完成`,
                    },
                    {
                      title: '末期评估',
                      description: detail.data?.progress?.final ? '已归档' : '待完成 / 待关联',
                    },
                    {
                      title: '结束与随访',
                      description: ep.status === 'Closed' ? '已结束，保留后续事项' : '待办理',
                    },
                  ]}
                />
              </Card>
            </>
          ) : (
            <Alert
              className="patient-section-gap"
              type="info"
              showIcon
              title="请选择一项当前或历史疗程，或为本次有效就诊创建康复疗程。"
            />
          )}
          <Card title="当前与历史疗程" className="patient-section-gap">
            <CompactTable
              rows={all}
              columns={[
                {
                  title: '疗程号 / 名称',
                  render: (_: any, r: Row) => (
                    <>
                      {r.name}
                      <div>{r.title}</div>
                    </>
                  ),
                },
                { title: '对应就诊', render: (_: any, r: Row) => r.encounter_key?.slice(3) },
                {
                  title: '起止日期',
                  render: (_: any, r: Row) =>
                    `${r.starts_on || stamp(r.opened_at)} 至 ${r.ends_on || (r.closed_at ? stamp(r.closed_at) : '待确定')}`,
                },
                { title: '责任团队', render: (_: any, r: Row) => r.responsible_team_name || '未登记' },
                { title: '状态', render: (_: any, r: Row) => <Status value={r.status} /> },
                {
                  title: '操作',
                  render: (_: any, r: Row) => (
                    <Button
                      type="link"
                      onClick={() => c.go(patientURL('03', patient, r.encounter_key, r.name))}
                    >
                      {r.status === 'Closed' ? '历史详情' : '查看详情'}
                    </Button>
                  ),
                },
              ]}
            />
          </Card>
          {w && (
            <Card title="本次就诊暂停与恢复记录" className="patient-section-gap">
              {!!holdRecords.data?.replans?.length && (
                <Card type="inner" title="恢复后的待排事项">
                  <Alert
                    showIcon
                    type="warning"
                    title="原时段与原记录保留。以下事项须由授权人员完成临床核对、改约或取消后重新安排，尚未重新预约。"
                  />
                  <CompactTable
                    rows={holdRecords.data.replans}
                    columns={[
                      { title: '原任务', dataIndex: 'name' },
                      { title: '待办状态', dataIndex: 'queue_state' },
                      { title: '复核原因', dataIndex: 'resource_check' },
                      {
                        title: '下一步',
                        render: (_: any, r: Row) => (
                          <Space>
                            <Button
                              onClick={() => c.go(`/desk/rehab-order/${encodeURIComponent(r.rehab_order)}`)}
                            >
                              核对医嘱
                            </Button>
                            <Button
                              onClick={() =>
                                c.go(`/desk/rehab-handoffs/${encodeURIComponent(r.name)}/change-edit`)
                              }
                            >
                              改约与影响确认
                            </Button>
                          </Space>
                        ),
                      },
                    ]}
                  />
                </Card>
              )}
              <CompactTable
                rows={holdRecords.data?.rows}
                columns={[
                  { title: '暂停号', dataIndex: 'name' },
                  {
                    title: '限定项目 / 医嘱',
                    render: (_: any, r: Row) => r.therapy_type || r.rehab_order || '本次就诊全部治疗',
                  },
                  { title: '限定治疗师', render: (_: any, r: Row) => r.therapist_name || '全部授权治疗师' },
                  {
                    title: '实际登记 / 生效时段',
                    render: (_: any, r: Row) => (
                      <>
                        {stamp(r.paused_at)}
                        <div className="patient-subtext">
                          {stamp(r.scope_starts_at || r.paused_at)} 至{' '}
                          {r.scope_ends_at ? stamp(r.scope_ends_at) : '恢复时止'}
                        </div>
                      </>
                    ),
                  },
                  { title: '状态', render: (_: any, r: Row) => <Status value={r.status} /> },
                  {
                    title: '操作',
                    render: (_: any, r: Row) => (
                      <Space>
                        <Button type="link" onClick={() => setNoticeHold(r.name)}>
                          通知回执
                        </Button>
                        <Button
                          type="link"
                          disabled={r.status !== 'Active' || !holdRecords.data?.can_manage}
                          onClick={() => open('resume', r)}
                        >
                          恢复前核验
                        </Button>
                      </Space>
                    ),
                  },
                ]}
              />
            </Card>
          )}
          <div className="patient-action-footer">
            <span>当前岗位授权范围 · 患者 / 就诊 / 疗程分别标识</span>
            <Space wrap>
              <Button
                type="primary"
                disabled={w?.historical || !w?.capabilities?.can_manage || c.writing || !!c.pending}
                onClick={() => open('create')}
              >
                创建康复疗程
              </Button>
              <Button disabled={!ep || ep.status !== 'Active' || w?.historical} onClick={() => open('pause')}>
                暂停设置
              </Button>
              <Button danger disabled={!w?.capabilities?.can_stop} onClick={() => setPane('stop')}>
                结束医嘱治疗
              </Button>
              <Button
                disabled={!ep || ep.status !== 'Active' || !w?.capabilities?.can_manage}
                onClick={() => open('close')}
              >
                结束疗程
              </Button>
              <Button disabled={!ep} onClick={() => open('history')}>
                历史详情
              </Button>
              <Button
                disabled={!ep || ep.status !== 'Active' || w?.historical || !options.data?.can_assign}
                onClick={() => open('initial')}
              >
                分派初期评估
              </Button>
              <Button disabled={!ep || ep.status !== 'Active'} onClick={() => open('link')}>
                关联原始记录
              </Button>
            </Space>
          </div>
          <ClinicalDrawer
            open={!!pane && pane !== 'stop'}
            title={
              pane === 'create'
                ? '创建疗程与就诊关联'
                : pane === 'initial'
                  ? '本疗程初期评估分派'
                  : pane === 'pause'
                    ? stage
                      ? '暂停影响预览与确认'
                      : '设置暂停范围与原因'
                    : pane === 'resume'
                      ? '恢复前资源核验'
                      : pane === 'close'
                        ? '结束疗程前核对'
                        : pane === 'history'
                          ? '疗程历史与暂停变更链'
                          : '关联本次就诊原始记录'
            }
            form={form}
            draft={['create', 'pause'].includes(pane || '') ? saveDraft : undefined}
            onClose={close}
            footer={
              !['history', 'consent'].includes(pane || '') && (
                <>
                  <Button
                    onClick={() => {
                      setStage(0);
                      setPreview(undefined);
                    }}
                    disabled={!stage || c.writing}
                  >
                    返回修改
                  </Button>
                  <Button
                    type="primary"
                    loading={c.writing}
                    disabled={
                      !!c.pending ||
                      (pane === 'close' && !closeData.data?.can_close) ||
                      (pane === 'link' && !source)
                    }
                    onClick={submit}
                  >
                    {pane === 'pause'
                      ? stage
                        ? '确认暂停'
                        : '预览影响'
                      : pane === 'resume'
                        ? stage
                          ? '确认恢复并核验排程'
                          : '核对影响范围'
                        : pane === 'close'
                          ? '提交结束确认'
                          : pane === 'link'
                            ? '确认关联'
                            : pane === 'initial'
                              ? preview
                                ? '确认分派初评'
                                : '预览任务核验'
                              : '创建疗程'}
                  </Button>
                </>
              )
            }
          >
            {['create', 'pause'].includes(pane || '') && (
              <Button onClick={restoreDraft}>恢复本人上次草稿</Button>
            )}
            <Form
              form={form}
              layout="vertical"
              onValuesChange={(changed) => {
                c.setDirty(true);
                if (pane === 'initial' && !('confirmed' in changed)) setPreview(undefined);
                if (stage && !('confirmed' in changed)) {
                  setStage(0);
                  setPreview(undefined);
                }
              }}
            >
              {pane === 'create' && (
                <>
                  <Alert
                    showIcon
                    type="info"
                    title="患者与就诊必须一致，保存后仅建立疗程，不生成治疗或收费。"
                  />
                  <div className="patient-form-grid patient-section-gap">
                    <Form.Item name="encounter_key" label="关联就诊" rules={[{ required: true }]}>
                      <Select
                        options={w?.encounters
                          .filter(
                            (r: Row) =>
                              r.key === w?.encounter_key &&
                              r.source_access !== false &&
                              r.status !== 'Discharged',
                          )
                          .map((r: Row) => ({ value: r.key, label: `${r.name} · ${r.department || ''}` }))}
                      />
                    </Form.Item>
                    <Form.Item name="title" label="疗程名称" rules={[{ required: true }]}>
                      <Input maxLength={140} />
                    </Form.Item>
                    <Form.Item name="responsible_team" label="责任团队" rules={[{ required: true }]}>
                      <Select
                        options={options.data?.teams
                          .filter((t: Row) => t.company === w?.encounter?.company)
                          .map((t: Row) => ({ value: t.name, label: t.team_name }))}
                      />
                    </Form.Item>
                    <Form.Item name="responsible_physician" label="负责医师" rules={[{ required: true }]}>
                      <ClinicianPicker
                        patient={patient}
                        encounter={w?.encounter_key || encounter}
                        kind="physicians"
                      />
                    </Form.Item>
                    <Form.Item name="starts_on" label="计划开始" rules={[{ required: true }]}>
                      <DatePicker />
                    </Form.Item>
                    <Form.Item name="ends_on" label="计划结束" rules={[{ required: true }]}>
                      <DatePicker />
                    </Form.Item>
                  </div>
                  <Form.Item name="indication" label="康复指征与建立依据" rules={[{ required: true }]}>
                    <Input.TextArea rows={4} maxLength={2000} />
                  </Form.Item>
                </>
              )}
              {pane === 'consent' && (
                <Loading busy={consent.busy} error={consent.error}>
                  <Alert showIcon title={consent.data?.notice} />
                  <CompactTable
                    rows={consent.data?.rows}
                    columns={[
                      { title: '本疗程来源', dataIndex: 'label' },
                      { title: '原始编号', dataIndex: 'name' },
                      {
                        title: '下一步',
                        render: (_: any, r: Row) => (
                          <Button
                            onClick={() =>
                              c.go(
                                legacy('rehab-consents', {
                                  company: w?.encounter?.company,
                                  source_doctype: r.doctype,
                                  source_name: r.name,
                                }),
                              )
                            }
                          >
                            按原文书流程签署
                          </Button>
                        ),
                      },
                    ]}
                  />
                </Loading>
              )}
              {pane === 'initial' && (
                <Loading busy={assignment.busy} error={assignment.error}>
                  <Alert
                    showIcon
                    title="沿用当前患者、就诊及疗程；既有同版本初评可引用，不能挪用其他疗程已关联评估。"
                  />
                  {!preview ? (
                    <>
                      <Form.Item name="assignments" label="初评量表与实际执行人" rules={[{ required: true }]}>
                        <Assignments options={assignment.data || {}} />
                      </Form.Item>
                      <Form.Item name="due_date" label="最晚完成日期" rules={[{ required: true }]}>
                        <DatePicker />
                      </Form.Item>
                      <Form.Item name="remarks" label="派工说明">
                        <Input.TextArea rows={3} />
                      </Form.Item>
                    </>
                  ) : (
                    <>
                      <CompactTable
                        rows={[...preview.existing, ...preview.missing]}
                        rowKey="template"
                        columns={[
                          { title: '量表', render: (_: any, r: Row) => r.template || r.assessment_template },
                          {
                            title: '办理方式',
                            render: (_: any, r: Row) => (r.name ? '引用既有有效任务' : '新建评估任务'),
                          },
                        ]}
                      />
                      <RequiredConfirm label="已核对当前疗程、量表版本与实际执行人" />
                    </>
                  )}
                </Loading>
              )}
              {pane === 'pause' && !stage && (
                <Loading busy={holds.busy} error={holds.error}>
                  <Alert
                    showIcon
                    type="info"
                    title="暂停范围按本次就诊登记。选择具体项目、医嘱、治疗师及时间后先核对实际影响。"
                  />
                  <div className="patient-form-grid patient-section-gap">
                    <Form.Item name="scope_dimension" label="暂停维度" rules={[{ required: true }]}>
                      <Select
                        options={[
                          { value: 'patient', label: '本次就诊全部治疗（明确选择）' },
                          { value: 'project', label: '指定治疗项目' },
                          { value: 'order', label: '指定医嘱' },
                          { value: 'task', label: '指定单次任务' },
                          { value: 'therapist', label: '指定实际治疗师' },
                        ]}
                        onChange={() =>
                          form.setFieldsValue({
                            rehab_order: undefined,
                            therapy_type: undefined,
                            treatment_task: undefined,
                            therapist: undefined,
                          })
                        }
                      />
                    </Form.Item>
                    <Form.Item name="reason_category" label="暂停原因类别" rules={[{ required: true }]}>
                      <Select
                        options={['临床观察', '生命体征变化', '患者申请', '设备或资源', '其他'].map(
                          (value) => ({ value, label: value }),
                        )}
                      />
                    </Form.Item>
                    <Form.Item
                      name="rehab_order"
                      label="暂停医嘱"
                      rules={[{ required: ['order', 'task'].includes(dimension) }]}
                    >
                      <Select
                        allowClear
                        placeholder="本次就诊全部医嘱"
                        options={holds.data?.orders.map((r: Row) => ({
                          value: r.name,
                          label: `${r.therapy_type} · ${r.name}`,
                        }))}
                      />
                    </Form.Item>
                    <Form.Item
                      name="therapy_type"
                      label="限定治疗项目"
                      rules={[{ required: dimension === 'project' }]}
                    >
                      <Select
                        allowClear
                        placeholder="全部项目"
                        options={Array.from(
                          new Set((holds.data?.orders || []).map((r: Row) => r.therapy_type)),
                        ).map((value) => ({ value: String(value), label: String(value) }))}
                      />
                    </Form.Item>
                    <Form.Item
                      name="therapist"
                      label="限定实际治疗师"
                      rules={[{ required: dimension === 'therapist' }]}
                    >
                      <Select
                        allowClear
                        placeholder="全部治疗师"
                        options={
                          Array.from(
                            new Map(
                              (holds.data?.tasks || []).map((t: Row) => [
                                t.assigned_to,
                                { value: t.assigned_to, label: t.assigned_to_name },
                              ]),
                            ).values(),
                          ) as any
                        }
                      />
                    </Form.Item>
                    <Form.Item
                      name="treatment_task"
                      label="限定单次任务"
                      rules={[{ required: dimension === 'task' }]}
                    >
                      <Select
                        allowClear
                        placeholder="不限定单次任务"
                        options={holds.data?.tasks.map((t: Row) => ({
                          value: t.name,
                          label: `${t.therapy_type} · ${stamp(t.starts_at)} · ${t.name}`,
                        }))}
                      />
                    </Form.Item>
                    <Form.Item name="scope_starts_at" label="暂停开始时间" rules={[{ required: true }]}>
                      <DatePicker showTime format="YYYY-MM-DD HH:mm" />
                    </Form.Item>
                    <Form.Item name="scope_ends_at" label="暂停结束时间" rules={[{ required: true }]}>
                      <DatePicker showTime format="YYYY-MM-DD HH:mm" />
                    </Form.Item>
                    <Form.Item name="review_due" label="预计复核日期" rules={[{ required: true }]}>
                      <DatePicker />
                    </Form.Item>
                  </div>
                  <Form.Item name="reason" label="暂停原因" rules={[{ required: true }]}>
                    <Input.TextArea rows={3} maxLength={2000} />
                  </Form.Item>
                  <Form.Item name="clinical_reference" label="临床依据" rules={[{ required: true }]}>
                    <Input.TextArea rows={3} maxLength={2000} />
                  </Form.Item>
                </Loading>
              )}
              {['pause', 'resume'].includes(pane || '') && stage === 1 && (
                <>
                  <Alert type="warning" showIcon title={preview?.notice} />
                  <Tabs
                    items={[
                      {
                        key: 'affected',
                        label: `受影响安排 ${preview?.affected.length || 0}`,
                        children: <CompactTable rows={preview?.affected} columns={tasksColumns} />,
                      },
                      {
                        key: 'continuing',
                        label: `继续执行的其他安排 ${preview?.continuing.length || 0}`,
                        children: <CompactTable rows={preview?.continuing} columns={tasksColumns} />,
                      },
                    ]}
                  />
                  <RequiredConfirm />
                </>
              )}
              {pane === 'resume' && (
                <>
                  <Descriptions
                    bordered
                    column={1}
                    items={[
                      { key: 'hold', label: '原暂停', children: hold?.name },
                      {
                        key: 'scope',
                        label: '原范围',
                        children: `${hold?.therapy_type || hold?.rehab_order || '本次就诊'} · ${hold?.therapist_name || '全部治疗师'}`,
                      },
                    ]}
                  />
                  <Form.Item
                    className="patient-section-gap"
                    name="reason"
                    label="恢复依据与复核意见"
                    rules={[{ required: true }]}
                  >
                    <Input.TextArea rows={4} maxLength={2000} />
                  </Form.Item>
                  <Alert
                    type="info"
                    showIcon
                    title="恢复本条暂停后，其他暂停、医嘱有效性、CA签章、资质和资源限制继续生效。过期原时段须重新排程。"
                  />
                </>
              )}
              {pane === 'close' && (
                <Loading busy={closeData.busy} error={closeData.error}>
                  <Form.Item name="closed_on" label="拟结束日期（实际办理当日）" rules={[{ required: true }]}>
                    <DatePicker disabled />
                  </Form.Item>
                  <Form.Item name="goal_evaluation" label="康复目标评价" rules={[{ required: true }]}>
                    <Input.TextArea rows={3} />
                  </Form.Item>
                  <Form.Item
                    name="future_disposition"
                    label="未来预约处理依据与未结事项去向"
                    rules={[{ required: true }]}
                  >
                    <Input.TextArea
                      rows={3}
                      placeholder="须先通过交接与异常实际处理未执行安排；本次结束不会删除历史"
                    />
                  </Form.Item>
                  <Alert
                    showIcon
                    type={closeData.data?.can_close ? 'success' : 'warning'}
                    title={
                      closeData.data?.can_close
                        ? '当前预核对条件已满足，提交时将再次核验实际来源。'
                        : '仍有阻断事项，请先补齐原始业务资料。'
                    }
                  />
                  <CompactTable
                    rows={closeData.data?.checks?.map((r: Row, i: number) => ({ ...r, name: i }))}
                    columns={[
                      { title: '核对项目', dataIndex: 'item' },
                      {
                        title: '当前结果',
                        render: (_: any, r: Row) => (
                          <Typography.Text type={r.blocking ? 'danger' : 'success'}>
                            {r.state}
                          </Typography.Text>
                        ),
                      },
                    ]}
                  />
                  <Typography.Paragraph type="secondary" className="patient-section-gap">
                    {closeData.data?.notice}
                  </Typography.Paragraph>
                  <Form.Item name="reason" label="结束原因与临床结论" rules={[{ required: true }]}>
                    <Input.TextArea rows={4} maxLength={2000} />
                  </Form.Item>
                  <RequiredConfirm label="已核对末期评估、小结及未完成任务，费用与随访继续独立追踪" />
                  <Button
                    onClick={() =>
                      c.go(`${patientURL('02', patient, w?.encounter_key || encounter, episode)}&tab=reports`)
                    }
                  >
                    补齐评估与文书
                  </Button>
                  <Button onClick={closeData.reload}>补齐后重新核验</Button>
                </Loading>
              )}
              {pane === 'history' && (
                <>
                  <Typography.Paragraph>
                    按当前患者、就诊和疗程读取历史，原始记录、实际登记与计划生效时间分别保留。
                  </Typography.Paragraph>
                  <Evidence value={detail.data?.closure} />
                  <Timeline
                    items={[
                      ...(detail.data?.history || []).map((r: Row) => ({
                        time: r.event_time,
                        content: (
                          <>
                            <strong>{text(r.action)}</strong>
                            <div>
                              {stamp(r.event_time)} · {r.actor_name || '实际操作人待核对'}
                            </div>
                            <Typography.Paragraph>{r.reason}</Typography.Paragraph>
                          </>
                        ),
                      })),
                      ...(detail.data?.holds?.rows || []).flatMap((r: Row) => [
                        {
                          time: r.paused_at,
                          content: (
                            <>
                              <strong>暂停登记 {r.name}</strong>
                              <div>
                                {stamp(r.paused_at)} · {r.paused_by_name}
                              </div>
                              <div>
                                限定：{r.therapy_type || r.rehab_order || '本次就诊全部治疗'} /{' '}
                                {r.therapist_name || '全部治疗师'}
                              </div>
                              <div>
                                生效时段 {stamp(r.scope_starts_at || r.paused_at)} 至{' '}
                                {r.scope_ends_at ? stamp(r.scope_ends_at) : '恢复时止'}
                              </div>
                            </>
                          ),
                        },
                        ...(r.resumed_at
                          ? [
                              {
                                time: r.resumed_at,
                                content: (
                                  <>
                                    <strong>恢复登记</strong>
                                    <div>
                                      {stamp(r.resumed_at)} · {r.resumed_by_name}
                                    </div>
                                    <div>{r.resume_note}</div>
                                  </>
                                ),
                              },
                            ]
                          : []),
                      ]),
                    ]
                      .sort((a, b) => String(a.time).localeCompare(String(b.time)))
                      .map(({ content }) => ({ content }))}
                  />
                </>
              )}
              {pane === 'link' && (
                <>
                  <Alert
                    showIcon
                    title="仅登记与本患者、就诊及疗程明确一致的原始业务，保留原编号和变更历史。"
                  />
                  <Select
                    className="patient-section-gap"
                    aria-label="关联来源类型"
                    value={section}
                    options={[
                      { value: 'assessments', label: '评估报告与任务' },
                      { value: 'orders', label: '康复医嘱' },
                      { value: 'cases', label: '病例沟通与康复小结' },
                    ]}
                    onChange={(value) => {
                      setSection(value);
                      setSource('');
                    }}
                  />
                  <Loading busy={candidates.busy} error={candidates.error}>
                    <CompactTable
                      rows={candidates.data?.rows}
                      rowSelection={{
                        type: 'radio',
                        selectedRowKeys: source ? [source] : [],
                        onChange: (keys: string[]) => setSource(String(keys[0])),
                      }}
                      columns={[
                        { title: '原始编号', dataIndex: 'name' },
                        {
                          title: '来源名称',
                          render: (_: any, r: Row) =>
                            r.therapy_type || r.template_name_snapshot || r.title || r.assessment_template,
                        },
                        { title: '状态', render: (_: any, r: Row) => <Status value={r.status} /> },
                      ]}
                    />
                  </Loading>
                  <Form.Item name="evidence" label="关联核对依据" className="patient-section-gap">
                    <Input.TextArea rows={3} />
                  </Form.Item>
                  <RequiredConfirm />
                </>
              )}
            </Form>
          </ClinicalDrawer>
        </div>
      )}
    </Loading>
  );
}

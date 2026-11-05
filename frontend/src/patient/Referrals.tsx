import { useModel } from '@umijs/max';
import {
  Alert,
  Card,
  Checkbox,
  DatePicker,
  Descriptions,
  Form,
  Input,
  Modal,
  Pagination,
  Select,
  Space,
  Tabs,
  Timeline,
  Typography,
} from 'antd';
import dayjs from 'dayjs';
import { useEffect, useState } from 'react';
import type { Row } from '../services/types';
import {
  Assignments,
  SafeButton as Button,
  ClinicalDrawer,
  ClinicianPicker,
  CompactTable,
  call,
  Loading,
  legacy,
  PatientPicker,
  patientURL,
  RequiredConfirm,
  Status,
  serializeAssignments,
  stamp,
  text,
  useClinical,
  useRemote,
} from './shared';

const inboxes = [
  { key: 'Submitted', label: '待接收' },
  { key: 'Accepted', label: '处理中' },
  { key: 'Returned', label: '退回待补充' },
  { key: 'Feedback', label: '已反馈' },
  { key: 'sent', label: '我发起的' },
];
export function Referrals({
  patient: incomingPatient,
  encounter: incomingEncounter,
}: {
  patient: string;
  encounter: string;
  episode: string;
}) {
  const c = useClinical();
  const { initialState } = useModel('@@initialState');
  const [tab, setTab] = useState('Submitted');
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState('');
  const [input, setInput] = useState('');
  const [selection, setSelection] = useState<Row | undefined>(() => {
    const id = new URLSearchParams(window.location.search).get('referral');
    return id ? { name: id } : undefined;
  });
  const [pane, setPane] = useState<string>();
  const [form] = Form.useForm();
  const [patient, setPatient] = useState(incomingPatient);
  const [encounter, setEncounter] = useState(incomingEncounter !== 'current' ? incomingEncounter : '');
  const [preview, setPreview] = useState<Row>();
  const [payload, setPayload] = useState<Row>();
  const [receipt, setReceipt] = useState<Row>();
  const [draftId, setDraftId] = useState<string>();
  const [draftSourceVersion, setDraftSourceVersion] = useState<string>();
  const options = useRemote(() => call('options'), []);
  const list = useRemote(
    () =>
      call('referrals', {
        box: tab === 'sent' ? 'sent' : 'received',
        status: tab === 'sent' ? '' : tab,
        search,
        page,
      }),
    [tab, search, page],
  );
  const detail = useRemote(
    () => (selection ? call('referral_detail', { name: selection.name }) : Promise.resolve(undefined)),
    [selection?.name, receipt?.operation],
  );
  const visits = useRemote(
    () =>
      patient && ['new', 'resubmit'].includes(pane || '')
        ? call('visits', { patient })
        : Promise.resolve(undefined),
    [patient, pane],
  );
  const drafts = useRemote(
    () => (pane === 'drafts' ? call<Row[]>('drafts') : Promise.resolve(undefined)),
    [pane],
  );
  const reports = useRemote(
    () =>
      selection && pane === 'feedback'
        ? call('referral_reports', { name: selection.name })
        : Promise.resolve(undefined),
    [selection?.name, pane],
  );
  const current = detail.data;
  const isNew = pane === 'new' || pane === 'resubmit';
  const open = (kind: string, row?: Row) => {
    form.resetFields();
    setPreview(undefined);
    setPayload(undefined);
    if (row) setSelection(row);
    setPane(kind);
    if (kind === 'new') {
      setDraftId(undefined);
      setPatient(incomingPatient);
      setEncounter(incomingEncounter !== 'current' ? incomingEncounter : '');
    }
    if (kind === 'assign')
      form.setFieldsValue({
        stage: 'Initial',
        assignments: [{}],
        ...current?.responsibility,
        expected_receive_at: dayjs(current?.responsibility?.expected_receive_at || options.data?.now).add(
          1,
          'hour',
        ),
      });
    if (kind === 'feedback') {
      const draft = current?.draft;
      form.setFieldsValue({
        outcome: 'Suitable',
        ...(draft ? { ...draft.content, report: draft.report } : current?.feedback || {}),
        review_due: draft?.review_due ? dayjs(draft.review_due) : undefined,
      });
    }
    if (kind === 'resubmit' && current) {
      setDraftId(undefined);
      setDraftSourceVersion(current.modified);
      setPatient(current.patient);
      setEncounter(current.encounter_key);
      form.setFieldsValue({
        ...current.application,
        expected_at: current.application.expected_at ? dayjs(current.application.expected_at) : undefined,
        recipient: current.recipient,
        target_department: current.target_department,
      });
    }
  };
  const close = () => {
    setPane(undefined);
    c.setDirty(false);
    form.resetFields();
  };
  useEffect(() => {
    if (patient && pane === 'new') {
      form.setFieldsValue({ patient, encounter: encounter || undefined });
    }
  }, [patient, encounter, pane, form]);
  const switchContext = (nextPatient: string, nextEncounter: string) => {
    if (c.writing || c.pending) return;
    const change = () => {
      form.resetFields();
      setDraftId(undefined);
      setPatient(nextPatient);
      setEncounter(nextEncounter);
      setPreview(undefined);
      setPayload(undefined);
      c.setDirty(false);
    };
    if (c.dirty && patient && encounter) {
      Modal.confirm({
        title: '切换患者或就诊前处理当前申请',
        content: '原临床内容不会带入新患者或另一次就诊。',
        cancelText: '继续填写',
        footer: (_, { CancelBtn }) => (
          <Space>
            <CancelBtn />
            <Button
              onClick={async () => {
                await saveDraft();
                Modal.destroyAll();
                change();
              }}
            >
              保存原草稿并切换
            </Button>
            <Button
              danger
              onClick={() => {
                Modal.destroyAll();
                change();
              }}
            >
              放弃原输入并切换
            </Button>
          </Space>
        ),
      });
    } else change();
  };
  const content = (values: Row) => ({
    outcome: values.outcome,
    assessment: values.assessment || '',
    plan: values.plan || '',
    reason: values.reason || '',
    reassessment: values.reassessment || '',
  });
  const application = (values: Row) => ({
    reason: values.reason || '',
    clinical_question: values.clinical_question || '',
    contact: values.contact || '',
    expected_at: values.expected_at?.format
      ? values.expected_at.format('YYYY-MM-DD HH:mm:ss')
      : values.expected_at || '',
  });
  const saveDraft = async () => {
    const values = form.getFieldsValue(true);
    if (isNew) {
      const saved = await c.perform('referral_draft', {
        draft_operation: draftId,
        referral_name: pane === 'resubmit' ? current?.name : undefined,
        expected_modified: pane === 'resubmit' ? draftSourceVersion || current?.modified : undefined,
        patient,
        encounter,
        recipient: values.recipient,
        target_department: values.target_department,
        content: application(values),
      });
      setDraftId(saved.operation);
    } else if (pane === 'feedback' && current)
      await c.perform('referral_feedback_draft', {
        name: current.name,
        expected_modified: current.modified,
        content: content(values),
        report: values.report,
      });
    c.setDirty(false);
  };
  const submit = async () => {
    const values = await form.validateFields();
    let response: Row;
    if (isNew) {
      response = await c.perform(
        pane === 'resubmit' ? 'referral_resubmit' : 'referral_submit',
        pane === 'resubmit'
          ? {
              name: current?.name,
              expected_modified: draftSourceVersion || current?.modified,
              draft_operation: draftId,
              content: application(values),
              reason: '按原申请补充后重新提交',
            }
          : {
              patient,
              encounter,
              recipient: values.recipient,
              target_department: values.target_department,
              content: application(values),
              draft_operation: draftId,
            },
      );
    } else if (pane === 'transfer') {
      response = await c.perform('referral_transfer', {
        name: current?.name,
        expected_modified: current?.modified,
        recipient: values.recipient,
        target_department: values.target_department,
        reason: values.reason,
      });
    } else if (pane === 'return')
      response = await c.perform('referral_return', {
        name: current?.name,
        expected_modified: current?.modified,
        reason: values.reason,
        required_items: values.required_items,
        due_on: values.due_on.format('YYYY-MM-DD HH:mm:ss'),
      });
    else if (pane === 'assign') {
      if (current?.status === 'Submitted') {
        response = await c.perform('referral_accept', {
          name: current.name,
          expected_modified: current.modified,
          responsible_team: values.responsible_team,
          responsible_physician: values.responsible_physician,
          expected_receive_at: values.expected_receive_at.format('YYYY-MM-DD HH:mm:ss'),
        });
        setReceipt(response);
        detail.reload();
        c.setDirty(false);
        return;
      }
      if (!preview) {
        const next = {
          name: current?.name,
          assignments: serializeAssignments(values.assignments || []),
          stage: values.stage,
          due_date: values.due_date.format('YYYY-MM-DD'),
          remarks: values.remarks || '',
          responsible_team: values.responsible_team,
          responsible_physician: values.responsible_physician,
          expected_receive_at: values.expected_receive_at.format('YYYY-MM-DD HH:mm:ss'),
        };
        const result = await call('referral_assignment_preview', next);
        setPayload(next);
        setPreview(result);
        return;
      }
      response = await c.perform('referral_assign', {
        ...payload,
        expected_modified: current?.modified,
        token: preview.token,
      });
    } else if (pane === 'feedback') {
      if (!preview) {
        const next = { name: current?.name, content: content(values), report: values.report };
        const result = await call('feedback_preview', next);
        setPayload({
          ...next,
          review_due: values.review_due?.format('YYYY-MM-DD'),
          responsible: values.responsible,
          reason: values.correction_reason,
        });
        setPreview(result);
        return;
      }
      response = await c.perform('referral_feedback', {
        ...payload,
        expected_modified: current?.modified,
        token: preview.token,
      });
    } else return;
    c.setDirty(false);
    setReceipt(response);
    setPane(undefined);
    setSelection(response.transferred ? undefined : response.name ? { name: response.name } : selection);
    list.reload();
    detail.reload();
  };
  const acknowledge = async () => {
    if (!current) return;
    const result = await c.perform('referral_read', { name: current.name });
    setReceipt(result);
    detail.reload();
  };
  const outcome = Form.useWatch('outcome', form) || 'Suitable';
  const header = current && (
    <Descriptions
      bordered
      column={2}
      items={[
        { key: 'patient', label: '患者', children: `${current.patient_name} · ${current.patient}` },
        { key: 'encounter', label: '本次就诊', children: current.encounter_key.slice(3) },
        { key: 'requester', label: '申请医师', children: current.requester_name },
        { key: 'source', label: '申请科室', children: current.source_department },
        { key: 'receiver', label: '当前接收人', children: current.recipient_name },
        { key: 'target', label: '接收科室', children: current.target_department },
        { key: 'due', label: '期望完成时间', children: stamp(current.application.expected_at) },
        { key: 'status', label: '状态', children: <Status value={current.status} /> },
      ]}
    />
  );
  return (
    <div data-testid="patient-referrals">
      <Tabs
        activeKey={tab}
        items={inboxes}
        onChange={(value) => {
          setTab(value);
          setPage(1);
          setSelection(undefined);
        }}
      />
      <div className="patient-searchbar">
        <Input
          aria-label="转介患者检索"
          allowClear
          placeholder="姓名 / 患者号 / 转介号"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onPressEnter={() => {
            setSearch(input);
            setPage(1);
          }}
        />
        <Button
          type="primary"
          onClick={() => {
            setSearch(input);
            setPage(1);
          }}
        >
          查询
        </Button>
        <Button
          onClick={() => {
            setInput('');
            setSearch('');
            setPage(1);
          }}
        >
          重置
        </Button>
        <Button type="primary" onClick={() => open('new')}>
          发起转介
        </Button>
        <Button onClick={() => open('drafts')}>我的草稿</Button>
      </div>
      <div className="patient-referral-layout">
        <Card title={inboxes.find((t) => t.key === tab)?.label}>
          <Loading busy={list.busy} error={list.error} retry={list.reload}>
            <CompactTable
              rows={list.data?.rows}
              columns={[
                {
                  title: '转介号 / 患者',
                  render: (_: any, r: Row) => (
                    <>
                      <Typography.Text strong>{r.name}</Typography.Text>
                      <div className="patient-subtext">
                        {r.patient_name} · {r.patient}
                      </div>
                    </>
                  ),
                },
                { title: '申请科室', dataIndex: 'source_department' },
                { title: '临床问题', render: (_: any, r: Row) => r.application?.clinical_question },
                { title: '期望时间', render: (_: any, r: Row) => stamp(r.application?.expected_at) },
                {
                  title: '操作',
                  render: (_: any, r: Row) => (
                    <Button type="link" onClick={() => setSelection(r)}>
                      查看申请
                    </Button>
                  ),
                },
              ]}
              onRow={(r: Row) => ({
                onClick: () => setSelection(r),
                className: selection?.name === r.name ? 'patient-selected-row' : '',
              })}
            />
            <Pagination
              className="patient-section-gap"
              simple
              current={page}
              total={list.data?.total ?? (page + (list.data?.has_more ? 1 : 0)) * 20}
              pageSize={20}
              onChange={setPage}
            />
          </Loading>
        </Card>
        <Card title={current?.name || '申请摘要'}>
          <Loading busy={detail.busy} error={detail.error}>
            {current ? (
              <>
                <Typography.Title level={4}>
                  {current.patient_name} <Typography.Text type="secondary">{current.patient}</Typography.Text>
                </Typography.Title>
                <Descriptions
                  column={1}
                  items={[
                    { key: 'dept', label: '申请科室', children: current.source_department },
                    { key: 'requester', label: '申请医师', children: current.requester_name },
                    { key: 'due', label: '期望完成', children: stamp(current.application.expected_at) },
                  ]}
                />
                <Typography.Paragraph>{current.application.clinical_question}</Typography.Paragraph>
                <Alert showIcon title="接收前核对本次临床资料、岗位资质和患者范围。" />
                <Space wrap className="patient-section-gap">
                  {current.is_recipient && current.status === 'Submitted' && (
                    <Button type="primary" onClick={() => open('assign')}>
                      接收与分派
                    </Button>
                  )}
                  <Button onClick={() => open('detail')}>查看申请</Button>
                  {current.is_recipient && ['Submitted', 'Accepted'].includes(current.status) && (
                    <Button onClick={() => open('transfer')}>转交其他团队</Button>
                  )}
                  {current.is_recipient && current.status === 'Submitted' && (
                    <Button onClick={() => open('return')}>退回补充</Button>
                  )}
                  {current.is_requester && current.status === 'Returned' && (
                    <Button type="primary" onClick={() => open('resubmit')}>
                      补充后再次提交
                    </Button>
                  )}
                  {current.is_recipient && ['Accepted', 'Feedback'].includes(current.status) && (
                    <>
                      <Button onClick={() => open('assign')}>评估分派</Button>
                      <Button type="primary" onClick={() => open('feedback')}>
                        接诊反馈
                      </Button>
                    </>
                  )}
                  {current.status === 'Feedback' && <Button onClick={() => open('history')}>反馈回执</Button>}
                </Space>
              </>
            ) : (
              <Typography.Paragraph type="secondary">
                从左侧选择本次转介，查看申请摘要及当前处理动作。
              </Typography.Paragraph>
            )}
          </Loading>
        </Card>
      </div>
      {receipt && (
        <Alert
          className="patient-section-gap"
          type="success"
          showIcon
          title={receipt.message}
          description={
            <Space wrap>
              <span>原转介号 {receipt.name}</span>
              {receipt.tasks?.map((task: string) => (
                <Button key={task} type="link" onClick={() => c.go(legacy('rehab-assessments', { task }))}>
                  {task}
                </Button>
              ))}
            </Space>
          }
        />
      )}
      <ClinicalDrawer
        open={!!pane}
        title={
          pane === 'new'
            ? '临床转介申请录入'
            : pane === 'resubmit'
              ? '申请补充与再次提交'
              : pane === 'return'
                ? '退回补充与版本流转'
                : pane === 'assign'
                  ? '接收与评估团队分派'
                  : pane === 'feedback'
                    ? preview
                      ? '确认发送反馈'
                      : '接诊评估与反馈草稿'
                    : pane === 'history'
                      ? '转介反馈回执与协作全程'
                      : pane === 'drafts'
                        ? '本人转介草稿'
                        : '申请详情与临床资料核对'
        }
        form={form}
        draft={isNew || pane === 'feedback' ? saveDraft : undefined}
        onClose={close}
        footer={
          !['detail', 'history', 'drafts'].includes(pane || '') && (
            <>
              <Button onClick={saveDraft} disabled={!(isNew || pane === 'feedback') || c.writing}>
                保存草稿
              </Button>
              <Button
                type="primary"
                loading={c.writing}
                disabled={
                  !!c.pending ||
                  (pane === 'resubmit' && (!current || current.status !== 'Returned')) ||
                  (pane === 'assign' && current?.status !== 'Submitted' && !current?.assessment_options)
                }
                onClick={submit}
              >
                {pane === 'assign'
                  ? current?.status === 'Submitted'
                    ? '确认接收'
                    : preview
                      ? '确认分派评估'
                      : '核验评估任务'
                  : pane === 'feedback'
                    ? preview
                      ? '确认发送反馈'
                      : '预览反馈'
                    : pane === 'return'
                      ? '确认退回补充'
                      : '提交申请'}
              </Button>
            </>
          )
        }
      >
        <Form
          form={form}
          layout="vertical"
          onValuesChange={(changed) => {
            c.setDirty(true);
            if (!('confirmed' in changed)) setPreview(undefined);
          }}
        >
          {isNew && (
            <>
              <Alert
                showIcon
                title={
                  pane === 'resubmit'
                    ? '补充后沿用原转介编号，保留原申请、退回依据和各版本记录。'
                    : '由实际申请医师登记本次临床问题。提交后进入接收队列，不生成治疗医嘱。'
                }
              />
              <div className="patient-form-grid patient-section-gap">
                <Form.Item label="患者" required>
                  <PatientPicker
                    disabled={pane === 'resubmit'}
                    value={patient || undefined}
                    onChange={(value) => {
                      switchContext(value, '');
                    }}
                  />
                </Form.Item>
                <Form.Item label="关联本次就诊" required>
                  <Select
                    disabled={pane === 'resubmit'}
                    aria-label="转介关联就诊"
                    value={encounter || undefined}
                    options={visits.data?.visits
                      .filter((v: Row) => v.source_access !== false && v.status !== 'Discharged')
                      .map((v: Row) => ({ value: v.key, label: `${v.name} · ${v.department || ''}` }))}
                    onChange={(value) => {
                      switchContext(patient, value);
                    }}
                  />
                </Form.Item>
                <Form.Item name="target_department" label="接收科室" rules={[{ required: true }]}>
                  <Select
                    disabled={pane === 'resubmit'}
                    options={options.data?.departments.map((r: Row) => ({
                      value: r.name,
                      label: r.department || r.name,
                    }))}
                  />
                </Form.Item>
                <Form.Item name="recipient" label="康复接收人" rules={[{ required: true }]}>
                  {pane === 'resubmit' ? (
                    <Select
                      disabled
                      options={[{ value: current?.recipient, label: current?.recipient_name }]}
                    />
                  ) : (
                    <ClinicianPicker patient={patient} encounter={encounter} />
                  )}
                </Form.Item>
                <Form.Item name="contact" label="实际联系人与联系方式" rules={[{ required: true }]}>
                  <Input maxLength={500} />
                </Form.Item>
                <Form.Item name="expected_at" label="期望完成时间" rules={[{ required: true }]}>
                  <DatePicker showTime format="YYYY-MM-DD HH:mm" />
                </Form.Item>
              </div>
              <Form.Item name="clinical_question" label="临床问题" rules={[{ required: true }]}>
                <Input.TextArea rows={3} maxLength={4000} />
              </Form.Item>
              <Form.Item name="reason" label="申请理由与当前临床资料" rules={[{ required: true }]}>
                <Input.TextArea rows={4} maxLength={4000} />
              </Form.Item>
              <RequiredConfirm />
            </>
          )}
          {!isNew && current && pane !== 'drafts' && header}
          {pane === 'detail' && current && (
            <>
              {current.return_requirements && (
                <Alert
                  showIcon
                  type="warning"
                  title="退回补充要求"
                  description={
                    <>
                      <div>{current.return_requirements.required_items}</div>
                      <div>补充期限：{stamp(current.return_requirements.due_on)}</div>
                    </>
                  }
                />
              )}
              <Card title="临床摘要" className="patient-section-gap">
                <Descriptions
                  column={1}
                  items={[
                    { key: 'question', label: '临床问题', children: current.application.clinical_question },
                    { key: 'reason', label: '申请理由与资料', children: current.application.reason },
                    { key: 'contact', label: '实际联系人', children: current.application.contact },
                    {
                      key: 'diagnoses',
                      label: '本次诊断',
                      children:
                        current.clinical_source?.diagnosis_summary?.join('、') || '尚未取得可核对的诊断资料',
                    },
                    {
                      key: 'risk',
                      label: '风险资料核对',
                      children: current.clinical_source?.risk_status || '来源待核实',
                    },
                    { key: 'source', label: '本次病历来源', children: current.clinical_source?.name },
                    {
                      key: 'source-time',
                      label: '来源更新时间',
                      children: stamp(current.clinical_source?.modified),
                    },
                  ]}
                />
                {current.clinical_source && (
                  <>
                    <Alert showIcon type="warning" title={current.clinical_source.notice} />
                    <Button
                      className="patient-section-gap"
                      onClick={() => c.go(current.clinical_source.href)}
                    >
                      核对本次原始病历
                    </Button>
                  </>
                )}
              </Card>
              <Alert
                className="patient-section-gap"
                showIcon
                title="原申请临床资料来自实际申请人，接收后仍须完成独立评估。"
              />
              <Space wrap className="patient-section-gap">
                {current.is_recipient && current.status === 'Submitted' && (
                  <>
                    <Button type="primary" onClick={() => open('assign')}>
                      接收与分派
                    </Button>
                    <Button onClick={() => open('return')}>退回补充</Button>
                  </>
                )}
                {initialState?.capabilities.patient_modules?.includes('02') && (
                  <Button onClick={() => c.go(patientURL('02', current.patient, current.encounter_key))}>
                    全景档案
                  </Button>
                )}
                <Button onClick={() => open('history')}>版本与办理历史</Button>
              </Space>
            </>
          )}
          {pane === 'transfer' && current && (
            <>
              <Alert showIcon title="转交保留原申请号与协作记录；原接收人不再具备原接收身份的办理权限。" />
              <Form.Item name="recipient" label="新的康复接收人" rules={[{ required: true }]}>
                <ClinicianPicker patient={current.patient} encounter={current.encounter_key} />
              </Form.Item>
              <Form.Item name="target_department" label="转交科室" rules={[{ required: true }]}>
                <Select
                  options={options.data?.departments.map((r: Row) => ({
                    value: r.name,
                    label: r.department || r.name,
                  }))}
                />
              </Form.Item>
              <Form.Item name="reason" label="转交原因" rules={[{ required: true }]}>
                <Input.TextArea rows={4} />
              </Form.Item>
              <RequiredConfirm label="已核对新接收人、临床资料及实际转交原因" />
            </>
          )}
          {pane === 'return' && (
            <>
              <Form.Item
                name="reason"
                label="具体退回原因与补充要求"
                className="patient-section-gap"
                rules={[{ required: true }]}
              >
                <Input.TextArea rows={4} maxLength={4000} />
              </Form.Item>
              <Form.Item name="required_items" label="需补充项目" rules={[{ required: true }]}>
                <Checkbox.Group
                  options={['本次就诊资料', '临床病历摘要', '风险与禁忌核对', '检查及评估来源', '其他说明']}
                />
              </Form.Item>
              <Form.Item name="due_on" label="预计补充截止时间" rules={[{ required: true }]}>
                <DatePicker showTime format="YYYY-MM-DD HH:mm" />
              </Form.Item>
              <RequiredConfirm />
            </>
          )}
          {pane === 'assign' && (
            <>
              <div className="patient-form-grid patient-section-gap">
                <Form.Item name="responsible_team" label="接收责任团队" rules={[{ required: true }]}>
                  <Select
                    options={options.data?.teams
                      .filter((t: Row) => t.company === current?.company)
                      .map((t: Row) => ({ value: t.name, label: t.team_name }))}
                  />
                </Form.Item>
                <Form.Item name="responsible_physician" label="负责医师" rules={[{ required: true }]}>
                  <ClinicianPicker
                    patient={current?.patient || ''}
                    encounter={current?.encounter_key || ''}
                    kind="physicians"
                  />
                </Form.Item>
                <Form.Item name="expected_receive_at" label="预计接诊时间" rules={[{ required: true }]}>
                  <DatePicker showTime format="YYYY-MM-DD HH:mm" />
                </Form.Item>
              </div>
              <Alert
                className="patient-section-gap"
                showIcon
                title={
                  current?.status === 'Submitted'
                    ? '先由当前接收人确认接收；评估分派由具有相应岗位与来源权限的医师另行核验。'
                    : current?.assessment_options
                      ? '逐项核对量表授权、实际执行人和既有待完成任务。'
                      : '本次已接收；当前岗位不能分派评估，请由获授权康复医师办理。'
                }
              />
              {current?.status !== 'Submitted' &&
                current?.assessment_options &&
                (!preview ? (
                  <>
                    <div className="patient-form-grid patient-section-gap">
                      <Form.Item name="stage" label="评估阶段" rules={[{ required: true }]}>
                        <Select
                          options={['Initial', 'Interim', 'Final'].map((value) => ({
                            value,
                            label: text(value),
                          }))}
                        />
                      </Form.Item>
                      <Form.Item name="due_date" label="预计完成日期" rules={[{ required: true }]}>
                        <DatePicker />
                      </Form.Item>
                    </div>
                    <Form.Item name="assignments" label="评估任务" rules={[{ required: true }]}>
                      <Assignments options={current.assessment_options} />
                    </Form.Item>
                    <Form.Item name="remarks" label="分派说明">
                      <Input.TextArea rows={3} />
                    </Form.Item>
                  </>
                ) : (
                  <>
                    <Descriptions
                      className="patient-section-gap"
                      bordered
                      column={1}
                      items={[
                        {
                          key: 'existing',
                          label: '引用原有任务',
                          children: preview.existing.map((r: Row) => r.name).join('、') || '无',
                        },
                        { key: 'new', label: '新建任务', children: `${preview.missing.length} 项` },
                      ]}
                    />
                    <Button className="patient-section-gap" onClick={() => setPreview(undefined)}>
                      返回调整
                    </Button>
                  </>
                ))}
              <RequiredConfirm label="已核对接收人、就诊、实际岗位与本次办理范围" />
            </>
          )}
          {pane === 'feedback' &&
            current &&
            (!preview ? (
              <>
                {current.status === 'Feedback' && (
                  <Form.Item name="correction_reason" label="正式反馈修订原因" rules={[{ required: true }]}>
                    <Input.TextArea rows={3} />
                  </Form.Item>
                )}
                <Form.Item
                  name="outcome"
                  label="实际接诊结果"
                  className="patient-section-gap"
                  rules={[{ required: true }]}
                >
                  <Select
                    options={['Suitable', 'Not Suitable', 'Deferred'].map((value) => ({
                      value,
                      label: text(value),
                    }))}
                  />
                </Form.Item>
                <Form.Item
                  name="report"
                  label="关联已归档评估版本"
                  rules={[{ required: outcome === 'Suitable' }]}
                >
                  <Select
                    allowClear
                    options={reports.data?.rows.map((r: Row) => ({
                      value: r.name,
                      label: `${r.title} · ${r.name} · ${stamp(r.submitted_at)}`,
                    }))}
                    placeholder="仅限本次就诊完整已归档报告"
                  />
                </Form.Item>
                {reports.error && <Alert type="warning" title={reports.error} />}
                {outcome === 'Suitable' ? (
                  <>
                    <Form.Item name="assessment" label="评估结论摘要" rules={[{ required: true }]}>
                      <Input.TextArea rows={4} maxLength={8000} />
                    </Form.Item>
                    <Form.Item name="plan" label="后续建议" rules={[{ required: true }]}>
                      <Input.TextArea rows={4} maxLength={8000} />
                    </Form.Item>
                  </>
                ) : (
                  <>
                    <Form.Item name="reason" label="不适宜或暂缓的具体原因" rules={[{ required: true }]}>
                      <Input.TextArea rows={4} maxLength={4000} />
                    </Form.Item>
                    <Form.Item name="reassessment" label="重新评估条件" rules={[{ required: true }]}>
                      <Input.TextArea rows={3} maxLength={4000} />
                    </Form.Item>
                    <div className="patient-form-grid">
                      <Form.Item name="review_due" label="建议复核日期" rules={[{ required: true }]}>
                        <DatePicker />
                      </Form.Item>
                      <Form.Item name="responsible" label="复核责任人" rules={[{ required: true }]}>
                        <ClinicianPicker patient={current.patient} encounter={current.encounter_key} />
                      </Form.Item>
                    </div>
                  </>
                )}
              </>
            ) : (
              <>
                <Card title="转介反馈发送预览" className="patient-section-gap">
                  <Descriptions
                    bordered
                    column={1}
                    items={[
                      { key: 'outcome', label: '接诊结果', children: text(preview.content.outcome) },
                      {
                        key: 'report',
                        label: '引用评估版本',
                        children: preview.report
                          ? `${preview.report.name} · ${preview.report.template_digest.slice(0, 12)}`
                          : '未引用评估报告',
                      },
                      {
                        key: 'signature',
                        label: '评估归档 / CA',
                        children: preview.report
                          ? `已归档 / ${preview.report.ca_verified ? 'CA已验证' : 'CA未验证或未接通'}`
                          : '不适用',
                      },
                      {
                        key: 'assessment',
                        label: '评估结论 / 原因',
                        children: preview.content.assessment || preview.content.reason,
                      },
                      {
                        key: 'plan',
                        label: '后续建议 / 复评条件',
                        children: preview.content.plan || preview.content.reassessment,
                      },
                      {
                        key: 'receiver',
                        label: '接收科室与人员',
                        children: `${preview.referral.source_department} / ${preview.referral.feedback_recipient_name || preview.referral.requester_name}`,
                      },
                    ]}
                  />
                </Card>
                <RequiredConfirm label="已核对引用报告版本、反馈内容及实际接收人" />
                <Button onClick={() => setPreview(undefined)}>返回草稿</Button>
                <Alert className="patient-section-gap" showIcon title={preview.notice} />
              </>
            ))}
          {pane === 'history' && current && (
            <>
              <Timeline
                className="patient-section-gap"
                items={current.history.map((r: Row) => ({
                  content: (
                    <>
                      <Typography.Text strong>{text(r.action)}</Typography.Text>
                      <div>
                        {stamp(r.event_time)} · {r.actor_name}
                      </div>
                      <Typography.Paragraph>
                        {r.reason || r.snapshot.application?.clinical_question}
                      </Typography.Paragraph>
                    </>
                  ),
                }))}
              />
              <Card title="正式反馈与独立回执">
                <Descriptions
                  column={1}
                  items={[
                    { key: 'saved', label: '正式反馈', children: current.delivery },
                    {
                      key: 'read',
                      label: '接收人已读',
                      children: current.read_receipts.length
                        ? current.read_receipts
                            .map((r: Row) => `${r.actor_name} · ${stamp(r.creation)}`)
                            .join('；')
                        : '尚未取得本人阅读确认',
                    },
                    { key: 'external', label: '外部通知', children: '未取得HIS或外部渠道送达回执' },
                  ]}
                />
                {current.status === 'Feedback' &&
                  [current.requester, current.feedback_recipient].includes(initialState?.user) && (
                    <Button type="primary" onClick={acknowledge} disabled={c.writing || !!c.pending}>
                      确认本人已阅反馈
                    </Button>
                  )}
              </Card>
              {current.feedback && (
                <Card title="已保存接诊结果" className="patient-section-gap">
                  <Descriptions
                    column={1}
                    items={[
                      { key: 'outcome', label: '结果', children: text(current.feedback.outcome) },
                      {
                        key: 'assessment',
                        label: '结论 / 原因',
                        children: current.feedback.assessment || current.feedback.reason,
                      },
                      {
                        key: 'plan',
                        label: '建议 / 复评条件',
                        children: current.feedback.plan || current.feedback.reassessment,
                      },
                    ]}
                  />
                </Card>
              )}
            </>
          )}
          {pane === 'drafts' && (
            <Loading busy={drafts.busy} error={drafts.error}>
              <CompactTable
                rows={drafts.data}
                columns={[
                  { title: '患者', dataIndex: 'patient_name' },
                  { title: '来源就诊', dataIndex: 'encounter' },
                  { title: '保存时间', render: (_: any, r: Row) => stamp(r.saved_at) },
                  {
                    title: '操作',
                    render: (_: any, r: Row) => (
                      <Button
                        type="link"
                        onClick={() => {
                          setDraftId(r.name);
                          setDraftSourceVersion(r.values.expected_modified);
                          if (r.values.referral_name) setSelection({ name: r.values.referral_name });
                          setPatient(r.patient);
                          setEncounter(r.encounter);
                          setPane(r.values.referral_name ? 'resubmit' : 'new');
                          form.resetFields();
                          const values = r.values;
                          form.setFieldsValue({
                            ...values.content,
                            recipient: values.recipient,
                            target_department: values.target_department,
                            expected_at: values.content?.expected_at
                              ? dayjs(values.content.expected_at)
                              : undefined,
                          });
                        }}
                      >
                        继续填写
                      </Button>
                    ),
                  },
                ]}
              />
            </Loading>
          )}
        </Form>
      </ClinicalDrawer>
    </div>
  );
}

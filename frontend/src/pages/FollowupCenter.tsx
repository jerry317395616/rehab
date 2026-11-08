import {
  type ActionType,
  DrawerForm,
  ModalForm,
  PageContainer,
  type ProColumns,
  ProDescriptions,
  ProFormCheckbox,
  ProFormDatePicker,
  ProFormDateTimePicker,
  ProFormDependency,
  type ProFormInstance,
  ProFormRadio,
  ProFormSelect,
  ProFormText,
  ProFormTextArea,
  ProLayout,
  ProTable,
} from '@ant-design/pro-components';
import { history, useLocation, useModel } from '@umijs/max';
import { Alert, App, Button, Drawer, Result, Skeleton, Space, Tabs, Tag, Typography } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { navigation, navigationHref } from '../components/navigation';
import { useFollowupCommands } from '../followup/commands';
import { answerText, QuestionAnswer, questionKinds } from '../followup/QuestionFields';
import { FollowupRules, rulesForAPI, rulesForForm } from '../followup/Rules';
import { api } from '../services/api';
import type { Bootstrap, Row } from '../services/types';

const PLAN = 'Rehab Followup Plan',
  TASK = 'Rehab Followup Task';
const RECORD = 'Rehab Followup Record',
  TEMPLATE = 'Rehab Followup Template';
const required = [{ required: true, message: '请填写或选择' }];
const confirmed = [
  {
    validator: (_: unknown, value: boolean) =>
      value ? Promise.resolve() : Promise.reject(new Error('请明确核对并确认')),
  },
];
const labels: Record<string, string> = {
  Draft: '草稿',
  Active: '进行中',
  Closed: '已总结闭环',
  Terminated: '已终止',
  Pending: '待执行',
  Completed: '已成功随访',
  'Not Completed': '未完成',
  Cancelled: '已取消',
  Superseded: '旧版节点',
  Submitted: '已归档',
  Discarded: '已弃用',
  Published: '已发布',
  Retired: '已停用',
  Telephone: '电话',
  InPerson: '当面 / 上门',
  Video: '视频',
  Other: '其他',
  NoAnswer: '无人接听',
  Declined: '拒绝本次随访',
  Unable: '无法完成',
  Patient: '患者本人',
  Guardian: '监护人',
  NotReached: '未联系到',
  Yes: '需要',
  No: '不需要',
  NotAssessed: '未评估',
  'Rehab Physician': '康复医师',
  'Rehab Therapist': '康复治疗师',
  'Rehab Nurse': '康复护士',
  PlanCreated: '创建计划',
  PlanDraftSaved: '保存计划草稿',
  PlanActivated: '临床确认启用',
  PlanRevised: '修订计划',
  PlanClosed: '总结闭环',
  PlanTerminated: '终止计划',
  ContactWithdrawn: '停止联系',
  TaskDeferred: '节点延期',
  TaskReassigned: '节点转派',
  TaskNotCompleted: '登记未完成',
  TaskReopened: '安排补访',
  TaskCompleted: '节点完成',
  TaskCancelled: '节点取消',
  TaskSuperseded: '替代旧版节点',
  RecordDraftCreated: '新增记录草稿',
  RecordDraftSaved: '保存记录草稿',
  RecordArchived: '归档记录',
  RecordDiscarded: '弃用草稿',
  DraftUpdated: '保存计划草稿',
  RecordDraftDiscarded: '弃用草稿并保留原因',
  create_plan: '创建计划',
  update_plan: '修改计划',
  activate_plan: '启用计划',
  close_plan: '结束计划',
  change_task: '变更节点',
  save_record: '暂存记录',
  submit_record: '归档记录',
  discard_record: '弃用草稿',
  create_template: '新建模板版本',
  update_template: '修改模板草稿',
  change_template: '发布 / 停用模板',
  create_question: '新建题目版本',
  update_question: '修改题目草稿',
  change_question: '发布 / 停用题目',
  delete_question: '删除未引用题目草稿',
  create_questionnaire: '新建问卷版本',
  update_questionnaire: '修改问卷草稿',
  change_questionnaire: '发布 / 停用问卷',
  delete_questionnaire: '删除未引用问卷草稿',
};
const tag = (value: string) => (
  <Tag
    color={
      ['Completed', 'Submitted', 'Published'].includes(value)
        ? 'success'
        : ['Pending', 'Active'].includes(value)
          ? 'processing'
          : 'default'
    }
  >
    {labels[value] || value}
  </Tag>
);
const fields = (pairs: [string, string][]) => pairs.map(([dataIndex, title]) => ({ dataIndex, title }));
const views: [string, string][] = [
  ['plans', '随访计划'],
  ['admissions', '出院患者'],
  ['tasks', '随访任务'],
  ['records', '随访记录'],
  ['templates', '规则与问题模板'],
  ['commands', '我的操作回执'],
];
const answerValues = (value: Row, questions: Row[], toForm: boolean) => {
  const answers: Row = { ...(value.answers || {}) };
  for (const q of questions)
    if (q.kind === 'YesNo') {
      const v = answers[q.key];
      if (toForm) answers[q.key] = v === true ? 'Yes' : v === false ? 'No' : v;
      else answers[q.key] = v === 'Yes' ? true : v === 'No' ? false : v;
    }
  return answers;
};
const valuesForForm = (value: Row, questions: Row[]) => ({
  ...value,
  answers: answerValues(value, questions, true),
});
const valuesForAPI = (value: Row, questions: Row[]) =>
  Object.fromEntries(
    [
      'performed_at',
      'method',
      'outcome',
      'respondent',
      'relationship',
      'identity_confirmed',
      'answers',
      'summary',
      'needs_action',
      'action_plan',
      'early_reason',
    ].map((k) => [
      k,
      k === 'answers'
        ? answerValues(value, questions, false)
        : (value[k] ?? (['relationship', 'summary', 'action_plan', 'early_reason'].includes(k) ? '' : null)),
    ]),
  );

const call = (method: string, data: Row = {}, write = false) =>
  api<Row>(`followup_workspace_api.${method}`, data, write);

function Workspace() {
  const { initialState, loading, error } = useModel('@@initialState');
  const boot = initialState as Bootstrap | undefined;
  const location = useLocation();
  const { message, modal } = App.useApp();
  const commands = useFollowupCommands();
  const action = useRef<ActionType>(undefined);
  const [options, setOptions] = useState<Row>();
  const [view, setView] = useState(() => {
    const initial = new URLSearchParams(location.search).get('view');
    return views.some(([key]) => key === initial) ? initial || 'plans' : 'plans';
  });
  const [tableError, setTableError] = useState('');
  const [fatal, setFatal] = useState('');
  const [reading, setReading] = useState(false);
  const readingRef = useRef(false);
  const [detail, setDetail] = useState<Row>();
  const [editor, setEditor] = useState<Row>();
  const [dirty, setDirty] = useState(false);
  const [operation, setOperation] = useState<Row>();
  const [preview, setPreview] = useState<Row>();
  const editForm = useRef<ProFormInstance>(undefined);
  const scope = new URLSearchParams(location.search).get('company') || '';
  const allowed =
    boot?.capabilities.desk_pages?.includes('rehab-followups') &&
    (!boot.capabilities.visible_desk_paths ||
      boot.capabilities.visible_desk_paths.includes('/desk/rehab-followups'));

  const fail = (e: unknown) => message.error(e instanceof Error ? e.message : '操作未完成，请重新核对');
  const person = (user: string, data?: Row) =>
    data?.people?.[user] || options?.people?.[user] || (user === boot?.user ? boot?.full_name : user) || '—';
  const disabled = commands.busy || Boolean(commands.pending) || reading;

  useEffect(() => {
    if (!boot || !allowed) return;
    let active = true;
    call('options')
      .then((value) => {
        if (!active) return;
        setOptions(value);
        if (!value.source_read_allowed) setView('templates');
      })
      .catch((e) => {
        if (active) setFatal(e instanceof Error ? e.message : '随访权限读取失败');
      });
    const revoke = () => {
      setDetail(undefined);
      setEditor(undefined);
      setOperation(undefined);
      setPreview(undefined);
      setOptions(undefined);
      setFatal('当前资料访问范围已变化，请重新核对工作台权限');
    };
    window.addEventListener('rehab-authority-changed', revoke);
    return () => {
      active = false;
      window.removeEventListener('rehab-authority-changed', revoke);
    };
  }, [boot, allowed]);

  async function load(doctype: string, name: string) {
    if (readingRef.current || commands.busy || commands.pending) {
      message.info('请先完成当前办理');
      return;
    }
    if (
      ['Rehab Followup Question', 'Rehab Followup Questionnaire', 'Rehab Followup Bank Event'].includes(
        doctype,
      )
    ) {
      window.location.assign('/rehab/06/05?' + new URLSearchParams({ doctype, record: name }));
      return;
    }
    readingRef.current = true;
    setReading(true);
    try {
      setDetail({ doctype, data: await call('detail', { doctype, name }) });
    } catch (e) {
      setDetail(undefined);
      fail(e);
    } finally {
      readingRef.current = false;
      setReading(false);
    }
  }
  useEffect(() => {
    if (!options || !allowed) return;
    const query = new URLSearchParams(location.search),
      name = query.get('record');
    if (!name) return;
    if (
      ['Rehab Followup Question', 'Rehab Followup Questionnaire', 'Rehab Followup Bank Event'].includes(
        query.get('doctype') || '',
      )
    ) {
      window.location.replace('/rehab/06/05?' + query.toString());
      return;
    }
    let active = true;
    readingRef.current = true;
    setReading(true);
    call('detail', { doctype: query.get('doctype') || PLAN, name })
      .then((data) => {
        if (active) setDetail({ doctype: query.get('doctype') || PLAN, data });
      })
      .catch((error) => {
        if (active) {
          setDetail(undefined);
          setFatal(error instanceof Error ? error.message : '原业务读取失败');
        }
      })
      .finally(() => {
        if (active) {
          readingRef.current = false;
          setReading(false);
        }
      });
    return () => {
      active = false;
      readingRef.current = false;
    };
  }, [options, location.search, allowed]);

  async function edit(kind: 'plan' | 'template' | 'record', original?: Row, admission?: Row, copy = false) {
    if (disabled) return;
    setReading(true);
    readingRef.current = true;
    try {
      setPreview(undefined);
      if (kind === 'record') {
        const task = original?.task
          ? original
          : await call('detail', { doctype: TASK, name: original?.record.followup_task });
        if (!task.capabilities.can_record) throw new Error('当前账号不是该待执行任务的有效随访人');
        const record = original?.record ? original : task.draft;
        if (record && (record.record.recorded_by !== options?.actor || record.record.status !== 'Draft'))
          throw new Error('只能修改本人未归档的记录草稿');
        setEditor({
          kind,
          task,
          original: record,
          openKey: crypto.randomUUID(),
          initialValues: { values: valuesForForm(record?.values || {}, task.snapshot.questions) },
        });
      } else {
        const row = original?.[kind];
        const extra =
          kind === 'plan'
            ? await call('options', { inpatient_record: row?.inpatient_record || admission?.name })
            : options || {};
        if (
          kind === 'plan' &&
          original?.policy?.template?.name &&
          !extra.templates.some((t: Row) => t.name === original.policy.template.name)
        ) {
          const retained = await call('detail', { doctype: TEMPLATE, name: original.policy.template.name });
          extra.templates.push({ ...retained.template, title: retained.template.title + '（原使用版本）' });
        }
        const rules = kind === 'plan' ? original?.policy?.rules : original?.rules;
        const initialValues = {
          ...row,
          company: row?.company || admission?.company || scope || undefined,
          title: row?.title,
          reference: original?.policy?.reference || row?.reference,
          assignment: row?.assigned_to ? `${row.assigned_to}\t${row.assigned_role}` : undefined,
          template: original?.policy?.template?.name,
          rules: rulesForForm(rules),
        };
        setEditor({
          kind,
          original,
          admission,
          options: extra,
          copy,
          initialValues,
          openKey: crypto.randomUUID(),
        });
      }
      setDirty(false);
    } catch (e) {
      fail(e);
    } finally {
      setReading(false);
      readingRef.current = false;
    }
  }
  const closeEditor = () => {
    if (commands.busy || commands.pending) {
      message.warning('请先核对原请求回执');
      return;
    }
    if (dirty)
      modal.confirm({
        title: '放弃未保存的修改？',
        content: '已经入库的业务与历史会保留。',
        onOk: () => {
          setEditor(undefined);
          setDirty(false);
        },
      });
    else setEditor(undefined);
  };
  async function op(title: string, method: string, data: Row, source?: Row) {
    if (disabled) return;
    let extra: Row | undefined;
    if (method === 'change_task' && ['reassign', 'reopen'].includes(data.action)) {
      setReading(true);
      try {
        extra = await call('options', { inpatient_record: source?.inpatient_record });
      } catch (e) {
        fail(e);
        return;
      } finally {
        setReading(false);
      }
    }
    setOperation({ title, method, data, options: extra, source });
  }
  const reload = () => action.current?.reload();
  const changeView = (next: string) => {
    if (disabled) return;
    setView(next);
    setTableError('');
  };
  const rowColumns: ProColumns<Row>[] = [
    {
      title: '检索',
      dataIndex: 'search',
      hideInTable: true,
      fieldProps: { placeholder: view === 'commands' ? '原请求号' : '患者 / 住院号 / 计划或任务号 / 名称' },
    },
    {
      title: '机构',
      dataIndex: 'company',
      valueType: 'select',
      initialValue: scope || undefined,
      valueEnum: Object.fromEntries((options?.companies || []).map((c: Row) => [c.name, { text: c.name }])),
    },
  ];
  if (view === 'admissions')
    rowColumns.push(
      { title: '患者', dataIndex: 'patient_name', search: false },
      { title: '患者号', dataIndex: 'patient', search: false },
      { title: '原生住院编号', dataIndex: 'name', search: false },
      { title: '科室', dataIndex: 'medical_department', search: false },
      { title: '入院时间', dataIndex: 'admitted_datetime', valueType: 'dateTime', search: false },
      { title: '出院时间', dataIndex: 'discharge_datetime', valueType: 'dateTime', search: false },
      { title: '入院日期', dataIndex: 'admitted', valueType: 'dateRange', hideInTable: true },
      { title: '出院日期', dataIndex: 'discharged', valueType: 'dateRange', hideInTable: true },
    );
  else if (view === 'commands')
    rowColumns.push(
      { title: '原请求号', dataIndex: 'request_id', search: false, copyable: true },
      { title: '操作', dataIndex: 'action', search: false, render: (_, r) => labels[r.action] || r.action },
      { title: '原业务号', dataIndex: 'target_name', search: false, copyable: true },
      { title: '办理时间', dataIndex: 'creation', valueType: 'dateTime', search: false },
    );
  else {
    const statuses =
      view === 'plans'
        ? ['Draft', 'Active', 'Closed', 'Terminated']
        : view === 'templates'
          ? ['Draft', 'Published', 'Retired']
          : view === 'tasks'
            ? ['Pending', 'Completed', 'Not Completed', 'Cancelled', 'Superseded']
            : ['Draft', 'Submitted', 'Discarded'];
    rowColumns.push({
      title: '状态',
      dataIndex: 'status',
      valueType: 'select',
      valueEnum: Object.fromEntries(statuses.map((s) => [s, { text: labels[s] }])),
      render: (_, r) => tag(r.status),
    });
    if (['plans', 'templates'].includes(view))
      rowColumns.push(
        { title: '名称', dataIndex: 'title', search: false },
        { title: '随访类型', dataIndex: 'followup_type', search: view === 'plans' },
      );
    if (view !== 'templates') rowColumns.push({ title: '患者', dataIndex: 'patient_name', search: false });
    if (view === 'plans')
      rowColumns.push(
        { title: '原生住院编号', dataIndex: 'inpatient_record', search: false },
        { title: '起始日', dataIndex: 'starts_on', valueType: 'date', search: false },
        {
          title: '执行人',
          dataIndex: 'assigned_to',
          search: false,
          render: (_, r) => person(r.assigned_to, r),
        },
        {
          title: '当前节点进度',
          dataIndex: 'progress',
          search: false,
          render: (_, r) =>
            `${r.progress.Completed} 已成功 / ${r.progress.Pending} 待执行 / ${r.progress['Not Completed']} 未完成 / ${r.progress.Cancelled} 取消`,
        },
      );
    if (view === 'templates') rowColumns.push({ title: '版本', dataIndex: 'version', search: false });
    if (view === 'tasks')
      rowColumns.push(
        { title: '节点', dataIndex: 'node_label', search: false },
        { title: '应访日期', dataIndex: 'due_on', valueType: 'date', search: false },
        {
          title: '执行人',
          dataIndex: 'assigned_to',
          search: false,
          render: (_, r) => person(r.assigned_to, r),
        },
        { title: '原日期', dataIndex: 'original_due_on', valueType: 'date', search: false },
      );
    if (view === 'records')
      rowColumns.push(
        { title: '实际联系时间', dataIndex: 'performed_at', valueType: 'dateTime', search: false },
        {
          title: '联系结果',
          dataIndex: 'outcome',
          search: false,
          render: (_, r) => labels[r.outcome] || '未填写',
        },
        {
          title: '记录人',
          dataIndex: 'recorded_by',
          search: false,
          render: (_, r) => person(r.recorded_by, r),
        },
      );
    rowColumns.push({ title: '业务号', dataIndex: 'name', search: false, ellipsis: true, copyable: true });
  }
  rowColumns.push({
    title: '操作',
    valueType: 'option',
    render: (_, row) =>
      view === 'admissions'
        ? [
            <Button
              key="new"
              type="link"
              disabled={disabled || !options?.can_plan}
              onClick={() => edit('plan', undefined, row)}
            >
              新建随访计划
            </Button>,
            <Button
              key="source"
              type="link"
              disabled={disabled}
              onClick={() =>
                window.location.assign(`/desk/rehab-followups/references/${encodeURIComponent(row.name)}`)
              }
            >
              医院就诊号核对
            </Button>,
          ]
        : [
            <Button
              key="detail"
              type="link"
              disabled={disabled}
              onClick={() =>
                load(
                  view === 'commands'
                    ? row.target_doctype
                    : view === 'plans'
                      ? PLAN
                      : view === 'templates'
                        ? TEMPLATE
                        : view === 'tasks'
                          ? TASK
                          : RECORD,
                  view === 'commands' ? row.target_name : row.name,
                )
              }
            >
              查看与办理
            </Button>,
          ],
  });

  const current = detail?.data;
  const doc =
    current?.[
      ({ [PLAN]: 'plan', [TASK]: 'task', [RECORD]: 'record', [TEMPLATE]: 'template' } as Row)[detail?.doctype]
    ];
  const assignmentOptions = (value?: Row) =>
    (value?.assignees || []).map((u: Row) => ({
      label: `${u.full_name} · ${labels[u.role] || u.role}`,
      value: `${u.name}\t${u.role}`,
    }));
  const pendingFeedback = commands.pending && (
    <Alert
      type="warning"
      showIcon
      title="原操作回执待确认"
      description={
        <Space wrap>
          <Typography.Text copyable>{commands.pending.request_id}</Typography.Text>
          <Button disabled={commands.busy} loading={commands.busy} onClick={commands.recover}>
            查询原请求
          </Button>
          {commands.retryAllowed && (
            <Button disabled={commands.busy} loading={commands.busy} onClick={commands.retry}>
              重试原请求
            </Button>
          )}
        </Space>
      }
    />
  );
  const historyColumns = (kind: string): ProColumns<Row>[] => [
    ...fields(
      kind === 'events'
        ? [
            ['event_time', '时间'],
            ['action', '操作'],
            ['actor', '办理人'],
            ['reason', '依据'],
          ]
        : kind === 'revisions'
          ? [
              ['revision', '版本'],
              ['changed_at', '时间'],
              ['changed_by', '修订人'],
              ['reason', '依据'],
            ]
          : kind === 'tasks'
            ? [
                ['node_label', '节点'],
                ['due_on', '日期'],
                ['assigned_to', '执行人'],
                ['status', '状态'],
              ]
            : [
                ['performed_at', '联系时间'],
                ['outcome', '结果'],
                ['recorded_by', '记录人'],
                ['status', '状态'],
              ],
    ).map((c) => ({
      ...c,
      search: false,
      render: (_: unknown, r: Row) =>
        PEOPLE_FIELD(c.dataIndex)
          ? person(r[c.dataIndex], r)
          : ['status', 'outcome', 'action'].includes(c.dataIndex)
            ? labels[r[c.dataIndex]] || r[c.dataIndex]
            : r[c.dataIndex] || '—',
    })),
    {
      title: '详情',
      valueType: 'option',
      render: (_, r) =>
        kind === 'events' || kind === 'revisions' ? (
          <Button
            type="link"
            onClick={() =>
              setPreview({
                title: kind === 'events' ? '原办理前后状态' : '原规则版本',
                people: r.people,
                raw:
                  kind === 'events'
                    ? { before: JSON.parse(r.before_snapshot), after: JSON.parse(r.after_snapshot) }
                    : JSON.parse(r.policy_json),
              })
            }
          >
            查看原版本
          </Button>
        ) : (
          <Button
            type="link"
            disabled={disabled}
            onClick={() => load(kind === 'tasks' ? TASK : RECORD, r.name)}
          >
            查看与办理
          </Button>
        ),
    },
  ];
  if (!boot)
    return error && !loading ? (
      <Result
        status="error"
        title="工作台加载失败"
        extra={<Button onClick={() => window.location.reload()}>重新加载</Button>}
      />
    ) : (
      <Skeleton active />
    );
  return (
    <ProLayout
      title="康复诊疗平台"
      logo="/assets/rehab/images/rehab.svg"
      layout="mix"
      route={{ routes: navigation(boot) }}
      location={{ pathname: '/06/01' }}
      avatarProps={{ title: boot.full_name }}
      menuItemRender={(item, dom) => (
        <a
          href={navigationHref(item.path || '/')}
          onClick={(event) => {
            event.preventDefault();
            if (commands.busy || commands.pending || editor) {
              message.warning('请先完成当前表单及原请求核对');
              return;
            }
            const path = navigationHref(item.path || '/');
            if (path.startsWith('/desk/')) window.location.assign(path);
            else history.push(path.replace(/^\/rehab/, ''));
          }}
        >
          {dom}
        </a>
      )}
    >
      <PageContainer title="随访管理" breadcrumb={{ items: [{ title: '患者服务' }, { title: '随访管理' }] }}>
        {!allowed || fatal ? (
          <Result
            status="403"
            title={fatal || '当前岗位没有此菜单权限'}
            extra={
              <Space>
                <Button onClick={() => window.location.reload()}>重新核对权限</Button>
                <Button onClick={() => window.location.assign('/rehab/06/01')}>返回列表重新选择范围</Button>
              </Space>
            }
          />
        ) : !options ? (
          <Skeleton active />
        ) : (
          <>
            {pendingFeedback}
            {tableError && <Alert type="error" showIcon title="本次查询未完成" description={tableError} />}
            <ProTable<Row>
              key={view}
              actionRef={action}
              rowKey={view === 'commands' ? 'request_id' : 'name'}
              columns={rowColumns}
              pagination={tableError ? false : { defaultPageSize: 30, showSizeChanger: false }}
              scroll={{ x: 'max-content' }}
              toolbar={{
                menu: {
                  type: 'tab',
                  activeKey: view,
                  items: views
                    .filter(([key]) => options.source_read_allowed || ['templates', 'commands'].includes(key))
                    .map(([key, label]) => ({ key, label })),
                  onChange: (key) => changeView(String(key || 'plans')),
                },
              }}
              toolBarRender={() =>
                view === 'templates' && options.can_plan
                  ? [
                      <Button key="new" type="primary" disabled={disabled} onClick={() => edit('template')}>
                        新建模板
                      </Button>,
                    ]
                  : view === 'plans' && options.can_plan
                    ? [
                        <Button
                          key="new"
                          type="primary"
                          disabled={disabled}
                          onClick={() => changeView('admissions')}
                        >
                          选择出院患者建计划
                        </Button>,
                      ]
                    : []
              }
              request={async (params) => {
                try {
                  const values: Row = {};
                  for (const k of ['search', 'company', 'status', 'followup_type'])
                    if (params[k]) values[k] = params[k];
                  for (const k of ['admitted', 'discharged'])
                    if (params[k]) {
                      values[`${k}_from`] = params[k][0];
                      values[`${k}_to`] = params[k][1];
                    }
                  const response = await call('queue', { view, values, page: params.current || 1 });
                  const rows = response.rows || response.plans || response.admissions || [];
                  setTableError('');
                  return {
                    data: rows.map((r: Row) => ({ ...r, people: response.people })),
                    total: response.total,
                    success: true,
                  };
                } catch (e) {
                  setTableError(e instanceof Error ? e.message : '请重新查询');
                  return { data: [], success: false };
                }
              }}
            />
          </>
        )}
        <Drawer
          title="随访业务详情"
          width={1120}
          open={Boolean(detail)}
          destroyOnHidden
          onClose={() => {
            if (commands.busy || commands.pending) message.warning('请先核对原请求');
            else setDetail(undefined);
          }}
          extra={
            <Button
              loading={reading}
              disabled={Boolean(commands.pending) || commands.busy}
              onClick={() => load(detail?.doctype, doc?.name)}
            >
              刷新原业务
            </Button>
          }
        >
          {pendingFeedback}
          {doc && (
            <>
              {current.source_valid === false && (
                <Alert type="warning" title="原生出院资料需要核对" description={current.source_error} />
              )}
              <ProDescriptions
                column={2}
                dataSource={{ ...doc, current_patient_name: current.current_patient_name }}
                columns={[
                  ...fields([
                    ['name', '业务号'],
                    ['title', '名称'],
                    ['patient_name', '原计划患者姓名'],
                    ['current_patient_name', '当前可读取患者姓名 / 标识'],
                    ['patient', '患者号'],
                    ['inpatient_record', '原生住院编号'],
                    ['followup_plan', '随访计划'],
                    ['followup_task', '随访任务'],
                    ['company', '机构'],
                    ['department', '科室'],
                    ['admitted_at', '入院时间'],
                    ['discharged_at', '出院时间'],
                    ['starts_on', '起始日'],
                    ['node_label', '节点'],
                    ['original_due_on', '原应访日期'],
                    ['due_on', '当前应访日期'],
                    ['followup_type', '随访类型'],
                    ['revision', '规则版本'],
                    ['version', '模板版本'],
                  ]).filter((c) =>
                    c.dataIndex === 'current_patient_name'
                      ? Boolean(current.current_patient_name)
                      : doc[c.dataIndex] !== undefined,
                  ),
                  { title: '状态', dataIndex: 'status', render: () => tag(doc.status) },
                  ...['assigned_to', 'created_by', 'recorded_by', 'reviewed_by', 'activated_by', 'closed_by']
                    .filter((k) => doc[k])
                    .map((k) => ({
                      title: (
                        {
                          assigned_to: '执行人',
                          created_by: '制定人',
                          recorded_by: '记录人',
                          reviewed_by: '审核人',
                          activated_by: '确认人',
                          closed_by: '结束人',
                        } as Row
                      )[k],
                      dataIndex: k,
                      render: () => person(doc[k], current),
                    })),
                  ...fields([
                    ['contact_basis', '联系依据'],
                    ['activation_note', '启用依据'],
                    ['close_reason', '闭环 / 终止原因'],
                    ['reference', '来源依据'],
                    ['review_note', '审核依据'],
                    ['retirement_reason', '停用原因'],
                  ]).filter((c) => doc[c.dataIndex]),
                ]}
              />
              <Space wrap>
                {detail?.doctype === PLAN && ['Draft', 'Active'].includes(doc.status) && (
                  <>
                    {current.capabilities.can_manage && current.source_valid && (
                      <Button disabled={disabled} onClick={() => edit('plan', current)}>
                        {doc.status === 'Draft' ? '编辑草稿' : '修订计划'}
                      </Button>
                    )}
                    {doc.status === 'Draft' && current.capabilities.can_confirm && current.source_valid && (
                      <Button
                        type="primary"
                        disabled={disabled}
                        onClick={() =>
                          op('临床确认并启用', 'activate_plan', {
                            name: doc.name,
                            expected_modified: doc.modified,
                          })
                        }
                      >
                        临床确认并启用
                      </Button>
                    )}
                    {doc.status === 'Active' && current.capabilities.can_confirm && current.source_valid && (
                      <Button
                        disabled={disabled}
                        onClick={() =>
                          op('随访总结闭环', 'close_plan', {
                            name: doc.name,
                            expected_modified: doc.modified,
                            action: 'close',
                          })
                        }
                      >
                        总结闭环
                      </Button>
                    )}
                    {current.capabilities.can_manage && (
                      <Button
                        danger
                        disabled={disabled}
                        onClick={() =>
                          op(doc.status === 'Draft' ? '作废计划草稿' : '终止当前计划', 'close_plan', {
                            name: doc.name,
                            expected_modified: doc.modified,
                            action: 'terminate',
                          })
                        }
                      >
                        {doc.status === 'Draft' ? '作废草稿' : '终止计划'}
                      </Button>
                    )}
                    {current.capabilities.can_stop_contact && (
                      <Button
                        danger
                        disabled={disabled}
                        onClick={() =>
                          op('停止当前计划联系', 'close_plan', {
                            name: doc.name,
                            expected_modified: doc.modified,
                            action: 'withdraw',
                          })
                        }
                      >
                        停止本计划联系
                      </Button>
                    )}
                  </>
                )}
                {detail?.doctype === TASK && (
                  <>
                    {current.capabilities.can_record && (
                      <Button type="primary" disabled={disabled} onClick={() => edit('record', current)}>
                        {current.draft ? '继续填写草稿' : '填写随访记录'}
                      </Button>
                    )}
                    {doc.status === 'Pending' &&
                      current.source_valid &&
                      (current.capabilities.can_manage || doc.assigned_to === options?.actor) && (
                        <>
                          <Button
                            disabled={disabled}
                            onClick={() =>
                              op(
                                '随访延期',
                                'change_task',
                                { name: doc.name, expected_modified: doc.modified, action: 'reschedule' },
                                current,
                              )
                            }
                          >
                            延期
                          </Button>
                          {current.capabilities.can_manage && (
                            <Button
                              disabled={disabled}
                              onClick={() =>
                                op(
                                  '随访转派',
                                  'change_task',
                                  { name: doc.name, expected_modified: doc.modified, action: 'reassign' },
                                  current,
                                )
                              }
                            >
                              转派
                            </Button>
                          )}
                          <Button
                            disabled={disabled}
                            onClick={() =>
                              op(
                                '登记节点未完成',
                                'change_task',
                                { name: doc.name, expected_modified: doc.modified, action: 'close' },
                                current,
                              )
                            }
                          >
                            登记未完成
                          </Button>
                        </>
                      )}
                    {doc.status === 'Not Completed' &&
                      current.capabilities.can_manage &&
                      current.source_valid && (
                        <Button
                          disabled={disabled}
                          onClick={() =>
                            op(
                              '重新安排补访',
                              'change_task',
                              { name: doc.name, expected_modified: doc.modified, action: 'reopen' },
                              current,
                            )
                          }
                        >
                          安排补访
                        </Button>
                      )}
                  </>
                )}
                {detail?.doctype === RECORD &&
                  doc.status === 'Draft' &&
                  doc.recorded_by === options?.actor && (
                    <>
                      <Button disabled={disabled} onClick={() => edit('record', current)}>
                        编辑草稿
                      </Button>
                      <Button
                        danger
                        disabled={disabled}
                        onClick={() =>
                          op('弃用未归档草稿', 'discard_record', {
                            name: doc.name,
                            expected_modified: doc.modified,
                          })
                        }
                      >
                        弃用草稿
                      </Button>
                    </>
                  )}
                {detail?.doctype === TEMPLATE && (
                  <>
                    {current.can_edit && (
                      <Button disabled={disabled} onClick={() => edit('template', current)}>
                        编辑模板草稿
                      </Button>
                    )}
                    {options?.can_plan && (
                      <Button disabled={disabled} onClick={() => edit('template', current, undefined, true)}>
                        复制新版本
                      </Button>
                    )}
                    {current.can_publish && (
                      <Button
                        type="primary"
                        disabled={disabled}
                        onClick={() =>
                          op('审核发布模板', 'change_template', {
                            name: doc.name,
                            expected_modified: doc.modified,
                            action: 'publish',
                          })
                        }
                      >
                        审核发布
                      </Button>
                    )}
                    {current.can_change && (
                      <Button
                        danger
                        disabled={disabled}
                        onClick={() =>
                          op('停用模板', 'change_template', {
                            name: doc.name,
                            expected_modified: doc.modified,
                            action: 'retire',
                          })
                        }
                      >
                        停用模板
                      </Button>
                    )}
                  </>
                )}
              </Space>
              {detail?.doctype === PLAN && (
                <Tabs
                  items={[
                    {
                      key: 'tasks',
                      label: '现行节点',
                      children: (
                        <ProTable<Row>
                          rowKey="name"
                          search={false}
                          options={false}
                          dataSource={current.tasks.map((r: Row) => ({ ...r, people: current.people }))}
                          columns={historyColumns('tasks')}
                          pagination={{ defaultPageSize: 20 }}
                        />
                      ),
                    },
                    {
                      key: 'rules',
                      label: '本版规则与问题',
                      children: (
                        <RuleDetails value={current.policy.rules} reference={current.policy.reference} />
                      ),
                    },
                    ...(
                      [
                        ['events', '办理历史'],
                        ['records', '全部记录'],
                        ['revisions', '历次规则'],
                        ['tasks', '全部节点'],
                      ] as [string, string][]
                    ).map(([kind, label]) => ({
                      key: 'history-' + kind,
                      label,
                      children: (
                        <ProTable<Row>
                          key={doc.name + doc.modified + kind}
                          rowKey="name"
                          search={false}
                          options={false}
                          columns={historyColumns(kind)}
                          pagination={{ defaultPageSize: 30, showSizeChanger: false }}
                          request={async (p) => {
                            const r = await call('history', { name: doc.name, kind, page: p.current || 1 });
                            return {
                              data: r.rows.map((row: Row) => ({ ...row, people: r.people })),
                              total: r.total,
                              success: true,
                            };
                          }}
                        />
                      ),
                    })),
                  ]}
                />
              )}
              {detail?.doctype === TEMPLATE && (
                <RuleDetails value={current.rules} reference={doc.reference} />
              )}
              {detail?.doctype === TASK && (
                <>
                  <ProDescriptions
                    dataSource={current.contact}
                    columns={fields([
                      ['mobile', '当前获准读取的手机'],
                      ['phone', '电话'],
                      ['email', '邮箱'],
                    ])}
                  />
                  <ProTable<Row>
                    headerTitle="本节点联系记录"
                    search={false}
                    options={false}
                    rowKey="name"
                    dataSource={current.history.map((r: Row) => ({ ...r, people: current.people }))}
                    columns={historyColumns('records')}
                    pagination={false}
                  />
                  {current.history_has_more && (
                    <Alert type="info" title="更多记录请到随访记录清单，使用本任务号检索。" />
                  )}
                </>
              )}
              {detail?.doctype === RECORD && (
                <>
                  <Alert type="info" title="人工登记的联系记录，未连接医院 CA 验签" />
                  <ProDescriptions
                    dataSource={current.values}
                    columns={fields([
                      ['performed_at', '实际联系时间'],
                      ['method', '方式'],
                      ['outcome', '联系结果'],
                      ['respondent', '联系对象'],
                      ['relationship', '与患者关系'],
                      ['summary', '结论 / 未完成原因'],
                      ['needs_action', '后续处置'],
                      ['action_plan', '处置安排'],
                      ['early_reason', '提前联系原因'],
                    ]).map((c) => ({
                      ...c,
                      render: () => labels[current.values[c.dataIndex]] || current.values[c.dataIndex] || '—',
                    }))}
                  />
                  <ProTable<Row>
                    headerTitle="本次随访回答"
                    rowKey="key"
                    dataSource={current.snapshot.questions}
                    search={false}
                    options={false}
                    pagination={false}
                    tableLayout="fixed"
                    columns={[
                      { title: '序号', valueType: 'index', width: 60 },
                      { title: '随访问题', dataIndex: 'label', width: 350 },
                      {
                        title: '题型',
                        dataIndex: 'kind',
                        width: 100,
                        render: (_, q) => (questionKinds as Row)[q.kind],
                      },
                      { title: '回答', render: (_, q) => answerText(q, current.values.answers[q.key]) },
                    ]}
                  />
                </>
              )}
            </>
          )}
        </Drawer>
        <DrawerForm<Row>
          key={editor?.openKey || 'closed'}
          name="followupEditor"
          title={
            editor?.kind === 'record'
              ? '随访记录填写'
              : editor?.kind === 'plan'
                ? '随访计划配置'
                : '随访模板配置'
          }
          formRef={editForm}
          initialValues={editor?.initialValues}
          open={Boolean(editor)}
          width={1000}
          onOpenChange={(open) => {
            if (!open) closeEditor();
          }}
          onValuesChange={() => setDirty(true)}
          disabled={commands.busy || Boolean(commands.pending)}
          drawerProps={{ destroyOnHidden: true, maskClosable: false }}
          submitter={{
            searchConfig: { submitText: editor?.kind === 'record' ? '暂存记录草稿' : '保存草稿 / 修订' },
            submitButtonProps: { loading: commands.busy, disabled: Boolean(commands.pending) },
            resetButtonProps: { disabled: commands.busy || Boolean(commands.pending) },
          }}
          onFinish={async (values) => {
            if (!editor) return false;
            let method: string, payload: Row;
            if (editor.kind === 'record') {
              method = 'save_record';
              payload = {
                followup_task: editor.task.task.name,
                values: valuesForAPI(values.values || {}, editor.task.snapshot.questions),
                ...(editor.original
                  ? { name: editor.original.record.name, expected_modified: editor.original.record.modified }
                  : {}),
              };
            } else {
              const original = editor.original?.[editor.kind];
              payload = {
                title: values.title,
                rules: rulesForAPI(values.rules),
                reference: values.reference,
              };
              if (editor.kind === 'plan') {
                const [assigned_to, assigned_role] = String(values.assignment || '').split('\t');
                Object.assign(payload, {
                  starts_on: values.starts_on,
                  assigned_to,
                  assigned_role,
                  contact_basis: values.contact_basis || '',
                  template: values.template || null,
                });
                if (original) {
                  method = 'update_plan';
                  Object.assign(payload, {
                    name: original.name,
                    expected_modified: original.modified,
                    reason: values.reason || '',
                  });
                } else {
                  method = 'create_plan';
                  Object.assign(payload, {
                    inpatient_record: editor.admission.name,
                    followup_type: values.followup_type,
                  });
                }
              } else {
                Object.assign(payload, { followup_type: values.followup_type });
                if (original && !editor.copy) {
                  method = 'update_template';
                  Object.assign(payload, { name: original.name, expected_modified: original.modified });
                } else {
                  method = 'create_template';
                  Object.assign(payload, {
                    company: values.company,
                    ...(editor.copy ? { copy_from: original.name } : {}),
                  });
                }
              }
            }
            await commands.execute(method, payload, async (saved) => {
              setDirty(false);
              reload();
              if (editor.kind === 'record') {
                setEditor({ ...editor, original: saved });
                editForm.current?.setFieldsValue({
                  values: valuesForForm(saved.values, editor.task.snapshot.questions),
                });
                setDetail({
                  doctype: TASK,
                  data: await call('detail', { doctype: TASK, name: editor.task.task.name }),
                });
              } else {
                setEditor(undefined);
                setDetail({ doctype: editor.kind === 'plan' ? PLAN : TEMPLATE, data: saved });
              }
            });
            return false;
          }}
        >
          {pendingFeedback}
          {editor?.kind === 'record' ? (
            <>
              <Alert
                type="info"
                title={`按实际联系填写 · 站点时区 ${options?.timezone}`}
                description="暂存不等同归档；无人接听不会被计为成功随访。"
              />
              <ProFormDateTimePicker name={['values', 'performed_at']} label="实际联系时间" />
              <ProFormSelect
                name={['values', 'method']}
                label="联系方法"
                valueEnum={{ Telephone: '电话', InPerson: '当面 / 上门', Video: '视频', Other: '其他' }}
              />
              <ProFormSelect
                name={['values', 'outcome']}
                label="联系结果"
                valueEnum={{
                  Completed: '已完成联系',
                  NoAnswer: '无人接听',
                  Declined: '拒绝本次随访',
                  Unable: '无法完成',
                }}
              />
              <ProFormSelect
                name={['values', 'respondent']}
                label="实际联系对象"
                valueEnum={{ Patient: '患者本人', Guardian: '监护人', Other: '其他', NotReached: '未联系到' }}
              />
              <ProFormText name={['values', 'relationship']} label="联系对象与患者的关系" />
              <ProFormRadio.Group
                name={['values', 'identity_confirmed']}
                label="已实际核对联系对象身份"
                options={[
                  { label: '是', value: true },
                  { label: '否', value: false },
                ]}
              />
              <ProFormDependency name={['values']}>
                {({ values }) =>
                  values?.outcome === 'Completed' ? (
                    <>
                      {editor.task.snapshot.questions.map((q: Row) => (
                        <QuestionAnswer key={q.key} question={q} />
                      ))}
                    </>
                  ) : (
                    <Alert
                      type="info"
                      title="未完成联系不登记患者回答"
                      action={
                        <Button
                          onClick={() => {
                            editForm.current?.setFieldValue(['values', 'answers'], {});
                            setDirty(true);
                            message.info('已清空当前表单的回答，暂存后才会入库');
                          }}
                        >
                          清空本次回答
                        </Button>
                      }
                    />
                  )
                }
              </ProFormDependency>
              <ProFormTextArea name={['values', 'summary']} label="随访结论 / 未完成原因" />
              <ProFormSelect
                name={['values', 'needs_action']}
                label="是否需要后续处置"
                valueEnum={{ Yes: '需要', No: '不需要', NotAssessed: '未评估' }}
              />
              <ProFormTextArea name={['values', 'action_plan']} label="后续处置安排" />
              <ProFormTextArea name={['values', 'early_reason']} label="早于应访日期联系的原因" />
              {editor.original && (
                <Space>
                  <Button
                    type="primary"
                    disabled={disabled}
                    onClick={() => {
                      if (dirty) {
                        message.warning('请先暂存本次修改，再核对归档');
                        return;
                      }
                      void op('核对并归档随访记录', 'submit_record', {
                        name: editor.original.record.name,
                        expected_modified: editor.original.record.modified,
                      });
                    }}
                  >
                    核对并归档
                  </Button>
                  <Button
                    danger
                    disabled={disabled}
                    onClick={() =>
                      op('弃用未归档草稿', 'discard_record', {
                        name: editor.original.record.name,
                        expected_modified: editor.original.record.modified,
                      })
                    }
                  >
                    弃用草稿
                  </Button>
                </Space>
              )}
            </>
          ) : (
            <>
              {editor?.kind === 'plan' ? (
                <>
                  <ProDescriptions
                    column={2}
                    dataSource={editor.options.source}
                    columns={fields([
                      ['patient_name', '原计划患者姓名'],
                      ['current_patient_name', '当前可读取患者姓名 / 标识'],
                      ['patient', '患者号'],
                      ['inpatient_record', '原生住院编号'],
                      ['company', '机构'],
                      ['discharged_at', '实际出院时间'],
                    ])}
                  />
                  <ProFormSelect
                    name="template"
                    label="复用已发布模板"
                    options={(editor.options.templates || []).map((t: Row) => ({
                      label: `${t.title} · 第 ${t.version} 版`,
                      value: t.name,
                    }))}
                    fieldProps={{
                      onChange: async (value) => {
                        if (!value) return;
                        try {
                          const r = await call('detail', { doctype: TEMPLATE, name: value });
                          editForm.current?.setFieldValue('rules', rulesForForm(r.rules));
                          editForm.current?.setFieldValue('reference', r.template.reference);
                          if (!editor.original)
                            editForm.current?.setFieldValue('followup_type', r.template.followup_type);
                          setDirty(true);
                          message.info('已复制原模板内容，可在本患者计划内调整');
                        } catch (e) {
                          fail(e);
                        }
                      },
                    }}
                  />
                  <ProFormDatePicker name="starts_on" label="随访起始日" rules={required} />
                  <ProFormSelect
                    name="assignment"
                    label="执行人及岗位"
                    options={assignmentOptions(editor.options)}
                    rules={required}
                  />
                  <ProFormTextArea name="contact_basis" label="允许联系的核对依据" />
                </>
              ) : (
                <ProFormSelect
                  name="company"
                  label="机构"
                  options={(options?.companies || []).map((c: Row) => ({ label: c.name, value: c.name }))}
                  rules={required}
                  disabled={Boolean(editor?.original)}
                />
              )}
              <ProFormText name="title" label="名称" rules={required} />
              <ProFormText
                name="followup_type"
                label="随访类型"
                rules={required}
                disabled={editor?.kind === 'plan' && Boolean(editor.original)}
              />
              <FollowupRules onRulesChange={() => setDirty(true)} />
              <ProFormTextArea name="reference" label="规则及问题内容依据" rules={required} />
              {editor?.kind === 'plan' && editor.original?.plan.status === 'Active' && (
                <ProFormTextArea name="reason" label="本次修订原因" rules={required} />
              )}
              <Button
                disabled={disabled}
                onClick={async () => {
                  try {
                    const v = editForm.current?.getFieldsValue(true) || {};
                    if (!v.starts_on && editor?.kind === 'plan') throw new Error('请选择起始日');
                    const r = await api<Row>(
                      'followup_api.preview_rules',
                      {
                        rules: rulesForAPI(v.rules),
                        starts_on: v.starts_on || options?.server_time?.slice(0, 10),
                      },
                      true,
                    );
                    setPreview({ title: '节点日期预览', nodes: r.nodes });
                  } catch (e) {
                    fail(e);
                  }
                }}
              >
                预览生成的节点日期
              </Button>
            </>
          )}
        </DrawerForm>
        <ModalForm<Row>
          name="followupOperation"
          title={operation?.title}
          open={Boolean(operation)}
          onOpenChange={(open) => {
            if (!open && !commands.busy && !commands.pending) setOperation(undefined);
          }}
          modalProps={{ destroyOnHidden: true, maskClosable: false }}
          disabled={commands.busy || Boolean(commands.pending)}
          submitter={{
            submitButtonProps: { loading: commands.busy, disabled: Boolean(commands.pending) },
            resetButtonProps: { disabled: commands.busy || Boolean(commands.pending) },
          }}
          onFinish={async (values) => {
            if (!operation) return false;
            const payload = { ...operation.data };
            if (operation.method === 'activate_plan')
              Object.assign(payload, {
                confirmation: values.reason,
                contact_confirmed: values.confirmed ? 1 : 0,
              });
            else if (operation.method !== 'submit_record') payload.reason = values.reason;
            if (operation.method === 'change_task') {
              if (['reschedule', 'reopen'].includes(payload.action)) payload.due_on = values.due_on;
              if (['reassign', 'reopen'].includes(payload.action))
                [payload.assigned_to, payload.assigned_role] = String(values.assignment || '').split('\t');
            }
            const accepted = await commands.execute(operation.method, payload, (saved) => {
              const dt = operation.method.includes('template')
                ? TEMPLATE
                : operation.method === 'change_task'
                  ? TASK
                  : operation.method.includes('record')
                    ? RECORD
                    : PLAN;
              setDetail({ doctype: dt, data: saved });
              setOperation(undefined);
              setEditor(undefined);
              setDirty(false);
              reload();
            });
            return accepted;
          }}
        >
          {pendingFeedback}
          {operation?.method !== 'submit_record' && (
            <ProFormTextArea
              name="reason"
              label={operation?.method === 'activate_plan' ? '临床确认依据' : '本次原因 / 总结'}
              rules={required}
            />
          )}
          {operation?.method === 'change_task' &&
            ['reschedule', 'reopen'].includes(operation.data.action) && (
              <ProFormDatePicker name="due_on" label="新的应访日期" rules={required} />
            )}
          {operation?.options && (
            <ProFormSelect
              name="assignment"
              label="新执行人及岗位"
              options={assignmentOptions(operation.options)}
              rules={required}
            />
          )}
          <ProFormCheckbox name="confirmed" rules={confirmed}>
            {operation?.method === 'activate_plan'
              ? '已核实临床计划及允许联系的依据'
              : '已核对原业务、当前状态及本次操作影响'}
          </ProFormCheckbox>
        </ModalForm>
        <Drawer
          title={preview?.title}
          open={Boolean(preview)}
          width={900}
          onClose={() => setPreview(undefined)}
          destroyOnHidden
        >
          {preview?.nodes && (
            <ProTable
              rowKey="offset_days"
              search={false}
              options={false}
              dataSource={preview.nodes}
              columns={fields([
                ['due_on', '应访日期'],
                ['label', '合并后的节点'],
                ['offset_days', '距起始日天数'],
              ])}
              pagination={{ defaultPageSize: 20 }}
            />
          )}
          {preview?.raw && (
            <div>
              <SnapshotDetails value={preview.raw} people={preview.people || {}} />
            </div>
          )}
        </Drawer>
      </PageContainer>
    </ProLayout>
  );
}

function SnapshotDetails({ value, people }: { value: Row; people: Row }) {
  if (value.rules)
    return (
      <>
        <ProDescriptions dataSource={value} columns={fields([['starts_on', '本版起始日']])} />
        <RuleDetails value={value.rules} reference={value.reference} />
      </>
    );
  const captions: Row = {
    status: '状态',
    revision: '版本',
    policy_digest: '规则摘要',
    content_digest: '原文摘要',
    assigned_to: '执行人',
    assigned_role: '执行岗位',
    starts_on: '起始日',
    contact_allowed: '允许本计划联系',
    closed_at: '结束时间',
    close_reason: '结束原因',
    due_on: '应访日期',
    completed_record: '原完成记录',
    closed_reason: '节点关闭原因',
    performed_at: '联系时间',
    outcome: '联系结果',
    discard_reason: '弃用原因',
  };
  const display = (input: unknown) =>
    input === null || input === undefined || input === ''
      ? '未保存值'
      : people[String(input)] || labels[String(input)] || String(input);
  const rows = [...new Set([...Object.keys(value.before || {}), ...Object.keys(value.after || {})])].map(
    (key) => ({
      key,
      title: captions[key] || key,
      before: display(value.before?.[key]),
      after: display(value.after?.[key]),
    }),
  );
  return (
    <ProTable
      rowKey="key"
      search={false}
      options={false}
      dataSource={rows}
      columns={fields([
        ['title', '业务字段'],
        ['before', '办理前'],
        ['after', '办理后'],
      ])}
      pagination={false}
    />
  );
}

function PEOPLE_FIELD(key: string) {
  return ['actor', 'changed_by', 'recorded_by', 'assigned_to'].includes(key);
}
function RuleDetails({ value, reference }: { value: Row; reference: string }) {
  return (
    <>
      <ProDescriptions
        dataSource={{
          mode: ({ Fixed: '固定间隔', Nodes: '指定节点', Combined: '组合模式' } as Row)[value.mode],
          interval_days: value.interval_days,
          repeat_count: value.repeat_count,
          reference,
        }}
        columns={fields([
          ['mode', '节点模式'],
          ['interval_days', '间隔天数'],
          ['repeat_count', '重复次数'],
          ['reference', '内容依据'],
        ])}
      />
      {value.mode !== 'Fixed' && (
        <ProTable
          rowKey="key"
          search={false}
          options={false}
          dataSource={value.nodes}
          columns={fields([
            ['label', '指定节点'],
            ['offset_days', '距起始日天数'],
          ])}
          pagination={false}
        />
      )}
      <ProTable<Row>
        rowKey="key"
        search={false}
        options={false}
        dataSource={value.questions}
        columns={[
          { title: '问题', dataIndex: 'label' },
          {
            title: '题型',
            dataIndex: 'kind',
            render: (_, r) => (questionKinds as Row)[r.kind],
          },
          { title: '必答', dataIndex: 'required', render: (_, r) => (r.required ? '是' : '否') },
          { title: '单选选项', dataIndex: 'choices', render: (_, r) => r.choices.join(' / ') },
          {
            title: '评分范围',
            dataIndex: 'scale',
            render: (_, r) =>
              r.scale
                ? `${r.scale.minimum} 至 ${r.scale.maximum} ${r.scale.unit} · 步长 ${r.scale.step}`
                : '—',
          },
        ]}
        pagination={false}
      />
    </>
  );
}
export default function FollowupCenter() {
  return (
    <App>
      <Workspace />
    </App>
  );
}

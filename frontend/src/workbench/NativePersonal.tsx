import {
  type ActionType,
  ModalForm,
  PageContainer,
  type ProColumns,
  ProDescriptions,
  ProFormCheckbox,
  ProFormDatePicker,
  ProFormList,
  ProFormSelect,
  ProFormTextArea,
  ProLayout,
  ProTable,
  QueryFilter,
} from '@ant-design/pro-components';
import { history, useLocation, useModel } from '@umijs/max';
import { Alert, App, Button, Drawer, Empty, Result, Skeleton, Space, Tag, Typography } from 'antd';
import type { Dayjs } from 'dayjs';
import { useCallback, useEffect, useRef, useState } from 'react';
import { navigation, navigationHref } from '../components/navigation';
import { useFollowupCommands } from '../followup/commands';
import { api } from '../services/api';
import type { Bootstrap, Row } from '../services/types';

const names: Row = {
  Assigned: '未开始',
  'In Progress': '进行中',
  Scheduled: '待执行',
  Accepted: '已接收',
  Completed: '已完成',
  'Pending Review': '待临床签收',
  'Awaiting Signature': '待医院签章',
  Authorized: '已授权',
  Rejected: '已退回',
  Cancelled: '已取消',
  Verified: '已核验',
  Mismatch: '核验不符',
  Pending: '待接收',
  Superseded: '原版本已失效',
  Read: '已读',
  Unread: '未读',
  Delivered: '已送达',
  Inpatient: '住院',
  Outpatient: '门诊',
};
const kinds: Row = { assessment: '评估', treatment: '治疗', nursing: '护理', review: '临床签收' };
const tabs: Row = {
  tasks: '待办任务',
  overdue: '逾期事项',
  ledger: '工作台账',
  patients: '我的患者',
  transfers: '转交确认',
  handoffs: '治疗交接',
  reminders: '近期提醒',
  efficiency: '个人效能',
};
const cards: Row = { tasks: '责任任务', unfinished: '逾期事项', patients: '我的患者', workload: '个人效能' };
const required = [{ required: true, message: '请填写或选择' }];
const confirmed = [
  {
    validator: (_: unknown, v: boolean) =>
      v ? Promise.resolve() : Promise.reject(new Error('请核对后确认')),
  },
];
const call = (method: string, data: Row = {}, write = false) =>
  api<Row>('workbench_workspace_api.' + method, data, write);
const native = (method: string, data: Row = {}) => api<Row>('workbench_v15_api.' + method, data);
const state = (v: string) => (
  <Tag color={v === 'Completed' || v === 'Accepted' ? 'success' : 'default'}>{names[v] || v}</Tag>
);
const fields = (pairs: [string, string][]) => pairs.map(([dataIndex, title]) => ({ dataIndex, title }));

export function NativePersonal() {
  const { initialState, loading, error } = useModel('@@initialState');
  const boot = initialState as Bootstrap | undefined;
  const location = useLocation();
  const query = new URLSearchParams(location.search);
  const { message, modal } = App.useApp();
  const action = useRef<ActionType>(undefined);
  const commands = useFollowupCommands('workbench_workspace_api');
  const [options, setOptions] = useState<Row>();
  const [scope, setScope] = useState<Row>();
  const [summary, setSummary] = useState<Row>();
  const [reading, setReading] = useState(false);
  const [summarizing, setSummarizing] = useState(false);
  const summaryRead = useRef(0);
  const [problem, setProblem] = useState('');
  const [fatal, setFatal] = useState('');
  const initialView = query.get('view') || '';
  const [view, setView] = useState(initialView in tabs ? initialView : 'tasks');
  const [detail, setDetail] = useState<Row>();
  const [operation, setOperation] = useState<Row>();
  const [layout, setLayout] = useState<Row>();
  const [efficiency, setEfficiency] = useState<Row>();
  const allowed = boot?.capabilities.workbench_modules?.includes('01');
  const locked = reading || commands.busy || Boolean(commands.pending);
  const editing = Boolean(operation) || Boolean(layout);
  const disabled = locked || editing;
  const fail = useCallback(
    (e: unknown) => message.error(e instanceof Error ? e.message : '本次办理未完成'),
    [message],
  );
  const refresh = useCallback(async () => {
    if (!scope) return;
    const id = ++summaryRead.current;
    setSummarizing(true);
    try {
      const value = await call('summary', scope);
      if (id === summaryRead.current) {
        setSummary(value);
        setProblem('');
      }
    } catch (e) {
      if (id === summaryRead.current) {
        setSummary(undefined);
        setProblem(e instanceof Error ? e.message : '查询失败');
      }
    } finally {
      if (id === summaryRead.current) setSummarizing(false);
    }
  }, [scope]);
  useEffect(() => {
    if (!boot || !allowed) return;
    let active = true;
    const query = new URLSearchParams(location.search);
    call('options')
      .then((o) => {
        if (!active) return;
        setOptions(o);
        const role = o.roles.find((r: Row) => r.value === query.get('role'))?.value || o.roles[0]?.value;
        if (!role) {
          setFatal('当前账号没有可用的个人工作台岗位');
          return;
        }
        const pref = o.layouts[role];
        const today = o.now.slice(0, 10);
        const yesterday = new Date(Date.parse(today + 'T00:00:00Z') - 86400000).toISOString().slice(0, 10);
        setScope({
          role,
          day: query.get('day') || (pref.window === 'yesterday' ? yesterday : today),
          company: query.get('company') ?? (pref.company || (o.companies.length === 1 ? o.companies[0] : '')),
          department:
            query.get('department') ??
            (pref.department || (o.departments.length === 1 ? o.departments[0] : '')),
        });
      })
      .catch((e) => active && setFatal(e.message));
    const revoke = () => {
      setScope(undefined);
      setSummary(undefined);
      setOptions(undefined);
      setDetail(undefined);
      setOperation(undefined);
      setLayout(undefined);
      setFatal('访问授权已变化，请重新核对当前岗位与范围。');
    };
    window.addEventListener('rehab-workbench-authority', revoke);
    window.addEventListener('rehab-authority-changed', revoke);
    return () => {
      active = false;
      window.removeEventListener('rehab-workbench-authority', revoke);
      window.removeEventListener('rehab-authority-changed', revoke);
    };
  }, [boot, allowed, location.search]);
  useEffect(() => {
    void refresh();
    return () => {
      summaryRead.current++;
    };
  }, [refresh]);
  useEffect(() => {
    if (!scope) return;
    const query = new URLSearchParams(location.search);
    const name = query.get('task'),
      transfer = query.get('transfer');
    let active = true;
    if (!name && !transfer) return;
    setReading(true);
    native(
      transfer ? 'transfer_detail' : 'task',
      transfer ? { name: transfer } : { kind: query.get('kind') || 'assessment', name },
    )
      .then((r) => active && setDetail({ kind: transfer ? 'transfer' : 'task', data: r }))
      .catch((e) => active && fail(e))
      .finally(() => active && setReading(false));
    return () => {
      active = false;
    };
  }, [scope, location.search, fail]);
  const load = async (kind: string, row: Row) => {
    if (disabled) return;
    setReading(true);
    try {
      const method = kind === 'transfer' ? 'transfer_detail' : kind === 'message' ? 'message' : 'task';
      const r = await native(method, {
        name: row.task || row.name,
        ...(method === 'task' ? { kind: row.kind } : {}),
        ...(method === 'message' ? { sender: 0 } : {}),
      });
      setDetail({ kind, data: r });
    } catch (e) {
      fail(e);
    } finally {
      setReading(false);
    }
  };
  const go = (row: Row, path = row.route) => {
    if (disabled) return;
    const q = new URLSearchParams({ p: row.patient, enc: row.encounter || '', ep: row.episode || '' });
    if (path !== '/02/02') q.set('task', row.task || row.name);
    if (row.kind === 'review') q.set('order', row.name);
    if (path === '/04/04') q.set('transfer', row.name);
    history.push(path + '?' + q.toString());
  };
  const start = async (bedside = false) => {
    if (disabled || !detail?.data) return;
    setReading(true);
    try {
      const doc = detail.data;
      const result = await native('verify', {
        kind: doc.kind,
        name: doc.name,
        version: doc.version,
        bedside: bedside ? 1 : 0,
        confirmed: bedside ? 1 : 0,
      });
      const q = new URLSearchParams({
        p: result.patient,
        enc: result.encounter || '',
        ep: result.episode || '',
        task: result.name,
      });
      if (result.kind === 'review') q.set('order', result.name);
      if (bedside) q.set('mode', 'bedside');
      history.push(result.route + '?' + q.toString());
    } catch (e) {
      fail(e);
    } finally {
      setReading(false);
    }
  };
  const applied = async (value: Row) => {
    setOperation(undefined);
    setLayout(undefined);
    if (value.transfer) setDetail({ kind: 'transfer', data: value.transfer });
    else if (value.message) setDetail({ kind: 'message', data: value.message });
    await refresh();
    action.current?.reload();
  };
  const feedback = commands.pending && (
    <Alert
      type="warning"
      showIcon
      title="原操作回执待确认"
      description={
        <Space wrap>
          <Typography.Text copyable>{commands.pending.request_id}</Typography.Text>
          <Button disabled={commands.busy} onClick={commands.recover} loading={commands.busy}>
            查询原请求
          </Button>
          {commands.retryAllowed && (
            <Button disabled={commands.busy} onClick={commands.retry}>
              重试原请求
            </Button>
          )}
        </Space>
      }
    />
  );
  const columns: ProColumns<Row>[] =
    view === 'patients'
      ? [
          { title: '患者姓名', dataIndex: 'patient_name', search: false },
          { title: '患者号', dataIndex: 'patient', search: false },
          {
            title: '就诊类型',
            dataIndex: 'care',
            valueType: 'select',
            valueEnum: { Inpatient: '住院', Outpatient: '门诊' },
          },
          { title: '就诊记录', dataIndex: 'encounter', search: false },
          { title: '康复疗程', dataIndex: 'episode', search: false },
          { title: '位置', dataIndex: 'location', search: false },
          { title: '责任人员', dataIndex: 'actor_name', search: false },
        ]
      : [
          { title: '患者姓名', dataIndex: 'patient_name', search: false },
          { title: '患者号', dataIndex: 'patient', search: false },
          { title: '任务', dataIndex: 'label', search: false },
          { title: '任务类型', dataIndex: 'kind', valueType: 'select', valueEnum: kinds },
          { title: '安排日期', dataIndex: 'at', search: false },
          { title: '截止时间', dataIndex: 'due', search: false },
          {
            title: '状态',
            dataIndex: 'status',
            valueType: 'select',
            valueEnum: names,
            render: (_, r) => (
              <Space wrap>
                {state(r.status)}
                {r.overdue && <Tag color="warning">逾期</Tag>}
              </Space>
            ),
          },
          { title: '责任人', dataIndex: 'actor_name', search: false },
          ...(view === 'transfers'
            ? [
                { title: '接收人', dataIndex: 'receiver', search: false },
                {
                  title: '交接状态',
                  dataIndex: 'state',
                  search: false,
                  render: (_: unknown, r: Row) => state(r.state),
                },
              ]
            : []),
          ...(view === 'reminders'
            ? [
                { title: '提醒内容', dataIndex: 'subject', search: false },
                { title: '提醒时间', dataIndex: 'event_at', search: false },
              ]
            : []),
          ...(view === 'efficiency'
            ? [
                { title: '实际完成时间', dataIndex: 'performed_at', search: false },
                { title: '计量值', dataIndex: 'weight', search: false },
                { title: '单位', dataIndex: 'unit', search: false },
              ]
            : []),
        ];
  if (view !== 'patients')
    columns.splice(2, 0, { title: '原任务号', search: false, render: (_, row) => row.task || row.name });
  columns.unshift({
    title: '任务 / 患者检索',
    dataIndex: 'search',
    hideInTable: true,
    fieldProps: { placeholder: '姓名、患者号或任务编号' },
  });
  columns.push({
    title: '操作',
    valueType: 'option',
    fixed: 'right',
    width: 130,
    render: (_, r) => [
      view === 'patients' ? (
        <Button key="patient" type="link" disabled={disabled} onClick={() => go(r, '/02/02')}>
          康复档案
        </Button>
      ) : view === 'handoffs' ? (
        <Button key="handoff" type="link" disabled={disabled} onClick={() => go(r, '/04/04')}>
          治疗交接
        </Button>
      ) : (
        <Button
          key="detail"
          type="link"
          disabled={disabled}
          onClick={() =>
            load(
              view === 'transfers' ? 'transfer' : view === 'reminders' ? 'message' : 'task',
              view === 'transfers' || view === 'reminders' ? { ...r, task: r.name } : r,
            )
          }
        >
          查看与办理
        </Button>
      ),
    ],
  });
  const doc = detail?.data;
  if (!boot)
    return error && !loading ? (
      <Result
        status="error"
        title="个人工作台加载失败"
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
      location={{ pathname: '/01/01' }}
      avatarProps={{ title: boot.full_name }}
      menuItemRender={(item, dom) => (
        <a
          href={navigationHref(item.path || '/')}
          onClick={(event) => {
            event.preventDefault();
            if (disabled) {
              message.warning('请先完成当前办理或查询原回执');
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
      <PageContainer
        title="我的工作台"
        breadcrumb={{ items: [{ title: '工作台' }, { title: '我的工作台' }] }}
      >
        {!allowed || fatal ? (
          <Result
            status="403"
            title={fatal || '当前岗位没有个人工作台权限'}
            extra={<Button onClick={() => window.location.reload()}>重新核对权限</Button>}
          />
        ) : !options || !scope ? (
          <Skeleton active />
        ) : (
          <>
            {feedback}
            {problem && <Alert type="error" showIcon title="查询未完成" description={problem} />}
            {!!summary?.unavailable?.length && (
              <Alert
                type="warning"
                showIcon
                title="部分原始任务来源暂不可用"
                description={summary.unavailable.join('、')}
              />
            )}
            <QueryFilter<Row>
              key={JSON.stringify(scope)}
              initialValues={scope}
              disabled={disabled}
              onFinish={async (values) => {
                setDetail(undefined);
                setEfficiency(undefined);
                setScope({
                  role: values.role,
                  day: values.day,
                  company: values.company || '',
                  department: values.department || '',
                });
              }}
              onReset={() => {
                setDetail(undefined);
                setScope({ ...scope, day: options.now.slice(0, 10), company: '', department: '' });
              }}
            >
              <ProFormSelect
                name="role"
                label="当前岗位"
                options={options.roles}
                allowClear={false}
                rules={required}
              />
              <ProFormDatePicker
                name="day"
                label="业务日期"
                rules={required}
                fieldProps={{ disabledDate: (d: Dayjs) => d.format('YYYY-MM-DD') > options.now.slice(0, 10) }}
              />
              <ProFormSelect
                name="company"
                label="机构"
                options={options.companies.map((v: string) => ({ label: v, value: v }))}
              />
              <ProFormSelect
                name="department"
                label="科室"
                options={options.departments.map((v: string) => ({ label: v, value: v }))}
              />
            </QueryFilter>
            {summarizing ? (
              <Skeleton active paragraph={false} />
            ) : (
              summary && (
                <ProDescriptions
                  column={4}
                  columns={summary.layout.cards
                    .filter((key: string) => !summary.layout.hidden.includes(key))
                    .map((key: string) => ({
                      title: cards[key],
                      render: () => (
                        <Button
                          type="link"
                          disabled={disabled}
                          onClick={() =>
                            setView(
                              key === 'patients'
                                ? 'patients'
                                : key === 'workload'
                                  ? 'efficiency'
                                  : key === 'unfinished'
                                    ? 'overdue'
                                    : 'tasks',
                            )
                          }
                        >
                          {key === 'workload' ? '查看个人效能' : summary.counts[key]}
                        </Button>
                      ),
                    }))}
                />
              )
            )}
            {view === 'efficiency' && efficiency && (
              <ProDescriptions
                dataSource={efficiency.personal}
                columns={[
                  ...fields([
                    ['staff', '当前人员'],
                    ['assessments', '已提交评估'],
                    ['nursing', '已完成护理'],
                    ['performance', '归属治疗工作量'],
                  ]),
                ]}
              />
            )}
            <ProTable<Row>
              key={scope.role + scope.day + scope.company + scope.department + view}
              actionRef={action}
              rowKey={(row) => (row.kind || view) + ':' + row.name}
              columns={columns}
              scroll={{ x: 'max-content' }}
              pagination={{ defaultPageSize: 30, showSizeChanger: false }}
              toolbar={{
                menu: {
                  type: 'tab',
                  activeKey: view,
                  items: Object.entries(tabs).map(([key, label]) => ({ key, label: label as string })),
                  onChange: (key) => {
                    if (!disabled) {
                      setView(String(key));
                      setEfficiency(undefined);
                    }
                  },
                },
              }}
              toolBarRender={() => [
                <Button
                  key="layout"
                  disabled={disabled || !summary}
                  onClick={() =>
                    summary &&
                    setLayout({
                      ...summary.layout,
                      role: scope.role,
                      version: summary.layout_version,
                      ordered: summary.layout.cards.map((key: string) => ({ key })),
                    })
                  }
                >
                  岗位布局
                </Button>,
              ]}
              request={async (params) => {
                try {
                  const values: Row = {};
                  for (const key of ['search', 'kind', 'status', 'care'])
                    if (params[key]) values[key] = params[key];
                  const r = await call('queue', { ...scope, view, values, page: params.current || 1 });
                  setProblem('');
                  if (view === 'efficiency') setEfficiency(r);
                  return { data: r.rows, total: r.total, success: true };
                } catch (e) {
                  setProblem(e instanceof Error ? e.message : '读取失败');
                  return { data: [], total: 0, success: false };
                }
              }}
              locale={{
                emptyText: (
                  <Empty
                    description={
                      view === 'tasks'
                        ? '当前账号在所选日期没有本人待办；可查看工作台账、我的患者或切换岗位。'
                        : '当前范围暂无记录'
                    }
                  />
                ),
              }}
            />
          </>
        )}
        <Drawer
          title="个人责任事项"
          open={Boolean(detail)}
          width={1100}
          destroyOnHidden
          onClose={() => {
            if (!disabled) setDetail(undefined);
          }}
          extra={
            <Button
              disabled={disabled}
              onClick={() => doc && load(detail?.kind || 'task', { ...doc, name: doc.name, task: undefined })}
            >
              刷新原业务
            </Button>
          }
        >
          {feedback}
          {doc &&
            (detail?.kind === 'task' ? (
              <>
                <ProDescriptions
                  dataSource={doc}
                  columns={[
                    ...fields([
                      ['name', '原任务号'],
                      ['patient_name', '患者姓名'],
                      ['patient', '患者号'],
                      ['encounter', '就诊记录'],
                      ['episode', '康复疗程'],
                      ['label', '责任任务'],
                      ['actor_name', '当前责任人'],
                      ['due', '截止时间'],
                      ['version', '原业务版本'],
                    ]),
                    { title: '状态', dataIndex: 'status', render: () => state(doc.status) },
                  ]}
                />
                {doc.issue && (
                  <Alert type="warning" title="设备停机，原任务需先改约" description={doc.issue.label} />
                )}
                <Space wrap>
                  <Button
                    type="primary"
                    disabled={disabled || !doc.can_start || !!doc.issue}
                    onClick={() => start()}
                  >
                    进入原业务办理
                  </Button>
                  <Button disabled={disabled} onClick={() => go(doc, '/02/02')}>
                    康复档案
                  </Button>
                  <Button
                    disabled={
                      disabled ||
                      doc.kind === 'review' ||
                      !doc.can_start ||
                      !doc.episode ||
                      !doc.encounter?.startsWith('ip:')
                    }
                    onClick={() =>
                      modal.confirm({
                        title: '床旁身份核对',
                        content: '已核对患者身份、当前住院和康复疗程，并确认由本人承担本项责任。',
                        onOk: () => start(true),
                      })
                    }
                  >
                    床旁核对后办理
                  </Button>
                  <Button
                    disabled={disabled || !doc.can_transfer}
                    onClick={() => setOperation({ action: 'transfer', doc, openKey: crypto.randomUUID() })}
                  >
                    转交任务
                  </Button>
                  <Button
                    disabled={
                      disabled ||
                      !['Assigned', 'In Progress', 'Scheduled', 'Accepted', 'Verified', 'Mismatch'].includes(
                        doc.status,
                      )
                    }
                    onClick={() => setOperation({ action: 'nudge', doc, openKey: crypto.randomUUID() })}
                  >
                    发送催办
                  </Button>
                </Space>
                <ProTable<Row>
                  headerTitle="原任务处理轨迹"
                  rowKey="at"
                  dataSource={doc.history}
                  search={false}
                  options={false}
                  pagination={false}
                  columns={fields([
                    ['at', '时间'],
                    ['label', '事项'],
                    ['actor', '人员'],
                  ])}
                />
              </>
            ) : detail?.kind === 'transfer' ? (
              <>
                <ProDescriptions
                  dataSource={{ ...doc.task, ...doc }}
                  columns={fields([
                    ['patient_name', '患者姓名'],
                    ['label', '责任任务'],
                    ['from_name', '原责任人'],
                    ['receiver', '接收人'],
                    ['sender', '提出人'],
                    ['reason', '转交原因'],
                    ['at', '提出时间'],
                  ])}
                />
                <Alert
                  type={doc.changed ? 'warning' : 'info'}
                  title={
                    doc.changed
                      ? '原任务版本已变化，请重新核对。'
                      : doc.state === 'Pending'
                        ? '接收前仍由原责任人负责。'
                        : '该转交已办理，原历史持续保留。'
                  }
                />
                <Space wrap>
                  {state(doc.state)}
                  <Button
                    type="primary"
                    disabled={disabled || !doc.can_receive || doc.changed}
                    onClick={() => setOperation({ action: 'receive', doc, openKey: crypto.randomUUID() })}
                  >
                    确认接收
                  </Button>
                  <Button disabled={disabled} onClick={() => load('task', { ...doc.task, task: undefined })}>
                    查看当前原任务
                  </Button>
                </Space>
              </>
            ) : (
              <>
                <ProDescriptions
                  dataSource={doc}
                  columns={fields([
                    ['subject', '提醒内容'],
                    ['recipient', '接收人员'],
                    ['at', '发送时间'],
                    ['delivery', '送达状态'],
                  ])}
                />
                <Button disabled={disabled || !doc.task} onClick={() => doc.task && load('task', doc.task)}>
                  查看原任务
                </Button>
                <Button
                  disabled={disabled || Boolean(doc.read_at)}
                  onClick={() => setOperation({ action: 'read', doc, openKey: crypto.randomUUID() })}
                >
                  标记已读
                </Button>
                <ProTable<Row>
                  rowKey="name"
                  headerTitle="实际送达回执"
                  search={false}
                  options={false}
                  pagination={false}
                  dataSource={doc.attempts}
                  columns={fields([
                    ['channel', '渠道'],
                    ['status', '状态'],
                    ['at', '时间'],
                  ])}
                />
              </>
            ))}
        </Drawer>
        <ModalForm<Row>
          key={operation?.openKey || 'closed'}
          title={
            operation?.action === 'transfer'
              ? '转交评估任务'
              : operation?.action === 'receive'
                ? '确认接收任务'
                : operation?.action === 'read'
                  ? '标记消息已读'
                  : '发送催办'
          }
          open={Boolean(operation)}
          onOpenChange={(open) => {
            if (!open && !commands.pending && !commands.busy) setOperation(undefined);
          }}
          disabled={commands.busy || Boolean(commands.pending)}
          modalProps={{ destroyOnHidden: true, maskClosable: false }}
          onFinish={async (values) => {
            if (!operation) return false;
            const doc = operation.doc;
            const payload =
              operation.action === 'transfer'
                ? {
                    name: doc.name,
                    version: doc.version,
                    receiver: values.receiver,
                    reason: values.reason,
                    notify: true,
                    confirmed: true,
                  }
                : operation.action === 'receive'
                  ? { name: doc.name, version: doc.task.version, confirmed: true }
                  : operation.action === 'read'
                    ? { ids: [doc.name], confirmed: true }
                    : { kind: doc.kind, name: doc.name, version: doc.version, confirmed: true };
            return commands.execute(operation.action, payload, applied);
          }}
        >
          {feedback}
          <Alert type="info" title="只办理当前原任务，不改变原截止时间；接收前保留原责任人。" />
          {operation?.action === 'transfer' && (
            <>
              <ProFormSelect
                name="receiver"
                label="接收人员"
                rules={required}
                debounceTime={300}
                fieldProps={{ showSearch: true, filterOption: false }}
                request={async ({ keyWords }) =>
                  keyWords?.length >= 2
                    ? api<Row[]>('workbench_v15_api.candidates', {
                        name: operation.doc.name,
                        version: operation.doc.version,
                        search: keyWords,
                      })
                    : []
                }
              />
              <ProFormTextArea name="reason" label="转交原因" rules={required} />
            </>
          )}
          <ProFormCheckbox name="confirmed" rules={confirmed}>
            已核对患者、原任务与本次操作范围
          </ProFormCheckbox>
        </ModalForm>
        <ModalForm<Row>
          key={layout ? layout.role + '-' + layout.version : 'closed'}
          title="岗位工作台布局"
          initialValues={layout}
          open={Boolean(layout)}
          onOpenChange={(open) => {
            if (!open && !commands.pending && !commands.busy) setLayout(undefined);
          }}
          modalProps={{ destroyOnHidden: true, maskClosable: false }}
          disabled={commands.busy || Boolean(commands.pending)}
          onFinish={async (values) =>
            commands.execute(
              'layout',
              {
                role: layout?.role,
                version: layout?.version,
                settings: {
                  cards: values.ordered.map((r: Row) => r.key),
                  hidden: values.hidden || [],
                  company: values.company || '',
                  department: values.department || '',
                  window: values.window,
                  order: values.order,
                },
              },
              applied,
            )
          }
        >
          {feedback}
          <Alert type="info" title="责任任务和未完成事项始终保留；布局按当前账号及岗位分别保存。" />
          <ProFormList
            name="ordered"
            label="展示顺序"
            min={4}
            max={4}
            copyIconProps={false}
            deleteIconProps={false}
            creatorButtonProps={false}
          >
            <ProFormSelect name="key" label="展示项" valueEnum={cards} rules={required} />
          </ProFormList>
          <ProFormCheckbox.Group
            name="hidden"
            label="默认收起"
            options={[
              { label: '我的患者', value: 'patients' },
              { label: '个人效能', value: 'workload' },
            ]}
          />
          <ProFormSelect
            name="company"
            label="默认机构"
            options={options?.companies.map((v: string) => ({ label: v, value: v }))}
          />
          <ProFormSelect
            name="department"
            label="默认科室"
            options={options?.departments.map((v: string) => ({ label: v, value: v }))}
          />
          <ProFormSelect
            name="window"
            label="默认日期"
            valueEnum={{ today: '今日', yesterday: '昨日' }}
            rules={required}
          />
          <ProFormSelect
            name="order"
            label="默认排序"
            valueEnum={{ due: '截止时间', created: '建立时间' }}
            rules={required}
          />
          <Button
            disabled={commands.busy || Boolean(commands.pending)}
            onClick={() =>
              commands.execute(
                'layout',
                {
                  role: layout?.role,
                  version: layout?.version,
                  settings: {
                    cards: ['tasks', 'unfinished', 'patients', 'workload'],
                    hidden: ['workload'],
                    company: '',
                    department: '',
                    window: 'today',
                    order: 'due',
                  },
                },
                applied,
              )
            }
          >
            恢复岗位默认
          </Button>
        </ModalForm>
      </PageContainer>
    </ProLayout>
  );
}

import {
  type ActionType,
  ModalForm,
  PageContainer,
  type ProColumns,
  ProDescriptions,
  ProFormCheckbox,
  ProFormTextArea,
  ProLayout,
  ProTable,
} from '@ant-design/pro-components';
import { history, useLocation, useModel } from '@umijs/max';
import {
  Alert,
  App,
  Button,
  Drawer,
  Empty,
  Result,
  Skeleton,
  Space,
  Tabs,
  Tag,
  Timeline,
  Typography,
} from 'antd';
import { useCallback, useEffect, useRef, useState } from 'react';
import { navigation, navigationHref } from '../components/navigation';
import { useFollowupCommands } from '../followup/commands';
import { api } from '../services/api';
import type { Bootstrap, Row } from '../services/types';

const call = (method: string, args: Row = {}) => api<Row>('message_workspace_api.' + method, args);
const labels: Row = {
  Read: '已读',
  Unread: '未读',
  Delivered: '已送达',
  Failed: '明确失败',
  Unknown: '结果未知',
  Suppressed: '已抑制',
  'Provider Accepted': '平台已受理',
  Assigned: '未开始',
  'In Progress': '进行中',
  Completed: '已完成',
  Pending: '待接收',
  'Pending Review': '待临床签收',
  'Awaiting Signature': '待医院签章',
  Authorized: '已授权',
  Rejected: '已退回',
  Cancelled: '已取消',
  Scheduled: '待执行',
  Accepted: '已接收',
  Skipped: '已跳过',
};
const tabs: Row = {
  all: '全部消息',
  unread: '未读消息',
  read: '已读消息',
  open: '业务未完成',
  records: '处理记录',
  failures: '推送异常',
};
const state = (value: string) => (
  <Tag
    color={
      value === 'Failed'
        ? 'error'
        : value === 'Unknown'
          ? 'warning'
          : value === 'Read' || value === 'Delivered'
            ? 'success'
            : 'default'
    }
  >
    {labels[value] || value || '—'}
  </Tag>
);
const columns = (fields: [string, string][]) => fields.map(([dataIndex, title]) => ({ dataIndex, title }));
const confirm = [
  {
    validator: (_: unknown, value: boolean) =>
      value ? Promise.resolve() : Promise.reject(new Error('请核对后确认')),
  },
];

export function NativeMessages() {
  const { initialState, loading, error } = useModel('@@initialState');
  const boot = initialState as Bootstrap | undefined;
  const location = useLocation();
  const { message } = App.useApp();
  const action = useRef<ActionType>(undefined);
  const commands = useFollowupCommands('message_workspace_api');
  const query = new URLSearchParams(location.search);
  const initial = query.get('view') || 'all';
  const [view, setView] = useState(initial in tabs ? initial : 'all');
  const [options, setOptions] = useState<Row>();
  const [problem, setProblem] = useState('');
  const [fatal, setFatal] = useState('');
  const [reading, setReading] = useState(false);
  const [detail, setDetail] = useState<Row>();
  const [operation, setOperation] = useState<Row>();
  const [selection, setSelection] = useState<{ ids: string[]; rows: Row[] }>({ ids: [], rows: [] });
  const [results, setResults] = useState<Row[]>();
  const [types, setTypes] = useState<string[]>([]);
  const readVersion = useRef(0);
  const allowed = boot?.capabilities.workbench_modules?.includes('03');
  const locked = reading || commands.busy || Boolean(commands.pending);
  const editing = Boolean(operation);
  const disabled = locked || editing;
  const fail = useCallback(
    (e: unknown) => message.error(e instanceof Error ? e.message : '读取未完成'),
    [message],
  );
  const load = useCallback(
    async (name: string, kind = 'message', sender = '0') => {
      const version = ++readVersion.current;
      setReading(true);
      try {
        const data = await call('detail', { name, kind, sender });
        if (version === readVersion.current) setDetail({ kind, data });
      } catch (e) {
        if (version === readVersion.current) fail(e);
      } finally {
        if (version === readVersion.current) setReading(false);
      }
    },
    [fail],
  );
  useEffect(() => {
    if (!boot || !allowed) return;
    let active = true;
    call('options')
      .then((value) => {
        if (active) setOptions(value);
      })
      .catch((e) => active && setFatal(e.message));
    const revoke = () => {
      readVersion.current++;
      setReading(false);
      setOptions(undefined);
      setDetail(undefined);
      setSelection({ ids: [], rows: [] });
      setOperation(undefined);
      setFatal('当前访问授权已变化，请重新核对权限。');
    };
    window.addEventListener('rehab-authority-changed', revoke);
    window.addEventListener('rehab-workbench-authority', revoke);
    return () => {
      active = false;
      readVersion.current++;
      window.removeEventListener('rehab-authority-changed', revoke);
      window.removeEventListener('rehab-workbench-authority', revoke);
    };
  }, [boot, allowed]);
  useEffect(() => {
    if (!options) return;
    const query = new URLSearchParams(location.search);
    const id = query.get('msg') || query.get('message'),
      attempt = query.get('attempt');
    if (attempt && options.message_ops) void load(attempt, 'channel');
    else if (id) void load(id, 'message', query.get('sender') || '0');
  }, [options, location.search, load]);
  const applied = async (value: Row) => {
    if (value.items) {
      setResults(value.items);
      setSelection({ ids: [], rows: [] });
      if (detail?.kind === 'message') {
        const current = value.items.find((item: Row) => item.name === detail.data.name)?.message;
        if (current) setDetail({ kind: 'message', data: current });
      }
    } else if (value.channel) setDetail({ kind: 'channel', data: value.channel });
    setOperation(undefined);
    action.current?.reload();
  };
  const original = async () => {
    if (!detail || disabled) return;
    setReading(true);
    try {
      const row = await call('detail', {
        name: detail.data.name,
        sender: new URLSearchParams(location.search).get('sender') || '0',
      });
      setDetail({ kind: 'message', data: row });
      const task = row.task;
      const params = new URLSearchParams({
        p: row.patient || '',
        enc: task?.encounter || '',
        ep: task?.episode || '',
      });
      if (row.assessment_transfer) {
        params.set('transfer', row.assessment_transfer);
        history.push('/01/01?' + params);
      } else if (row.transfer) {
        params.set('transfer', row.transfer);
        params.set('task', row.source);
        history.push('/04/04?' + params);
      } else if (task) {
        params.set('task', task.name);
        if (task.kind === 'review') params.set('order', task.name);
        history.push(task.route + '?' + params);
      } else if (row.target) {
        if (row.target.path.startsWith('/desk/')) window.location.assign(row.target.path);
        else {
          params.set('enc', row.target.encounter || '');
          history.push(row.target.path + '?' + params);
        }
      } else message.info('该消息没有当前可访问的业务入口，请核对原始来源。');
    } catch (e) {
      fail(e);
    } finally {
      setReading(false);
    }
  };
  const feedback = commands.pending && (
    <Alert
      type="warning"
      showIcon
      title="办理结果待确认"
      description={
        <Space wrap>
          <Typography.Text copyable>{commands.pending.request_id}</Typography.Text>
          <Button loading={commands.busy} disabled={commands.busy} onClick={commands.recover}>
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
  const listColumns: ProColumns<Row>[] = [
    {
      title: '检索消息',
      dataIndex: 'search',
      hideInTable: true,
      fieldProps: { placeholder: '主题、消息号、患者号或原任务号', maxLength: 100 },
    },
    {
      title: '机构',
      dataIndex: 'company',
      hideInTable: true,
      valueType: 'select',
      initialValue:
        query.get('company') || (options?.companies.length === 1 ? options.companies[0] : undefined),
      fieldProps: { options: options?.companies.map((value: string) => ({ label: value, value })) },
    },
    {
      title: '科室',
      dataIndex: 'department',
      hideInTable: true,
      valueType: 'select',
      initialValue:
        query.get('department') || (options?.departments.length === 1 ? options.departments[0] : undefined),
      fieldProps: { options: options?.departments.map((value: string) => ({ label: value, value })) },
    },
    {
      title: '消息日期',
      dataIndex: 'day',
      hideInTable: true,
      valueType: 'date',
      initialValue: query.get('day') || undefined,
    },
    {
      title: '消息类型',
      key: 'search-type',
      dataIndex: 'type',
      hideInTable: true,
      valueType: 'select',
      fieldProps: { options: types.map((value) => ({ label: value, value })) },
    },
    {
      title: '阅读状态',
      dataIndex: 'reading',
      hideInTable: true,
      valueType: 'select',
      valueEnum: { Read: '已读', Unread: '未读' },
    },
    {
      title: '业务状态',
      dataIndex: 'business',
      hideInTable: true,
      valueType: 'select',
      valueEnum: { Open: '未完成', Closed: '已结束' },
    },
    { title: '到达时间', dataIndex: 'at', search: false, valueType: 'dateTime', width: 170 },
    { title: '类型', dataIndex: 'type', search: false, width: 170, ellipsis: true },
    {
      title: '阅读',
      dataIndex: 'read_at',
      search: false,
      width: 80,
      render: (_, row) => state(row.read_at ? 'Read' : 'Unread'),
    },
    {
      title: '业务状态',
      key: 'native',
      search: false,
      width: 120,
      render: (_, row) => state(row.task?.status || row.status),
    },
    { title: '患者姓名', dataIndex: 'patient_name', search: false, width: 160 },
    { title: '患者号', dataIndex: 'patient', search: false, width: 180 },
    { title: '原任务号', dataIndex: 'source', search: false, width: 180 },
    { title: '消息主题', dataIndex: 'subject', search: false, width: 320, ellipsis: true },
    {
      title: '阅读时间',
      key: 'read-time',
      dataIndex: 'read_at',
      search: false,
      valueType: 'dateTime',
      width: 180,
      hideInTable: view !== 'records' && view !== 'read',
    },
    {
      title: '操作',
      valueType: 'option',
      fixed: 'right',
      width: 100,
      render: (_, row) => [
        <Button key="detail" type="link" disabled={disabled} onClick={() => load(row.name)}>
          查看消息
        </Button>,
      ],
    },
  ];
  const failureColumns: ProColumns<Row>[] = [
    ...listColumns.slice(0, 4),
    {
      title: '渠道状态',
      key: 'search-status',
      dataIndex: 'status',
      hideInTable: true,
      valueType: 'select',
      valueEnum: {
        Failed: '明确失败',
        Unknown: '结果未知',
        Suppressed: '已抑制',
        'Provider Accepted': '平台已受理',
      },
    },
    { title: '时间', dataIndex: 'at', search: false, valueType: 'dateTime' },
    { title: '接收人员', dataIndex: 'recipient', search: false },
    { title: '渠道', dataIndex: 'channel', search: false },
    { title: '事件编号', dataIndex: 'event', search: false },
    { title: '原任务号', dataIndex: 'source', search: false },
    { title: '回执状态', dataIndex: 'status', search: false, render: (_, row) => state(row.status) },
    {
      title: '接收绑定',
      key: 'binding',
      search: false,
      render: (_, row) => (row.binding_ok ? '当前有效' : '失效或待核验'),
    },
    {
      title: '院内补发',
      key: 'fallback',
      search: false,
      render: (_, row) => (row.retry?.length ? '已有留痕' : '尚未补发'),
    },
    {
      title: '操作',
      valueType: 'option',
      fixed: 'right',
      width: 100,
      render: (_, row) => [
        <Button key="receipt" type="link" disabled={disabled} onClick={() => load(row.name, 'channel')}>
          核验回执
        </Button>,
      ],
    },
  ];
  const attempts: ProColumns<Row>[] = [
    ...columns([
      ['at', '时间'],
      ['channel', '渠道'],
      ['name', '尝试编号'],
    ]),
    { title: '状态', dataIndex: 'status', render: (_, row) => state(row.status) },
  ];
  if (!boot)
    return error && !loading ? (
      <Result
        status="error"
        title="消息中心加载失败"
        extra={<Button onClick={() => window.location.reload()}>重新加载</Button>}
      />
    ) : (
      <Skeleton active />
    );
  const doc = detail?.data;
  const isChannel = detail?.kind === 'channel';
  const isFailure = view === 'failures';
  return (
    <ProLayout
      title="康复诊疗平台"
      logo="/assets/rehab/images/rehab.svg"
      layout="mix"
      route={{ routes: navigation(boot) }}
      location={{ pathname: '/01/03' }}
      avatarProps={{ title: boot.full_name }}
      menuItemRender={(item, dom) => (
        <a
          href={navigationHref(item.path || '/')}
          onClick={(event) => {
            event.preventDefault();
            if (disabled) {
              message.warning('请先完成当前办理或核对原请求');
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
      <PageContainer title="消息中心" breadcrumb={{ items: [{ title: '工作台' }, { title: '消息中心' }] }}>
        {!allowed || fatal ? (
          <Result
            status="403"
            title={fatal || '当前岗位没有消息中心权限'}
            extra={<Button onClick={() => window.location.reload()}>重新核对权限</Button>}
          />
        ) : !options ? (
          <Skeleton active />
        ) : (
          <>
            {problem && <Alert type="error" showIcon title="查询未完成" description={problem} />}
            {feedback}
            {isFailure && (
              <Alert
                type="info"
                showIcon
                title="平台受理、渠道送达、本人阅读和业务办理分别留痕。"
                description="只有明确失败、接收授权仍有效且尚未补发的记录可补发院内消息；未知结果须先核验原渠道。"
              />
            )}
            <ProTable<Row>
              key={view}
              actionRef={action}
              rowKey="name"
              columns={isFailure ? failureColumns : listColumns}
              scroll={{ x: 'max-content' }}
              pagination={{ defaultPageSize: 30, showSizeChanger: false }}
              onSubmit={() => setSelection({ ids: [], rows: [] })}
              onReset={() => setSelection({ ids: [], rows: [] })}
              toolbar={{
                menu: {
                  type: 'tab',
                  activeKey: view,
                  items: Object.entries(tabs)
                    .filter(([key]) => key !== 'failures' || options.message_ops)
                    .map(([key, label]) => ({ key, label })),
                  onChange: (key) => {
                    if (!disabled) {
                      setSelection({ ids: [], rows: [] });
                      setView(String(key));
                    }
                  },
                },
              }}
              toolBarRender={() =>
                isFailure
                  ? [
                      <Button
                        key="channels"
                        disabled={disabled || !options.manage_channels}
                        onClick={() => window.location.assign('/desk/rehab-alerts/delivery')}
                      >
                        渠道账号管理
                      </Button>,
                    ]
                  : [
                      <Button
                        key="read"
                        disabled={disabled || !selection.ids.length}
                        onClick={() =>
                          setOperation({ action: 'read', ids: selection.ids, rows: selection.rows })
                        }
                      >
                        批量标记已读
                      </Button>,
                    ]
              }
              rowSelection={
                isFailure
                  ? false
                  : {
                      selectedRowKeys: selection.ids,
                      preserveSelectedRowKeys: true,
                      onChange: (keys, rows) => {
                        if (keys.length > 100) {
                          message.warning('每次最多选择100条消息');
                          return;
                        }
                        setSelection({ ids: keys.map(String), rows: rows.filter(Boolean) });
                      },
                      getCheckboxProps: (row) => ({
                        disabled: disabled || Boolean(row.read_at) || !row.can_mark_read,
                      }),
                    }
              }
              tableAlertOptionRender={() =>
                !isFailure && (
                  <Button type="link" onClick={() => setSelection({ ids: [], rows: [] })}>
                    取消选择
                  </Button>
                )
              }
              request={async (params) => {
                try {
                  const values: Row = {};
                  for (const key of ['search', 'day', 'type', 'reading', 'business', 'status'])
                    if (params[key]) values[key] = params[key];
                  if (view === 'unread') values.reading = 'Unread';
                  if (view === 'read') values.reading = 'Read';
                  if (view === 'open') values.business = 'Open';
                  if (isFailure && (!options.message_ops || !params.company || !params.department)) {
                    setProblem('查看推送异常前请选择有权限的机构和科室。');
                    return { data: [], total: 0, success: false };
                  }
                  const value = await call('queue', {
                    view: isFailure ? 'failures' : view === 'records' ? 'records' : 'inbox',
                    company: params.company,
                    department: params.department,
                    values,
                    page: params.current || 1,
                  });
                  setProblem('');
                  if (!values.type && !values.search) setTypes(value.types);
                  return { data: value.rows, total: value.total, success: true };
                } catch (e) {
                  setProblem(e instanceof Error ? e.message : '消息查询未完成');
                  return { data: [], total: 0, success: false };
                }
              }}
            />
            {results && (
              <ProTable<Row>
                headerTitle="本次阅读处理结果"
                rowKey="name"
                search={false}
                options={false}
                pagination={false}
                dataSource={results}
                columns={[
                  ...columns([
                    ['name', '消息编号'],
                    ['reason', '处理说明'],
                  ]),
                  { title: '结果', dataIndex: 'status', render: (_, row) => state(row.status) },
                  { title: '实际阅读时间', key: 'at', render: (_, row) => row.message?.read_at || '—' },
                ]}
              />
            )}
            <Drawer
              open={Boolean(detail)}
              width={960}
              title={isChannel ? '渠道回执与补发核验' : '消息详情'}
              onClose={() => {
                if (!commands.pending && !commands.busy) {
                  readVersion.current++;
                  setReading(false);
                  setDetail(undefined);
                }
              }}
              extra={
                <Button
                  disabled={disabled}
                  onClick={() =>
                    doc &&
                    load(doc.name, detail?.kind, new URLSearchParams(location.search).get('sender') || '0')
                  }
                >
                  刷新原记录
                </Button>
              }
            >
              {feedback}
              {doc ? (
                <>
                  <ProDescriptions
                    dataSource={doc}
                    columns={columns(
                      isChannel
                        ? [
                            ['name', '渠道尝试编号'],
                            ['event', '事件编号'],
                            ['source', '原任务号'],
                            ['recipient', '接收人员'],
                            ['channel', '原渠道'],
                            ['at', '产生时间'],
                          ]
                        : [
                            ['subject', '主题'],
                            ['name', '消息编号'],
                            ['event', '事件编号'],
                            ['recipient', '接收人员'],
                            ['patient_name', '患者姓名'],
                            ['patient', '患者号'],
                            ['source', '原任务号'],
                            ['at', '到达时间'],
                            ['read_at', '阅读时间'],
                          ],
                    )}
                  />
                  {isChannel ? (
                    <>
                      <ProDescriptions
                        dataSource={doc}
                        columns={[
                          { title: '原渠道结果', dataIndex: 'status', render: () => state(doc.status) },
                          {
                            title: '接收绑定',
                            key: 'binding',
                            render: () => (doc.binding_ok ? '当前有效' : '失效或待核验'),
                          },
                          {
                            title: '补发条件',
                            key: 'retry',
                            render: () =>
                              doc.retry?.length
                                ? '原事件已有院内补发留痕'
                                : doc.can_retry
                                  ? '当前允许补发院内消息'
                                  : '当前不能补发，请核对原渠道或接收授权',
                          },
                        ]}
                      />
                      <ProTable<Row>
                        headerTitle="原渠道与院内补发记录"
                        rowKey="name"
                        search={false}
                        options={false}
                        pagination={false}
                        dataSource={[doc, ...(doc.retry || [])]}
                        columns={attempts}
                      />
                      <Button
                        type="primary"
                        disabled={disabled || !doc.can_retry || Boolean(doc.retry?.length)}
                        onClick={() => setOperation({ action: 'retry', doc })}
                      >
                        补发院内消息
                      </Button>
                    </>
                  ) : (
                    <>
                      <ProDescriptions
                        dataSource={doc.task || {}}
                        columns={[
                          ...columns([
                            ['actor_name', '当前责任人员'],
                            ['encounter', '就诊标识'],
                            ['episode', '疗程标识'],
                            ['due', '原截止时间'],
                          ]),
                          {
                            title: '原业务状态',
                            key: 'state',
                            render: () => state(doc.task?.status || doc.status),
                          },
                          {
                            title: '阅读状态',
                            key: 'read',
                            render: () => state(doc.read_at ? 'Read' : 'Unread'),
                          },
                        ]}
                      />
                      <Space wrap>
                        <Button
                          type="primary"
                          disabled={
                            disabled || !(doc.task || doc.target || doc.transfer || doc.assessment_transfer)
                          }
                          onClick={original}
                        >
                          查看原业务
                        </Button>
                        <Button
                          disabled={disabled || Boolean(doc.read_at) || !doc.can_mark_read}
                          onClick={() => setOperation({ action: 'read', ids: [doc.name], rows: [doc] })}
                        >
                          标记已读
                        </Button>
                      </Space>
                      <Tabs
                        items={[
                          {
                            key: 'receipts',
                            label: '渠道尝试',
                            children: (
                              <ProTable<Row>
                                rowKey="name"
                                search={false}
                                options={false}
                                pagination={false}
                                dataSource={doc.attempts}
                                columns={attempts}
                              />
                            ),
                          },
                          {
                            key: 'trace',
                            label: '处理轨迹',
                            children: (
                              <Timeline
                                items={[
                                  ...(doc.attempts || []).map((row: Row) => ({
                                    children: (
                                      <Space>
                                        {row.at}
                                        {row.channel}
                                        {state(row.status)}
                                      </Space>
                                    ),
                                  })),
                                  {
                                    children: doc.read_at
                                      ? `${doc.read_at}　本人标记已读`
                                      : '本人尚未标记已读',
                                  },
                                  {
                                    children: (
                                      <Space>原业务当前状态{state(doc.task?.status || doc.status)}</Space>
                                    ),
                                  },
                                ]}
                              />
                            ),
                          },
                        ]}
                      />
                    </>
                  )}
                </>
              ) : (
                <Empty description="正在读取原消息" />
              )}
            </Drawer>
            <ModalForm<Row>
              key={
                operation ? JSON.stringify([operation.action, operation.ids, operation.doc?.name]) : 'closed'
              }
              title={operation?.action === 'retry' ? '补发院内消息确认' : '阅读确认'}
              open={Boolean(operation)}
              disabled={commands.busy || Boolean(commands.pending)}
              modalProps={{ destroyOnHidden: true, maskClosable: false }}
              onOpenChange={(open) => {
                if (!open && !commands.busy && !commands.pending) setOperation(undefined);
              }}
              onFinish={async (values) => {
                if (!operation) return false;
                return commands.execute(
                  operation.action,
                  operation.action === 'read'
                    ? { ids: operation.ids, confirmed: values.confirmed }
                    : {
                        name: operation.doc.name,
                        version: operation.doc.version,
                        reason: values.reason,
                        confirmed: values.confirmed,
                      },
                  applied,
                );
              }}
            >
              {feedback}
              {operation?.action === 'read' ? (
                <>
                  <Alert
                    type="info"
                    showIcon
                    title={`本次选中${operation.ids.length}条本人消息。`}
                    description="已读只保存阅读时间；临床任务、签署和交接状态由原业务维护。授权变化和已读记录会逐项反馈。"
                  />
                  <ProTable<Row>
                    rowKey="name"
                    search={false}
                    options={false}
                    pagination={{ pageSize: 10 }}
                    dataSource={operation.rows}
                    columns={columns([
                      ['subject', '主题'],
                      ['source', '原任务号'],
                      ['read_at', '原阅读时间'],
                    ])}
                  />
                </>
              ) : (
                <>
                  <ProDescriptions
                    dataSource={operation?.doc}
                    columns={columns([
                      ['event', '原事件'],
                      ['source', '原任务'],
                      ['recipient', '接收人员'],
                      ['status', '原渠道结果'],
                    ])}
                  />
                  <ProFormTextArea
                    name="reason"
                    label="补发原因"
                    rules={[
                      { required: true, message: '请填写补发原因' },
                      { whitespace: true, message: '请填写有效内容' },
                    ]}
                    fieldProps={{ maxLength: 1000, showCount: true }}
                  />
                </>
              )}
              <ProFormCheckbox name="confirmed" rules={confirm}>
                已核对本次消息、接收范围及当前处理条件
              </ProFormCheckbox>
            </ModalForm>
          </>
        )}
      </PageContainer>
    </ProLayout>
  );
}

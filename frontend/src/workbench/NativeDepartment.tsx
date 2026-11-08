import {
  ModalForm,
  PageContainer,
  ProCard,
  type ProColumns,
  ProDescriptions,
  ProFormCheckbox,
  ProFormDatePicker,
  type ProFormInstance,
  ProFormSelect,
  ProLayout,
  ProTable,
  QueryFilter,
} from '@ant-design/pro-components';
import { history, useLocation, useModel } from '@umijs/max';
import {
  Alert,
  App,
  Button,
  Col,
  Drawer,
  Empty,
  Row as GridRow,
  Progress,
  Result,
  Skeleton,
  Space,
  Spin,
  Statistic,
  Tag,
  Typography,
} from 'antd';
import { useCallback, useEffect, useRef, useState } from 'react';
import { navigation, navigationHref } from '../components/navigation';
import { useFollowupCommands } from '../followup/commands';
import { api } from '../services/api';
import type { Bootstrap, Row } from '../services/types';

const call = (method: string, data: Row = {}) => api<Row>('department_workspace_api.' + method, data);
const tabs: Row = {
  patients: '在治患者',
  assessments: '当日评估',
  treatments: '当日治疗',
  overdue: '流程逾期',
  reviews: '医嘱待处理',
  issues: '治疗异常',
  ranking: '人员工作量',
  trend: '近7天趋势',
};
const states: Row = {
  Assigned: '未开始',
  'In Progress': '进行中',
  Completed: '已完成',
  Scheduled: '待执行',
  Accepted: '已接收',
  'Pending Review': '待临床签收',
  'Awaiting Signature': '待医院签章',
  Authorized: '已授权',
  Mismatch: '核验不符',
  Verified: '已核验',
  Cancelled: '已取消',
};
const kinds: Row = { assessment: '评估', treatment: '治疗', nursing: '护理', review: '临床签收' };
const roles = { all: '全部岗位', physician: '康复医师', therapist: '治疗师', nurse: '康复护士' };
const metrics: Row = { assessments: '评估提交量', performance: '治疗工作量', nursing: '护理完成量' };
const fields = (values: [string, string][]) => values.map(([dataIndex, title]) => ({ dataIndex, title }));
const state = (value: string) => (
  <Tag color={value === 'Completed' ? 'success' : value === 'Mismatch' ? 'warning' : 'default'}>
    {states[value] || value || '—'}
  </Tag>
);

export function NativeDepartment() {
  const { initialState, loading, error } = useModel('@@initialState');
  const boot = initialState as Bootstrap | undefined;
  const location = useLocation(),
    query = new URLSearchParams(location.search);
  const { message } = App.useApp();
  const [options, setOptions] = useState<Row>();
  const [scope, setScope] = useState<Row>();
  const [data, setData] = useState<Row>();
  const initial = query.get('view') || '';
  const [tab, setTab] = useState(initial in tabs ? initial : 'patients');
  const [filter, setFilter] = useState<Row>({});
  const [detail, setDetail] = useState<Row>();
  const [facts, setFacts] = useState<Row>();
  const [operation, setOperation] = useState(false);
  const [report, setReport] = useState<Row>();
  const [reading, setReading] = useState(false);
  const [handling, setHandling] = useState(false);
  const [problem, setProblem] = useState('');
  const [fatal, setFatal] = useState('');
  const generation = useRef(0),
    form = useRef<ProFormInstance>(undefined),
    listForm = useRef<ProFormInstance>(undefined);
  const commands = useFollowupCommands('department_workspace_api');
  const allowed = boot?.capabilities.workbench_modules?.includes('02');
  const locked = reading || handling || commands.busy || Boolean(commands.pending) || operation;
  const fail = useCallback(
    (value: unknown) => message.error(value instanceof Error ? value.message : '读取未完成'),
    [message],
  );
  const refresh = useCallback(async () => {
    if (!scope) return;
    const id = ++generation.current;
    setReading(true);
    setProblem('');
    setDetail(undefined);
    setFacts(undefined);
    setReport(undefined);
    try {
      const result = await call('overview', scope);
      if (id === generation.current) {
        setData(result);
        if (!result.can_detail) setTab('trend');
      }
    } catch (e) {
      if (id === generation.current) {
        setData(undefined);
        setProblem(e instanceof Error ? e.message : '统计查询未完成');
      }
    } finally {
      if (id === generation.current) setReading(false);
    }
  }, [scope]);
  const reload = async () => {
    if (!scope) return;
    if (scope.cutoff || scope.snapshot) {
      const current = { ...scope };
      delete current.cutoff;
      delete current.snapshot;
      setScope(current);
    } else await refresh();
  };
  useEffect(() => {
    if (!allowed || !boot) return;
    let active = true;
    const query = new URLSearchParams(location.search);
    call('options')
      .then((value) => {
        if (!active) return;
        setOptions(value);
        setScope({
          company: query.get('company') || (value.companies.length === 1 ? value.companies[0] : ''),
          department: query.get('department') || (value.departments.length === 1 ? value.departments[0] : ''),
          day: query.get('day') || value.now.slice(0, 10),
          period: query.get('period') || 'week',
          ...(query.get('cutoff') ? { cutoff: query.get('cutoff'), snapshot: query.get('snapshot') } : {}),
        });
      })
      .catch((e) => active && setFatal(e.message));
    const revoke = () => {
      generation.current++;
      setData(undefined);
      setDetail(undefined);
      setFacts(undefined);
      setFatal('当前统计授权已变化，请重新核对权限。');
    };
    window.addEventListener('rehab-authority-changed', revoke);
    window.addEventListener('rehab-workbench-authority', revoke);
    return () => {
      active = false;
      generation.current++;
      window.removeEventListener('rehab-authority-changed', revoke);
      window.removeEventListener('rehab-workbench-authority', revoke);
    };
  }, [allowed, boot, location.search]);
  useEffect(() => {
    if (scope?.company && scope.department) void refresh();
  }, [scope, refresh]);
  const changeTab = (value: string, values: Row = {}) => {
    if (locked) return;
    setTab(value);
    setFilter(values);
  };
  const openTask = async (row: Row) => {
    if (locked) return;
    setFacts(undefined);
    setHandling(true);
    try {
      setDetail(await call('detail', { kind: row.kind, name: row.task || row.name, version: row.version }));
    } catch (e) {
      fail(e);
    } finally {
      setHandling(false);
    }
  };
  const go = (path: string, row: Row) => {
    const q = new URLSearchParams({ p: row.patient || '', enc: row.encounter || '', ep: row.episode || '' });
    if (path !== '/02/02') q.set('task', row.name);
    if (row.kind === 'review') q.set('order', row.name);
    if (path === '/04/01') {
      q.set('record', row.name);
      q.set('date', scope?.day || String(row.at).slice(0, 10));
      q.set('company', row.company);
      q.set('department', row.department);
    }
    history.push(path + '?' + q);
  };
  const original = async () => {
    if (!detail || locked) return;
    setHandling(true);
    try {
      const row = await call('detail', { kind: detail.kind, name: detail.name, version: detail.version });
      go(row.issue ? '/04/01' : row.route, row);
    } catch (e) {
      fail(e);
    } finally {
      setHandling(false);
    }
  };
  const showFacts = async (row?: Row) => {
    if (!data || !scope || locked) return;
    setHandling(true);
    try {
      const value = await call('facts', {
        ...scope,
        cutoff: data.cutoff,
        actor: row?.name || '',
        metric: filter.metric || 'assessments',
        ranking_snapshot: data.ranking_snapshot,
      });
      setFacts({ ...value, staff: row?.staff || '全部人员' });
    } catch (e) {
      fail(e);
    } finally {
      setHandling(false);
    }
  };
  const feedback = commands.pending && (
    <Alert
      type="warning"
      showIcon
      title="报表生成结果待确认"
      description={
        <Space wrap>
          <Typography.Text copyable>{commands.pending.request_id}</Typography.Text>
          <Button disabled={commands.busy} loading={commands.busy} onClick={commands.recover}>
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
  const searchColumns: ProColumns<Row>[] = [
    {
      title: tab === 'ranking' ? '人员检索' : '患者 / 业务检索',
      dataIndex: 'search',
      hideInTable: true,
      fieldProps: {
        placeholder: tab === 'ranking' ? '姓名或人员账号' : '姓名、患者号或业务编号',
        maxLength: 100,
      },
      initialValue: filter.search,
    },
    ...(tab === 'ranking'
      ? ([
          {
            title: '当前岗位',
            dataIndex: 'role',
            hideInTable: true,
            valueType: 'select',
            initialValue: filter.role || 'all',
            valueEnum: roles,
          },
          {
            title: '排名指标',
            dataIndex: 'metric',
            hideInTable: true,
            valueType: 'select',
            initialValue: filter.metric || 'assessments',
            valueEnum: metrics,
          },
        ] as ProColumns<Row>[])
      : []),
    ...(tab !== 'ranking' && tab !== 'patients'
      ? ([
          {
            title: '业务状态',
            dataIndex: 'status',
            hideInTable: true,
            valueType: 'select',
            valueEnum: states,
            initialValue: filter.status,
          },
          {
            title: '责任人员',
            dataIndex: 'actor',
            hideInTable: true,
            valueType: 'select',
            initialValue: filter.actor,
            fieldProps: {
              showSearch: true,
              options: [
                ...new Map(
                  (data?.[tab] || [])
                    .filter((r: Row) => r.actor)
                    .map((r: Row) => [r.actor, { value: r.actor, label: r.actor_name }]),
                ).values(),
              ],
            },
          },
        ] as ProColumns<Row>[])
      : []),
  ];
  const taskColumns: ProColumns<Row>[] = [
    ...searchColumns,
    { title: '患者姓名', dataIndex: 'patient_name', search: false, width: 160 },
    { title: '患者号', dataIndex: 'patient', search: false, width: 180 },
    { title: '业务编号', dataIndex: 'name', search: false, width: 180 },
    { title: '类型', dataIndex: 'kind', search: false, render: (_, row) => kinds[row.kind] || row.kind },
    { title: '当前状态', key: 'state', search: false, render: (_, row) => state(row.status) },
    { title: '任务', dataIndex: 'label', search: false, width: 260, ellipsis: true },
    { title: '责任人员', dataIndex: 'actor_name', search: false },
    { title: '安排日期', dataIndex: 'at', search: false },
    { title: '原截止时间', dataIndex: 'due', search: false },
    {
      title: '设备影响',
      key: 'issue',
      search: false,
      render: (_, row) => (row.issue ? <Tag color="warning">停机待改约</Tag> : '—'),
    },
    {
      title: '操作',
      valueType: 'option',
      fixed: 'right',
      width: 120,
      render: (_, row) => [
        <Button key="detail" type="link" disabled={locked} onClick={() => openTask(row)}>
          查看与办理
        </Button>,
      ],
    },
  ];
  const patientColumns: ProColumns<Row>[] = [
    ...searchColumns,
    { title: '患者姓名', dataIndex: 'patient_name', search: false },
    { title: '患者号', dataIndex: 'patient', search: false },
    {
      title: '就诊',
      dataIndex: 'care',
      search: false,
      render: (_, row) => (row.care === 'Inpatient' ? '住院' : row.care === 'Outpatient' ? '门诊' : '待核对'),
    },
    { title: '位置', dataIndex: 'location', search: false },
    { title: '就诊标识', dataIndex: 'encounter', search: false },
    { title: '疗程标识', dataIndex: 'episode', search: false },
    { title: '责任人员', dataIndex: 'actor_name', search: false },
    {
      title: '操作',
      valueType: 'option',
      fixed: 'right',
      width: 100,
      render: (_, row) => [
        <Button key="archive" type="link" disabled={locked} onClick={() => go('/02/02', row)}>
          康复档案
        </Button>,
      ],
    },
  ];
  const rankingColumns: ProColumns<Row>[] = [
    ...searchColumns,
    { title: '排名', dataIndex: 'rank', search: false },
    { title: '姓名', dataIndex: 'staff', search: false },
    {
      title: '当前岗位',
      dataIndex: 'roles',
      search: false,
      render: (_, row) => row.roles.join('、') || '历史岗位待核对',
    },
    { title: '评估提交（份）', dataIndex: 'assessments', search: false, valueType: 'digit' },
    { title: '治疗工作量（折算次）', dataIndex: 'performance', search: false },
    { title: '护理完成（次）', dataIndex: 'nursing', search: false, valueType: 'digit' },
    {
      title: '操作',
      valueType: 'option',
      fixed: 'right',
      width: 130,
      render: (_, row) => [
        <Button key="facts" type="link" disabled={locked} onClick={() => showFacts(row)}>
          查看完成明细
        </Button>,
      ],
    },
  ];
  const rows = (data?.[tab] || []) as Row[];
  let displayed = tab === 'ranking' ? [...(data?.ranking || [])] : [...rows];
  const term = String(filter.search || '')
    .trim()
    .toLowerCase();
  if (term)
    displayed = displayed.filter((row) =>
      ['name', 'task', 'patient', 'patient_name', 'label', 'staff', 'actor_name'].some((key) =>
        String(row[key] || '')
          .toLowerCase()
          .includes(term),
      ),
    );
  if (tab === 'ranking') {
    if (filter.role && filter.role !== 'all')
      displayed = displayed.filter((row) => row.roles.includes(roles[filter.role as keyof typeof roles]));
    const metric = filter.metric || 'assessments';
    displayed.sort((a, b) => Number(b[metric]) - Number(a[metric]) || a.name.localeCompare(b.name));
    displayed = displayed.map((row, i) => ({ ...row, rank: i + 1 }));
    if (data?.metric_available?.[metric] === false) displayed = [];
  } else {
    if (filter.status) displayed = displayed.filter((row) => row.status === filter.status);
    if (filter.actor) displayed = displayed.filter((row) => row.actor === filter.actor);
  }
  if (!boot)
    return error && !loading ? (
      <Result
        status="error"
        title="科室工作台加载失败"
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
      location={{ pathname: '/01/02' }}
      avatarProps={{ title: boot.full_name }}
      menuItemRender={(item, dom) => (
        <a
          href={navigationHref(item.path || '/')}
          onClick={(event) => {
            event.preventDefault();
            if (locked) {
              message.warning('请先完成当前操作或核对原请求');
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
        title="科室工作台"
        breadcrumb={{ items: [{ title: '工作台' }, { title: '科室工作台' }] }}
      >
        {!allowed || fatal ? (
          <Result
            status="403"
            title={fatal || '当前岗位没有科室工作台权限'}
            extra={<Button onClick={() => window.location.reload()}>重新核对权限</Button>}
          />
        ) : !options || !scope ? (
          <Skeleton active />
        ) : (
          <>
            {feedback}
            {problem && (
              <Alert
                type="error"
                showIcon
                title="统计查询未完成"
                description={problem}
                action={
                  <Button disabled={locked} onClick={reload}>
                    重新查询
                  </Button>
                }
              />
            )}
            <QueryFilter<Row>
              key={JSON.stringify(scope)}
              formRef={form}
              initialValues={scope}
              disabled={locked}
              onFinish={async (values) => {
                setFilter({});
                setScope(values);
                return true;
              }}
              onReset={() => {
                setFilter({});
                setScope({
                  company: options.companies.length === 1 ? options.companies[0] : '',
                  department: options.departments.length === 1 ? options.departments[0] : '',
                  day: options.now.slice(0, 10),
                  period: 'week',
                });
              }}
            >
              <ProFormSelect
                name="company"
                label="机构"
                rules={[{ required: true, message: '请选择机构' }]}
                options={options.companies.map((value: string) => ({ label: value, value }))}
              />
              <ProFormSelect
                name="department"
                label="科室"
                rules={[{ required: true, message: '请选择科室' }]}
                options={options.departments.map((value: string) => ({ label: value, value }))}
              />
              <ProFormDatePicker
                name="day"
                label="统计日期"
                rules={[{ required: true, message: '请选择统计日期' }]}
              />
              <ProFormSelect
                name="period"
                label="人员排名周期"
                rules={[{ required: true, message: '请选择周期' }]}
                options={[
                  { value: 'day', label: '当日' },
                  { value: 'week', label: '近7天' },
                  { value: 'month', label: '近30天' },
                ]}
              />
            </QueryFilter>
            {!scope.company || !scope.department ? (
              <Empty description="请选择授权机构和科室后查询" />
            ) : reading && !data ? (
              <Skeleton active />
            ) : (
              data && (
                <Spin spinning={reading || handling}>
                  {!!Object.keys(data.unavailable).length && (
                    <Alert
                      type="warning"
                      showIcon
                      title="部分来源不可用，相关指标不以0代替"
                      description={Object.entries(data.unavailable)
                        .map(([key, value]) => key + '：' + value)
                        .join('；')}
                    />
                  )}
                  <ProDescriptions
                    dataSource={data}
                    columns={fields([
                      ['day', '统计日'],
                      ['cutoff', '完成事实截止'],
                      ['refreshed', '查询时间'],
                      ['timezone', '医院时区'],
                      ['period_start', '排名起始日'],
                      ['period_end', '排名结束日'],
                      ['workload_rule', '工作量口径'],
                    ])}
                  />
                  <Typography.Paragraph type="secondary">{data.basis}</Typography.Paragraph>
                  <GridRow gutter={[16, 16]}>
                    {(
                      [
                        ['patients', '在治患者', '人'],
                        ['assessments', '当日评估安排', '项'],
                        ['treatments', '当日治疗安排', '项'],
                        ['review_pending', '医嘱待处理', '份'],
                      ] as const
                    ).map(([key, title, unit]) => (
                      <Col key={key} xs={24} sm={12} xl={6}>
                        <ProCard title={title}>
                          <Statistic
                            value={data.totals[key] ?? '不可用'}
                            suffix={data.totals[key] === null ? '' : unit}
                          />
                          <Button
                            type="link"
                            disabled={!data.can_detail || data.totals[key] === null || locked}
                            onClick={() => changeTab(key === 'review_pending' ? 'reviews' : key)}
                          >
                            查看明细
                          </Button>
                        </ProCard>
                      </Col>
                    ))}
                  </GridRow>
                  <ProDescriptions
                    dataSource={data.totals}
                    columns={fields([
                      ['assessment_finished', '当日实际提交评估'],
                      ['treatment_finished', '当日实际结束治疗'],
                      ['overdue', '待处理逾期事项'],
                      ['impacted', '受停机影响预约'],
                    ])}
                  />
                  <ProTable<Row>
                    key={tab + JSON.stringify(scope)}
                    formRef={listForm}
                    rowKey="name"
                    search={tab === 'trend' || !data.can_detail ? false : undefined}
                    dataSource={
                      tab === 'trend' ? data.trend.map((row: Row) => ({ ...row, name: row.date })) : displayed
                    }
                    scroll={{ x: 'max-content' }}
                    pagination={tab === 'trend' ? false : { defaultPageSize: 30, showSizeChanger: false }}
                    options={{ reload }}
                    onSubmit={(values) => setFilter(values)}
                    onReset={() => setFilter({})}
                    toolbar={{
                      menu: {
                        type: 'tab',
                        activeKey: tab,
                        items: Object.entries(tabs)
                          .filter(([key]) => data.can_detail || key === 'trend')
                          .map(([key, label]) => ({ key, label })),
                        onChange: (key) => changeTab(String(key)),
                      },
                    }}
                    toolBarRender={() => [
                      <Button
                        key="export"
                        disabled={locked || !data.can_export}
                        onClick={() => setOperation(true)}
                      >
                        生成概览报表
                      </Button>,
                      ...(tab === 'ranking'
                        ? [
                            <Button
                              key="facts"
                              disabled={
                                locked ||
                                !data.ranking_snapshot ||
                                data.metric_available?.[filter.metric || 'assessments'] === false
                              }
                              onClick={() => showFacts()}
                            >
                              全部完成明细
                            </Button>,
                          ]
                        : []),
                    ]}
                    columns={
                      tab === 'patients'
                        ? patientColumns
                        : tab === 'ranking'
                          ? rankingColumns
                          : tab === 'trend'
                            ? [
                                { title: '日期', dataIndex: 'date' },
                                ...(['treatment', 'assessment'] as const).map((key) => ({
                                  title: key === 'treatment' ? '实际结束治疗（次）' : '实际提交评估（份）',
                                  dataIndex: key,
                                  render: (_: unknown, row: Row) =>
                                    row[key] === null ? (
                                      <Tag>来源不可用</Tag>
                                    ) : (
                                      <Progress
                                        percent={
                                          (Number(row[key]) * 100) /
                                          Math.max(
                                            1,
                                            ...data.trend.map((item: Row) => Number(item[key] || 0)),
                                          )
                                        }
                                        format={() => String(row[key]) + (key === 'treatment' ? '次' : '份')}
                                      />
                                    ),
                                })),
                                {
                                  title: '统计范围',
                                  dataIndex: 'partial',
                                  render: (_, row) => (row.partial ? '截至当前时点' : '完整日'),
                                },
                                {
                                  title: '操作',
                                  valueType: 'option',
                                  render: (_, row) => [
                                    <Button
                                      key="day"
                                      type="link"
                                      disabled={locked}
                                      onClick={() => {
                                        form.current?.setFieldsValue({ day: row.date });
                                        setScope({
                                          ...scope,
                                          day: row.date,
                                          cutoff: undefined,
                                          snapshot: undefined,
                                        });
                                      }}
                                    >
                                      查看当日
                                    </Button>,
                                  ],
                                },
                              ]
                            : taskColumns
                    }
                  />
                  {tab === 'trend' && (
                    <Typography.Paragraph type="secondary">
                      每条柱形按该指标近7天峰值缩放，数值为实际结束或提交量。当天尚未结束，不将其当作完整历史日比较。
                    </Typography.Paragraph>
                  )}
                  {tab === 'ranking' && (
                    <Typography.Paragraph type="secondary">
                      完成量按实际提交者、护理完成人统计；治疗归属采用当前核定版本，变更后需刷新。岗位按当前启用角色显示，各类指标分别排名。
                    </Typography.Paragraph>
                  )}
                  {report && (
                    <ProDescriptions
                      title="已生成的概览报表"
                      dataSource={report}
                      columns={[
                        ...fields([
                          ['name', '报表编号'],
                          ['day', '统计日期'],
                          ['cutoff', '数据截止'],
                        ]),
                        {
                          title: '文件',
                          key: 'download',
                          render: () => (
                            <Button
                              type="link"
                              href={
                                '/api/method/rehab.workbench_v15_api.download?name=' +
                                encodeURIComponent(report.name)
                              }
                            >
                              下载CSV
                            </Button>
                          ),
                        },
                      ]}
                    />
                  )}
                </Spin>
              )
            )}
            <Drawer
              open={Boolean(detail)}
              title="原业务核对"
              width={960}
              onClose={() => {
                if (!locked) setDetail(undefined);
              }}
              extra={
                <Button disabled={locked} onClick={() => detail && openTask(detail)}>
                  刷新原记录
                </Button>
              }
            >
              {detail && (
                <>
                  <ProDescriptions
                    dataSource={detail}
                    columns={[
                      ...fields([
                        ['patient_name', '患者姓名'],
                        ['patient', '患者号'],
                        ['name', '业务编号'],
                        ['encounter', '就诊标识'],
                        ['episode', '疗程标识'],
                        ['actor_name', '当前责任人员'],
                        ['label', '业务项目'],
                        ['due', '原截止时间'],
                      ]),
                      { title: '状态', key: 'status', render: () => state(detail.status) },
                    ]}
                  />
                  <Space wrap>
                    <Button type="primary" disabled={locked} onClick={original}>
                      {detail.issue ? '处理受影响排程' : '查看原业务'}
                    </Button>
                    <Button disabled={locked} onClick={() => go('/02/02', detail)}>
                      康复档案
                    </Button>
                    {detail.issue?.work_order && (
                      <Button
                        disabled={locked}
                        onClick={() =>
                          history.push(
                            '/10/02?' +
                              new URLSearchParams({
                                company: detail.company,
                                department: detail.department,
                                record: detail.issue.work_order,
                                device: detail.issue.device,
                                view: 'maintenance',
                              }),
                          )
                        }
                      >
                        查看设备工单
                      </Button>
                    )}
                  </Space>
                  <ProTable<Row>
                    headerTitle="原业务轨迹"
                    rowKey={(row, index) => String(index) + row.at}
                    search={false}
                    options={false}
                    pagination={false}
                    dataSource={detail.history || []}
                    columns={fields([
                      ['at', '时间'],
                      ['label', '事件'],
                      ['actor', '操作人员'],
                    ])}
                  />
                </>
              )}
            </Drawer>
            <Drawer
              open={Boolean(facts)}
              title={(facts?.staff || '') + ' · 实际完成明细'}
              width={1080}
              onClose={() => {
                if (!locked) setFacts(undefined);
              }}
            >
              {facts && (
                <>
                  <ProDescriptions
                    dataSource={facts}
                    columns={fields([
                      ['start', '起始日'],
                      ['end', '结束日'],
                      ['rule', '口径'],
                    ])}
                  />
                  <ProTable<Row>
                    rowKey="name"
                    search={false}
                    options={false}
                    pagination={{ defaultPageSize: 30 }}
                    scroll={{ x: 'max-content' }}
                    dataSource={facts.rows}
                    columns={[
                      ...fields([
                        ['fact_at', '实际完成时间'],
                        ['fact_actor_name', '实际完成人员'],
                        ['patient_name', '患者姓名'],
                        ['patient', '患者号'],
                        ['reference', '完成事实编号'],
                        ['task', '原业务编号'],
                        ['quantity', '数量'],
                        ['unit', '单位'],
                      ]),
                      {
                        title: '操作',
                        valueType: 'option',
                        fixed: 'right',
                        render: (_, row) => [
                          <Button key="detail" type="link" disabled={locked} onClick={() => openTask(row)}>
                            查看原业务
                          </Button>,
                        ],
                      },
                    ]}
                  />
                </>
              )}
            </Drawer>
            <ModalForm<Row>
              title="生成科室概览报表"
              open={operation}
              disabled={commands.busy || Boolean(commands.pending)}
              modalProps={{ destroyOnHidden: true, maskClosable: false }}
              onOpenChange={(value) => {
                if (!commands.busy && !commands.pending) setOperation(value);
              }}
              onFinish={async (values) => {
                if (!scope || !data || !values.confirmed) return false;
                return commands.execute(
                  'report',
                  {
                    company: scope.company,
                    department: scope.department,
                    day: scope.day,
                    cutoff: data.cutoff,
                    snapshot: data.snapshot,
                  },
                  (value) => {
                    setReport(value.report);
                    setOperation(false);
                  },
                );
              }}
            >
              {feedback}
              <ProDescriptions
                dataSource={data}
                columns={fields([
                  ['company', '机构'],
                  ['department', '科室'],
                  ['day', '统计日期'],
                  ['cutoff', '数据截止'],
                ])}
              />
              <ProFormCheckbox
                name="confirmed"
                rules={[
                  {
                    validator: (_: unknown, value: boolean) =>
                      value ? Promise.resolve() : Promise.reject(new Error('请核对后确认')),
                  },
                ]}
              >
                已核对范围、截止时点与不可用来源；报表按本次概览保存
              </ProFormCheckbox>
            </ModalForm>
          </>
        )}
      </PageContainer>
    </ProLayout>
  );
}

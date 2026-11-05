import { FilterOutlined, SearchOutlined } from '@ant-design/icons';
import { ProTable } from '@ant-design/pro-components';
import { useLocation, useModel } from '@umijs/max';
import {
  Alert,
  Card,
  Checkbox,
  DatePicker,
  Empty,
  Form,
  Grid,
  Input,
  Pagination,
  Select,
  Space,
  Tabs,
  Tree,
  Typography,
} from 'antd';
import dayjs from 'dayjs';
import { useEffect, useRef, useState } from 'react';
import type { Row } from '../services/types';
import { AccessRequest } from './actions';
import { FollowupDrawer } from './aftercare';
import {
  SafeButton as Button,
  ClinicalDrawer,
  CompactTable,
  call,
  Loading,
  native,
  patientURL,
  Status,
  stamp,
  text,
  useClinical,
  useRemote,
} from './shared';

const memory = new Map<string, Row>();
const modes = [
  { key: 'current', label: '在治患者' },
  { key: 'outpatient', label: '门诊当日' },
  { key: 'bedside', label: '床旁患者' },
  { key: 'history', label: '已出院' },
];
export function PatientList() {
  const location = useLocation();
  const small = !Grid.useBreakpoint().md;
  const { initialState } = useModel('@@initialState');
  const user = initialState?.user || '';
  const initial = memory.get(user) || {};
  const appliedDefault = useRef(new Set(initial.mode ? [initial.mode] : []));
  const returnScroll = useRef(initial.scroll || 0);
  const restoredScroll = useRef(false);
  const currentView = useRef<Row>({});
  const [mode, setMode] = useState(initial.mode || 'current');
  const [filters, setFilters] = useState<Row>(initial.filters || { sort_by: 'department_entered' });
  const [input, setInput] = useState(filters.search || '');
  const [page, setPage] = useState(initial.page || 1);
  const [advanced, setAdvanced] = useState(false);
  const [accessRequest, setAccessRequest] = useState(false);
  const [columnIds, setColumnIds] = useState<string[]>(initial.columns || []);
  const [followup, setFollowup] = useState<Row>();
  const [discharge, setDischarge] = useState<Row>();
  const [form] = Form.useForm();
  const c = useClinical();
  const options = useRemote(() => call('options'), []);
  const preferences = useRemote(() => call('preferences', { mode }), [mode]);
  const result = useRemote(() => call('patients', { mode, values: filters, page }), [mode, filters, page]);
  const discharged = useRemote(
    () =>
      discharge
        ? call('discharge_details', { patient: discharge.patient, encounter: discharge.encounter_key })
        : Promise.resolve(undefined),
    [discharge?.row_key],
  );
  currentView.current = { mode, filters, page, columns: columnIds };
  useEffect(
    () => () => {
      memory.set(user, { ...currentView.current, scroll: window.scrollY });
    },
    [user],
  );
  useEffect(() => {
    if (result.data && !restoredScroll.current) {
      restoredScroll.current = true;
      requestAnimationFrame(() => window.scrollTo({ top: returnScroll.current }));
    }
  }, [result.data]);
  useEffect(() => {
    memory.set(user, { mode, filters, page, columns: columnIds, scroll: window.scrollY });
  }, [mode, filters, page, columnIds, user]);
  useEffect(() => {
    const state = location.state as Row;
    if (typeof state?.v7Search === 'string') {
      setFilters((v) => ({ ...v, search: state.v7Search }));
      setInput(state.v7Search);
      setPage(1);
    }
  }, [location.state]);
  useEffect(() => {
    if (preferences.data && !columnIds.length) setColumnIds(preferences.data.columns);
  }, [preferences.data, columnIds.length]);
  useEffect(() => {
    const data = preferences.data;
    if (!data || data.mode !== mode || appliedDefault.current.has(mode)) return;
    appliedDefault.current.add(mode);
    const saved = data.default_view && data.views[data.default_view];
    if (saved && saved.mode === mode) {
      setFilters(saved.filters);
      setInput(saved.filters.search || '');
      setColumnIds(saved.columns);
      setPage(1);
    }
  }, [preferences.data, mode]);
  const query = (values: Row) => {
    setFilters(values);
    setPage(1);
  };
  const changeMode = (value: string) => {
    setMode(value);
    setPage(1);
    setColumnIds([]);
    setFilters((v) => ({
      search: v.search || '',
      company: v.company,
      department: v.department,
      team: v.team,
      date: initialState?.date,
      sort_by: value === 'outpatient' ? 'appointment_time' : 'department_entered',
    }));
  };
  const open = (row: Row, tab = '') =>
    c.go(
      patientURL('02', row.patient, row.encounter_key || 'current', row.current_episode?.name || '') +
        (tab ? `&tab=${tab}` : ''),
    );
  const formatFilters = (v: Row) => {
    const value = { ...v };
    delete value.name;
    delete value.make_default;
    delete value.columns;
    for (const k of ['entered_from', 'entered_to', 'discharged_from', 'discharged_to', 'date'])
      if (value[k]) value[k] = dayjs(value[k]).format('YYYY-MM-DD');
    return value;
  };
  const apply = async (save = false) => {
    const values = await form.validateFields();
    const next = formatFilters(values);
    if (save) {
      if (!values.name?.trim()) {
        form.setFields([{ name: 'name', errors: ['请填写个人视图名称'] }]);
        return;
      }
      await call('save_view', {
        name: values.name.trim(),
        values: next,
        mode,
        column_ids: values.columns || columnIds,
        make_default: !!values.make_default,
      });
      preferences.reload();
    }
    setColumnIds(values.columns || columnIds);
    query(next);
    setInput(next.search || '');
    c.setDirty(false);
    setAdvanced(false);
  };
  const tree = [
    {
      key: 'all',
      title: '全部授权患者',
      children: (options.data?.companies || []).map((company: Row) => ({
        key: JSON.stringify(['company', company.name]),
        title: company.name,
        children: (options.data?.departments || []).map((dep: Row) => ({
          key: JSON.stringify(['dep', company.name, dep.name]),
          title: dep.department || dep.name,
          children: (options.data?.teams || [])
            .filter((team: Row) => team.company === company.name && team.department === dep.name)
            .map((team: Row) => ({
              key: JSON.stringify(['team', company.name, dep.name, team.name]),
              title: team.team_name,
            })),
        })),
      })),
    },
  ];
  const schema = preferences.data?.schema || [];
  const selectedColumns = columnIds.length
    ? columnIds
    : schema.filter((s: Row) => s.default).map((s: Row) => s.key);
  const columns: any[] = [
    {
      title: '床位 / 场景',
      key: 'location',
      width: 125,
      render: (_: any, r: Row) =>
        r.encounter?.bed?.bed_name ||
        r.encounter?.bed?.unit_name ||
        r.encounter?.bed?.bed ||
        r.bed?.unit_name ||
        (r.encounter_key?.startsWith('pe:') ? '门诊' : r.encounter?.department || '—'),
    },
    {
      title: '患者',
      key: 'patient',
      width: 190,
      fixed: 'left',
      render: (_: any, r: Row) => (
        <>
          <Typography.Text strong>{r.patient_name}</Typography.Text>
          <div className="patient-subtext">{r.patient}</div>
        </>
      ),
    },
    {
      title: mode === 'history' ? '出院就诊 / 疗程' : '就诊与疗程',
      key: 'encounter',
      width: 220,
      render: (_: any, r: Row) => (
        <>
          <div>{r.encounter_key?.slice(3) || '待选择明确就诊'}</div>
          <div className="patient-subtext">
            {r.current_episode?.name || r.episodes?.map((e: Row) => e.name).join('、') || '尚未建立疗程'}
          </div>
        </>
      ),
    },
    {
      title: '临床信息',
      key: 'clinical',
      width: 200,
      render: (_: any, r: Row) =>
        r.diagnosis_summary?.length ? (
          r.diagnosis_summary.join('、')
        ) : (
          <Typography.Text type="secondary">见本次就诊档案</Typography.Text>
        ),
    },
    {
      title: '责任团队',
      key: 'team',
      width: 160,
      render: (_: any, r: Row) =>
        r.team_names?.join('、') || r.current_episode?.responsible_team_name || '未登记',
    },
    {
      title: '风险核对',
      key: 'risk',
      width: 140,
      render: (_: any, r: Row) => (
        <Button size="small" type="link" onClick={() => open(r, 'risks')}>
          {r.risk_status || '查看风险来源'}
        </Button>
      ),
    },
    {
      title: '疗程状态',
      key: 'course_status',
      width: 130,
      render: (_: any, r: Row) => (
        <Status
          value={
            r.current_episode?.status || r.list_status || (mode === 'history' ? 'Discharged' : 'Unknown')
          }
        />
      ),
    },
    ...(mode === 'outpatient'
      ? [
          {
            title: '预约 / 项目',
            key: 'slots',
            width: 240,
            render: (_: any, r: Row) => (
              <>
                {(r.appointments || r.today_tasks || []).map((t: Row) => (
                  <div key={t.name}>
                    {stamp(t.starts_at || t.appointment_time)} ·{' '}
                    {t.therapy_type || t.appointment_type || text(t.status)}
                  </div>
                ))}
              </>
            ),
          },
        ]
      : []),
    ...(mode === 'bedside' || mode === 'discharge_pending'
      ? [
          {
            title: '当日任务',
            key: 'tasks',
            width: 220,
            render: (_: any, r: Row) => (
              <>
                {r.today_tasks?.map((t: Row) => (
                  <div key={t.name}>
                    {stamp(t.starts_at)} · {t.therapy_type} <Status value={t.status} />
                  </div>
                )) || '当前权限下未取得任务'}
              </>
            ),
          },
        ]
      : []),
    ...(mode === 'history'
      ? [
          {
            title: '出院时间',
            key: 'discharged_at',
            width: 170,
            render: (_: any, r: Row) => stamp(r.encounter?.ends_at),
          },
        ]
      : []),
    ...schema
      .filter(
        (s: Row) =>
          [
            'department',
            'entered_at',
            'admitted_at',
            'sex',
            'age',
            'last_assessment',
            'pending_tasks',
            'checkin',
            'order_status',
            'project',
            'setting',
            'bed',
            'followup_status',
            'episodes',
          ].includes(s.key) && selectedColumns.includes(s.key),
      )
      .map((s: Row) => ({
        title: s.label,
        key: s.key,
        width: 150,
        render: (_: any, r: Row) =>
          ['entered_at', 'admitted_at', 'last_assessment'].includes(s.key)
            ? stamp(r[s.key] || (s.key === 'admitted_at' ? r.encounter?.starts_at : ''))
            : text(
                r[s.key] ??
                  (s.key === 'setting'
                    ? r.encounter_key?.startsWith('pe:')
                      ? 'Outpatient'
                      : 'Inpatient'
                    : s.key === 'bed'
                      ? r.encounter?.bed?.bed_name
                      : s.key === 'project'
                        ? (r.today_tasks || []).map((t: Row) => t.therapy_type)
                        : s.key === 'order_status'
                          ? (r.today_tasks || []).map((t: Row) => t.order_status)
                          : s.key === 'department'
                            ? r.encounter?.department
                            : null),
              ),
      })),
    {
      title: '操作',
      key: 'actions',
      width: mode === 'history' ? 245 : 180,
      fixed: 'right',
      render: (_: any, r: Row) => (
        <Space wrap>
          <Button type="link" size="small" onClick={() => open(r)}>
            {mode === 'history' ? '历史档案' : '全景档案'}
          </Button>
          {mode === 'history' ? (
            <>
              <Button type="link" size="small" onClick={() => setFollowup(r)}>
                院后随访
              </Button>
              <Button type="link" size="small" onClick={() => setDischarge(r)}>
                保留事项
              </Button>
            </>
          ) : (
            <Button
              type="link"
              size="small"
              onClick={() =>
                c.go(patientURL('03', r.patient, r.encounter_key || 'current', r.current_episode?.name || ''))
              }
            >
              疗程
            </Button>
          )}
        </Space>
      ),
    },
  ];
  return (
    <div data-testid="patient-list">
      <Tabs activeKey={mode === 'discharge_pending' ? 'history' : mode} items={modes} onChange={changeMode} />
      <div className="patient-searchbar">
        <Input
          allowClear
          prefix={<SearchOutlined />}
          aria-label="患者检索"
          placeholder="姓名 / 患者号 / 住院号"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onPressEnter={() => query({ ...filters, search: input })}
        />
        <Select
          aria-label="责任团队筛选"
          allowClear
          placeholder="全部授权团队"
          value={filters.team}
          options={options.data?.teams.map((t: Row) => ({ value: t.name, label: t.team_name }))}
          onChange={(team) => query({ ...filters, team })}
        />
        <Select
          aria-label="疗程状态筛选"
          allowClear
          placeholder="全部状态"
          value={filters.status}
          options={[
            { value: 'current', label: '在治' },
            { value: 'paused', label: '暂停' },
            { value: 'ended', label: '已结束' },
          ]}
          onChange={(status) => query({ ...filters, status })}
        />
        {mode === 'outpatient' && (
          <DatePicker
            aria-label="门诊日期"
            value={dayjs(filters.date || initialState?.date)}
            onChange={(v) => v && query({ ...filters, date: v.format('YYYY-MM-DD') })}
          />
        )}
        <Button type="primary" onClick={() => query({ ...filters, search: input })}>
          查询
        </Button>
        <Button
          onClick={() => {
            query({ sort_by: 'department_entered' });
            setInput('');
          }}
        >
          重置
        </Button>
        <Button
          icon={<FilterOutlined />}
          onClick={() => {
            form.setFieldsValue({
              ...filters,
              columns: columnIds,
              ...Object.fromEntries(
                ['date', 'entered_from', 'entered_to', 'discharged_from', 'discharged_to'].map((k) => [
                  k,
                  filters[k] ? dayjs(filters[k]) : undefined,
                ]),
              ),
            });
            setAdvanced(true);
          }}
        >
          高级筛选
        </Button>
        <Typography.Text className="patient-asof" type="secondary">
          更新于 {stamp(result.data?.as_of)}
        </Typography.Text>
      </div>
      <div className={['current', 'history'].includes(mode) ? 'patient-list-layout' : ''}>
        {['current', 'history'].includes(mode) && (
          <Card title="科室与治疗组" size="small" className="patient-org-tree">
            <Tree
              defaultExpandedKeys={['all']}
              treeData={tree}
              onSelect={(keys) => {
                const [kind, company, department, team] =
                  keys[0] && keys[0] !== 'all' ? JSON.parse(String(keys[0])) : ['all'];
                query({ ...filters, company: kind === 'all' ? undefined : company, department, team });
              }}
            />
            <Typography.Paragraph type="secondary">患者范围随当前岗位授权更新</Typography.Paragraph>
          </Card>
        )}
        <Loading busy={result.busy} error={result.error} retry={result.reload}>
          {result.data && (
            <Alert
              className="patient-section-gap"
              type="info"
              showIcon
              title={`当前授权范围 ${result.data.metrics.total} 人 · 住院 ${result.data.metrics.inpatient} 人 · 门诊 ${result.data.metrics.outpatient} 人`}
              description={result.data.count_basis}
            />
          )}
          {small ? (
            <Card title={modes.find((m) => m.key === mode)?.label || '出院后任务'}>
              <CompactTable rows={result.data?.rows} columns={columns} rowKey="row_key" />
              <Pagination
                current={page}
                pageSize={20}
                total={result.data?.total || 0}
                showSizeChanger={false}
                onChange={setPage}
              />
              {!result.data?.rows.length && <Button onClick={() => setAccessRequest(true)}>申请调阅</Button>}
            </Card>
          ) : (
            <ProTable<Row>
              headerTitle={
                mode === 'discharge_pending' ? '出院后保留事项' : modes.find((m) => m.key === mode)?.label
              }
              search={false}
              options={{ reload: result.reload, density: false, setting: false }}
              columns={columns.filter(
                (col) =>
                  ['patient', 'encounter', 'location', 'clinical', 'risk', 'actions'].includes(
                    String(col.key),
                  ) || selectedColumns.includes(String(col.key)),
              )}
              dataSource={result.data?.rows || []}
              rowKey="row_key"
              scroll={{ x: 1250 }}
              pagination={{
                current: page,
                pageSize: 20,
                total: result.data?.total || 0,
                showSizeChanger: false,
                onChange: setPage,
              }}
              toolBarRender={() => [
                <Select
                  key="view"
                  aria-label="个人视图"
                  placeholder="个人视图"
                  allowClear
                  style={{ width: 180 }}
                  options={Object.keys(preferences.data?.views || {}).map((name) => ({
                    value: name,
                    label: name,
                  }))}
                  onChange={(name) => {
                    const view = preferences.data?.views[name];
                    if (view) {
                      setMode(view.mode);
                      setFilters(view.filters);
                      setInput(view.filters.search || '');
                      setColumnIds(view.columns);
                      setPage(1);
                    }
                  }}
                />,
                mode === 'history' && (
                  <Button
                    key="pending"
                    onClick={() => {
                      setMode('discharge_pending');
                      setPage(1);
                    }}
                  >
                    出院后任务
                  </Button>
                ),
              ]}
              locale={{
                emptyText: (
                  <Empty description="当前范围内未找到可见匹配记录">
                    <Space>
                      <Button
                        onClick={() => {
                          query({ sort_by: 'name' });
                          setInput('');
                        }}
                      >
                        清空筛选
                      </Button>
                      <Button onClick={() => changeMode('history')}>查看历史患者</Button>
                      <Button type="link" onClick={() => setAccessRequest(true)}>
                        申请调阅
                      </Button>
                    </Space>
                  </Empty>
                ),
              }}
            />
          )}
        </Loading>
      </div>
      <AccessRequest open={accessRequest} search={input} onClose={() => setAccessRequest(false)} />
      <ClinicalDrawer
        open={advanced}
        title="多条件筛选与保存视图"
        form={form}
        onClose={() => {
          setAdvanced(false);
          c.setDirty(false);
        }}
        footer={
          <>
            <Button
              onClick={async () => {
                await native('patient_list_api.reset_columns', { mode });
                form.resetFields();
                setColumnIds([]);
                preferences.reload();
              }}
            >
              恢复默认字段
            </Button>
            <Button
              onClick={async () => {
                const name = form.getFieldValue('name');
                if (name) {
                  await native('patient_list_api.delete_view', { name });
                  preferences.reload();
                }
              }}
            >
              删除所填个人视图
            </Button>
            <Button onClick={() => form.resetFields()}>重置条件</Button>
            <Button onClick={() => apply(true)}>保存个人视图</Button>
            <Button type="primary" onClick={() => apply()}>
              应用筛选
            </Button>
          </>
        }
      >
        <Form form={form} layout="vertical" onValuesChange={() => c.setDirty(true)}>
          <div className="patient-form-grid">
            <Form.Item name="search" label="患者检索">
              <Input />
            </Form.Item>
            <Form.Item name="care_setting" label="就诊类型">
              <Select
                allowClear
                options={['Inpatient', 'Outpatient', 'Bedside'].map((value) => ({
                  value,
                  label: text(value),
                }))}
              />
            </Form.Item>
            <Form.Item name="company" label="院区 / 机构">
              <Select
                allowClear
                options={options.data?.companies.map((r: Row) => ({ value: r.name, label: r.name }))}
              />
            </Form.Item>
            <Form.Item name="department" label="来源科室">
              <Select
                allowClear
                options={options.data?.departments.map((r: Row) => ({
                  value: r.name,
                  label: r.department || r.name,
                }))}
              />
            </Form.Item>
            <Form.Item name="ward" label="病区 / 床位关键词">
              <Input placeholder="按当前授权床位来源筛选" />
            </Form.Item>
            <Form.Item name="risk" label="风险核对记录">
              <Select
                allowClear
                options={[
                  { value: 'recorded', label: '已登记风险核对' },
                  { value: 'unrecorded', label: '尚未登记风险核对' },
                ]}
              />
            </Form.Item>
            <Form.Item name="team" label="责任团队">
              <Select
                allowClear
                options={options.data?.teams.map((r: Row) => ({ value: r.name, label: r.team_name }))}
              />
            </Form.Item>
            <Form.Item name="status" label="疗程状态">
              <Select
                allowClear
                options={[
                  { value: 'current', label: '在治' },
                  { value: 'paused', label: '暂停' },
                  { value: 'ended', label: '已结束' },
                ]}
              />
            </Form.Item>
            {[
              'entered_from',
              'entered_to',
              ...(mode === 'history' ? ['discharged_from', 'discharged_to'] : []),
            ].map((name, i) => (
              <Form.Item
                key={name}
                name={name}
                label={['入科起始日期', '入科结束日期', '出院起始日期', '出院结束日期'][i]}
              >
                <DatePicker />
              </Form.Item>
            ))}
            <Form.Item name="sort_by" label="排序方式">
              <Select
                options={preferences.data?.sort_options?.map((r: Row) => ({
                  value: r.value || r.key,
                  label: r.label,
                }))}
              />
            </Form.Item>
            <Form.Item name="name" label="保存为个人视图">
              <Input maxLength={60} placeholder="填写视图名称" />
            </Form.Item>
          </div>
          <Form.Item name="columns" label="显示字段">
            <Checkbox.Group
              options={schema.map((s: Row) => ({ value: s.key, label: s.label, disabled: s.required }))}
            />
          </Form.Item>
          <Form.Item name="make_default" valuePropName="checked">
            <Checkbox>设为本人的默认视图</Checkbox>
          </Form.Item>
          <Alert type="info" showIcon title="个人视图只保存条件与列配置，患者范围始终按当前授权重新核验。" />
        </Form>
      </ClinicalDrawer>
      <FollowupDrawer row={followup} onClose={() => setFollowup(undefined)} />
      <ClinicalDrawer
        open={!!discharge}
        title="出院状态更新后的任务处理"
        onClose={() => setDischarge(undefined)}
      >
        <Loading busy={discharged.busy} error={discharged.error}>
          <Alert showIcon title="本次出院已退出在治清单，未结事项与历史继续保留。" />
          <CompactTable
            rows={discharged.data?.rows}
            columns={[
              { title: '业务类别', dataIndex: 'label' },
              { title: '当前事实', dataIndex: 'state' },
              { title: '处理去向', dataIndex: 'next' },
              {
                title: '操作',
                render: (_: any, r: Row) => (
                  <Button type="link" onClick={() => c.go(r.href)}>
                    查看原业务
                  </Button>
                ),
              },
            ]}
          />
        </Loading>
      </ClinicalDrawer>
    </div>
  );
}

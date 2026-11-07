import { PlusOutlined } from '@ant-design/icons';
import {
  type ActionType,
  DrawerForm,
  ModalForm,
  PageContainer,
  type ProColumns,
  ProFormDependency,
  type ProFormInstance,
  ProFormSelect,
  ProFormText,
  ProFormTextArea,
  ProTable,
} from '@ant-design/pro-components';
import { useModel } from '@umijs/max';
import {
  Alert,
  App,
  Button,
  Card,
  Col,
  DatePicker,
  Flex,
  Form,
  Row as GridRow,
  Result,
  Space,
  Tag,
  TimePicker,
} from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { useRef, useState } from 'react';
import { useRemote } from '../patient/shared';
import { api } from '../services/api';
import type { Row } from '../services/types';

const service = 'roster_api';
const required = [{ required: true, message: '请填写或选择' }];
const weekdays = ['星期一', '星期二', '星期三', '星期四', '星期五', '星期六', '星期日'].map(
  (label, value) => ({ label, value }),
);
const kinds = [
  { label: '上班', value: 'Work' },
  { label: '值班', value: 'Duty' },
  { label: '请假', value: 'Leave' },
  { label: '调休', value: 'Rest' },
  { label: '出差', value: 'Travel' },
];

type Choice = { value: string; label: string };
type Template = {
  name: string;
  modified: string;
  plan_title: string;
  company: string;
  department: string;
  starts_on: string;
  ends_on: string;
  enabled: number;
  revision: number;
  people: { therapist: string; evidence?: string }[];
  slots: { weekday: number; start: string; end: string; kind: string; projects: string[] }[];
  staff_choices: Choice[];
  project_choices: Choice[];
  people_count?: number;
  slots_count?: number;
};
type QueryResult<T> = { rows: T[]; total: number };
type Editor = Omit<Template, 'slots' | 'starts_on' | 'ends_on'> & {
  dates: [Dayjs, Dayjs];
  slots: (Omit<Template['slots'][number], 'start' | 'end'> & { times: [Dayjs, Dayjs] })[];
};

const available = (kind: string) => ['Work', 'Duty'].includes(kind);
const date = (value: Dayjs | string) => dayjs(value).format('YYYY-MM-DD');
const clock = (value: string) => dayjs(`2000-01-01T${value}:00`);
const optionsFor = async (
  company: string | undefined,
  kind: 'staff' | 'project',
  search?: string,
  saved: Choice[] = [],
) => {
  if (!company) return [];
  const found = await api<Choice[]>(`${service}.choices`, { company, kind, search });
  return [...new Map([...saved, ...found].map((option) => [option.value, option])).values()];
};

export default function RosterPlans() {
  const { initialState } = useModel('@@initialState');
  if (!initialState?.capabilities.roster_plan_management) {
    return (
      <PageContainer title="排班计划管理">
        <Result status="403" title="当前账号没有排班计划管理权限" />
      </PageContainer>
    );
  }
  return <RosterDirectory today={initialState.date || dayjs().format('YYYY-MM-DD')} />;
}

function RosterDirectory({ today }: { today: string }) {
  const { message } = App.useApp();
  const action = useRef<ActionType>(null);
  const filters = useRef<ProFormInstance | undefined>(undefined);
  const option = useRemote(
    () => api<{ companies: Choice[]; departments: Choice[] }>(`${service}.options`),
    [],
  );
  const [company, setCompany] = useState<string>();
  const [staffSearch, setStaffSearch] = useState('');
  const [editor, setEditor] = useState<Template | 'new'>();
  const [generation, setGeneration] = useState<Template>();
  const [statusTarget, setStatusTarget] = useState<Template>();
  const [history, setHistory] = useState<Template>();
  const staff = useRemote(() => optionsFor(company, 'staff', staffSearch), [company, staffSearch]);
  const [busy, setBusy] = useState<string>();
  const companies = option.data?.companies || [];
  const departments = option.data?.departments || [];
  const template = editor === 'new' ? undefined : editor;
  const notify = (error: unknown) => {
    message.error((error as Error).message);
    return false;
  };
  const open = async (row: Template, mode: 'edit' | 'generate' | 'history') => {
    setBusy(row.name + mode);
    try {
      const full = await api<Template>(`${service}.detail`, { name: row.name });
      if (mode === 'edit') setEditor(full);
      else if (mode === 'generate') setGeneration(full);
      else setHistory(full);
    } catch (error) {
      notify(error);
    } finally {
      setBusy(undefined);
    }
  };
  const columns: ProColumns<Template>[] = [
    { title: '模板名称', dataIndex: 'search', render: (_, row) => row.plan_title },
    {
      title: '机构',
      dataIndex: 'company',
      valueType: 'select',
      fieldProps: { options: companies, showSearch: true },
    },
    {
      title: '科室',
      dataIndex: 'department',
      valueType: 'select',
      fieldProps: { options: departments, showSearch: true },
    },
    {
      title: '适用人员',
      dataIndex: 'therapist',
      valueType: 'select',
      hideInTable: true,
      fieldProps: {
        'aria-label': '筛选适用人员',
        allowClear: true,
        disabled: !company,
        placeholder: '先选择机构',
        showSearch: { filterOption: false, onSearch: setStaffSearch },
        options: staff.data,
        loading: staff.busy,
      },
    },
    {
      title: '有效周次',
      dataIndex: 'week',
      valueType: 'dateWeek',
      hideInTable: true,
      fieldProps: { 'aria-label': '有效周次' },
    },
    { title: '生效日期', dataIndex: 'starts_on', search: false },
    { title: '结束日期', dataIndex: 'ends_on', search: false },
    { title: '人员数', dataIndex: 'people_count', search: false, width: 75 },
    { title: '每周时段', dataIndex: 'slots_count', search: false, width: 88 },
    {
      title: '版本',
      dataIndex: 'revision',
      search: false,
      width: 68,
      render: (_, row) => `V${row.revision}`,
    },
    {
      title: '状态',
      dataIndex: 'enabled',
      width: 85,
      valueType: 'select',
      valueEnum: { 1: '启用', 0: '停用' },
      render: (_, row) => (
        <Tag color={row.enabled ? 'success' : 'default'}>{row.enabled ? '启用' : '停用'}</Tag>
      ),
    },
    {
      title: '操作',
      valueType: 'option',
      width: 290,
      render: (_, row) => (
        <Space wrap>
          <Button
            type="link"
            size="small"
            loading={busy === `${row.name}edit`}
            onClick={() => open(row, 'edit')}
          >
            编辑
          </Button>
          <Button
            type="link"
            size="small"
            loading={busy === `${row.name}history`}
            onClick={() => open(row, 'history')}
          >
            生成记录
          </Button>
          <Button
            type="link"
            size="small"
            disabled={!row.enabled}
            loading={busy === `${row.name}generate`}
            onClick={() => open(row, 'generate')}
          >
            生成明细
          </Button>
          <Button type="link" size="small" danger={!!row.enabled} onClick={() => setStatusTarget(row)}>
            {row.enabled ? '停用' : '启用'}
          </Button>
        </Space>
      ),
    },
  ];
  const initial = template
    ? {
        ...template,
        dates: [dayjs(template.starts_on), dayjs(template.ends_on)],
        slots: template.slots.map((slot) => ({ ...slot, times: [clock(slot.start), clock(slot.end)] })),
      }
    : {
        company,
        dates: [dayjs(today), dayjs(today).add(30, 'day')],
        people: [{}],
        slots: [{ kind: 'Work' }],
      };

  return (
    <PageContainer title="排班计划管理">
      {option.error && <Alert type="error" title={option.error} />}
      <ProTable<Template>
        rowKey="name"
        actionRef={action}
        formRef={filters}
        columns={columns}
        dateFormatter={false}
        search={{ labelWidth: 'auto' }}
        form={{
          onValuesChange: (values) => {
            if ('company' in values) {
              setCompany(values.company);
              setStaffSearch('');
              filters.current?.setFieldValue('therapist', undefined);
            }
          },
        }}
        onReset={() => {
          setCompany(undefined);
          setStaffSearch('');
        }}
        scroll={{ x: 1050 }}
        onRequestError={notify}
        request={async ({ current, pageSize, week, ...filters }) => {
          const result = await api<QueryResult<Template>>(`${service}.directory`, {
            ...filters,
            week: week ? date(week) : undefined,
            page: current,
            page_size: pageSize,
          });
          return { data: result.rows, total: result.total, success: true };
        }}
        toolBarRender={() => [
          <Button key="new" type="primary" icon={<PlusOutlined />} onClick={() => setEditor('new')}>
            新增排班模板
          </Button>,
        ]}
      />
      {editor && (
        <DrawerForm<Editor>
          key={template?.name || 'new'}
          title={template ? `编辑排班模板 · V${template.revision}` : '新增排班模板'}
          open
          dateFormatter={false}
          drawerProps={{ destroyOnHidden: true }}
          initialValues={initial}
          onOpenChange={(open) => {
            if (!open) setEditor(undefined);
          }}
          submitter={{ searchConfig: { submitText: '保存模板' } }}
          onFinish={async (values) => {
            try {
              const result = await api<Template>(
                `${service}.save`,
                {
                  name: template?.name,
                  expected: template?.modified,
                  values: {
                    plan_title: values.plan_title,
                    company: values.company,
                    department: values.department,
                    starts_on: date(values.dates[0]),
                    ends_on: date(values.dates[1]),
                    people: values.people,
                    slots: values.slots.map(({ weekday, times, kind, projects }) => ({
                      weekday,
                      kind,
                      start: times[0].format('HH:mm'),
                      end: times[1].format('HH:mm'),
                      projects: available(kind) ? projects : [],
                    })),
                  },
                },
                true,
              );
              message.success(`已保存模板 V${result.revision}`);
              action.current?.reload();
              return true;
            } catch (error) {
              return notify(error);
            }
          }}
        >
          <ProFormText name="plan_title" label="模板名称" rules={required} fieldProps={{ maxLength: 140 }} />
          <ProFormSelect
            name="company"
            label="机构"
            options={companies}
            rules={required}
            disabled={!!template}
            showSearch
          />
          <ProFormSelect
            name="department"
            label="科室"
            options={departments}
            rules={required}
            disabled={!!template}
            showSearch
          />
          <Form.Item name="dates" label="有效日期" rules={required}>
            <DatePicker.RangePicker />
          </Form.Item>
          <ProFormDependency name={['company']}>
            {({ company }) => (
              <>
                <Form.List name="people">
                  {(fields, { add, remove }) => (
                    <Flex vertical gap="small" align="stretch">
                      {fields.map(({ name, key }) => (
                        <Card
                          key={key}
                          size="small"
                          title={`适用人员 ${name + 1}`}
                          extra={
                            <Button type="link" danger onClick={() => remove(name)}>
                              移除人员
                            </Button>
                          }
                        >
                          <GridRow gutter={16}>
                            <Col xs={24} sm={12}>
                              <ProFormSelect
                                name={[name, 'therapist']}
                                label="治疗师"
                                rules={required}
                                showSearch
                                params={{ company }}
                                request={({ company, keyWords }) =>
                                  optionsFor(company, 'staff', keyWords, template?.staff_choices)
                                }
                              />
                            </Col>
                            <Col xs={24} sm={12}>
                              <ProFormText
                                name={[name, 'evidence']}
                                label="已核验资质依据"
                                tooltip="生成上班、值班时所用的医院资质核验依据"
                                fieldProps={{ maxLength: 140 }}
                              />
                            </Col>
                          </GridRow>
                        </Card>
                      ))}
                      <Button icon={<PlusOutlined />} onClick={() => add()}>
                        添加适用人员
                      </Button>
                    </Flex>
                  )}
                </Form.List>
                <Form.List name="slots">
                  {(fields, { add, remove }) => (
                    <Flex vertical gap="small" align="stretch">
                      {fields.map(({ name, key }) => (
                        <Card
                          key={key}
                          size="small"
                          title={`每周班次 ${name + 1}`}
                          extra={
                            <Button type="link" danger onClick={() => remove(name)}>
                              移除时段
                            </Button>
                          }
                        >
                          <GridRow gutter={16}>
                            <Col xs={24} sm={6}>
                              <ProFormSelect
                                name={[name, 'weekday']}
                                label="星期"
                                options={weekdays}
                                rules={required}
                              />
                            </Col>
                            <Col xs={24} sm={12}>
                              <Form.Item name={[name, 'times']} label="开始和结束时间" rules={required}>
                                <TimePicker.RangePicker
                                  format="HH:mm"
                                  order={false}
                                  placeholder={['开始', '结束']}
                                />
                              </Form.Item>
                            </Col>
                            <Col xs={24} sm={6}>
                              <ProFormSelect
                                name={[name, 'kind']}
                                label="工作类型"
                                options={kinds}
                                rules={required}
                              />
                            </Col>
                          </GridRow>
                          <Form.Item
                            noStyle
                            shouldUpdate={(prev, next) =>
                              prev.slots?.[name]?.kind !== next.slots?.[name]?.kind
                            }
                          >
                            {({ getFieldValue }) =>
                              available(getFieldValue(['slots', name, 'kind'])) && (
                                <ProFormSelect
                                  name={[name, 'projects']}
                                  label="可预约治疗项目"
                                  mode="multiple"
                                  rules={required}
                                  showSearch
                                  params={{ company }}
                                  request={({ company, keyWords }) =>
                                    optionsFor(company, 'project', keyWords, template?.project_choices)
                                  }
                                />
                              )
                            }
                          </Form.Item>
                        </Card>
                      ))}
                      <Button icon={<PlusOutlined />} onClick={() => add({ kind: 'Work' })}>
                        添加班次时段
                      </Button>
                    </Flex>
                  )}
                </Form.List>
              </>
            )}
          </ProFormDependency>
        </DrawerForm>
      )}
      {generation && (
        <ModalForm<{ dates: [Dayjs, Dayjs]; therapists: string[] }>
          title="生成排班明细"
          open
          dateFormatter={false}
          initialValues={{
            dates: Array.from({ length: 2 }, () =>
              dayjs(generation.starts_on > today ? generation.starts_on : today),
            ),
            therapists: generation.people.map((person) => person.therapist),
          }}
          onOpenChange={(open) => {
            if (!open) setGeneration(undefined);
          }}
          submitter={{ searchConfig: { submitText: '确认生成' } }}
          onFinish={async ({ dates, therapists }) => {
            try {
              const receipt = await api<{ created: number; skipped_days: number }>(
                `${service}.generate`,
                {
                  name: generation.name,
                  expected: generation.modified,
                  therapists,
                  starts_on: date(dates[0]),
                  ends_on: date(dates[1]),
                },
                true,
              );
              message.success(`已生成 ${receipt.created} 条明细，跳过 ${receipt.skipped_days} 个人员日期`);
              setHistory(generation);
              return true;
            } catch (error) {
              return notify(error);
            }
          }}
        >
          <Alert
            showIcon
            title={`${generation.plan_title} · V${generation.revision}`}
            description="每次可生成 31 天。已经生成的人员日期保留原班次及原模板版本。"
          />
          <Form.Item name="dates" label="生成日期范围" rules={required}>
            <DatePicker.RangePicker />
          </Form.Item>
          <ProFormSelect
            name="therapists"
            label="适用人员"
            mode="multiple"
            options={generation.staff_choices}
            rules={required}
          />
        </ModalForm>
      )}
      {statusTarget && (
        <ModalForm<{ reason: string }>
          title={statusTarget.enabled ? '停用排班模板' : '启用排班模板'}
          open
          onOpenChange={(open) => {
            if (!open) setStatusTarget(undefined);
          }}
          onFinish={async ({ reason }) => {
            try {
              await api(
                `${service}.set_enabled`,
                {
                  name: statusTarget.name,
                  expected: statusTarget.modified,
                  enabled: statusTarget.enabled ? 0 : 1,
                  reason,
                },
                true,
              );
              action.current?.reload();
              message.success('状态已保存');
              return true;
            } catch (error) {
              return notify(error);
            }
          }}
        >
          <ProFormTextArea name="reason" label="原因" rules={required} fieldProps={{ maxLength: 400 }} />
        </ModalForm>
      )}
      {history && (
        <DrawerForm
          title={`生成记录 · ${history.plan_title}`}
          open
          submitter={false}
          onOpenChange={(open) => {
            if (!open) setHistory(undefined);
          }}
        >
          <ProTable<Row>
            rowKey="name"
            search={false}
            options={false}
            scroll={{ x: 650 }}
            columns={[
              { title: '日期', dataIndex: 'work_date' },
              { title: '治疗师', dataIndex: 'person' },
              { title: '工作类型', dataIndex: 'work_label' },
              {
                title: '开始',
                dataIndex: 'starts_at',
                render: (_, row) => dayjs(row.starts_at).format('HH:mm'),
              },
              { title: '结束', dataIndex: 'ends_at', render: (_, row) => dayjs(row.ends_at).format('HH:mm') },
              {
                title: '治疗项目',
                dataIndex: 'projects',
                render: (_, row) => row.projects.join('、') || '—',
              },
              { title: '模板版本', dataIndex: 'plan_revision', render: (_, row) => `V${row.plan_revision}` },
            ]}
            onRequestError={notify}
            request={async ({ current, pageSize }) => {
              const result = await api<QueryResult<Row>>(`${service}.history`, {
                name: history.name,
                page: current,
                page_size: pageSize,
              });
              return { data: result.rows, total: result.total, success: true };
            }}
          />
        </DrawerForm>
      )}
    </PageContainer>
  );
}

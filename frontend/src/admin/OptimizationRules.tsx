import { PlusOutlined } from '@ant-design/icons';
import {
  type ActionType,
  DrawerForm,
  ModalForm,
  type ProColumns,
  ProDescriptions,
  ProFormDependency,
  ProFormDigit,
  ProFormSelect,
  ProFormText,
  ProFormTextArea,
  ProTable,
} from '@ant-design/pro-components';
import { Alert, App, Button, Drawer, Form, Popconfirm, Space, Tag, TimePicker } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { useRef, useState } from 'react';
import { useRemote } from '../patient/shared';
import { api } from '../services/api';

const endpoint = 'optimization_profile_api';
const required = [{ required: true, message: '请填写或选择' }];
const weekdays = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'].map((label, value) => ({
  value,
  label,
}));
const modes = [
  { label: '尽早安排', value: 'Earliest' },
  { label: '负荷均衡', value: 'Balanced' },
  { label: '自定权重', value: 'Custom' },
];
const dispatch = [
  { label: '个人派工', value: 'Individual' },
  { label: '团队派工', value: 'Team' },
];
const pools = { staff: '候选治疗师', rooms: '候选治疗场地', equipment: '候选设备' } as const;
type Pool = keyof typeof pools;
const poolNames = Object.keys(pools) as Pool[];
type Option = { value: string; label: string };
type Configuration = Record<Pool, string[]> & {
  daily_start: string;
  daily_end: string;
  weekdays: number[];
  grid: number;
  mode: string;
  assignment_mode: string;
  time_weight: number;
  load_weight: number;
  seconds: number;
  min_duration: number;
  max_duration: number;
};
type Profile = {
  name: string;
  rule_title: string;
  company: string;
  department: string;
  modified: string;
  revision: number;
  enabled: number;
  status_reason?: string;
  can_delete?: boolean;
};
type Detail = Profile & { configuration: Configuration; choices: Record<Pool, Option[]> };
type Editor = Omit<Configuration, 'daily_start' | 'daily_end'> & {
  rule_title: string;
  company: string;
  department: string;
  window: [Dayjs, Dayjs];
};
const defaults: Configuration = {
  daily_start: '08:00',
  daily_end: '18:00',
  weekdays: [0, 1, 2, 3, 4],
  grid: 15,
  mode: 'Balanced',
  assignment_mode: 'Individual',
  time_weight: 1,
  load_weight: 1,
  seconds: 10,
  min_duration: 5,
  max_duration: 720,
  staff: [],
  rooms: [],
  equipment: [],
};
const clock = (value: string) => dayjs(`2000-01-01T${value}:00`);

function initialValues(detail?: Detail) {
  const { daily_start, daily_end, ...config } = detail?.configuration || defaults;
  return {
    ...config,
    rule_title: detail?.rule_title,
    company: detail?.company,
    department: detail?.department,
    window: [clock(daily_start), clock(daily_end)],
  };
}

export default function OptimizationRules() {
  const { message } = App.useApp();
  const action = useRef<ActionType>(null);
  const [editor, setEditor] = useState<Detail | 'new'>();
  const [status, setStatus] = useState<Profile>();
  const [detail, setDetail] = useState<Detail>();
  const [busy, setBusy] = useState('');
  const option = useRemote(
    () => api<{ companies: Option[]; departments: Option[] }>(`${endpoint}.options`),
    [],
  );
  const companies = option.data?.companies || [];
  const departments = option.data?.departments || [];
  const edited = editor === 'new' ? undefined : editor;

  const notify = (error: unknown) => {
    message.error((error as Error).message);
    return false;
  };
  const open = async (row: Profile, edit: boolean) => {
    setBusy(row.name + edit);
    try {
      const full = await api<Detail>(`${endpoint}.detail`, { name: row.name });
      if (edit) setEditor(full);
      else setDetail(full);
    } catch (error) {
      notify(error);
    } finally {
      setBusy('');
    }
  };
  const columns: ProColumns<Profile>[] = [
    { title: '规则名称', dataIndex: 'search', render: (_, row) => row.rule_title },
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
      title: '状态',
      dataIndex: 'enabled',
      valueType: 'select',
      valueEnum: { 0: '停用', 1: '启用' },
      render: (_, row) => (
        <Tag color={row.enabled ? 'success' : 'default'}>{row.enabled ? '启用' : '停用'}</Tag>
      ),
    },
    { title: '版本', dataIndex: 'revision', search: false, render: (_, row) => `V${row.revision}` },
    { title: '更新时间', dataIndex: 'modified', valueType: 'dateTime', search: false },
    {
      title: '操作',
      valueType: 'option',
      render: (_, row) => (
        <Space>
          <Button type="link" loading={busy === row.name + false} onClick={() => open(row, false)}>
            查看
          </Button>
          <Button type="link" loading={busy === row.name + true} onClick={() => open(row, true)}>
            编辑
          </Button>
          <Button type="link" onClick={() => setStatus(row)}>
            {row.enabled ? '停用' : '启用'}
          </Button>
          {row.can_delete && (
            <Popconfirm
              title="删除这条未使用的规则？"
              okText="删除"
              onConfirm={async () => {
                try {
                  await api(`${endpoint}.delete`, { name: row.name, expected: row.modified }, true);
                  message.success('规则已删除');
                  action.current?.reload();
                } catch (error) {
                  notify(error);
                }
              }}
            >
              <Button type="link" danger>
                删除
              </Button>
            </Popconfirm>
          )}
        </Space>
      ),
    },
  ];
  return (
    <>
      {!!option.error && <Alert type="error" showIcon title={option.error} />}
      <ProTable<Profile>
        rowKey="name"
        actionRef={action}
        columns={columns}
        scroll={{ x: 'max-content' }}
        request={async ({ current, pageSize, search, enabled, company, department }) => {
          try {
            const result = await api<{ rows: Profile[]; total: number }>(`${endpoint}.directory`, {
              page: current,
              page_size: pageSize,
              search,
              enabled,
              company,
              department,
            });
            return { data: result.rows, total: result.total, success: true };
          } catch (error) {
            notify(error);
            return { data: [], total: 0, success: false };
          }
        }}
        toolBarRender={() => [
          <Button key="new" type="primary" icon={<PlusOutlined />} onClick={() => setEditor('new')}>
            新增规则
          </Button>,
        ]}
      />
      {editor && (
        <DrawerForm<Editor>
          title={edited ? '编辑智能排程规则' : '新增智能排程规则'}
          open
          dateFormatter={false}
          drawerProps={{ size: 720, onClose: () => setEditor(undefined) }}
          initialValues={initialValues(edited)}
          submitter={{ searchConfig: { submitText: '保存规则' } }}
          onFinish={async ({ rule_title, company, department, window, ...config }) => {
            try {
              await api(
                `${endpoint}.save`,
                {
                  name: edited?.name,
                  expected: edited?.modified,
                  values: {
                    rule_title,
                    company,
                    department,
                    configuration: {
                      ...config,
                      daily_start: window[0].format('HH:mm'),
                      daily_end: window[1].format('HH:mm'),
                    },
                  },
                },
                true,
              );
              message.success(edited ? '规则已更新' : '规则已新增，请核对后启用');
              setEditor(undefined);
              action.current?.reload();
              return true;
            } catch (error) {
              return notify(error);
            }
          }}
        >
          <ProFormText name="rule_title" label="规则名称" rules={required} fieldProps={{ maxLength: 140 }} />
          <ProFormSelect
            name="company"
            label="机构"
            options={companies}
            disabled={!!edited}
            rules={required}
          />
          <ProFormSelect
            name="department"
            label="科室"
            options={departments}
            disabled={!!edited}
            rules={required}
          />
          <Form.Item name="window" label="每日可安排时段" rules={required}>
            <TimePicker.RangePicker format="HH:mm" order={false} />
          </Form.Item>
          <ProFormSelect
            name="weekdays"
            label="允许排程的星期"
            mode="multiple"
            options={weekdays}
            rules={required}
          />
          <ProFormSelect name="assignment_mode" label="派工方式" options={dispatch} rules={required} />
          <ProFormSelect name="mode" label="排程目标" options={modes} rules={required} />
          <ProFormDependency name={['mode']}>
            {({ mode }) =>
              mode === 'Custom' && (
                <>
                  <ProFormDigit name="time_weight" label="尽早安排权重" min={0} max={100} rules={required} />
                  <ProFormDigit name="load_weight" label="负荷均衡权重" min={0} max={100} rules={required} />
                </>
              )
            }
          </ProFormDependency>
          <ProFormSelect
            name="grid"
            label="排程步长"
            options={[5, 10, 15, 30, 60].map((value) => ({ value, label: `${value} 分钟` }))}
            rules={required}
          />
          <ProFormDigit name="seconds" label="求解时限（秒）" min={1} max={15} rules={required} />
          <ProFormDigit name="min_duration" label="最短治疗时长（分钟）" min={5} max={720} rules={required} />
          <ProFormDigit name="max_duration" label="最长治疗时长（分钟）" min={5} max={720} rules={required} />
          <Alert
            type="info"
            showIcon
            title="资源范围留空时，系统按项目资质、实际排班和资源可用性选取候选。"
          />
          <ProFormDependency name={['company', 'department']}>
            {({ company, department }) =>
              poolNames.map((kind) => (
                <ProFormSelect
                  key={kind}
                  name={kind}
                  label={pools[kind]}
                  mode="multiple"
                  disabled={!company || !department}
                  params={{ company, department }}
                  request={async ({ company: selectedCompany, department: selectedDepartment, keyWords }) => {
                    if (!selectedCompany || !selectedDepartment) return [];
                    try {
                      const rows = await api<Option[]>(`${endpoint}.choices`, {
                        company: selectedCompany,
                        department: selectedDepartment,
                        kind,
                        search: keyWords,
                      });
                      return [
                        ...new Map(
                          [...(edited?.choices[kind] || []), ...rows].map((item) => [item.value, item]),
                        ).values(),
                      ];
                    } catch (error) {
                      notify(error);
                      return edited?.choices[kind] || [];
                    }
                  }}
                  showSearch
                  fieldProps={{ maxCount: 30 }}
                />
              ))
            }
          </ProFormDependency>
        </DrawerForm>
      )}
      {status && (
        <ModalForm<{ reason: string }>
          open
          title={status.enabled ? '停用排程规则' : '启用排程规则'}
          modalProps={{ onCancel: () => setStatus(undefined) }}
          submitter={{ searchConfig: { submitText: status.enabled ? '确认停用' : '确认启用' } }}
          onFinish={async ({ reason }) => {
            try {
              await api(
                `${endpoint}.set_enabled`,
                {
                  name: status.name,
                  expected: status.modified,
                  enabled: status.enabled ? 0 : 1,
                  reason,
                },
                true,
              );
              message.success(status.enabled ? '规则已停用' : '规则已启用');
              setStatus(undefined);
              action.current?.reload();
              return true;
            } catch (error) {
              return notify(error);
            }
          }}
        >
          <Alert type="info" showIcon title="本次操作影响后续试算。历史方案继续使用生成时的规则快照。" />
          <ProFormTextArea name="reason" label="操作原因" rules={required} fieldProps={{ maxLength: 500 }} />
        </ModalForm>
      )}
      <Drawer title={detail?.rule_title} open={!!detail} size={620} onClose={() => setDetail(undefined)}>
        {detail && (
          <ProDescriptions<Detail>
            column={1}
            dataSource={detail}
            columns={[
              { title: '机构', dataIndex: 'company' },
              { title: '科室', dataIndex: 'department' },
              { title: '版本', render: () => `V${detail.revision} · ${detail.enabled ? '启用' : '停用'}` },
              { title: '最近启停原因', dataIndex: 'status_reason' },
              {
                title: '每日时段',
                render: () => `${detail.configuration.daily_start} 至 ${detail.configuration.daily_end}`,
              },
              {
                title: '星期',
                render: () => detail.configuration.weekdays.map((value) => weekdays[value]?.label).join('、'),
              },
              {
                title: '派工方式',
                render: () =>
                  dispatch.find((item) => item.value === detail.configuration.assignment_mode)?.label,
              },
              {
                title: '排程目标',
                render: () => modes.find((item) => item.value === detail.configuration.mode)?.label,
              },
              {
                title: '步长和求解时限',
                render: () => `${detail.configuration.grid} 分钟 / ${detail.configuration.seconds} 秒`,
              },
              {
                title: '时长范围',
                render: () =>
                  `${detail.configuration.min_duration} 至 ${detail.configuration.max_duration} 分钟`,
              },
              ...poolNames.map((kind) => ({
                title: pools[kind],
                render: () =>
                  detail.configuration[kind]
                    .map((name) => detail.choices[kind].find((item) => item.value === name)?.label || name)
                    .join('、') || '所有符合条件的资源',
              })),
            ]}
          />
        )}
      </Drawer>
    </>
  );
}

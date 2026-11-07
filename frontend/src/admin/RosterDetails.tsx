import { SwapOutlined } from '@ant-design/icons';
import {
  type ActionType,
  ModalForm,
  type ProColumns,
  ProDescriptions,
  ProFormText,
  ProFormTextArea,
  ProTable,
} from '@ant-design/pro-components';
import { Alert, App, Button, Drawer, Form, Space, Tag, TimePicker } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { useRef, useState } from 'react';
import { useRemote } from '../patient/shared';
import { api } from '../services/api';

const service = 'roster_detail_api';
const required = [{ required: true, message: '请填写此项' }];
const kinds = { Work: '上班', Duty: '值班', Leave: '请假', Rest: '调休', Travel: '出差' };
const actions = { Adjust: '调整时段', Disable: '停用', Enable: '启用', Swap: '换班' };

type Choice = { value: string; label: string };
type Slot = {
  name: string;
  plan_title: string;
  plan_revision: number;
  company: string;
  department: string;
  therapist: string;
  person: string;
  work_date: string;
  starts_at: string;
  ends_at: string;
  work_kind: keyof typeof kinds;
  enabled: number;
  modified: string;
  operator: string;
  projects: string[];
  available_minutes: number;
  hr_impacts: { kind: string; start: string; end: string; uncertain: boolean }[];
};
type Event = {
  name: string;
  occurred_at: string;
  operator: string;
  action: keyof typeof actions;
  reason: string;
  previous_person?: string;
  person?: string;
};
type Detail = { slot: Slot; events: Event[] };
type Mode = 'adjust' | 'enabled' | 'swap';
type FormValues = {
  reason: string;
  times?: [Dayjs, Dayjs];
  first_evidence?: string;
  second_evidence?: string;
};

const time = (value: string) => dayjs(value).format('HH:mm');
const slotText = (row: Slot) =>
  [row.person, row.work_date, time(row.starts_at), '至', time(row.ends_at)].join(' ');

export default function RosterDetails({ today, canGenerate }: { today: string; canGenerate: boolean }) {
  const { message } = App.useApp();
  const action = useRef<ActionType>(null);
  const [selected, setSelected] = useState<Slot[]>([]);
  const [editor, setEditor] = useState<{ mode: Mode; rows: Slot[] }>();
  const [detail, setDetail] = useState<Detail>();
  const [reading, setReading] = useState<string>();
  const options = useRemote(
    () => api<{ companies: Choice[]; departments: Choice[] }>(`${service}.options`),
    [],
  );
  const error = (err: unknown) => {
    message.error((err as Error).message);
    return false;
  };
  const show = async (row: Slot) => {
    setReading(row.name);
    try {
      setDetail(await api<Detail>(`${service}.detail`, { name: row.name }));
    } catch (err) {
      error(err);
    } finally {
      setReading(undefined);
    }
  };
  const columns: ProColumns<Slot>[] = [
    { title: '日期范围', dataIndex: 'dates', hideInTable: true, valueType: 'dateRange' },
    { title: '治疗师姓名', dataIndex: 'staff_search', render: (_, row) => row.person },
    { title: '工作类型', dataIndex: 'work_kind', valueType: 'select', valueEnum: kinds },
    {
      title: '机构',
      dataIndex: 'company',
      valueType: 'select',
      fieldProps: { options: options.data?.companies, showSearch: true },
    },
    {
      title: '科室',
      dataIndex: 'department',
      valueType: 'select',
      fieldProps: { options: options.data?.departments, showSearch: true },
    },
    { title: '班次日期', dataIndex: 'work_date', search: false, width: 105 },
    {
      title: '时段',
      dataIndex: 'starts_at',
      search: false,
      width: 115,
      render: (_, row) => `${time(row.starts_at)} 至 ${time(row.ends_at)}`,
    },
    {
      title: '治疗项目',
      dataIndex: 'projects',
      search: false,
      ellipsis: true,
      renderText: (projects: string[]) => projects.join('、') || '—',
    },
    {
      title: '状态',
      dataIndex: 'enabled',
      width: 80,
      valueType: 'select',
      valueEnum: { 0: '停用', 1: '启用' },
      render: (_, row) => (
        <Tag color={row.enabled ? 'success' : 'default'}>{row.enabled ? '启用' : '停用'}</Tag>
      ),
    },
    {
      title: '可约分钟',
      dataIndex: 'available_minutes',
      search: false,
      width: 100,
      render: (_, row) =>
        row.hr_impacts.length ? (
          <Tag color="warning">{row.available_minutes} · 人事缺勤</Tag>
        ) : (
          row.available_minutes
        ),
    },
    {
      title: '操作',
      valueType: 'option',
      width: 205,
      render: (_, row) => (
        <Space wrap>
          <Button type="link" size="small" loading={reading === row.name} onClick={() => show(row)}>
            详情
          </Button>
          <Button
            type="link"
            size="small"
            disabled={!row.enabled}
            onClick={() => setEditor({ mode: 'adjust', rows: [row] })}
          >
            调整时段
          </Button>
          <Button
            type="link"
            size="small"
            danger={!!row.enabled}
            onClick={() => setEditor({ mode: 'enabled', rows: [row] })}
          >
            {row.enabled ? '停用' : '启用'}
          </Button>
        </Space>
      ),
    },
  ];
  const first = editor?.rows[0];
  const second = editor?.rows[1];
  const title =
    editor?.mode === 'adjust'
      ? '调整班次时段'
      : editor?.mode === 'swap'
        ? '确认换班'
        : first?.enabled
          ? '停用班次'
          : '启用班次';
  const submit = async (values: FormValues) => {
    if (!first || !editor) return false;
    try {
      const base = { name: first.name, expected: first.modified, reason: values.reason };
      if (editor.mode === 'adjust' && values.times) {
        const [start, end] = values.times.map((item) => item.format('HH:mm'));
        await api(
          `${service}.adjust`,
          {
            ...base,
            starts_at: `${first.work_date} ${start}`,
            ends_at: `${first.work_date} ${end}`,
          },
          true,
        );
      } else if (editor.mode === 'enabled') {
        await api(`${service}.set_enabled`, { ...base, enabled: first.enabled ? 0 : 1 }, true);
      } else if (editor.mode === 'swap' && second) {
        await api(
          `${service}.swap`,
          {
            first: first.name,
            first_expected: first.modified,
            second: second.name,
            second_expected: second.modified,
            reason: values.reason,
            first_evidence: values.first_evidence,
            second_evidence: values.second_evidence,
          },
          true,
        );
      }
      message.success('排班明细已更新');
      setEditor(undefined);
      setSelected([]);
      action.current?.reload();
      return true;
    } catch (err) {
      return error(err);
    }
  };
  return (
    <>
      {options.error && <Alert type="error" title={options.error} />}
      <ProTable<Slot>
        rowKey="name"
        actionRef={action}
        columns={columns}
        scroll={{ x: 1100 }}
        dateFormatter={false}
        search={{ labelWidth: 'auto', defaultCollapsed: false }}
        form={{ initialValues: { dates: [dayjs(today), dayjs(today).add(14, 'day')] } }}
        onRequestError={error}
        request={async ({ current, pageSize, dates, ...filters }) => {
          const result = await api<{ rows: Slot[]; total: number }>(`${service}.directory`, {
            ...filters,
            starts_on: dates ? dayjs(dates[0]).format('YYYY-MM-DD') : today,
            ends_on: dayjs(dates?.[1] || dayjs(today).add(14, 'day')).format('YYYY-MM-DD'),
            page: current,
            page_size: pageSize,
          });
          return { data: result.rows, total: result.total, success: true };
        }}
        rowSelection={{
          selectedRowKeys: selected.map((row) => row.name),
          hideSelectAll: true,
          onChange: (_, rows) => setSelected(rows),
          getCheckboxProps: (row) => ({
            disabled:
              !row.enabled ||
              !['Work', 'Duty'].includes(row.work_kind) ||
              (selected.length >= 2 && !selected.some((item) => item.name === row.name)),
            'aria-label': `选择 ${slotText(row)}`,
          }),
        }}
        onSubmit={() => setSelected([])}
        onReset={() => setSelected([])}
        tableAlertRender={false}
        toolBarRender={() => [
          <Button
            key="swap"
            type="primary"
            icon={<SwapOutlined />}
            disabled={selected.length !== 2}
            onClick={() => setEditor({ mode: 'swap', rows: selected })}
          >
            换班
          </Button>,
          ...(canGenerate
            ? [
                <Button key="generate" href="/rehab/12/15">
                  从模板生成
                </Button>,
              ]
            : []),
        ]}
      />
      {editor && first && (
        <ModalForm<FormValues>
          title={title}
          open
          dateFormatter={false}
          modalProps={{ onCancel: () => setEditor(undefined) }}
          onOpenChange={(open) => {
            if (!open) setEditor(undefined);
          }}
          initialValues={
            editor.mode === 'adjust' ? { times: [dayjs(first.starts_at), dayjs(first.ends_at)] } : {}
          }
          submitter={{ searchConfig: { submitText: '保存变更' } }}
          onFinish={submit}
        >
          <Alert showIcon title={slotText(first)} description={second ? slotText(second) : undefined} />
          {editor.mode === 'adjust' && (
            <Form.Item name="times" label="新班次时段" rules={required}>
              <TimePicker.RangePicker format="HH:mm" order={false} placeholder={['开始', '结束']} />
            </Form.Item>
          )}
          {second && (
            <>
              <ProFormText
                name="first_evidence"
                label={`接替第一班次的资质依据 · ${second.person}`}
                rules={required}
                fieldProps={{ maxLength: 140 }}
              />
              <ProFormText
                name="second_evidence"
                label={`接替第二班次的资质依据 · ${first.person}`}
                rules={required}
                fieldProps={{ maxLength: 140 }}
              />
            </>
          )}
          <ProFormTextArea name="reason" label="变更原因" rules={required} fieldProps={{ maxLength: 400 }} />
        </ModalForm>
      )}
      {detail && (
        <Drawer title="排班明细" size={800} open onClose={() => setDetail(undefined)}>
          <ProDescriptions<Slot>
            column={2}
            dataSource={detail.slot}
            columns={[
              { title: '治疗师', dataIndex: 'person' },
              { title: '工作类型', dataIndex: 'work_kind', valueEnum: kinds },
              { title: '时段', dataIndex: 'starts_at', render: (_, row) => slotText(row) },
              {
                title: '模板版本',
                dataIndex: 'plan_title',
                render: (_, row) => `${row.plan_title} · V${row.plan_revision}`,
              },
              {
                title: '治疗项目',
                dataIndex: 'projects',
                render: (_, row) => row.projects.join('、') || '—',
              },
              { title: '最近操作人', dataIndex: 'operator' },
            ]}
          />
          {detail.slot.hr_impacts.length > 0 && (
            <Alert
              type="warning"
              showIcon
              title={`人事缺勤影响班次，剩余可约 ${detail.slot.available_minutes} 分钟`}
              description={detail.slot.hr_impacts
                .map(
                  (item) =>
                    `${item.kind} ${time(item.start)} 至 ${time(item.end)}${item.uncertain ? '（具体时段待核对）' : ''}`,
                )
                .join('、')}
              action={
                <Button
                  href={`/rehab/04/01?${new URLSearchParams({ date: detail.slot.work_date, company: detail.slot.company, view: 'hr', scope: 'visible' })}`}
                >
                  查看待改派
                </Button>
              }
            />
          )}
          <ProTable<Event>
            headerTitle="变更记录"
            rowKey="name"
            search={false}
            options={false}
            pagination={false}
            dataSource={detail.events}
            columns={[
              { title: '时间', dataIndex: 'occurred_at' },
              { title: '操作人', dataIndex: 'operator' },
              { title: '操作', dataIndex: 'action', render: (_, row) => actions[row.action] },
              { title: '变更原因', dataIndex: 'reason' },
              {
                title: '换班',
                dataIndex: 'person',
                render: (_, row) => (row.person ? `${row.previous_person} → ${row.person}` : '—'),
              },
            ]}
          />
        </Drawer>
      )}
    </>
  );
}

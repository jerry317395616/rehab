import {
  Alert,
  App,
  Button,
  Card,
  Checkbox,
  Drawer,
  Form,
  Input,
  InputNumber,
  Select,
  Space,
  Statistic,
  Table,
  Tag,
  Typography,
} from 'antd';
import type { ReactNode } from 'react';
import { createContext, useContext, useEffect, useRef, useState } from 'react';
import { api, ApiError, newRequestID } from '../services/api';
import { useClinical } from '../patient/shared';
import type { Row } from '../services/types';

export { Loading, useRemote } from '../patient/shared';
export type { Row } from '../services/types';
export const V13 = <T = Row>(method: string, args: Row, write = false) =>
  api<T>(`operations_v13_api.${method}`, args, write);
export async function loadCompleteQueue(args: Row): Promise<Row> {
  const rows: Row[] = [];
  let first: Row | undefined;
  for (let page = 1; page <= 100; page += 1) {
    const value = await V13('queue', { ...args, page });
    first ||= value;
    if (typeof first.total === 'number' && typeof value.total === 'number' && first.total !== value.total)
      throw new Error('业务列表已变化，请刷新后重新查询。');
    rows.push(...(value.rows || []));
    if (new Set(rows.map((row) => row.name)).size !== rows.length)
      throw new Error('业务列表顺序已变化，请刷新后重新查询。');
    if (!value.has_more) return { ...first, rows, total: rows.length, page: 1, has_more: false };
  }
  throw new Error('业务记录超过完整在线范围，请缩小机构或查询条件。');
}
export const OperationsHeading = createContext<((title: string) => void) | undefined>(undefined);

export type Context = {
  section: string;
  company: string;
  department: string;
  start: string;
  end: string;
  search: string;
  refresh: number;
  now: string;
  user: string;
  canWrite: boolean;
  equipmentCategories?: string[];
  canCreateEquipmentCategory?: boolean;
  deviceIdentityReady?: boolean;
  devicePacketsReady?: boolean;
  scope: Row;
  reload: () => void;
  navigate: (path: string, context?: Row) => void;
};

const states: Record<string, string> = {
  Active: '有效',
  Open: '待处理',
  Draft: '草稿',
  Queued: '生成中',
  Complete: '已生成',
  Failed: '核对未通过',
  Cancelled: '已取消',
  Returned: '已退回',
  Published: '已发布',
  Sealed: '已封存',
  Approved: '已批准',
  'Pending Review': '待独立审核',
  'In Review': '待审核',
  'Awaiting Activation': '待启用',
  Retired: '已报废',
  Repairing: '维修中',
  'Awaiting Verification': '待恢复验证',
  Closed: '已关闭',
  Passed: '合格',
  Isolated: '已隔离',
  Linked: '已关联',
  Received: '已接收',
  Collecting: '采集中',
  Ended: '已结束',
  Superseded: '历史版本',
  Accepted: '已验收',
  Ready: '可输出',
  Partial: '部分成功',
};

export function Status({ value }: { value: string }) {
  if (!value) return <>—</>;
  const color = ['Failed', 'Isolated', 'Returned', '不可安排', '已报废'].includes(value)
    ? 'red'
    : ['Passed', 'Active', 'Complete', 'Accepted', 'Published', '可安排', 'Approved'].includes(value)
      ? 'green'
      : 'blue';
  return <Tag color={color}>{states[value] || value}</Tag>;
}

export function Head({ title, detail }: { title?: string; detail?: string }) {
  const reportHeading = useContext(OperationsHeading);
  useEffect(() => {
    if (title) reportHeading?.(title);
  }, [reportHeading, title]);
  return (
    <div className="v13-title">
      {!reportHeading && <Typography.Title level={4}>{title}</Typography.Title>}
      {detail && <Typography.Text type="secondary">{detail}</Typography.Text>}
    </div>
  );
}

export function Footer({ children }: { children: ReactNode }) {
  return (
    <footer className="v13-actions">
      <Typography.Text type="secondary">按当前授权范围办理</Typography.Text>
      <Space wrap>{children}</Space>
    </footer>
  );
}

export function Cards({
  items,
}: {
  items: { label: string; value?: string | number | null; unit?: string }[];
}) {
  return (
    <div className="v13-stats">
      {items.map((x) => (
        <Card size="small" key={x.label}>
          <Statistic title={x.label} value={x.value ?? '—'} suffix={x.value == null ? undefined : x.unit} />
        </Card>
      ))}
    </div>
  );
}

export function Facts({ title, items }: { title: string; items: [string, ReactNode][] }) {
  return (
    <Card size="small" title={title}>
      <dl className="v13-facts">
        {items.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value ?? '—'}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}

export type Column = [string, string, ((row: Row) => ReactNode)?];
export function Grid({
  title,
  rows = [],
  columns,
  selected,
  onSelect,
  busy = false,
}: {
  title: string;
  rows?: Row[];
  columns: Column[];
  selected?: string;
  onSelect?: (row: Row) => void;
  busy?: boolean;
}) {
  const keyed = rows.map((row, index) => ({ ...row, _key: row.name || row.id || String(index) }));
  return (
    <Card size="small" title={title}>
      <Table<Row>
        size="small"
        loading={busy}
        rowKey="_key"
        dataSource={keyed}
        scroll={{ x: 'max-content' }}
        columns={columns.map(([title, dataIndex, render]) => ({
          title,
          dataIndex,
          key: dataIndex,
          render: (value, row) =>
            render ? render(row) : value == null || value === '' ? '—' : String(value),
        }))}
        rowSelection={
          onSelect
            ? {
                type: 'radio',
                selectedRowKeys: selected ? [selected] : [],
                onChange: (_, records) => records[0] && onSelect(records[0]),
              }
            : undefined
        }
        onRow={onSelect ? (row) => ({ onClick: () => onSelect(row) }) : undefined}
        pagination={keyed.length > 10 ? { pageSize: 10, showSizeChanger: false } : false}
        locale={{ emptyText: '当前范围暂无记录' }}
      />
    </Card>
  );
}

export const stateColumn: Column = ['状态', 'status', (row) => <Status value={row.status} />];
export const eventColumns: Column[] = [
  ['时间', 'happened_at', (r) => r.happened_at || r.event_time],
  ['办理', 'action'],
  ['办理人', 'actor'],
  ['说明', 'note', (r) => r.note || r.reason],
];

export function RecordList({
  ctx,
  records,
  title,
  onSelect,
  selected,
}: {
  ctx: Context;
  records: { rows?: Row[]; page?: number; has_more?: boolean };
  title: string;
  selected?: string;
  onSelect: (row: Row) => void;
}) {
  return (
    <Grid
      title={title}
      rows={records.rows}
      columns={[
        ['业务编号', 'name'],
        ['名称', 'title'],
        ['来源', 'source_name'],
        stateColumn,
        ['更新时间', 'modified'],
      ]}
      selected={selected}
      onSelect={onSelect}
    />
  );
}

export type Field = {
  name: string;
  label: string;
  kind?: 'text' | 'note' | 'date' | 'time' | 'number' | 'select' | 'multi' | 'check' | 'list';
  choices?: (string | [string, string])[];
  fields?: Field[];
  optional?: boolean;
};
export const field = (
  name: string,
  label: string,
  kind: Field['kind'] = 'text',
  optional = false,
): Field => ({ name, label, kind, optional });
export const choice = (name: string, label: string, choices: Field['choices']): Field => ({
  name,
  label,
  kind: 'select',
  choices,
});
export const confirmed = (label = '已核对当前对象、来源及办理影响'): Field =>
  field('confirmed', label, 'check');
export const reviewFields = [
  choice('decision', '本次结论', [
    ['Approve', '确认通过'],
    ['Return', '退回补充'],
  ]),
  field('reason', '本次审批依据', 'note'),
  confirmed(),
];
export type Sheet = {
  title: string;
  action: string;
  fields: Field[];
  initial?: Row;
  map?: (values: Row) => Row;
  done?: (result: Row) => void;
  extra?: ReactNode;
  validate?: (values: Row) => Promise<Row>;
  checkedData?: (data: Row, preview: Row) => Row;
};

function Editor({ item }: { item: Field }) {
  if (item.kind === 'list') {
    return (
      <Form.List name={item.name}>
        {(entries, actions) => (
          <Card title={item.label} size="small" className="v13-list-field">
            {entries.map((entry) => (
              <div className="v13-editor-row" key={entry.key}>
                {item.fields?.map((child) => (
                  <FieldInput key={child.name} item={child} name={[entry.name, child.name]} />
                ))}
                <Button type="link" onClick={() => actions.remove(entry.name)}>
                  移除此项
                </Button>
              </div>
            ))}
            <Button onClick={() => actions.add()}>添加{item.label}</Button>
          </Card>
        )}
      </Form.List>
    );
  }
  return <FieldInput item={item} name={item.name} />;
}

function FieldInput({ item, name }: { item: Field; name: string | (string | number)[] }) {
  const rules = item.optional
    ? []
    : item.kind === 'check'
      ? [
          {
            validator: (_: unknown, value: boolean) =>
              value ? Promise.resolve() : Promise.reject(new Error('请明确确认')),
          },
        ]
      : [{ required: true, message: `请填写${item.label}` }];
  return (
    <Form.Item
      name={name}
      label={item.kind === 'check' ? undefined : item.label}
      rules={rules}
      valuePropName={item.kind === 'check' ? 'checked' : 'value'}
    >
      {item.kind === 'check' ? (
        <Checkbox>{item.label}</Checkbox>
      ) : item.kind === 'select' || item.kind === 'multi' ? (
        <Select
          mode={item.kind === 'multi' ? 'multiple' : undefined}
          options={item.choices?.map((x) =>
            Array.isArray(x) ? { value: x[0], label: x[1] } : { value: x, label: x },
          )}
        />
      ) : item.kind === 'number' ? (
        <InputNumber precision={0} min={0} />
      ) : item.kind === 'note' ? (
        <Input.TextArea rows={3} maxLength={2000} />
      ) : (
        <Input
          type={item.kind === 'time' ? 'datetime-local' : item.kind === 'date' ? 'date' : 'text'}
          maxLength={200}
        />
      )}
    </Form.Item>
  );
}

export function SheetForm({ ctx, sheet, onClose }: { ctx: Context; sheet: Sheet; onClose: () => void }) {
  const [form] = Form.useForm();
  const selectedDecision = Form.useWatch('decision', form);
  const approvalReason = Form.useWatch('reason', form);
  const hasConfirmation = Form.useWatch('confirmed', form);
  const decisionForm = sheet.fields.some((item) => item.name === 'decision');
  const { message, modal } = App.useApp();
  const { setDirty } = useClinical();
  const [dirty, markDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [verified, setVerified] = useState<Row>();
  const request = useRef<{ id: string; payload: string } | undefined>(undefined);
  const lock = useRef(false);
  useEffect(() => () => setDirty(false), [setDirty]);
  const close = () => {
    if (busy) return;
    if (!dirty) {
      onClose();
      return;
    }
    modal.confirm({
      title: '当前有未保存内容',
      content: '可继续填写，或明确放弃本次输入。',
      okText: '放弃修改',
      cancelText: '继续填写',
      onOk: onClose,
    });
  };
  const submit = async (values: Row) => {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError('');
    try {
      let data = sheet.map?.(values) || values;
      if (sheet.validate && !verified) {
        const result = await sheet.validate(data);
        setVerified(result);
        return;
      }
      if (verified) data = sheet.checkedData?.(data, verified) || { ...data, impact_token: verified.token };
      const payload = JSON.stringify(data);
      if (request.current && request.current.payload !== payload)
        throw new Error('原请求回执待确认，请先按原内容重试。');
      request.current ||= { id: newRequestID(), payload };
      const result = await V13(
        'command',
        { ...ctx.scope, action: sheet.action, request_id: request.current.id, data },
        true,
      );
      request.current = undefined;
      if (result.blocked) {
        setError(
          result.message +
            (result.conflicts?.length
              ? ' 冲突字段：' + result.conflicts.map((r: Row) => r.field).join('、')
              : ''),
        );
        const duplicate = result.conflicts?.[0]?.field;
        if (duplicate) form.scrollToField(duplicate, { focus: true });
        setVerified(result);
        return;
      }
      setDirty(false);
      message.success('本次操作已登记');
      onClose();
      ctx.reload();
      sheet.done?.(result);
    } catch (e) {
      if (e instanceof ApiError && e.status !== 0 && e.status < 500) request.current = undefined;
      setError(e instanceof Error ? e.message : '办理未完成，请重新核对。');
    } finally {
      lock.current = false;
      setBusy(false);
    }
  };
  return (
    <Drawer
      title={sheet.title}
      open
      width="min(720px, 100vw)"
      onClose={close}
      keyboard={!busy}
      maskClosable={false}
      footer={
        <Space>
          <Button onClick={close} disabled={busy}>
            取消
          </Button>
          {decisionForm ? (
            <>
              <Button
                type="primary"
                loading={busy}
                disabled={selectedDecision !== 'Approve' || !approvalReason?.trim() || !hasConfirmation}
                onClick={() => form.submit()}
              >
                确认审批
              </Button>
              <Button
                danger
                loading={busy}
                disabled={selectedDecision !== 'Return' || !approvalReason?.trim() || !hasConfirmation}
                onClick={() => form.submit()}
              >
                退回补充
              </Button>
            </>
          ) : (
            <Button
              type="primary"
              loading={busy}
              disabled={verified?.complete === false}
              onClick={() => form.submit()}
            >
              {sheet.validate && !verified ? '核对影响' : '确认提交'}
            </Button>
          )}
        </Space>
      }
    >
      {sheet.extra}
      {error && <Alert title={error} type="error" showIcon />}
      {verified?.rows && (
        <Grid
          title="原预约影响预览"
          rows={verified.rows}
          columns={[
            ['原任务', 'name', (r) => r.name || r.row?.name],
            ['开始', 'starts_at', (r) => r.starts_at || r.row?.starts_at],
            ['结束', 'ends_at', (r) => r.ends_at || r.row?.ends_at],
            ['校验', 'status', (r) => (r.ok == null ? r.status : r.ok ? '已通过' : r.reason)],
          ]}
        />
      )}
      {verified?.complete === false && <Alert title="预约影响范围不完整，须由有权岗位核对" type="warning" />}
      <Form
        form={form}
        layout="vertical"
        initialValues={sheet.initial}
        onFinish={submit}
        onValuesChange={(change) => {
          setDirty(true);
          markDirty(true);
          if (Object.keys(change).some((key) => key !== 'confirmed')) setVerified(undefined);
          if (Object.hasOwn(change, 'decision')) form.setFieldsValue({ reason: undefined, confirmed: false });
        }}
      >
        {sheet.fields.map((item) => (
          <Editor
            key={item.name}
            item={
              item.name === 'confirmed' && sheet.validate && !verified ? { ...item, optional: true } : item
            }
          />
        ))}
      </Form>
    </Drawer>
  );
}

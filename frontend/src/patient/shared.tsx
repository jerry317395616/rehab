import type { ButtonProps, FormInstance } from 'antd';
import {
  Alert,
  Button as AntButton,
  App,
  Card,
  Checkbox,
  Descriptions,
  Drawer,
  Empty,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Spin,
  Table,
  Tag,
  Typography,
} from 'antd';
import dayjs from 'dayjs';
import type { ReactNode } from 'react';
import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { ApiError, api } from '../services/api';
import type { Row } from '../services/types';

export function SafeButton({ onClick, ...props }: ButtonProps) {
  const { message } = App.useApp();
  return (
    <AntButton
      {...props}
      onClick={(event) => {
        try {
          Promise.resolve(onClick?.(event)).catch((error) => {
            message.open({
              key: 'clinical-action-error',
              type: error?.errorFields ? 'warning' : 'error',
              content: error?.errorFields
                ? '请核对表单中的必填项目与提示。'
                : error?.message || '本次操作未完成，请核对当前业务状态。',
            });
          });
        } catch (error) {
          message.open({ key: 'clinical-action-error', type: 'error', content: (error as Error).message });
        }
      }}
    />
  );
}
const Button = SafeButton;

export const call = <T = Row>(method: string, args: Row = {}) =>
  api<T>(`patient_v7_api.${method}`, args, true);
export const native = <T = Row>(method: string, args: Row = {}) => api<T>(method, args, true);
export const labels: Record<string, string> = {
  Male: '男',
  Female: '女',
  High: '高风险线索',
  Moderate: '中风险线索',
  Review: '待核实线索',
  HeadNeck: '头颈部',
  UpperLimb: '上肢',
  Trunk: '躯干',
  LowerLimb: '下肢',
  WholeBody: '全身',
  Other: '其他',
  Active: '在治',
  Closed: '已结束',
  Completed: '已完成',
  Submitted: '待接收',
  Returned: '退回待补充',
  Accepted: '处理中',
  Feedback: '已反馈',
  New: '待核实',
  Confirmed: '已核实',
  Dismissed: '暂缓 / 排除',
  Assigned: '已分派',
  'In Progress': '进行中',
  Scheduled: '待执行',
  Cancelled: '已取消',
  Resumed: '已恢复',
  Stopped: '已停止',
  Draft: '草稿',
  Authorized: '已确认',
  'Pending Review': '待审核',
  'Awaiting Signature': '待签章',
  Rejected: '已退回',
  Initial: '初期',
  Interim: '中期',
  Final: '末期',
  Inpatient: '住院',
  Outpatient: '门诊',
  Bedside: '床旁',
  Admitted: '在院',
  'Discharge Scheduled': '待出院',
  Discharged: '已出院',
  Matched: '触发线索',
  Unmatched: '未命中（不等于无风险）',
  Unknown: '待核实',
  Suitable: '适宜介入',
  'Not Suitable': '不适宜介入',
  Deferred: '暂缓介入',
  'Rehab Physician': '康复医师',
  'Rehab Clinical Reviewer': '临床审核医师',
  'Rehab Therapist': '治疗师',
  'Rehab Nurse': '护士',
};
export function text(value: any): string {
  if (value === undefined || value === null || value === '') return '—';
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (Array.isArray(value)) return value.map(text).join('、') || '—';
  if (typeof value === 'object')
    return Object.entries(value)
      .map(([k, v]) => `${fieldNames[k] || k}：${text(v)}`)
      .join('；');
  return labels[String(value)] || String(value);
}
export const fieldNames: Record<string, string> = {
  content: '临床内容',
  rule_title: '规则名称',
  rule_version: '规则版本',
  reviewed_by_name: '核实人员',
  reviewed_at: '核实时间',
  paused_by_name: '暂停登记人',
  resumed_by_name: '恢复登记人',
  actor_name: '操作人员',
  title: '名称',
  rows: '业务记录',
  kind: '记录类型',
  event_time: '发生时间',
  action: '操作',
  condition: '重新评估条件',
  review_due: '复核期限',
  responsible_name: '复核责任人',
  creation: '登记时间',
  historical: '历史来源',
  matches: '触发项目',
  match: '触发判定',
  rules: '规则条件',
  outcome: '接诊结果',
  assessment: '评估结论',
  plan: '后续建议',
  reassessment: '重新评估条件',
  expected_at: '期望完成时间',
  contact: '科室联系人',
  clinical_question: '临床问题',
  source_snapshot: '原始输入快照',
  current: '当前来源',
  snapshots: '原版本记录',
  events: '协作过程',
  notes: '沟通记录',
  available: '来源可读取',
  has_more: '仍有更多记录',
  page: '页码',
  doctor: '负责医师',
  department_name: '科室名称',
  score: '得分',
  checkin: '签到',
  record_date: '记录日期',
  content_text: '记录内容',
  name: '记录编号',
  patient: '患者号',
  patient_name: '姓名',
  company: '机构',
  department: '来源科室',
  status: '状态',
  starts_at: '开始时间',
  ends_at: '结束时间',
  source: '来源',
  rule: '规则',
  version: '版本',
  total_score: '总分',
  conclusion: '结论',
  recommendations: '建议',
  risk: '风险线索',
  region: '部位',
  disease_group: '病种组',
  age: '年龄',
  sex: '性别',
  diagnoses: '诊断来源',
  vital: '生命体征',
  reason: '依据',
  value: '原始值',
  measured_at: '测量时间',
  as_of: '核对时间',
  source_digest: '来源摘要',
  signature_verified: '历史签章',
  observation: '原始观察',
  signature_status: '签章状态',
  submitted_by: '归档人员',
  submitted_at: '归档时间',
  input: '原始输入',
  missing: '待补齐来源',
  state: '判定状态',
  observed_at: '实际发生时间',
};
export const stamp = (value: any) =>
  value ? (dayjs(value).isValid() ? dayjs(value).format('YYYY-MM-DD HH:mm') : text(value)) : '—';
export function Status({ value }: { value: any }) {
  return (
    <Tag
      color={
        ['Active', 'Completed', 'Authorized', 'Confirmed', 'Feedback'].includes(value)
          ? 'success'
          : ['New', 'Pending Review', 'Submitted', 'Dismissed', 'Draft'].includes(value)
            ? 'warning'
            : ['Cancelled', 'Rejected', 'Stopped'].includes(value)
              ? 'error'
              : 'default'
      }
    >
      {text(value)}
    </Tag>
  );
}
export function Evidence({ value }: { value: Row | undefined }) {
  if (!value) return <Empty description="当前授权范围内没有可调阅来源" />;
  return (
    <Descriptions
      size="small"
      bordered
      column={1}
      items={Object.entries(value)
        .filter(
          ([k]) =>
            !k.endsWith('_digest') &&
            ![
              'request_key',
              'request_digest',
              'doctype',
              'owner',
              'modified_by',
              'idx',
              'docstatus',
            ].includes(k) &&
            !(value[`${k}_name`] && !k.endsWith('_name')),
        )
        .map(([key, v]) => ({ key, label: fieldNames[key] || key, children: text(v) }))}
    />
  );
}

export function useRemote<T>(loader: () => Promise<T>, keys: any[]) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [revision, setRevision] = useState(0);
  const ref = useRef(loader);
  ref.current = loader;
  const key = JSON.stringify(keys);
  const loadedKey = useRef<string | undefined>(undefined);
  // biome-ignore lint/correctness/useExhaustiveDependencies: explicit serialized query and refresh revision drive this reusable loader.
  useEffect(() => {
    let live = true;
    if (loadedKey.current !== key) setData(undefined);
    loadedKey.current = key;
    setError(undefined);
    setBusy(true);
    ref
      .current()
      .then((v) => {
        if (live) setData(v);
      })
      .catch((e) => {
        if (live) {
          setData(undefined);
          setError(e.message);
        }
      })
      .finally(() => {
        if (live) setBusy(false);
      });
    return () => {
      live = false;
    };
  }, [key, revision]);
  return { data, error, busy, reload: () => setRevision((v) => v + 1) };
}
export function Loading({
  busy,
  error,
  children,
  retry,
}: {
  busy: boolean;
  error?: string;
  children: ReactNode;
  retry?: () => void;
}) {
  return error ? (
    <Alert type="error" showIcon title={error} action={retry && <Button onClick={retry}>重新查询</Button>} />
  ) : (
    <Spin spinning={busy}>{children}</Spin>
  );
}
type ClinicalContext = {
  go: (url: string, state?: Row) => void;
  setDirty: (value: boolean) => void;
  registerDraft: (value?: () => Promise<void>) => void;
  dirty: boolean;
  pending: Row | null;
  writing: boolean;
  perform: (action: string, data: Row) => Promise<Row>;
  recover?: () => Promise<void>;
};
export const Clinical = createContext<ClinicalContext>({} as ClinicalContext);
export const useClinical = () => useContext(Clinical);
const STORAGE = 'rehab-v7-pending-request';
export function useCommands(namespace = 'patient_v7_api', storage = STORAGE, actor = '') {
  const { message } = App.useApp();
  const [pending, setPending] = useState<Row | null>(() => {
    try {
      return JSON.parse(sessionStorage.getItem(storage) || 'null');
    } catch {
      return null;
    }
  });
  const [writing, setWriting] = useState(false);
  const active = useRef(false);
  // Business content stays in this tab's memory, never in browser storage.
  const original = useRef<{ request: string; action: string; data: Row; actor: string } | null>(null);
  const pendingRef = useRef(pending);
  pendingRef.current = pending;
  const remember = (value: Row | null) => {
    pendingRef.current = value;
    setPending(value);
    if (value) sessionStorage.setItem(storage, JSON.stringify(value));
    else {
      sessionStorage.removeItem(storage);
      original.current = null;
    }
  };
  const submit = async (metadata: Row, data: Row) => {
    if (active.current) throw new Error('原请求正在处理中，请稍候。');
    active.current = true;
    setWriting(true);
    remember(metadata);
    try {
      const result = await api<Row>(
        `${namespace}.command`,
        { action: metadata.action, request: metadata.request, data },
        true,
      );
      if (result.request_id !== metadata.request || !result.found)
        throw new ApiError('未取得可核对回执，请先查询原请求。', 0);
      remember(null);
      if (result.blocked) message.warning(result.message);
      else message.success(result.message || '本次办理已完成');
      return result;
    } catch (e) {
      if (namespace === 'billing_v11_api' && e instanceof ApiError && e.status === 409 && e.errorType === 'BillingRetryError')
        remember({ ...metadata, retryable: true });
      else if (e instanceof ApiError && e.status > 0 && e.status < 500) remember(null);
      else if (metadata.retryable) remember({ ...metadata, retryable: false });
      message.open({ key: 'clinical-action-error', type: 'error', content: (e as Error).message });
      throw e;
    } finally {
      active.current = false;
      setWriting(false);
    }
  };
  const perform = async (action: string, data: Row) => {
    if (active.current || pendingRef.current) throw new Error('请先核对正在办理的原请求回执。');
    const metadata = { request: crypto.randomUUID(), action, time: new Date().toISOString() };
    if (namespace === 'billing_v11_api')
      original.current = { request: metadata.request, action, data: JSON.parse(JSON.stringify(data)), actor };
    return submit(metadata, original.current?.data || data);
  };
  const showReceipt = (result: Row) => Modal.info({
    title: '原请求回执已确认',
    content: (
      <>
        <Typography.Paragraph>{result.message}</Typography.Paragraph>
        <Typography.Paragraph>业务编号：{result.name || result.operation}</Typography.Paragraph>
        {result.download_url && <Button href={result.download_url}>下载已生成台账</Button>}
        <Typography.Paragraph>请重新载入当前业务查看最新状态。</Typography.Paragraph>
      </>
    ),
  });
  const recover = async () => {
    if (!pending || active.current) return;
    active.current = true;
    setWriting(true);
    try {
      const result = await api<Row>(`${namespace}.receipt`, { request: pending.request }, true);
      if (result.found) {
        remember(null);
        showReceipt(result);
      } else if (namespace === 'billing_v11_api' && pending.retryable && original.current?.request === pending.request && original.current?.actor === actor)
        Modal.confirm({
          title: '并发办理已回滚，未找到完成回执',
          content: '将沿用刚才的请求号和已核对内容重试，服务器会再次核验来源，并复用其他人员已建立的原业务。',
          okText: '按原内容重试',
          cancelText: '继续保留',
          onOk: async () => {
            const saved = original.current;
            if (!saved || saved.request !== pending.request || saved.actor !== actor)
              throw new Error('原请求内容已不可用，请返回原业务重新核对。');
            const current = await api<Row>(`${namespace}.bootstrap`);
            if (current.user !== saved.actor) throw new Error('登录人员已变化，请重新载入并核对原业务。');
            const receipt = await submit(pending, saved.data);
            showReceipt(receipt);
          },
        });
      else
        Modal.confirm({
          title: '服务器尚未找到该请求的完成回执',
          content: '原提交已结束且无已提交回执。可保留当前输入，返回后重新核对再办理。',
          okText: '返回核对',
          cancelText: '继续保留',
          onOk: () => remember(null),
        });
    } catch (e) {
      message.error((e as Error).message);
    } finally {
      active.current = false;
      setWriting(false);
    }
  };
  const getState = useCallback(() => ({ busy: active.current, pending: pendingRef.current }), []);
  return {
    perform,
    writing,
    pending,
    recover,
    getState,
  };
}

export function ClinicalDrawer({
  title,
  open,
  onClose,
  form,
  draft,
  children,
  footer,
}: {
  title: string;
  open: boolean;
  onClose: () => void;
  form?: FormInstance;
  draft?: () => Promise<void>;
  children: ReactNode;
  footer?: ReactNode;
}) {
  const clinical = useClinical();
  useEffect(() => {
    if (!open) return;
    clinical.registerDraft(draft);
    return () => clinical.registerDraft(undefined);
  }, [open, draft, clinical.registerDraft]);
  const close = () => {
    if (clinical.writing || clinical.pending) return;
    if (!clinical.dirty) {
      onClose();
      return;
    }
    Modal.confirm({
      title: '有尚未保存的内容',
      content: '可以继续填写、保存草稿后关闭，或放弃本次修改。',
      footer: (_, { CancelBtn }) => (
        <Space>
          <CancelBtn />
          {draft && (
            <Button
              onClick={async () => {
                await draft();
                clinical.setDirty(false);
                Modal.destroyAll();
                onClose();
              }}
            >
              保存草稿
            </Button>
          )}
          <Button
            danger
            onClick={() => {
              form?.resetFields();
              clinical.setDirty(false);
              Modal.destroyAll();
              onClose();
            }}
          >
            放弃修改
          </Button>
        </Space>
      ),
      cancelText: '继续填写',
    });
  };
  return (
    <Drawer
      title={title}
      open={open}
      onClose={close}
      width="min(1000px, 100vw)"
      maskClosable={!clinical.writing && !clinical.pending}
      keyboard={!clinical.writing && !clinical.pending}
      destroyOnHidden
      footer={
        <div className="patient-drawer-footer">
          <Button onClick={close} disabled={clinical.writing || !!clinical.pending}>
            关闭
          </Button>
          <Space>{footer}</Space>
        </div>
      }
    >
      {children}
    </Drawer>
  );
}

export function PatientPicker({
  value,
  onChange,
  disabled,
}: {
  value?: string;
  onChange?: (value: string) => void;
  disabled?: boolean;
}) {
  const [options, setOptions] = useState<Row[]>([]);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const generation = useRef(0);
  const search = useCallback(async (q: string) => {
    const current = ++generation.current;
    const rows = await call<Row[]>('lookup', { kind: 'patients', search: q });
    if (current === generation.current)
      setOptions((previous) => Array.from(new Map([...previous, ...rows].map((r) => [r.value, r])).values()));
  }, []);
  useEffect(() => {
    search(value || '').catch(() => {});
    return () => {
      if (timer.current) clearTimeout(timer.current);
      generation.current++;
    };
  }, [search, value]);
  return (
    <Select
      disabled={disabled}
      aria-label="选择患者"
      value={value}
      onChange={onChange}
      showSearch
      filterOption={false}
      placeholder="输入姓名或患者号查找"
      options={options as any}
      onSearch={(q) => {
        if (timer.current) clearTimeout(timer.current);
        timer.current = setTimeout(() => search(q).catch(() => {}), 250);
      }}
    />
  );
}
export function ClinicianPicker({
  patient,
  encounter,
  kind = 'clinicians',
  ...props
}: {
  patient: string;
  encounter: string;
  kind?: string;
  value?: string;
  onChange?: (v: string) => void;
}) {
  const [options, setOptions] = useState<Row[]>([]);
  const generation = useRef(0);
  const search = useCallback(
    async (search: string) => {
      const token = ++generation.current;
      const rows = await call<Row[]>('lookup', { kind, patient, encounter, search });
      if (token === generation.current)
        setOptions((previous) =>
          Array.from(new Map([...previous, ...rows].map((r) => [r.value, r])).values()),
        );
    },
    [patient, encounter, kind],
  );
  useEffect(() => {
    setOptions([]);
    if (patient && encounter) search(props.value || '').catch(() => {});
    return () => {
      generation.current++;
    };
  }, [search, patient, encounter, props.value]);
  return (
    <Select
      {...props}
      disabled={!patient || !encounter}
      showSearch
      filterOption={false}
      labelRender={(r) => options.find((o) => o.value === r.value)?.label || '姓名待核对'}
      placeholder="选择当前就诊授权人员"
      options={options as any}
      onSearch={(q) => search(q).catch(() => {})}
    />
  );
}
export function Assignments({
  options,
  value = [],
  onChange,
  deadlines = false,
}: {
  options: Row;
  value?: Row[];
  onChange?: (value: Row[]) => void;
  deadlines?: boolean;
}) {
  const users = options?.assignees || [];
  return (
    <div className="assignment-list">
      {value.map((row, i) => (
        <Card
          size="small"
          key={row.key || i}
          title={`评估任务 ${i + 1}`}
          extra={
            <Button type="text" danger onClick={() => onChange?.(value.filter((_, n) => n !== i))}>
              移除
            </Button>
          }
        >
          <div className="patient-form-grid">
            <div>
              <span>量表</span>
              <Select
                aria-label={`量表 ${i + 1}`}
                placeholder="选择已授权量表"
                value={row.template}
                options={options?.templates?.map((t: Row) => ({ value: t.name, label: t.name }))}
                onChange={(template) => onChange?.(value.map((r, n) => (n === i ? { ...r, template } : r)))}
              />
            </div>
            <div>
              <span>执行人 / 岗位</span>
              <Select
                aria-label={`执行人 ${i + 1}`}
                value={row.assignee ? `${row.assignee}|${row.role}` : undefined}
                placeholder="选择实际评估人"
                options={users.map((u: Row) => ({
                  value: `${u.name}|${u.role}`,
                  label: `${u.full_name} · ${text(u.role)}`,
                }))}
                onChange={(v) => {
                  const user = users.find((u: Row) => `${u.name}|${u.role}` === v);
                  onChange?.(
                    value.map((r, n) => (n === i ? { ...r, assignee: user.name, role: user.role } : r)),
                  );
                }}
              />
            </div>
            {deadlines && (
              <div>
                <span>本任务完成日期（留空使用统一时限）</span>
                <Input
                  type="date"
                  aria-label={`本任务完成日期 ${i + 1}`}
                  value={row.due_date || ''}
                  onChange={(e) =>
                    onChange?.(value.map((r, n) => (n === i ? { ...r, due_date: e.target.value } : r)))
                  }
                />
              </div>
            )}
          </div>
        </Card>
      ))}
      <Button block type="dashed" onClick={() => onChange?.([...value, {}])} disabled={value.length >= 10}>
        添加评估任务
      </Button>
    </div>
  );
}
export function serializeAssignments(rows: Row[]) {
  return rows.map(({ template, assignee, role }) => ({ template, assignee, role }));
}
export function RequiredConfirm({ label = '已核对当前患者、就诊、范围及实际业务依据' }: { label?: string }) {
  return (
    <Form.Item
      name="confirmed"
      valuePropName="checked"
      rules={[
        {
          validator: (_, value) =>
            value ? Promise.resolve() : Promise.reject(new Error('请先完成办理核对')),
        },
      ]}
    >
      <Checkbox>{label}</Checkbox>
    </Form.Item>
  );
}
export function CompactTable({ rows = [], columns, rowKey = 'name', ...props }: any) {
  const [small, setSmall] = useState(() => window.matchMedia('(max-width: 767px)').matches);
  useEffect(() => {
    const media = window.matchMedia('(max-width: 767px)');
    const change = () => setSmall(media.matches);
    media.addEventListener('change', change);
    return () => media.removeEventListener('change', change);
  }, []);
  if (small)
    return (
      <div className="patient-mobile-records">
        {!rows.length && <Empty description="当前授权范围暂无记录" />}
        {rows.map((row: Row, index: number) => {
          const key = typeof rowKey === 'function' ? rowKey(row) : (row[rowKey] ?? index);
          const selection = props.rowSelection;
          const checked = selection?.selectedRowKeys?.includes(key);
          return (
            <Card
              className="patient-mobile-record"
              size="small"
              key={key}
              title={row.patient_name || row.title || row.name || '业务核对'}
              extra={
                selection && (
                  <Checkbox
                    checked={checked}
                    aria-label={`选择 ${row.patient_name || row.title || row.name}`}
                    onChange={(event) => {
                      const keys =
                        selection.type === 'radio'
                          ? [key]
                          : event.target.checked
                            ? [...(selection.selectedRowKeys || []), key]
                            : (selection.selectedRowKeys || []).filter((v: any) => v !== key);
                      selection.onChange?.(
                        keys,
                        rows.filter((r: Row) => keys.includes(r[rowKey])),
                      );
                    }}
                  />
                )
              }
            >
              <Descriptions
                column={1}
                size="small"
                items={columns.map((column: Row, i: number) => ({
                  key: column.key || column.dataIndex || i,
                  label: column.title,
                  children: column.render
                    ? column.render(column.dataIndex ? row[column.dataIndex] : undefined, row, index)
                    : text(row[column.dataIndex]),
                }))}
              />
            </Card>
          );
        })}
      </div>
    );
  return (
    <Table
      size="middle"
      dataSource={rows}
      columns={columns}
      rowKey={rowKey}
      scroll={{ x: 'max-content' }}
      pagination={false}
      {...props}
    />
  );
}
export function patientURL(menu: string, patient: string, encounter = 'current', episode = '') {
  const q = new URLSearchParams({ p: patient, enc: encounter });
  if (episode) q.set('ep', episode);
  return `/02/${menu}?${q}`;
}
export function legacy(page: string, params: Row = {}) {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) q.set(k, String(v));
  return `/desk/${page}${q.size ? `?${q}` : ''}`;
}

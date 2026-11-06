import {
  Alert,
  Card,
  DatePicker,
  Descriptions,
  Empty,
  Form,
  Input,
  Pagination,
  Select,
  Space,
  Tag,
  Typography,
} from 'antd';
import dayjs from 'dayjs';
import { useState } from 'react';
import {
  SafeButton as Button,
  CompactTable,
  PatientPicker,
  call as patientCall,
  stamp,
  useClinical,
  useRemote,
} from '../patient/shared';
import { api } from '../services/api';
import type { Row } from '../services/types';

export { Button, CompactTable, stamp, useClinical, useRemote };
export type ClinicalContext = { patient: string; encounter: string; episode: string; menu?: string };
export const C = <T = Row>(method: string, args: Row = {}) =>
  api<T>(`treatment_v9_api.${method}`, args, true);
export const labels: Record<string, string> = {
  Verified: '已核对',
  Mismatch: '核对不一致',
  Running: '治疗进行中',
  Ended: '已登记实际结束',
  Interrupted: '已中断',
  NeedsHandoff: '待登记交接',
  PendingReview: '待专业复核',
  Reviewed: '已复核',
  MakeupScheduled: '已安排补做',
  Accepted: '已接收',
  Submitted: '已提交',
  'Not Completed': '未完成',
  Waiting: '候诊中',
  Called: '已叫号',
  Present: '已到场',
  Missed: '已过号',
  Rechecked: '护士已复看',
  Ready: '候选已就绪',
  Partial: '部分成功',
  Failed: '办理失败',
  'Not Arrived': '未到达',
  Stale: '原安排已变化',
  Unable: '无法本人确认',
  Requested: '待本人确认',
  Draft: '草稿',
  Returned: '退回待补充',
  'Pending Review': '待临床审核',
  'Pending Signature': '待本人签署',
  Effective: '已生效',
  Published: '已发布',
  Suspended: '已停用',
  Superseded: '历史版本',
  Voided: '已作废',
  Scheduled: '已安排',
  Active: '在治',
  Closed: '已结束',
  'In Progress': '进行中',
  Assigned: '待办理',
  Completed: '已完成',
  Exited: '已退出',
  Cancelled: '已撤销',
  Prepared: '文件已生成',
  Unanswered: '未评',
  Answered: '已评',
  Initial: '初期',
  Interim: '中期',
  Final: '末期',
  'Short Term': '短期目标',
  'Long Term': '长期目标',
  'Rehab Physician': '康复医师',
  'Rehab Therapist': '康复治疗师',
  'Rehab Nurse': '护士',
  'Rehab Clinical Reviewer': '临床审核医师',
  'Rehab Manager': '康复管理者',
  Goal: '目标',
  Plan: '治疗方案',
  Summary: '临床小结',
  PlanTemplate: '方案模板',
  PathTemplate: '路径模板',
  Path: '临床路径',
  PathVariance: '路径变异',
  Revision: '修订',
  Void: '作废',
  Achieved: '已达成',
  'Partially Achieved': '部分达成',
  'Not Achieved': '未达成',
  Pending: '待办理',
  Unverified: '证据待核实',
  Current: '现行版本',
  'Not Connected': '未接通',
  'Not Configured': '未接通',
  Authorized: '已确认',
  'Awaiting Signature': '待签章',
  Rejected: '已退回',
  'Long Term Order': '长期',
  Temporary: '临时',
  assessment: '评估',
  order: '医嘱',
  execution: '治疗执行',
  document: '临床文书',
};
export const t = (value: any) =>
  value === null || value === undefined || value === '' ? '—' : labels[String(value)] || String(value);
export function State({ value }: { value: any }) {
  return (
    <Tag
      color={
        ['Effective', 'Published', 'Completed', 'Authorized'].includes(value)
          ? 'success'
          : ['Voided', 'Rejected', 'Cancelled'].includes(value)
            ? 'error'
            : ['Pending Review', 'Pending Signature', 'Returned', 'Draft'].includes(value)
              ? 'warning'
              : 'default'
      }
    >
      {t(value)}
    </Tag>
  );
}
export const dateValue = (v: any) => (v ? dayjs(v) : undefined);
export const dateText = (v: any, time = false) =>
  v ? dayjs(v).format(time ? 'YYYY-MM-DD HH:mm:ss' : 'YYYY-MM-DD') : '';
export const required = [{ required: true, message: '请填写或选择此项' }];
export function ClinicalDate({
  value,
  onChange,
  time = false,
  ...props
}: {
  value?: string;
  onChange?: (v: string) => void;
  time?: boolean;
  [key: string]: any;
}) {
  return (
    <DatePicker
      {...props}
      showTime={time}
      format={time ? 'YYYY-MM-DD HH:mm' : 'YYYY-MM-DD'}
      value={dateValue(value)}
      onChange={(v) => onChange?.(dateText(v, time))}
    />
  );
}
export function StaffPicker({
  company,
  patient = '',
  encounter = '',
  value,
  onChange,
  professional = false,
  ...props
}: {
  company: string;
  patient?: string;
  encounter?: string;
  value?: string;
  onChange?: (v: string) => void;
  professional?: boolean;
  [key: string]: any;
}) {
  const [q, setQ] = useState('');
  const directory = useRemote(
    () =>
      company ? C<Row[]>('directory', { company, search: q, selected: value || '' }) : Promise.resolve([]),
    [company, q, value],
  );
  return (
    <Select
      {...props}
      showSearch
      filterOption={false}
      disabled={!company}
      placeholder="按姓名选择实际责任人员"
      value={value}
      onChange={onChange}
      onSearch={setQ}
      options={directory.data?.filter(
        (r) =>
          !professional ||
          r.roles.some((x: string) => ['Rehab Physician', 'Rehab Clinical Reviewer'].includes(x)),
      )}
      labelRender={(r) => directory.data?.find((x) => x.value === r.value)?.label || '姓名待核对'}
    />
  );
}
export function SourcePicker({
  patient,
  encounter,
  episode = '',
  value,
  onChange,
  kind = '',
  multiple = false,
  ...props
}: ClinicalContext & {
  value?: any;
  onChange?: (v: any) => void;
  kind?: string;
  multiple?: boolean;
  [key: string]: any;
}) {
  const source = useRemote(
    () =>
      patient && encounter && encounter !== 'current'
        ? C<Row[]>('source_options', { patient, encounter, episode, kind })
        : Promise.resolve([]),
    [patient, encounter, episode, kind],
  );
  const key = (r: Row) => `${r.doctype}|${r.name}`;
  return (
    <Select
      {...props}
      mode={multiple ? 'multiple' : undefined}
      showSearch
      optionFilterProp="label"
      loading={source.busy}
      placeholder="选择本次就诊的原始记录"
      value={multiple ? value?.map(key) : value ? key(value) : undefined}
      options={source.data}
      onChange={(v) => {
        const convert = (x: string) => {
          const r = source.data?.find((r) => r.value === x);
          return r ? { doctype: r.doctype, name: r.name } : undefined;
        };
        onChange?.(Array.isArray(v) ? v.map(convert) : convert(v));
      }}
    />
  );
}
export function ContextSelector({ patient, encounter, episode, menu = '01' }: ClinicalContext) {
  const c = useClinical();
  const visits = useRemote(
    () => (patient ? patientCall('visits', { patient }) : Promise.resolve(undefined)),
    [patient],
  );
  const courses = useRemote(
    () =>
      patient && encounter && encounter !== 'current'
        ? patientCall('episodes', { patient, encounter })
        : Promise.resolve(undefined),
    [patient, encounter],
  );
  const go = (p: string, e = '', ep = '') => {
    const q = new URLSearchParams();
    if (p) q.set('p', p);
    if (e) q.set('enc', e);
    if (ep) q.set('ep', ep);
    c.go(`/04/${menu}?${q}`);
  };
  return (
    <Card size="small" className="clinical-context-selector">
      <div className="clinical-context-fields">
        <div className="clinical-context-field">
          患者
          <PatientPicker value={patient || undefined} onChange={(p) => go(p)} />
        </div>
        <div className="clinical-context-field">
          本次就诊
          <Select
            aria-label="诊疗本次就诊"
            value={encounter === 'current' ? undefined : encounter || undefined}
            placeholder="明确选择本次门诊或住院"
            options={visits.data?.visits
              ?.filter((v: Row) => v.source_access !== false)
              .map((v: Row) => ({
                value: v.key,
                label: `${v.name} · ${v.department || ''} ${v.status === 'Discharged' ? '（已出院）' : ''}`,
              }))}
            onChange={(e) => go(patient, e)}
          />
        </div>
        <div className="clinical-context-field">
          康复疗程
          <Select
            aria-label="诊疗康复疗程"
            allowClear
            value={episode || undefined}
            placeholder="选择明确关联的疗程"
            options={courses.data?.episodes?.map((r: Row) => ({
              value: r.name,
              label: `${r.title} · ${t(r.status)} · ${r.name}`,
            }))}
            onChange={(ep) => go(patient, encounter, ep || '')}
          />
        </div>
        {patient && (
          <Button
            onClick={() =>
              c.go(
                `/02/02?p=${encodeURIComponent(patient)}&enc=${encodeURIComponent(encounter)}${episode ? `&ep=${encodeURIComponent(episode)}` : ''}`,
              )
            }
          >
            全景档案
          </Button>
        )}
      </div>
    </Card>
  );
}
export function PaginationBar({
  data,
  page,
  onChange,
}: {
  data?: Row;
  page: number;
  onChange: (v: number) => void;
}) {
  return (
    <Pagination
      size="small"
      current={page}
      pageSize={20}
      total={data?.total ?? page * 20 + (data?.has_more ? 1 : 0)}
      showSizeChanger={false}
      onChange={onChange}
    />
  );
}
export function QueryBar({
  value,
  onSearch,
  children,
}: {
  value?: string;
  onSearch: (s: string) => void;
  children?: React.ReactNode;
}) {
  const [search, setSearch] = useState(value || '');
  return (
    <Card size="small" className="clinical-query">
      <Space wrap>
        <Input.Search
          aria-label="诊疗检索"
          placeholder="患者姓名 / 患者号 / 业务编号"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          onSearch={onSearch}
          style={{ width: 300, maxWidth: '100%' }}
        />
        <Button type="primary" onClick={() => onSearch(search)}>
          查询
        </Button>
        <Button
          onClick={() => {
            setSearch('');
            onSearch('');
          }}
        >
          重置
        </Button>
        {children}
      </Space>
    </Card>
  );
}
export function Notice({ title, warning = false }: { title: string; warning?: boolean }) {
  return <Alert showIcon type={warning ? 'warning' : 'info'} title={title} className="clinical-gap" />;
}
export function RecordIdentity({ record }: { record?: Row }) {
  if (!record) return null;
  return (
    <Card size="small" className="clinical-identity">
      <Space wrap>
        <Typography.Text strong>{record.patient_name || record.title}</Typography.Text>
        <span>患者 {record.patient || '—'}</span>
        <span>就诊 {record.encounter_key || '—'}</span>
        <span>疗程 {record.patient_episode || '—'}</span>
        <State value={record.status} />
      </Space>
    </Card>
  );
}
export function EmptyContext({ episode = false }: { episode?: boolean }) {
  return <Empty description={`请先选择患者与本次就诊${episode ? '，并明确康复疗程' : ''}`} />;
}
export function ReadOnlyFacts({ value }: { value?: Row }) {
  if (!value) return null;
  return (
    <Descriptions
      size="small"
      column={2}
      bordered
      items={Object.entries(value)
        .filter(([k, v]) => v !== null && typeof v !== 'object' && !/digest|json|key|doctype/.test(k))
        .map(([key, value]) => ({
          key,
          label:
            (
              {
                name: '编号',
                title: '名称',
                status: '状态',
                author_name: '作者',
                responsible_name: '责任人',
                reviewer_name: '复核医师',
                revision: '版本',
                creation: '建立时间',
                modified: '更新时间',
                encounter_key: '就诊',
              } as Row
            )[key] || key,
          children: t(value),
        }))}
    />
  );
}
export function TextAreaField({
  name,
  label,
  required: isRequired = true,
  rows = 3,
}: {
  name: any;
  label: string;
  required?: boolean;
  rows?: number;
}) {
  return (
    <Form.Item name={name} label={label} rules={isRequired ? required : undefined}>
      <Input.TextArea rows={rows} maxLength={4000} />
    </Form.Item>
  );
}

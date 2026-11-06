import { useLocation } from '@umijs/max';
import { Alert, Card, Descriptions, Empty, Space, Timeline } from 'antd';
import { useState } from 'react';
import { ClinicalDrawer, Loading, useClinical } from '../patient/shared';
import { api } from '../services/api';
import type { Row } from '../services/types';
import type { ClinicalContext } from './shared';
import {
  Button,
  ClinicalDate,
  CompactTable,
  Notice,
  PaginationBar,
  QueryBar,
  RecordIdentity,
  required,
  StaffPicker,
  State,
  stamp,
  TextAreaField,
  t,
  useRemote,
} from './shared';
import './support.css';

export {
  Button,
  ClinicalDate,
  ClinicalDrawer,
  CompactTable,
  Loading,
  Notice,
  PaginationBar,
  QueryBar,
  RecordIdentity,
  required,
  StaffPicker,
  State,
  stamp,
  TextAreaField,
  t,
  useClinical,
  useRemote,
};
export type Props = ClinicalContext & { options?: Row };
export const T = <V = Row>(method: string, args: Row = {}) =>
  api<V>(`treatment_v9_api.${method}`, args, true);
export function useTreatmentPage(menu: string, ctx: Props) {
  const c = useClinical();
  const location = useLocation();
  const query = new URLSearchParams(location.search);
  const selected = query.get('task') || query.get('record') || '';
  const [filters, setFilters] = useState<Row>({});
  const [view, setView] = useState('all');
  const [page, setPage] = useState(1);
  const range = {
    patient: ctx.patient,
    encounter: ctx.encounter === 'current' ? '' : ctx.encounter,
    patient_episode: ctx.episode,
    view,
    ...filters,
  };
  const list = useRemote(
    () => T('queue', { menu, filters: range, page }),
    [menu, ctx.patient, ctx.encounter, ctx.episode, filters, view, page],
  );
  const source = useRemote(
    () => (selected ? T('detail', { menu, name: selected }) : Promise.resolve(undefined)),
    [menu, selected],
  );
  const open = (name = '', anchor = '') => {
    const q = new URLSearchParams(location.search);
    q.delete('task');
    q.delete('record');
    q.delete('transfer');
    if (name) q.set('task', name);
    if (anchor) q.set('transfer', anchor);
    c.go(`/04/${menu}?${q}`);
  };
  const change = (next: Row) => {
    setFilters({ ...filters, ...next });
    setPage(1);
  };
  const refresh = () => {
    source.reload();
    list.reload();
  };
  return {
    c,
    selected,
    selectedTransfer: query.get('transfer'),
    filters,
    change,
    view,
    setView: (v: string) => {
      setView(v);
      setPage(1);
    },
    page,
    setPage,
    range,
    list,
    source,
    current: source.data as Row | undefined,
    open,
    refresh,
  };
}
export function TaskFacts({ task = {}, order = {}, extra = [] }: { task?: Row; order?: Row; extra?: any[] }) {
  return (
    <Descriptions
      size="small"
      bordered
      column={{ xs: 1, sm: 2 }}
      items={[
        { key: 'task', label: '原任务', children: task.name || '—' },
        {
          key: 'order',
          label: '医嘱及版本',
          children: (
            <>
              <Space wrap>
                {order.name || task.rehab_order || '—'}
                <State value={order.status} />
              </Space>
              {order.modified && <div>版本更新 {stamp(order.modified)}</div>}
            </>
          ),
        },
        { key: 'project', label: '治疗项目', children: task.therapy_type || order.therapy_type || '—' },
        {
          key: 'owner',
          label: '原责任人',
          children: task.assigned_name || task.assigned_to_name || task.responsible_name || '姓名待核对',
        },
        { key: 'start', label: '计划开始', children: stamp(task.starts_at || task.due_at) },
        { key: 'end', label: '计划结束', children: stamp(task.ends_at) },
        ...extra,
      ]}
    />
  );
}
export function EvidenceTimeline({ rows = [] }: { rows?: Row[] }) {
  if (!rows.length)
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="尚无该环节的实际办理回执" />;
  return (
    <Timeline
      items={rows.map((r, i) => ({
        key: r.name || i,
        children: (
          <>
            <strong>{r.title || r.label || t(r.action || r.kind || r.event)}</strong>
            <div>
              {r.actor_name || r.responsible_name || '—'} ·{' '}
              {stamp(r.event_time || r.occurred_at || r.creation || r.at)}
            </div>
            <div>{r.note || r.content || r.reason || r.message}</div>
            {r.status && <State value={r.status} />}
            <small>{r.name || r.reference}</small>
          </>
        ),
      }))}
    />
  );
}
export function PreviewEvidence({ value }: { value?: Row }) {
  if (!value) return null;
  const rows = value.rows || value.tasks || value.checks || value.diagnostics?.rows || [];
  return (
    <Card size="small" title="本次提交范围与校验" className="treatment-support-gap">
      {(value.blockers || []).map((r: any, i: number) => (
        <Alert
          key={r.code || i}
          showIcon
          type="error"
          title={typeof r === 'string' ? r : r.message || r.reason}
        />
      ))}
      {value.source_changed && <Alert type="error" showIcon title="原任务已改变，请刷新后重新核对" />}
      {rows.length > 0 && (
        <CompactTable
          dataSource={rows.map((r: Row, i: number) => ({
            ...r,
            name: r.name || r.task || r.key || String(i),
          }))}
          columns={[
            { title: '对象 / 检查项', render: (_: any, r: Row) => r.title || r.label || r.name },
            {
              title: '时间 / 原值',
              render: (_: any, r: Row) =>
                r.starts_at ? `${stamp(r.starts_at)} → ${stamp(r.ends_at)}` : (r.before ?? r.current ?? '—'),
            },
            {
              title: '校验结果 / 新值',
              render: (_: any, r: Row) => (
                <>
                  <State value={r.status || r.result} />
                  {r.after ?? r.reason ?? r.message}
                </>
              ),
            },
          ]}
        />
      )}
      {value.message && <Notice title={value.message} />}
      {value.can_request === false && <Notice warning title="存在未通过校验的任务，请处理后重新预览。" />}
    </Card>
  );
}
export function ReceiptEvidence({ rows = [] }: { rows?: Row[] }) {
  return (
    <CompactTable
      dataSource={rows.map((r, i) => ({ ...r, name: r.name || r.kind || String(i) }))}
      columns={[
        { title: '业务环节', render: (_: any, r: Row) => r.title || r.label || t(r.kind) },
        { title: '原始回执', dataIndex: 'name' },
        { title: '当前状态', dataIndex: 'status', render: (v: any) => <State value={v || '待核实'} /> },
        { title: '发生时间', render: (_: any, r: Row) => stamp(r.occurred_at || r.event_time) },
        { title: '接收时间', render: (_: any, r: Row) => stamp(r.received_at) },
      ]}
    />
  );
}

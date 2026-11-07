import { useLocation } from '@umijs/max';
import {
  Alert,
  App,
  Card,
  Checkbox,
  Descriptions,
  Form,
  Input,
  Select,
  Space,
  Statistic,
  Tag,
  Timeline,
  Typography,
} from 'antd';
import type { ReactNode } from 'react';
import { useState } from 'react';
import type { Row } from '../services/types';
import type { ClinicalContext } from './shared';
import {
  Button,
  C,
  ClinicalDate,
  CompactTable,
  PaginationBar,
  stamp,
  useClinical,
  useRemote,
} from './shared';
import './quality.css';

export const qcLabels: Record<string, string> = {
  Draft: '草稿',
  Returned: '退回补充',
  Assigned: '待责任确认',
  Unassigned: '待分派',
  'In Progress': '整改中',
  'Pending Review': '待独立复核',
  Approved: '待关闭',
  Closed: '已关闭',
  Queued: '排队中',
  Running: '运行中',
  Partial: '部分完成',
  Completed: '已完成',
  Failed: '失败',
  Pending: '待确认',
  Confirmed: '已建问题',
  Excluded: '复核排除',
  Published: '已发布',
  Effective: '已生效',
  Scheduled: '待生效',
  Superseded: '历史版本',
  Disabled: '已停用',
  Withdrawn: '已撤回',
  Prepared: '文件已生成',
  Generated: '材料包已生成',
  Succeeded: '检查成功',
  'Pending Confirmation': '待确认',
  'Issue Created': '已建整改问题',
  assessment_timeliness: '评估时效',
  order_execution: '医嘱执行',
  tcm_node: '中医节点',
  document_completeness: '文书缺失',
  risk_verification: '高风险核验',
  Created: '建立记录',
  'Check Started': '检查开始',
  'Check Completed': '检查完成',
  'Check Failed': '检查失败',
  'Check Retry': '恢复原批次',
  'Issues Confirmed': '确认生成问题',
  'Issue Linked': '关联整改问题',
  'Issue Assigned': '分派整改责任',
  'Issue Responsibility Accepted': '本人接收整改责任',
  'Feedback Draft Saved': '保存整改草稿',
  'Feedback Submitted': '提交整改复核',
  'Review approve': '独立复核通过',
  'Review return': '退回补充',
  'Issue Closed': '确认关闭问题',
  'Issue Reopened': '重开问题',
  'Issue Reminded': '发送逾期催办',
  'Exclusion Draft Saved': '保存误报核查草稿',
  'Exclusion Submitted': '提交误报复核',
  'Exclusion approve': '误报复核通过',
  'Exclusion return': '误报复核退回',
  'False Positive Excluded': '经复核排除命中',
  'Rule Draft Saved': '保存规则草稿',
  'Rule Submitted': '提交规则专业审核',
  'Rule Review approve': '专业批准并安排生效',
  'Rule Review return': '专业审核退回',
  'Rule Activated': '规则到期生效',
  'Rule Superseded': '保留历史规则版本',
  'Rule Withdrawn': '撤回待审版本',
  'Rule Disabled': '停用规则版本',
  'Calculation Started': '计算开始',
  'Calculation Completed': '计算完成',
  'Calculation Failed': '计算失败',
  'Package Downloaded': '下载材料包',
  'Report Downloaded': '下载报表',
  due_date: '应完成时间',
  actual: '实际完成时间',
  recorded: '实际录入时间',
  Initial: '初期',
  Interim: '中期',
  Final: '末期',
  Baseline: '治疗前',
  'Rehab Physician': '康复医师',
  'Rehab Therapist': '康复治疗师',
  'Rehab Nurse': '护士',
  'Rehab Clinical Reviewer': '临床审核医师',
  Authorized: '已确认',
  'Awaiting Signature': '待签章',
  Submitted: '已提交',
  Active: '在治',
  'Not Started': '未开始',
  Ended: '实际已结束',
  Clear: '可按原工作站条件办理',
  Hold: '暂缓，待源工作站核验',
  Block: '阻断，待源工作站处理',
};
export const qtext = (v: any): string =>
  v === undefined || v === null || v === ''
    ? '—'
    : typeof v === 'boolean'
      ? v
        ? '是'
        : '否'
      : qcLabels[String(v)] || String(v);
export function QCState({ value }: { value: any }) {
  return (
    <Tag
      color={
        ['Closed', 'Completed', 'Effective', 'Published'].includes(value)
          ? 'success'
          : ['Failed', 'Returned'].includes(value)
            ? 'error'
            : ['Pending Review', 'Queued', 'Scheduled'].includes(value)
              ? 'warning'
              : 'default'
      }
    >
      {qtext(value)}
    </Tag>
  );
}
export const ruleTypes = Object.entries(qcLabels)
  .filter(([k]) =>
    [
      'assessment_timeliness',
      'order_execution',
      'tcm_node',
      'document_completeness',
      'risk_verification',
    ].includes(k),
  )
  .map(([value, label]) => ({ value, label }));
export function QCPage({
  id,
  title,
  children,
  actions,
}: {
  id: string;
  title: string;
  children: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <section className="qc-page" data-interface={id}>
      <div className="qc-page-title">
        <div>
          <Typography.Text type="secondary">文书与质控 / {id}</Typography.Text>
          <Typography.Title level={4}>{title}</Typography.Title>
        </div>
      </div>
      {children}
      {actions && (
        <div className="qc-action-bar">
          <Typography.Text type="secondary">操作绑定当前对象与版本</Typography.Text>
          <Space wrap>{actions}</Space>
        </div>
      )}
    </section>
  );
}
export function QCFacts({ title, items }: { title: string; items: [string, any][] }) {
  return (
    <Card size="small" title={title}>
      <Descriptions
        size="small"
        column={{ xs: 1, sm: 2 }}
        items={items.map(([label, value]) => ({
          key: label,
          label,
          children: typeof value === 'object' && value !== null ? value : qtext(value),
        }))}
      />
    </Card>
  );
}
export function QCHistory({ rows = [] }: { rows?: Row[] }) {
  return (
    <Card size="small" title="完整办理轨迹">
      <Timeline
        items={rows.map((r, i) => ({
          key: r.name || i,
          content: (
            <>
              <strong>
                {stamp(r.creation || r.created_at)} · {qtext(r.action)}
              </strong>
              <div>
                {r.actor_name || r.actor_full_name || '经授权办理人员'} {r.note || r.message || ''}
              </div>
            </>
          ),
        }))}
      />
    </Card>
  );
}
export function QCIdentity({ record }: { record?: Row }) {
  if (!record) return null;
  return (
    <Card size="small" className="qc-identity">
      <Space wrap>
        <strong>{record.patient_name || record.title}</strong>
        <span>患者 {record.patient || '—'}</span>
        <span>本次就诊 {record.encounter_key || '—'}</span>
        <span>
          {record.name} · V{record.revision}
        </span>
        <QCState value={record.status} />
      </Space>
    </Card>
  );
}
export function QCConfirm({ label = '本人已核对当前对象、来源版本和办理条件' }: { label?: string }) {
  return (
    <Form.Item
      name="confirmed"
      valuePropName="checked"
      rules={[
        {
          validator: (_, v) =>
            v ? Promise.resolve() : Promise.reject(new Error('请由本人主动勾选核对确认')),
        },
      ]}
    >
      <Checkbox>{label}</Checkbox>
    </Form.Item>
  );
}
export function QCBack({ onBack, children = '返回' }: { onBack: () => void; children?: ReactNode }) {
  const c = useClinical();
  const { modal } = App.useApp();
  return (
    <Button
      disabled={c.writing || !!c.pending}
      onClick={() => {
        if (!c.dirty) {
          onBack();
          return;
        }
        modal.confirm({
          title: '当前有未保存内容',
          content: '可继续填写或放弃本次修改后返回；已保存的草稿会保留。',
          okText: '放弃修改并返回',
          cancelText: '继续填写',
          onOk: () => {
            c.setDirty(false);
            onBack();
          },
        });
      }}
    >
      {children}
    </Button>
  );
}
export function QCStats({ items }: { items: [string, any][] }) {
  return (
    <div className="qc-stats">
      {items.map(([title, value]) => (
        <Card key={title} size="small">
          <Statistic title={title} value={value ?? '—'} />
        </Card>
      ))}
    </div>
  );
}
export function QCError({ error }: { error?: string }) {
  return error ? (
    <Alert
      className="qc-gap"
      showIcon
      type="error"
      title={error}
      description="本次未完成，已保留表单输入。请核对提示及最新责任、版本状态后再办理。"
    />
  ) : null;
}
export function QCList({
  rows = [],
  onSelect,
  selected,
  columns,
  page,
  data,
  onPage,
}: {
  rows?: Row[];
  onSelect: (r: Row) => void;
  selected?: string;
  columns: any[];
  page: number;
  data?: Row;
  onPage: (p: number) => void;
}) {
  return (
    <Card size="small">
      <CompactTable
        rows={rows}
        rowSelection={{
          type: 'radio',
          selectedRowKeys: selected ? [selected] : [],
          onChange: (_: any, r: Row[]) => r[0] && onSelect(r[0]),
        }}
        onRow={(r: Row) => ({ onClick: () => onSelect(r) })}
        columns={columns}
      />
      <PaginationBar data={data} page={page} onChange={onPage} />
    </Card>
  );
}
export function QCFilter({
  search,
  onSearch,
  company,
  onCompany,
  options,
  status,
  onStatus,
  extra,
}: {
  search: string;
  onSearch: (s: string) => void;
  company: string;
  onCompany: (s: string) => void;
  options?: Row;
  status: string;
  onStatus: (s: string) => void;
  extra?: ReactNode;
}) {
  const [draft, setDraft] = useState(search);
  return (
    <Card size="small" className="qc-gap">
      <Space wrap>
        <Input.Search
          aria-label="质控检索"
          value={draft}
          placeholder="患者姓名 / 业务编号 / 规则名称"
          onChange={(e) => setDraft(e.target.value)}
          onSearch={onSearch}
          style={{ width: 280, maxWidth: '100%' }}
        />
        <Select
          aria-label="质控所属机构"
          value={company || undefined}
          placeholder="全部授权机构"
          allowClear
          style={{ minWidth: 180 }}
          onChange={(value) => onCompany(value || '')}
          options={options?.companies?.map((r: Row) => ({ value: r.name, label: r.name }))}
        />
        <Select
          aria-label="质控状态"
          allowClear
          placeholder="全部状态"
          value={status || undefined}
          style={{ minWidth: 150 }}
          onChange={(v) => onStatus(v || '')}
          options={[
            'Draft',
            'Unassigned',
            'Assigned',
            'In Progress',
            'Pending Review',
            'Returned',
            'Approved',
            'Closed',
            'Effective',
            'Scheduled',
            'Failed',
          ].map((value) => ({ value, label: qtext(value) }))}
        />
        <Button type="primary" onClick={() => onSearch(draft)}>
          查询
        </Button>
        <Button
          onClick={() => {
            setDraft('');
            onSearch('');
            onStatus('');
          }}
        >
          重置
        </Button>
        {extra}
      </Space>
    </Card>
  );
}
export function QCPeriod() {
  return (
    <div className="qc-form-grid">
      <Form.Item
        name="starts_on"
        label="统计开始日期"
        rules={[{ required: true, message: '请选择开始日期' }]}
      >
        <ClinicalDate />
      </Form.Item>
      <Form.Item name="ends_on" label="统计结束日期" rules={[{ required: true, message: '请选择结束日期' }]}>
        <ClinicalDate />
      </Form.Item>
    </div>
  );
}
export function QCSource({ source, label = '打开原业务' }: { source?: Row; label?: string }) {
  const c = useClinical();
  const path = source?.route || source?.source_route || source?.source_url;
  return (
    <Button disabled={!path} onClick={() => c.go(path.replace(/^\/rehab(?=\/)/, ''))}>
      {label}
    </Button>
  );
}
export function useQC(menu: string, ctx: ClinicalContext & { options?: Row }, kind: string, extra: Row = {}) {
  const c = useClinical();
  const loc = useLocation();
  const q = new URLSearchParams(loc.search);
  const selected = q.get('record') || '';
  const [company, setCompany] = useState('');
  const institution = ctx.options?.context?.company || company || '';
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState('');
  const list = useRemote(
    () =>
      C('queue', {
        menu,
        filters: {
          kind,
          company: institution,
          department: ctx.options?.context?.department || undefined,
          patient: menu === '05' || kind === 'QCCheck' ? '' : ctx.patient,
          encounter: menu === '05' || kind === 'QCCheck' || ctx.encounter === 'current' ? '' : ctx.encounter,
          patient_episode: menu === '05' || kind === 'QCCheck' ? '' : ctx.episode,
          search,
          status,
          ...extra,
        },
        page,
      }),
    [
      menu,
      kind,
      institution,
      ctx.options?.context?.department,
      ctx.patient,
      ctx.encounter,
      ctx.episode,
      search,
      status,
      page,
      extra,
    ],
  );
  const detail = useRemote(
    () => (selected ? C('detail', { menu, name: selected }) : Promise.resolve(undefined)),
    [menu, selected],
  );
  const show = (name: string) => {
    const query = new URLSearchParams(loc.search);
    if (name) query.set('record', name);
    else query.delete('record');
    c.go(`/07/${menu}?${query}`);
  };
  const refresh = async () => {
    await Promise.all([list.reload(), detail.reload()]);
  };
  return {
    c,
    selected,
    show,
    company: institution,
    setCompany,
    page,
    setPage,
    search,
    setSearch,
    status,
    setStatus,
    list,
    detail,
    refresh,
    record: detail.data?.record,
    content: detail.data?.content || detail.data?.record?.content || {},
    cap: detail.data?.capabilities || {},
  };
}

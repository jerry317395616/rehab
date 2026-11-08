import {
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
import { useEffect, useRef, useState } from 'react';
import { ClinicalDate, required } from '../clinical/shared';
import {
  SafeButton as Button,
  ClinicalDrawer,
  CompactTable,
  Loading,
  stamp,
  useClinical,
  useRemote,
} from '../patient/shared';
import { api } from '../services/api';
import type { Row } from '../services/types';

export type { Row };
export {
  Button,
  ClinicalDate,
  ClinicalDrawer,
  CompactTable,
  Loading,
  required,
  stamp,
  useClinical,
  useRemote,
};
export const useBilling = useClinical;
export const C = <T = Row>(method: string, args: Row = {}) => api<T>(`billing_v11_api.${method}`, args, true);
const labels: Record<string, string> = {
  Ended: '已完成',
  Interrupted: '已中断',
  Active: '有效',
  Confirmed: '已确认',
  Signed: '已签署',
  Unsigned: '待签署',
  Unchecked: '签署待核验',
  'Awaiting Signature': '待签署',
  'Not Duplicate': '非重复，存在独立执行',
  'Receipt Conflict': '回执冲突',
  Count: '笔数差异',
  Quantity: '数量差异',
  Amount: '金额差异',
  Status: '状态差异',
  Execution: '执行关联差异',
  'Possible Duplicate': '疑似重复',
  'Pending Receipt': '已登记待回执',
  'Not Posted': '明确未入账',
  'Not Configured': '未接通',
  Prepared: '待发送',
  Deduplicated: '已去重',
  Eligible: '条件已就绪',
  Draft: '草稿',
  Ready: '待发送',
  Pending: '待核对',
  Blocked: '前置条件未满足',
  Sent: '已发送待回执',
  PendingReceipt: '已发送待回执',
  Unknown: '结果待查询',
  Posted: '已入账',
  Failed: '明确失败',
  PendingReview: '待复核',
  'Pending Review': '待复核',
  Returned: '退回待补充',
  Approved: '审核通过',
  Reversed: '已冲正',
  Reversing: '冲正结果待查询',
  Closed: '已复核关闭',
  Resolved: '已处理',
  Open: '待处理',
  Partial: '部分成功',
  Completed: '已完成',
  Published: '已发布',
  Effective: '已生效',
  Scheduled: '待生效',
  Suspended: '已停用',
  Superseded: '历史版本',
  Cancelled: '已取消',
  NotConnected: '未接通',
  'Not Connected': '未接通',
  Unverified: '待核实',
  Verified: '核验通过',
  'Demo Verified': '【演示】软件验证',
  Risk: '存在风险',
  Created: '已创建',
  Updated: '已更新',
  Edited: '已修改',
  Assigned: '已指派',
  Downloaded: '已下载',
  'Request Prepared': '原请求已登记',
  'Request Queued': '原请求已入队',
  'Dispatch Started': '开始发送原请求',
  'Dispatch Prerequisite Changed': '发送前置条件已变化',
  'Not Sent': '尚未发送',
  'Unsent Request Resumed': '重新核对后恢复原未发送请求',
  'Unsent Business Resumed': '原业务恢复待回执',
  'Adapter Unavailable': '接口尚未接通',
  'Provider Result': '收到 HIS 业务回执',
  'Business Result': '更新业务结果',
  'Final Result Read': '查询最终业务结果',
  'Duplicate Receipt Received': '收到重复回执',
  'Conflicting Receipt Rejected': '回执冲突，保留原结果',
  'Correction Returned': '费用修正退回补充',
  'Compensation Blocked': '补偿发送已阻断',
  'Compensation Approved': '补偿复核通过',
  'Reviewed Correction Applied': '采用已审核修正',
  'Responsibility Reminder Registered': '责任提醒已登记',
  'Notification Read': '提醒已阅读',
  'Manual Investigation Repeated': '复用原人工核查',
  'Refund Draft Saved': '退费草稿已保存',
  'Refund Submitted': '退费已提交审批',
  'Refund Returned': '退费退回补充',
  'Refund Approved': '退费审批通过',
  'Conclusion Returned': '处理结论退回补充',
  'Conclusion Approved': '处理结论复核通过',
  'Difference Closed': '差异已复核关闭',
  'Report Confirmed': '日结报告已确认',
  'Evidence Uploaded': '原业务凭据已上传',
  'Evidence Downloaded': '凭据已授权下载',
  Pass: '通过',
  Warning: '提示',
  Fail: '未通过',
  Missing: '缺少资料',
  Duplicate: '已去重',
  Submitted: '待审核',
  BillingFee: '费用',
  Fee: '费用',
  Refund: '退费申请',
  Reconciliation: '对账批次',
  Difference: '对账差异',
  DifferenceReview: '差异独立复核',
  ReconciliationReport: '对账复核报告',
  FeeCorrection: '费用修正复核',
  FeeRequest: '计费发送请求',
  RefundRequest: '冲正发送请求',
  FeeReceipt: '业务回执',
  BillingBatch: '计费批次',
  Output: '授权导出',
  'Manual Investigation': '人工核查',
  'Refund Draft Cancelled': '未提交退费草稿已作废',
};
export const t = (v: any): string =>
  v === null || v === undefined || v === ''
    ? '—'
    : typeof v === 'boolean'
      ? v
        ? '是'
        : '否'
      : labels[String(v)] || String(v);
export function State({ value }: { value: any }) {
  return (
    <Tag
      color={
        ['Posted', 'Reversed', 'Closed', 'Resolved', 'Effective', 'Pass', 'Completed'].includes(value)
          ? 'success'
          : ['Failed', 'Blocked', 'Fail'].includes(value)
            ? 'error'
            : ['Unknown', 'PendingReview', 'Returned', 'Missing'].includes(value)
              ? 'warning'
              : 'default'
      }
    >
      {t(value)}
    </Tag>
  );
}
export const money = (v: any) => {
  if (v === null || v === undefined || v === '') return '—';
  const match = String(v).match(/^(-?)(\d+)(?:\.(\d+))?$/);
  if (!match) return '待核对';
  return `${match[1] || ''}${(match[2] || '').replace(/\B(?=(\d{3})+(?!\d))/g, ',')}.${(match[3] || '').padEnd(2, '0')}`;
};
export const content = (row?: Row): Row => row?.content || {};
export const feeContent = (row?: Row): Row => {
  const raw = content(row);
  return {
    ...raw.source,
    ...raw.mapping,
    ...raw,
    mapping: typeof raw.mapping === 'string' ? raw.mapping : raw.mapping?.mapping || raw.mapping?.name || '',
  };
};
export function ActionBar({ children }: { children: ReactNode }) {
  return (
    <div className="billing-actions">
      <Typography.Text type="secondary">核对原始业务后办理</Typography.Text>
      <Space wrap>{children}</Space>
    </div>
  );
}
export function Summary({
  items,
}: {
  items: { title: string; value: any; suffix?: string; hint?: string }[];
}) {
  return (
    <div className="billing-summary">
      {items.map((x) => (
        <Card size="small" key={x.title}>
          <Statistic title={x.title} value={x.value ?? '—'} suffix={x.suffix} />
          {x.hint && <Typography.Text type="secondary">{x.hint}</Typography.Text>}
        </Card>
      ))}
    </div>
  );
}
export function Identity({ row }: { row: Row }) {
  const c = content(row);
  return (
    <Card size="small" className="billing-identity">
      <Space wrap size="large">
        <Typography.Text strong>{row.patient_name || c.patient_name || '机构业务'}</Typography.Text>
        <span>{row.patient || ''}</span>
        <span>就诊：{row.encounter_key || c.encounter_key || '—'}</span>
        <span>业务号：{row.name}</span>
        <span>版本：{row.revision || 1}</span>
        <State value={row.status} />
      </Space>
    </Card>
  );
}
export function Evidence({ rows = [] }: { rows?: Row[] }) {
  return (
    <CompactTable
      rows={rows}
      columns={[
        { title: '核验项', dataIndex: 'label', render: (v: any, r: Row) => v || r.title || r.key },
        {
          title: '当前依据',
          dataIndex: 'evidence',
          render: (v: any, r: Row) => t(v || r.message || r.detail),
        },
        {
          title: '结果',
          dataIndex: 'status',
          render: (v: any, r: Row) => (
            <State value={v || (r.passed === true ? 'Pass' : r.passed === false ? 'Blocked' : 'Unknown')} />
          ),
        },
      ]}
    />
  );
}
export function AuditTrail({ rows = [] }: { rows?: Row[] }) {
  return (
    <Timeline
      items={rows.map((r) => ({
        children: (
          <>
            <Typography.Text>{r.action_label || t(r.action)}</Typography.Text>
            <div className="billing-muted">
              {r.actor_name || r.actor || '接口回执'} · {r.creation || r.time}
            </div>
            {r.note && <div>{r.note}</div>}
          </>
        ),
      }))}
    />
  );
}
export function StaffPicker({
  company,
  value,
  onChange,
  capability = '',
  ...props
}: {
  company: string;
  value?: string;
  onChange?: (v: string) => void;
  capability?: string;
  [key: string]: any;
}) {
  const [search, setSearch] = useState('');
  const q = useRemote(async () => {
    if (!company) return [];
    const r = await C<any>('directory', { company, search, selected: value || '', capability });
    return Array.isArray(r) ? r : r.options || r.rows || [];
  }, [company, search, value, capability]);
  return (
    <Select
      {...props}
      value={value}
      onChange={onChange}
      showSearch
      filterOption={false}
      onSearch={setSearch}
      options={q.data || []}
      disabled={!company}
      placeholder="按姓名选择责任人员"
      labelRender={(x) => q.data?.find((r: Row) => r.value === x.value)?.label || '姓名待核对'}
    />
  );
}
export function ReviewFields({
  form,
  approveLabel = '同意',
  returnLabel = '退回修改',
}: {
  form: any;
  approveLabel?: string;
  returnLabel?: string;
}) {
  return (
    <>
      <Form.Item name="decision" label="本次结论" rules={required}>
        <Select
          options={[
            { value: 'approve', label: approveLabel },
            { value: 'return', label: returnLabel },
          ]}
          onChange={() => form.setFieldsValue({ reason: undefined, confirmed: false })}
        />
      </Form.Item>
      <Form.Item name="reason" label="本次意见与依据" rules={required}>
        <Input.TextArea rows={4} placeholder="切换结论后须重新填写本次依据" />
      </Form.Item>
      <Form.Item
        name="confirmed"
        valuePropName="checked"
        rules={[
          {
            validator: (_, v) =>
              v ? Promise.resolve() : Promise.reject(new Error('请核对原业务和影响范围')),
          },
        ]}
      >
        <Checkbox>已核对原业务、版本与影响范围</Checkbox>
      </Form.Item>
    </>
  );
}
export function Facts({ items }: { items: { label: string; value: any }[] }) {
  return (
    <Descriptions
      column={{ xs: 1, sm: 2 }}
      size="small"
      items={items.map((x) => ({ key: x.label, label: x.label, children: t(x.value) }))}
    />
  );
}
export function useDraftGuard(_form: any, save?: () => Promise<void>) {
  const ui = useBilling();
  const saveRef = useRef(save);
  saveRef.current = save;
  const hasSave = !!save;
  useEffect(() => {
    ui.registerDraft(
      hasSave
        ? async () => {
            await saveRef.current?.();
          }
        : undefined,
    );
    return () => ui.registerDraft(undefined);
  }, [ui.registerDraft, hasSave]);
  return () => ui.setDirty(true);
}
export function Connection({ connected, message }: { connected?: boolean; message?: string }) {
  return connected === false ? (
    <Tag color="warning" title={message || '目录、入账和冲正结果以实际源系统回执为准。'}>
      HIS 接口待接入
    </Tag>
  ) : null;
}

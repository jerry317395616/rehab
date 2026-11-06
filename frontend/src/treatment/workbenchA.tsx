import { Alert, Card, Descriptions, Empty, Space, Tag, Typography } from 'antd';
import { CompactTable, text } from '../patient/shared';
import { api } from '../services/api';
import type { Row } from '../services/types';
export type Context = { patient: string; encounter: string; episode: string; options?: Row };
export const T = <R = Row>(method: string, args: Row = {}) =>
  api<R>(`treatment_v9_api.${method}`, args, true);
export const preview = (menu: string, action: string, data: Row) => T('preview', { menu, action, data });
export const rowsOf = (value: any): Row[] => (Array.isArray(value) ? value : value?.rows || []);
export function StateTag({ value }: { value: any }) {
  const labels: Record<string, string> = {
    Waiting: '候诊中',
    Called: '已叫号',
    Present: '已到治疗区',
    Missed: '过号',
    'Not Arrived': '待签到',
    Running: '执行中',
    Ended: '实际已结束',
    Interrupted: '已中断',
    Prepared: '待提交',
    Saved: '已保存',
    Failed: '未保存',
    Requested: '待本人确认',
    Unable: '无法确认',
  };
  return (
    <Tag
      color={
        ['Failed', 'Interrupted', 'Missed'].includes(value)
          ? 'warning'
          : ['Ended', 'Saved', 'Present'].includes(value)
            ? 'success'
            : undefined
      }
    >
      {labels[value] || text(value)}
    </Tag>
  );
}
export function IdentityStrip({ data }: { data?: Row }) {
  const p = data?.identity || data?.task || data || {};
  return (
    <Card size="small" className="v9-identity">
      <Space wrap>
        <Typography.Text strong>{p.patient_name || '患者身份待核对'}</Typography.Text>
        <span>{p.patient || '—'}</span>
        <span>本次就诊 {data?.visit?.key || data?.encounter || p.encounter_key || '—'}</span>
        <span>康复疗程 {data?.episode || p.episode || '—'}</span>
        <span>{text(p.care_setting)}</span>
      </Space>
    </Card>
  );
}
export function Feedback({ value }: { value?: Row }) {
  if (!value) return null;
  return (
    <div className="v9-feedback">
      <Alert
        showIcon
        type={value.valid === false ? 'error' : value.found === false ? 'warning' : 'info'}
        message={
          value.message ||
          value.reason ||
          (value.reservation_created === false ? '预览完成，尚未占用资源' : '已取得服务器业务回执')
        }
      />
      <Descriptions
        size="small"
        column={3}
        items={['name', 'request_id', 'operation']
          .filter((k) => value[k])
          .map((k) => ({
            key: k,
            label: { name: '业务编号', request_id: '请求编号', operation: '操作回执' }[k],
            children: value[k],
          }))}
      />
      {Array.isArray(value.rows) && (
        <CompactTable
          rows={value.rows}
          rowKey={(r: Row, i: number) => r.name || r.task?.name || r.index || i}
          columns={[
            {
              title: '任务 / 医嘱',
              render: (_: any, r: Row) =>
                (typeof r.task === 'string' ? r.task : r.task?.name) || r.rehab_order || r.name || r.index,
            },
            {
              title: '状态',
              render: (_: any, r: Row) => (
                <StateTag
                  value={
                    r.status ||
                    (r.ok === false || r.valid === false
                      ? 'Failed'
                      : r.ok === true || r.valid === true
                        ? value.reservation_created === false
                          ? '可安排'
                          : 'Saved'
                        : 'Pending')
                  }
                />
              ),
            },
            {
              title: '原因 / 通知回执',
              render: (_: any, r: Row) =>
                r.reason ||
                r.message ||
                (
                  {
                    'Queued locally': '已登记院内通知，外部送达待核实',
                    'Not sent': '尚未发送通知',
                  } as Record<string, string>
                )[r.notification] ||
                text(r.notification),
            },
          ]}
        />
      )}
    </div>
  );
}
export function EmptyPanel({ label = '当前授权范围暂无记录' }: { label?: string }) {
  return <Empty description={label} />;
}

import { Alert, Card, Drawer } from 'antd';
import { AuditTrail, C, content, Facts, Loading, money, type Row, useRemote } from './shared';

export function SourceEvidence({
  open,
  onClose,
  task,
  fee,
  business,
}: {
  open: boolean;
  onClose: () => void;
  task?: string;
  fee?: string;
  business?: string;
}) {
  const source = useRemote(async () => {
    if (!open) return {} as Row;
    if (business) return C('detail', { menu: '02', name: business });
    return C('preview', { menu: '01', action: 'billing.execution', data: fee ? { name: fee } : { task } });
  }, [open, task, fee, business]);
  const v = source.data?.source || source.data || {};
  const record = source.data?.record;
  const raw = content(record);
  const proof = raw.response || raw.result || raw;
  return (
    <Drawer
      title={business ? '原费用证据 · 只读核查' : '原执行记录 · 只读核查'}
      open={open}
      onClose={onClose}
      width="min(920px, 100vw)"
    >
      <Loading busy={source.busy} error={source.error} retry={source.reload}>
        {business ? (
          <>
            <Card title="原费用与业务回执">
              <Facts
                items={[
                  { label: '业务号', value: record?.name },
                  { label: '患者', value: record?.patient_name },
                  { label: '就诊', value: record?.encounter_key },
                  { label: '状态', value: record?.status },
                  { label: '原费用', value: proof.fee || raw.fee },
                  { label: '原请求', value: proof.request || raw.request_name },
                  { label: '执行号', value: proof.execution || raw.execution },
                  { label: '数量', value: proof.quantity || raw.quantity },
                  { label: '金额', value: money(proof.amount || raw.amount) },
                  { label: '币种', value: proof.currency || raw.currency },
                  { label: 'HIS凭据', value: proof.provider_receipt },
                  { label: '源系统时间', value: proof.occurred_at },
                  { label: '处理依据', value: proof.message || raw.reason },
                ]}
              />
            </Card>
            <Card title="原始办理轨迹">
              <AuditTrail rows={source.data?.history || []} />
            </Card>
          </>
        ) : (
          <>
            <Alert
              type="info"
              showIcon
              title="临床事实与费用处理分别留存"
              description="本页按当前岗位和原业务权限读取实际执行，不能补造执行、代替签署或修改临床数量。"
            />
            <Card title="患者、就诊与原执行">
              <Facts
                items={[
                  { label: '患者', value: v.patient_name },
                  { label: '患者号', value: v.patient },
                  { label: '就诊', value: v.encounter_key },
                  { label: '机构', value: v.company },
                  { label: '科室', value: v.department },
                  { label: '治疗任务', value: v.task },
                  { label: '实际执行号', value: v.execution },
                  { label: '医嘱', value: v.order },
                  { label: '医嘱状态', value: v.order_status },
                  { label: '治疗项目', value: v.therapy_type },
                  { label: '执行状态', value: v.execution_status },
                  { label: '实际开始', value: v.actual_start },
                  { label: '实际结束', value: v.actual_end },
                  { label: '实际数量', value: v.quantity },
                  { label: '执行单位', value: v.unit },
                  { label: '执行记录核对', value: v.execution_confirmation_status },
                  { label: '执行记录核对说明', value: v.execution_confirmation_message },
                  { label: '执行责任人', value: v.actor_name || v.actor },
                  { label: '原始治疗记录', value: v.session },
                ]}
              />
            </Card>
          </>
        )}
      </Loading>
    </Drawer>
  );
}

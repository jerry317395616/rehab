import { Alert, Descriptions, Form, Input, Select } from 'antd';
import { useState } from 'react';
import type { Row } from '../services/types';
import {
  SafeButton as Button,
  ClinicalDrawer,
  CompactTable,
  call,
  Loading,
  legacy,
  RequiredConfirm,
  stamp,
  text,
  useClinical,
  useRemote,
} from './shared';

export function AccessRequest({
  open,
  search,
  onClose,
}: {
  open: boolean;
  search: string;
  onClose: () => void;
}) {
  const c = useClinical();
  const [form] = Form.useForm();
  return (
    <ClinicalDrawer
      title="申请患者资料调阅"
      open={open}
      onClose={() => {
        onClose();
        c.setDirty(false);
        form.resetFields();
      }}
      form={form}
      footer={
        <Button
          type="primary"
          loading={c.writing}
          disabled={!!c.pending}
          onClick={async () => {
            const v = await form.validateFields();
            await c.perform('access_request', { reason: v.reason, search });
            c.setDirty(false);
            onClose();
            form.resetFields();
          }}
        >
          登记调阅申请
        </Button>
      }
    >
      <Alert showIcon title="检索无结果不代表患者存在或不存在。申请仅登记用途，不自动扩大患者权限。" />
      <Form form={form} layout="vertical" onValuesChange={() => c.setDirty(true)}>
        <Form.Item
          className="patient-section-gap"
          name="reason"
          label="实际调阅用途与授权依据"
          rules={[{ required: true }]}
        >
          <Input.TextArea rows={5} maxLength={2000} />
        </Form.Item>
        <RequiredConfirm label="我已核对当前工作范围，申请由授权岗位另行审核" />
      </Form>
    </ClinicalDrawer>
  );
}

export function StopOrder({
  open,
  patient,
  encounter,
  onClose,
  onSaved,
}: {
  open: boolean;
  patient: string;
  encounter: string;
  onClose: () => void;
  onSaved: (row: Row) => void;
}) {
  const c = useClinical();
  const [form] = Form.useForm();
  const [preview, setPreview] = useState<Row>();
  const options = useRemote(
    () => (open ? call('hold_options', { patient, encounter }) : Promise.resolve(undefined)),
    [open, patient, encounter],
  );
  const submit = async () => {
    const v = await form.validateFields();
    if (!preview) {
      setPreview(await call('stop_preview', { patient, encounter, rehab_order: v.rehab_order }));
      return;
    }
    const r = await c.perform('stop_order', {
      patient,
      encounter,
      rehab_order: v.rehab_order,
      token: preview.token,
      reason: v.reason,
      clinical_reference: v.clinical_reference,
    });
    c.setDirty(false);
    setPreview(undefined);
    form.resetFields();
    onSaved(r);
    onClose();
  };
  return (
    <ClinicalDrawer
      open={open}
      title="结束医嘱治疗与影响核对"
      form={form}
      onClose={() => {
        onClose();
        setPreview(undefined);
        form.resetFields();
        c.setDirty(false);
      }}
      footer={
        <Button
          type="primary"
          danger
          loading={c.writing}
          disabled={!!c.pending || !options.data?.can_stop}
          onClick={submit}
        >
          {preview ? '确认停止本医嘱后续治疗' : '预览停止影响'}
        </Button>
      }
    >
      <Loading busy={options.busy} error={options.error}>
        <Form
          form={form}
          layout="vertical"
          onValuesChange={(changed) => {
            c.setDirty(true);
            if (!('confirmed' in changed)) setPreview(undefined);
          }}
        >
          <Form.Item name="rehab_order" label="要结束治疗的原医嘱" rules={[{ required: true }]}>
            <Select
              options={options.data?.orders.map((r: Row) => ({
                value: r.name,
                label: `${r.therapy_type} · ${r.name}`,
              }))}
            />
          </Form.Item>
          <Form.Item name="reason" label="停止后续治疗的实际原因" rules={[{ required: true }]}>
            <Input.TextArea rows={3} maxLength={2000} />
          </Form.Item>
          <Form.Item name="clinical_reference" label="临床核对依据" rules={[{ required: true }]}>
            <Input.TextArea rows={3} maxLength={2000} />
          </Form.Item>
          {preview && (
            <>
              <Alert showIcon type="warning" title={preview.notice} />
              <CompactTable
                rows={preview.affected}
                columns={[
                  { title: '受影响任务', dataIndex: 'name' },
                  { title: '实际执行人', dataIndex: 'assigned_to_name' },
                  { title: '原计划时间', render: (_: any, r: Row) => stamp(r.starts_at) },
                ]}
              />
              <RequiredConfirm label="已核对全部影响，停止后不会通过恢复暂停重开本医嘱治疗" />
            </>
          )}
        </Form>
      </Loading>
    </ClinicalDrawer>
  );
}

export function HoldNotices({ name, onClose }: { name?: string; onClose: () => void }) {
  const data = useRemote(
    () => (name ? call('hold_notifications', { name }) : Promise.resolve(undefined)),
    [name],
  );
  return (
    <ClinicalDrawer open={!!name} title="暂停登记与通知回执" onClose={onClose}>
      <Loading busy={data.busy} error={data.error}>
        <Alert showIcon title={data.data?.notice} />
        <CompactTable
          rows={data.data?.rows.map((r: Row, i: number) => ({ ...r, key: i }))}
          rowKey="key"
          columns={[
            { title: '实际接收人', dataIndex: 'user_name' },
            { title: '站内登记', dataIndex: 'state' },
            { title: '消息已读', dataIndex: 'read_state' },
            { title: '登记时间', render: (_: any, r: Row) => stamp(r.created_at) },
            { title: '外部送达', render: () => '未取得外部送达回执' },
          ]}
        />
      </Loading>
    </ClinicalDrawer>
  );
}

export function IdentityDrawer({
  patient,
  encounter,
  open,
  onClose,
}: {
  patient: string;
  encounter: string;
  open: boolean;
  onClose: () => void;
}) {
  const c = useClinical();
  const data = useRemote(
    () => (open ? call('identity', { patient }) : Promise.resolve(undefined)),
    [open, patient],
  );
  return (
    <ClinicalDrawer open={open} title="患者主索引与旧标识映射" onClose={onClose}>
      <Loading busy={data.busy} error={data.error}>
        <Descriptions
          bordered
          column={1}
          items={[
            { key: 'mpi', label: '患者主索引', children: data.data?.index.identity },
            { key: 'primary', label: '当前主患者档案', children: data.data?.index.primary_patient },
          ]}
        />
        <Alert
          className="patient-section-gap"
          showIcon
          title="患者、就诊和疗程分别标识。合并保留原编号映射，不把不同次住院资料改写为同一次就诊。"
        />
        <CompactTable
          rows={data.data?.index.members}
          rowKey="patient"
          columns={[
            { title: '患者档案号', dataIndex: 'patient' },
            { title: '姓名', dataIndex: 'patient_name' },
            { title: '旧标识 / 主索引', dataIndex: 'identity' },
            {
              title: '授权就诊',
              render: (_: any, r: Row) =>
                r.encounters?.map((v: Row) => (
                  <div key={v.key}>
                    {v.name} · {stamp(v.starts_at)}
                  </div>
                )),
            },
          ]}
        />
        {data.data?.index.can_manage && (
          <Button
            className="patient-section-gap"
            onClick={() =>
              c.go(
                legacy(`rehab-patients/${encodeURIComponent(patient)}`, {
                  rehab_list_patient: patient,
                  rehab_list_encounter: encounter,
                  rehab_patient_tab: 'identity',
                }),
              )
            }
          >
            进入患者身份核对与独立审核
          </Button>
        )}
        {data.data?.history?.rows?.length > 0 && (
          <CompactTable
            rows={data.data?.history.rows}
            columns={[
              { title: '申请编号', dataIndex: 'name' },
              { title: '类型', dataIndex: 'action_type' },
              { title: '状态', render: (_: any, r: Row) => text(r.status) },
              { title: '原始依据', dataIndex: 'evidence' },
            ]}
          />
        )}
      </Loading>
    </ClinicalDrawer>
  );
}

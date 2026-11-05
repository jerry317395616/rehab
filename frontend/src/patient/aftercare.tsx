import { Alert, DatePicker, Descriptions, Form, Input, Select, Space } from 'antd';
import { useState } from 'react';
import type { Row } from '../services/types';
import {
  SafeButton as Button,
  ClinicalDrawer,
  call,
  Loading,
  legacy,
  RequiredConfirm,
  text,
  useClinical,
  useRemote,
} from './shared';

export function FollowupDrawer({ row, onClose }: { row?: Row; onClose: () => void }) {
  const c = useClinical();
  const [form] = Form.useForm();
  const [receipt, setReceipt] = useState<Row>();
  const data = useRemote(
    () =>
      row
        ? call('followup_context', { patient: row.patient || row.name, encounter: row.encounter_key })
        : Promise.resolve(undefined),
    [row?.row_key || row?.patient, row?.encounter_key],
  );
  const plans = data.data?.plans || [];
  const submit = async () => {
    if (!row) return;
    if (plans.length) {
      c.go(legacy(`rehab-followups/plan/${encodeURIComponent(plans[0].name)}`));
      return;
    }
    const values = await form.validateFields();
    const assignee = data.data?.options.assignees.find((a: Row) => `${a.name}|${a.role}` === values.assignee);
    const result = await c.perform('followup_create', {
      patient: row.patient || row.name,
      encounter: row.encounter_key,
      title: values.title,
      template: values.template,
      starts_on: values.starts_on.format('YYYY-MM-DD'),
      assigned_to: assignee.name,
      assigned_role: assignee.role,
      contact_basis: values.contact_basis,
    });
    setReceipt(result);
    c.setDirty(false);
    data.reload();
  };
  return (
    <ClinicalDrawer
      title="从出院就诊建立随访"
      open={!!row}
      onClose={() => {
        setReceipt(undefined);
        form.resetFields();
        onClose();
        c.setDirty(false);
      }}
      form={form}
      footer={
        <Button
          type="primary"
          loading={c.writing}
          disabled={
            !!c.pending ||
            !data.data ||
            (!plans.length && (!data.data?.options.can_plan || !data.data?.options.templates?.length))
          }
          onClick={submit}
        >
          {plans.length ? '打开原有随访计划' : '转入并完善计划'}
        </Button>
      }
    >
      <Loading busy={data.busy} error={data.error}>
        {data.data && !plans.length && !data.data.options.templates?.length && (
          <Alert
            showIcon
            type="warning"
            title="当前机构暂无已发布随访模板，请先完成模板核对。"
            action={<Button onClick={() => c.go(legacy('rehab-followups/templates'))}>查看随访模板</Button>}
          />
        )}
        <Descriptions
          bordered
          column={2}
          items={[
            { key: 'patient', label: '患者', children: row?.patient_name },
            { key: 'encounter', label: '来源就诊', children: row?.encounter_key?.slice(3) },
            { key: 'date', label: '出院日期', children: row?.encounter?.ends_at },
          ]}
        />
        {plans.length ? (
          <Alert
            className="patient-section-gap"
            showIcon
            type="success"
            title="本次出院已有有效随访计划，将引用原计划。"
            description={plans.map((p: Row) => p.title || p.name).join('、')}
          />
        ) : (
          <Form
            form={form}
            layout="vertical"
            className="patient-section-gap"
            onValuesChange={() => c.setDirty(true)}
          >
            <Form.Item name="title" label="计划用途 / 名称" rules={[{ required: true }]}>
              <Input />
            </Form.Item>
            <div className="patient-form-grid">
              <Form.Item name="template" label="已发布随访模板" rules={[{ required: true }]}>
                <Select
                  options={data.data?.options.templates?.map((t: Row) => ({ value: t.name, label: t.title }))}
                />
              </Form.Item>
              <Form.Item name="assignee" label="实际负责人员" rules={[{ required: true }]}>
                <Select
                  options={data.data?.options.assignees?.map((u: Row) => ({
                    value: `${u.name}|${u.role}`,
                    label: `${u.full_name} · ${text(u.role)}`,
                  }))}
                />
              </Form.Item>
              <Form.Item name="starts_on" label="计划起始日期" rules={[{ required: true }]}>
                <DatePicker />
              </Form.Item>
            </div>
            <Form.Item name="contact_basis" label="联系授权与核实依据" rules={[{ required: true }]}>
              <Input.TextArea rows={3} />
            </Form.Item>
            <RequiredConfirm label="已核对来源就诊及联系授权，草稿须在发布前再次核验" />
          </Form>
        )}
        <Alert
          className="patient-section-gap"
          showIcon
          type="info"
          title={data.data?.contact_notice || '须核对联系依据、授权与有效期。'}
        />
        {receipt && (
          <Space className="patient-section-gap">
            <Button onClick={() => c.go(legacy(`rehab-followups/plan/${encodeURIComponent(receipt.name)}`))}>
              完善随访计划
            </Button>
          </Space>
        )}
      </Loading>
    </ClinicalDrawer>
  );
}

import { Alert, Col, DatePicker, Form, Row as GridRow, Input, InputNumber, Select, Switch } from 'antd';
import dayjs from 'dayjs';
import { useRef, useState } from 'react';
import { api } from '../services/api';
import type { Field, Row } from '../services/types';
import { common, forms } from '../spec/forms';
import StructuredField from './StructuredField';

export function fieldsFor(kind: string) {
  return [...common, ...(forms[kind] || [])];
}
export function formValues(kind: string, data: Row) {
  const result = { ...data };
  for (const f of fieldsFor(kind))
    if (['date', 'datetime'].includes(f.type || '') && result[f.key]) result[f.key] = dayjs(result[f.key]);
  return result;
}
export function serializeForm(kind: string, data: Row) {
  const result = { ...data };
  for (const f of fieldsFor(kind))
    if (result[f.key] && ['date', 'datetime'].includes(f.type || ''))
      result[f.key] = dayjs(result[f.key]).format(f.type === 'date' ? 'YYYY-MM-DD' : 'YYYY-MM-DD HH:mm:ss');
  return result;
}

export default function RecordForm({
  kind,
  form,
  disabled,
  options,
  onChange,
  module,
  labels,
}: {
  kind: string;
  form: any;
  disabled: boolean;
  options: Row;
  onChange?: () => void;
  module: string;
  labels?: Row;
}) {
  const fields = fieldsFor(kind);
  const copySeq = useRef(0);
  const [lookups, setLookups] = useState<Row>({});
  const lookupSeq = useRef<Record<string, number>>({});
  async function searchLookup(key: string, search: string) {
    const n = (lookupSeq.current[key] || 0) + 1;
    lookupSeq.current[key] = n;
    try {
      const rows = await api<Row[]>('lookup', { module, field: key, search });
      if (lookupSeq.current[key] === n) setLookups((old) => ({ ...old, [key]: rows }));
    } catch {
      /* existing selections remain visible on a failed lookup */
    }
  }
  function control(f: Field) {
    if (f.type === 'json') return <StructuredField fieldKey={f.key} disabled={disabled} options={options} />;
    if (f.type === 'textarea')
      return <Input.TextArea rows={3} maxLength={4000} showCount disabled={disabled} />;
    if (f.type === 'number')
      return <InputNumber min={1} max={1000000} style={{ width: '100%' }} disabled={disabled} />;
    if (f.type === 'date' || f.type === 'datetime')
      return <DatePicker showTime={f.type === 'datetime'} style={{ width: '100%' }} disabled={disabled} />;
    if (f.type === 'switch') return <Switch disabled={disabled} />;
    if (f.type === 'select') {
      const key = {
        company: 'companies',
        department: 'departments',
        staff: 'staff',
        user: 'users',
        reviewer: 'users',
        responsible: 'users',
        business_approver: 'users',
        it_approver: 'users',
        therapy_type: 'therapy_types',
        copy_from: 'roles',
      }[f.key];
      let items =
        f.options?.map((v) => ({
          value: v,
          label:
            (
              {
                'Medical Department': '医疗科室',
                'Rehab Therapy Team': '康复治疗组',
                'Therapy Type': '治疗项目',
                'Rehab Acupoint': '经络穴位',
                'Rehab Resource': '设备与场地',
                Local: '本地维护',
              } as Row
            )[v] || v,
        })) || (key ? lookups[key] || options[key] || [] : []);
      if (key === 'roles')
        items = items.map((x: any) => (typeof x === 'string' ? { value: x, label: x } : x));
      const current = labels?.[f.key];
      if (current && !items.some((x: any) => x.value === current.value)) items = [current, ...items];
      return (
        <Select
          showSearch
          allowClear
          optionFilterProp="label"
          disabled={disabled}
          options={items}
          onSearch={key && key !== 'roles' ? (term) => searchLookup(key, term) : undefined}
          filterOption={key && key !== 'roles' ? false : undefined}
          placeholder={`请选择${f.label}`}
          notFoundContent="当前权限范围没有可选记录"
        />
      );
    }
    return <Input disabled={disabled} maxLength={300} autoComplete="off" />;
  }
  return (
    <>
      <Alert
        showIcon
        type="info"
        title="草稿保存后不会立即影响业务。请核对范围，完成独立审核后再执行生效操作。"
        style={{ marginBottom: 20 }}
      />
      <Form
        form={form}
        layout="vertical"
        disabled={disabled}
        scrollToFirstError
        onValuesChange={async (changed) => {
          onChange?.();
          if (kind === 'role_profile' && changed.copy_from) {
            const n = ++copySeq.current;
            try {
              const value = await api<Row>('role_matrix', { role: changed.copy_from });
              if (n !== copySeq.current) return;
              const matrix = value.permissions
                .filter(
                  (p: Row) =>
                    p.parent.startsWith('Rehab ') &&
                    !p.parent.startsWith('Rehab Admin ') &&
                    p.permlevel === 0,
                )
                .map((p: Row) => ({
                  doctype: p.parent,
                  ...Object.fromEntries(
                    ['read', 'write', 'create', 'print', 'export', 'if_owner'].map((k) => [k, !!p[k]]),
                  ),
                }));
              form.setFieldsValue({ matrix });
            } catch {
              /* the draft is unchanged if the source role cannot be read */
            }
          }
        }}
      >
        <GridRow gutter={20}>
          {fields.map((f) => (
            <Col
              span={f.type === 'json' || f.type === 'textarea' ? 24 : 12}
              xs={24}
              md={f.type === 'json' || f.type === 'textarea' ? 24 : 12}
              key={f.key}
            >
              <Form.Item
                name={f.key}
                label={f.label}
                extra={f.hint}
                rules={[
                  { required: f.required, message: `请填写${f.label}` },
                  ...(f.key === 'email'
                    ? [{ type: 'email' as const, message: '请输入有效医院账号地址' }]
                    : []),
                ]}
              >
                {control(f)}
              </Form.Item>
            </Col>
          ))}
        </GridRow>
      </Form>
    </>
  );
}

import {
  EditableProTable,
  ModalForm,
  type ProColumns,
  ProFormDependency,
  ProFormDigit,
  ProFormSelect,
  ProFormSwitch,
  ProFormText,
} from '@ant-design/pro-components';
import type { FormInstance } from 'antd';
import { Button, Form, Typography } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { C, type Row } from './shared';

export const required = [{ required: true, message: '请填写或选择' }];
const decimal = [
  ...required,
  { pattern: /^\d+(?:\.\d{1,8})?$/, message: '请输入明确的非负十进制值，最多8位小数' },
];
export const kinds: Record<string, string> = {
  qualification: '医师与治疗师资质',
  department: '科室范围',
  max_units: '周期次数或数量',
  max_amount: '周期金额',
  min_gap: '最小治疗间隔',
  combination: '互斥项目',
  order_total: '医嘱总次数',
  max_days: '治疗天数',
};
export const stages = [
  { value: 'Order', label: '医嘱开立' },
  { value: 'Schedule', label: '治疗排程' },
  { value: 'Execution', label: '实际执行' },
  { value: 'Billing', label: '实际计费' },
];
export const periods = [
  { value: 'Encounter', label: '单次就诊（原住院／门诊接诊）' },
  { value: 'CalendarDay', label: '自然日' },
  { value: 'CalendarWeek', label: '自然周' },
  { value: 'CalendarMonth', label: '自然月' },
  { value: 'CalendarYear', label: '自然年' },
  { value: 'RollingDays', label: '滚动时长' },
  { value: 'RollingCalendarDays', label: '滚动自然日' },
];
const settings = [
  { value: 'Inpatient', label: '住院' },
  { value: 'Outpatient', label: '门诊' },
  { value: 'Bedside', label: '床旁' },
];
export const sourceChoices = async (company: string, doctype: string, keyWords = '', extra: Row = {}) =>
  (
    await C('preview', {
      menu: '04',
      action: 'insurance.sources',
      data: { company, doctype, search: keyWords, ...extra },
    })
  ).rows;
export const editorRows = (rows: Row[] = []) =>
  rows.map((row) => ({
    ...row,
    ...(row.kind ? { enabled: row.enabled ?? true } : {}),
    _row: crypto.randomUUID(),
  }));
export const cleanRows = (rows: Row[] = []) =>
  rows.map((row) =>
    Object.fromEntries(
      (row.kind
        ? ['key', 'title', 'kind', 'entries', 'stages', 'severity', 'params', 'enabled', 'ahead']
        : [
            'key',
            'therapy_type',
            'item_code',
            'code_system',
            'code_value',
            'unit',
            'source_uom',
            'unit_basis',
            'units_per_basis',
            'care_settings',
          ]
      )
        .filter((key) => row[key] !== undefined)
        .map((key) => [key, row[key]]),
    ),
  );
const enumOf = (options: Row[]) => Object.fromEntries(options.map((row) => [row.value, { text: row.label }]));

/** Source-linked coding rows and rule conditions, composed only from official UI. */
export function InsuranceRows({
  form,
  company,
  field,
  entries = [],
  locked,
  onDirty,
}: {
  form: FormInstance;
  company: string;
  field: 'catalog' | 'rules';
  entries?: Row[];
  locked: boolean;
  onDirty: () => void;
}) {
  const rows: Row[] = Form.useWatch(field, form) || [];
  const [selected, setSelected] = useState<Row>();
  const [modalForm] = Form.useForm();
  const code = field === 'catalog';
  const previousKinds = useRef<Record<string, string>>({});
  useEffect(() => {
    previousKinds.current = Object.fromEntries(rows.map((row) => [row._row, row.kind]));
  }, [rows]);
  const update = (next: readonly Row[]) => {
    form.setFieldValue(
      field,
      next.map((row) => {
        const previous = previousKinds.current[row._row];
        return !code && previous && previous !== row.kind ? { ...row, params: {}, ahead: undefined } : row;
      }),
    );
    onDirty();
  };
  const open = (row: Row) => {
    modalForm.resetFields();
    modalForm.setFieldsValue(
      code
        ? row
        : {
            include_planned: false,
            ...row.params,
            entries: row.entries,
            stages: row.stages,
            ahead_enabled: !!row.ahead,
            ahead_remaining: row.ahead?.remaining,
          },
    );
    setSelected(row);
  };
  const columns: ProColumns<Row>[] = [
    {
      title: '标识',
      dataIndex: 'key',
      width: 140,
      formItemProps: {
        rules: [...required, { pattern: /^[a-z][a-z0-9_]{0,63}$/, message: '使用小写字母、数字及下划线' }],
      },
    },
    ...(code
      ? [
          { title: '治疗项目', dataIndex: 'therapy_type', editable: false as const, ellipsis: true },
          { title: '医保单位', dataIndex: 'unit', width: 95, formItemProps: { rules: required } },
          {
            title: '计量依据',
            dataIndex: 'unit_basis',
            valueType: 'select' as const,
            valueEnum: enumOf([
              { value: 'Session', label: '治疗次数' },
              { value: 'Minute', label: '实际分钟' },
              { value: 'InvoiceQuantity', label: '原始收费数量' },
            ]),
            width: 140,
            formItemProps: { rules: required },
          },
          {
            title: '单位换算量',
            dataIndex: 'units_per_basis',
            width: 120,
            formItemProps: { rules: decimal },
          },
        ]
      : [
          { title: '条件名称', dataIndex: 'title', width: 180, formItemProps: { rules: required } },
          {
            title: '条件类型',
            dataIndex: 'kind',
            valueType: 'select' as const,
            valueEnum: Object.fromEntries(Object.entries(kinds).map(([key, text]) => [key, { text }])),
            width: 170,
            formItemProps: { rules: required },
          },
          { title: '启用', dataIndex: 'enabled', valueType: 'switch' as const, width: 75 },
          {
            title: '级别',
            dataIndex: 'severity',
            valueType: 'select' as const,
            valueEnum: { Warn: { text: '提醒' }, Block: { text: '阻断' } },
            width: 90,
            formItemProps: { rules: required },
          },
        ]),
    {
      title: code ? '来源资料' : '范围与参数',
      dataIndex: '_source_picker',
      editable: false,
      width: 135,
      render: (_, row) => (
        <Button type="link" disabled={locked} onClick={() => open(row)}>
          {code ? '选择原生来源' : '条件设置'}
        </Button>
      ),
    },
    { title: '操作', valueType: 'option', width: 75 },
  ];
  const canAhead = selected && ['max_units', 'max_amount', 'max_days', 'order_total'].includes(selected.kind);
  return (
    <>
      <EditableProTable<Row>
        name={field}
        rowKey="_row"
        value={rows}
        onChange={update}
        columns={columns}
        search={false}
        options={false}
        scroll={{ x: 1050 }}
        pagination={{ pageSize: 10 }}
        maxLength={code ? 1000 : 200}
        recordCreatorProps={
          locked
            ? false
            : {
                newRecordType: 'dataSource',
                creatorButtonText: code ? '新增编码项' : '新增条件',
                record: () => ({
                  _row: crypto.randomUUID(),
                  key: 'entry_' + crypto.randomUUID().replaceAll('-', '').slice(0, 8),
                  ...(code
                    ? { unit_basis: 'Session', units_per_basis: '1', care_settings: [] }
                    : {
                        title: '',
                        kind: 'max_units',
                        entries: [],
                        stages: ['Schedule'],
                        severity: 'Warn',
                        enabled: true,
                        params: {},
                      }),
                }),
              }
        }
        editable={{
          type: 'multiple',
          editableKeys: locked ? [] : rows.map((row) => row._row),
          onValuesChange: (_, data) => update(data),
          actionRender: (_, __, dom) => [dom.delete],
        }}
        formItemProps={{
          rules: [
            {
              validator: () =>
                rows.length ? Promise.resolve() : Promise.reject(new Error('至少登记一条完整内容')),
            },
          ],
        }}
      />
      {selected && (
        <ModalForm
          name="insurance_condition"
          title={code ? '编码项的原生来源' : '条件范围与参数'}
          open
          form={modalForm}
          width={800}
          modalProps={{ destroyOnHidden: true, maskClosable: false }}
          onOpenChange={(value) => {
            if (!value) setSelected(undefined);
          }}
          submitter={{
            searchConfig: { submitText: '应用到当前草稿' },
            submitButtonProps: { disabled: locked },
          }}
          onValuesChange={(changed) => {
            if ('therapy_type' in changed) modalForm.setFieldValue('item_code', undefined);
            if ('code_system' in changed) modalForm.setFieldValue('code_value', undefined);
          }}
          onFinish={async (values) => {
            let next: Row;
            if (code) next = { ...selected, ...values };
            else {
              const { entries: chosen, stages: at, ahead_enabled, ahead_remaining, ...params } = values;
              if (['max_units', 'max_amount', 'order_total'].includes(selected.kind))
                params.maximum = String(params.maximum);
              next = { ...selected, entries: chosen, stages: at, params };
              delete next.ahead;
              if (ahead_enabled) next.ahead = { remaining: String(ahead_remaining) };
            }
            update(rows.map((row) => (row._row === selected._row ? next : row)));
            setSelected(undefined);
            return true;
          }}
        >
          {code ? (
            <>
              <ProFormSelect
                name="therapy_type"
                label="治疗项目"
                rules={required}
                params={{ company }}
                request={async ({ keyWords }) =>
                  sourceChoices(company, 'Therapy Type', keyWords, { selected: selected.therapy_type })
                }
                fieldProps={{ showSearch: { filterOption: false } }}
              />
              <ProFormDependency name={['therapy_type']}>
                {({ therapy_type }) => (
                  <ProFormSelect
                    name="item_code"
                    label="关联的原生收费项目"
                    rules={required}
                    params={{ company, therapy_type }}
                    request={async ({ keyWords }) =>
                      therapy_type
                        ? sourceChoices(company, 'Item', keyWords, {
                            therapy_type,
                            selected: selected.item_code,
                          })
                        : []
                    }
                    fieldProps={{ showSearch: { filterOption: false } }}
                  />
                )}
              </ProFormDependency>
              <ProFormSelect
                name="code_system"
                label="医保编码系统"
                rules={required}
                params={{ company }}
                request={async ({ keyWords }) =>
                  sourceChoices(company, 'Code System', keyWords, { selected: selected.code_system })
                }
                fieldProps={{ showSearch: { filterOption: false } }}
              />
              <ProFormDependency name={['code_system']}>
                {({ code_system }) => (
                  <ProFormSelect
                    name="code_value"
                    label="所属系统中的医保编码"
                    rules={required}
                    params={{ company, code_system }}
                    request={async ({ keyWords }) =>
                      code_system
                        ? sourceChoices(company, 'Code Value', keyWords, {
                            code_system,
                            selected: selected.code_value,
                          })
                        : []
                    }
                    fieldProps={{ showSearch: { filterOption: false } }}
                  />
                )}
              </ProFormDependency>
              <ProFormSelect
                name="source_uom"
                label="原生计费单位"
                rules={required}
                params={{ company }}
                request={async ({ keyWords }) =>
                  sourceChoices(company, 'UOM', keyWords, { selected: selected.source_uom })
                }
                fieldProps={{ showSearch: { filterOption: false } }}
              />
              <ProFormSelect
                name="care_settings"
                label="适用患者场景"
                rules={required}
                mode="multiple"
                options={settings}
              />
            </>
          ) : (
            <>
              <Typography.Paragraph>
                {kinds[selected.kind]}。规则只使用明确登记的原生来源及统计口径。
              </Typography.Paragraph>
              <ProFormSelect
                name="entries"
                label="适用编码项"
                rules={required}
                mode="multiple"
                options={entries}
              />
              <ProFormSelect
                name="stages"
                label="核验环节"
                rules={required}
                mode="multiple"
                options={stages}
              />
              {selected.kind === 'qualification' && (
                <>
                  <ProFormSelect
                    name="roles"
                    label="核验岗位"
                    rules={required}
                    mode="multiple"
                    options={[
                      { value: 'requester', label: '开立医师' },
                      { value: 'reviewer', label: '审核医师' },
                      { value: 'therapist', label: '实际治疗师' },
                    ]}
                  />
                  <ProFormSelect
                    name="codes"
                    label="院方明确登记的资质类型"
                    rules={required}
                    fieldProps={{ mode: 'tags' }}
                  />
                  <ProFormSelect
                    name="match"
                    label="资质匹配方式"
                    rules={required}
                    options={[
                      { value: 'All', label: '全部具备' },
                      { value: 'Any', label: '至少一项' },
                    ]}
                  />
                </>
              )}
              {selected.kind === 'department' && (
                <ProFormSelect
                  name="departments"
                  label="允许科室"
                  mode="multiple"
                  rules={required}
                  params={{ company }}
                  request={async ({ keyWords }) => sourceChoices(company, 'Medical Department', keyWords)}
                  fieldProps={{ showSearch: { filterOption: false } }}
                />
              )}
              {['max_units', 'max_amount', 'order_total'].includes(selected.kind) && (
                <ProFormText name="maximum" label="本条件上限" rules={decimal} />
              )}
              {selected.kind === 'max_days' && (
                <ProFormDigit
                  name="maximum"
                  label="最多不同治疗日期数"
                  min={1}
                  max={10000}
                  rules={required}
                  fieldProps={{ precision: 0 }}
                />
              )}
              {selected.kind === 'min_gap' && (
                <>
                  <ProFormDigit
                    name="minutes"
                    label="最小间隔（分钟）"
                    min={1}
                    max={527040}
                    rules={required}
                    fieldProps={{ precision: 0 }}
                  />
                  <ProFormSelect
                    name="gap_basis"
                    label="间隔统计口径"
                    rules={required}
                    options={[
                      { value: 'StartToStart', label: '开始到开始' },
                      { value: 'EndToStart', label: '结束到下次开始' },
                    ]}
                  />
                </>
              )}
              {['max_units', 'max_amount', 'max_days', 'combination'].includes(selected.kind) && (
                <>
                  <ProFormSelect
                    name="period"
                    label="统计周期"
                    rules={required}
                    options={periods}
                    fieldProps={{
                      onChange: (period) => {
                        modalForm.setFieldValue('days', undefined);
                        modalForm.setFieldValue('week_starts_on', undefined);
                        if (period === 'Encounter') modalForm.setFieldValue('time_basis', 'Service');
                      },
                    }}
                  />
                  <ProFormDependency name={['period']}>
                    {({ period }) => (
                      <>
                        {period === 'CalendarWeek' && (
                          <ProFormSelect
                            name="week_starts_on"
                            label="一周开始日"
                            rules={required}
                            options={['周一', '周二', '周三', '周四', '周五', '周六', '周日'].map(
                              (label, value) => ({ label, value }),
                            )}
                          />
                        )}
                        {['RollingDays', 'RollingCalendarDays'].includes(period) && (
                          <ProFormDigit
                            name="days"
                            label="滚动天数"
                            min={1}
                            max={366}
                            rules={required}
                            fieldProps={{ precision: 0 }}
                          />
                        )}
                      </>
                    )}
                  </ProFormDependency>
                  <ProFormDependency name={['period']}>
                    {({ period }) => (
                      <ProFormSelect
                        name="time_basis"
                        label="时间来源"
                        rules={required}
                        options={[
                          { value: 'Service', label: '服务时间' },
                          ...(period === 'Encounter'
                            ? []
                            : [{ value: 'Posting', label: '原始过账日期' }]),
                        ]}
                      />
                    )}
                  </ProFormDependency>
                </>
              )}
              {['max_units', 'max_amount', 'max_days', 'min_gap', 'combination'].includes(selected.kind) && (
                <ProFormSwitch name="include_planned" label="计入未执行的计划安排" />
              )}
              {['max_units', 'max_amount'].includes(selected.kind) && (
                <ProFormSelect
                  name="financial_basis"
                  label="财务数量口径"
                  rules={required}
                  options={[
                    { value: 'NotApplicable', label: '不涉及财务' },
                    { value: 'GrossDebits', label: '原始正向发生额' },
                    { value: 'NetCharges', label: '扣除有效冲正的净额' },
                  ]}
                />
              )}
              {selected.kind === 'max_amount' && (
                <>
                  <ProFormSelect
                    name="currency"
                    label="币种"
                    rules={required}
                    params={{ company }}
                    request={async ({ keyWords }) => sourceChoices(company, 'Currency', keyWords)}
                  />
                  <ProFormSelect
                    name="amount_basis"
                    label="金额来源"
                    rules={required}
                    options={[
                      { value: 'LineNetAmount', label: '原生未税净额' },
                      { value: 'InsuranceAmount', label: '医保承担金额' },
                    ]}
                  />
                </>
              )}
              {selected.kind === 'combination' && (
                <>
                  <ProFormSelect
                    name="mode"
                    label="互斥组合方式"
                    rules={required}
                    options={[
                      { value: 'AnyPair', label: '任意两项' },
                      { value: 'AllTogether', label: '全部项目' },
                    ]}
                  />
                  <ProFormSelect
                    name="presence_basis"
                    label="项目发生口径"
                    rules={required}
                    options={[
                      { value: 'PerformedServices', label: '服务发生' },
                      { value: 'GrossBilled', label: '正向计费' },
                      { value: 'NetBilled', label: '净计费' },
                    ]}
                  />
                </>
              )}
              {canAhead && (
                <>
                  <ProFormSwitch name="ahead_enabled" label="启用提前提醒" />
                  <ProFormDependency name={['ahead_enabled']}>
                    {({ ahead_enabled }) =>
                      ahead_enabled && (
                        <ProFormText
                          name="ahead_remaining"
                          label="剩余多少次数、天数或金额时提醒"
                          rules={decimal}
                        />
                      )
                    }
                  </ProFormDependency>
                </>
              )}
            </>
          )}
        </ModalForm>
      )}
    </>
  );
}

import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import { Alert, Button, Card, Empty, Input, InputNumber, Select, Space, Table } from 'antd';
import { useEffect, useRef, useState } from 'react';
import type { Row } from '../services/types';

export function DictionaryImportRows({
  value,
  onChange,
  disabled,
}: {
  value?: Row[];
  onChange?: (rows: Row[]) => void;
  disabled: boolean;
}) {
  const rows = Array.isArray(value) ? value : [];
  const keys: [string, string][] = [
    ['system', '来源系统'],
    ['code', '本地项目编码'],
    ['label', '原生项目名称'],
    ['item_code', '原生服务项新编码'],
    ['duration', '治疗时长（分钟）'],
  ];
  const change = (index: number, key: string, next: any) =>
    onChange?.(rows.map((row, i) => (i === index ? { ...row, [key]: next } : row)));
  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <Table<Row>
        size="small"
        rowKey={(_, index) => String(index)}
        pagination={false}
        dataSource={rows}
        scroll={{ x: 'max-content' }}
        columns={[
          ...keys.map(([key, title]) => ({
            key,
            title,
            dataIndex: key,
            width: 180,
            render: (current: any, _row: Row, index: number) =>
              key === 'duration' ? (
                <InputNumber
                  aria-label={`${title} ${index + 1}`}
                  min={1}
                  disabled={disabled}
                  value={current}
                  onChange={(next) => change(index, key, next)}
                />
              ) : (
                <Input
                  aria-label={`${title} ${index + 1}`}
                  disabled={disabled}
                  value={current}
                  maxLength={140}
                  onChange={(event) => change(index, key, event.target.value)}
                />
              ),
          })),
          ...(!disabled
            ? [
                {
                  key: 'remove',
                  title: '操作',
                  render: (_value: any, _row: Row, index: number) => (
                    <Button
                      danger
                      type="text"
                      aria-label={`移除第${index + 1}行`}
                      icon={<DeleteOutlined />}
                      onClick={() => onChange?.(rows.filter((_, i) => i !== index))}
                    />
                  ),
                },
              ]
            : []),
        ]}
      />
      {!disabled && (
        <Button
          icon={<PlusOutlined />}
          disabled={rows.length >= 200}
          onClick={() => onChange?.([...rows, {}])}
        >
          添加来源条目
        </Button>
      )}
      <Alert
        showIcon
        type="info"
        message="项目编码与原生服务项编码独立保留。预览只核对实际输入，生效后创建原生服务项目；本入口不设置收费价格或 HIS 收费映射。"
      />
    </Space>
  );
}

function SampleValue({
  value,
  onChange,
  disabled,
  label,
}: {
  value: any;
  onChange: (value: any) => void;
  disabled: boolean;
  label: string;
}) {
  const [type, setType] = useState(
    value === null
      ? 'null'
      : typeof value === 'boolean'
        ? 'boolean'
        : typeof value === 'number'
          ? 'number'
          : 'text',
  );
  useEffect(() => {
    if (value !== undefined)
      setType(
        value === null
          ? 'null'
          : typeof value === 'boolean'
            ? 'boolean'
            : typeof value === 'number'
              ? 'number'
              : 'text',
      );
  }, [value]);
  return (
    <Space.Compact style={{ width: '100%' }}>
      <Select
        aria-label={`${label}值类型`}
        value={type}
        disabled={disabled}
        style={{ width: 92, flexShrink: 0 }}
        options={[
          { value: 'text', label: '文本' },
          { value: 'number', label: '数字' },
          { value: 'boolean', label: '是/否' },
          { value: 'null', label: '空值' },
        ]}
        onChange={(next) => {
          setType(next);
          onChange(next === 'null' ? null : undefined);
        }}
      />
      {type === 'boolean' ? (
        <Select
          aria-label={label}
          disabled={disabled}
          value={typeof value === 'boolean' ? value : undefined}
          options={[
            { value: true, label: '是' },
            { value: false, label: '否' },
          ]}
          style={{ width: '100%' }}
          onChange={onChange}
        />
      ) : type === 'number' ? (
        <InputNumber
          aria-label={label}
          disabled={disabled}
          value={typeof value === 'number' ? value : undefined}
          onChange={onChange}
          style={{ width: '100%' }}
        />
      ) : (
        <Input
          aria-label={label}
          value={value === null || value === undefined ? '' : String(value)}
          disabled={disabled || type === 'null'}
          maxLength={1000}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
    </Space.Compact>
  );
}

export function MappingSamples({
  value,
  onChange,
  disabled,
  mapping,
}: {
  value?: Row[];
  onChange?: (value: Row[]) => void;
  disabled: boolean;
  mapping?: Row[];
}) {
  const rows = Array.isArray(value) ? value : [];
  const keys = useRef<string[]>([]);
  while (keys.current.length < rows.length) keys.current.push(crypto.randomUUID());
  const fields = Array.isArray(mapping) ? mapping.filter((row) => row.source && row.target) : [];
  function set(index: number, side: string, key: string, next: any) {
    onChange?.(rows.map((row, i) => (i === index ? { ...row, [side]: { ...row[side], [key]: next } } : row)));
  }
  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      {!fields.length && (
        <Alert type="info" showIcon message="先填写来源字段与目标字段映射，再编辑对应输入和预期结果。" />
      )}
      {!rows.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="尚未填写实际联调样例" />}
      {rows.map((row, index) => (
        <Card
          size="small"
          title={`映射样例 ${index + 1}`}
          key={keys.current[index]}
          extra={
            !disabled && (
              <Button
                type="text"
                danger
                icon={<DeleteOutlined />}
                aria-label={`删除第${index + 1}个映射样例`}
                onClick={() => {
                  keys.current.splice(index, 1);
                  onChange?.(rows.filter((_, i) => i !== index));
                }}
              />
            )
          }
        >
          <Table<Row>
            size="small"
            pagination={false}
            rowKey={(field) => `${field.source}:${field.target}`}
            dataSource={fields}
            scroll={{ x: 700 }}
            columns={[
              { title: '来源字段', dataIndex: 'source', width: 130 },
              {
                title: '实际输入',
                key: 'input',
                width: 220,
                render: (_, field) => (
                  <SampleValue
                    value={row.input?.[field.source]}
                    label={`样例${index + 1} ${field.source}输入`}
                    disabled={disabled}
                    onChange={(next) => set(index, 'input', field.source, next)}
                  />
                ),
              },
              { title: '目标字段', dataIndex: 'target', width: 130 },
              {
                title: '预期结果',
                key: 'expected',
                width: 220,
                render: (_, field) => (
                  <SampleValue
                    value={row.expected?.[field.target]}
                    label={`样例${index + 1} ${field.target}预期`}
                    disabled={disabled}
                    onChange={(next) => set(index, 'expected', field.target, next)}
                  />
                ),
              },
            ]}
          />
        </Card>
      ))}
      {!disabled && (
        <Button
          block
          type="dashed"
          icon={<PlusOutlined />}
          disabled={!fields.length || rows.length >= 50}
          onClick={() => onChange?.([...rows, { input: {}, expected: {} }])}
        >
          添加联调样例
        </Button>
      )}
    </Space>
  );
}

export function MigrationSourceRows({
  value,
  onChange,
  disabled,
}: {
  value?: Row[];
  onChange?: (value: Row[]) => void;
  disabled: boolean;
}) {
  const rows = Array.isArray(value) ? value : [];
  const fields: [string, string][] = [
    ['source_id', '来源记录标识'],
    ['patient_id', '患者主索引'],
    ['encounter_id', '就诊标识'],
    ['episode_id', '康复疗程标识'],
    ['attachment_reference', '附件引用'],
    ['signature_reference', '签名引用'],
  ];
  const kinds = [
    { value: 'patient', label: '患者' },
    { value: 'encounter', label: '就诊' },
    { value: 'episode', label: '疗程' },
    { value: 'document', label: '文书' },
    { value: 'execution', label: '执行' },
    { value: 'fee', label: '费用' },
  ];
  const set = (index: number, key: string, next: any) =>
    onChange?.(rows.map((row, i) => (i === index ? { ...row, [key]: next } : row)));
  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <Alert
        showIcon
        type="info"
        message="逐条保留来源标识及患者、就诊、疗程关系。填写清单不代表已导入生产或已核验签名。"
      />
      <Table<Row>
        size="small"
        rowKey={(_, index) => String(index)}
        pagination={false}
        dataSource={rows}
        scroll={{ x: 'max-content' }}
        locale={{ emptyText: '尚未添加来源记录' }}
        columns={[
          {
            title: '记录类型',
            dataIndex: 'kind',
            width: 120,
            render: (value, _, index) => (
              <Select
                aria-label={`第${index + 1}条来源记录类型`}
                disabled={disabled}
                value={value}
                options={kinds}
                onChange={(next) => set(index, 'kind', next)}
                style={{ width: '100%' }}
              />
            ),
          },
          ...fields.map(([key, title]) => ({
            title,
            dataIndex: key,
            width: 160,
            render: (value: any, _: Row, index: number) => (
              <Input
                aria-label={`第${index + 1}条${title}`}
                disabled={disabled}
                value={value}
                maxLength={300}
                onChange={(event) => set(index, key, event.target.value)}
              />
            ),
          })),
          ...(!disabled
            ? [
                {
                  title: '操作',
                  key: 'remove',
                  width: 70,
                  render: (_: any, __: Row, index: number) => (
                    <Button
                      type="text"
                      danger
                      icon={<DeleteOutlined />}
                      aria-label={`移除第${index + 1}条来源记录`}
                      onClick={() => onChange?.(rows.filter((_, i) => i !== index))}
                    />
                  ),
                },
              ]
            : []),
        ]}
      />
      {!disabled && (
        <Button
          block
          type="dashed"
          icon={<PlusOutlined />}
          disabled={rows.length >= 200}
          onClick={() => onChange?.([...rows, {}])}
        >
          添加来源记录
        </Button>
      )}
    </Space>
  );
}

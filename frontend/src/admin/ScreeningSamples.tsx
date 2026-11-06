import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import { Alert, Button, Card, DatePicker, Empty, Input, InputNumber, Select, Space, Typography } from 'antd';
import dayjs from 'dayjs';
import { useRef } from 'react';
import type { Row } from '../services/types';

const vitals = [
  ['temperature', '体温（℃）'],
  ['pulse', '脉搏（次/分）'],
  ['respiratory_rate', '呼吸频率（次/分）'],
  ['bp_systolic', '收缩压（mmHg）'],
  ['bp_diastolic', '舒张压（mmHg）'],
] as const;

export default function ScreeningSamples({
  value,
  onChange,
  disabled,
}: {
  value?: Row[];
  onChange?: (value: Row[]) => void;
  disabled: boolean;
}) {
  const rows = Array.isArray(value) ? value : [];
  const keys = useRef<string[]>([]);
  while (keys.current.length < rows.length) keys.current.push(crypto.randomUUID());
  const update = (index: number, key: string, next: any) =>
    onChange?.(rows.map((row, i) => (i === index ? { ...row, [key]: next } : row)));
  const input = (index: number, key: string, next: any) =>
    update(index, 'input', { ...rows[index]?.input, [key]: next });
  const fact = (index: number, key: string, next: any) =>
    input(index, 'facts', { ...rows[index]?.input?.facts, [key]: next });
  const time = (
    raw: any,
    onChangeTime: (next: string | undefined) => void,
    label: string,
    dateOnly = false,
  ) => (
    <DatePicker
      aria-label={label}
      disabled={disabled}
      showTime={!dateOnly}
      value={raw ? dayjs(raw) : undefined}
      format={dateOnly ? 'YYYY-MM-DD' : 'YYYY-MM-DD HH:mm:ss'}
      onChange={(next) => onChangeTime(next?.format(dateOnly ? 'YYYY-MM-DD' : 'YYYY-MM-DD HH:mm:ss'))}
    />
  );
  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <Alert
        type="info"
        showIcon
        message="使用本版完整筛查条件运算，缺失事实保留为缺失；样例不写入患者档案，也不替代专业审核。"
      />
      {!rows.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="尚未填写筛查核对样例" />}
      {rows.map((row, index) => {
        const facts = row.input?.facts || {};
        return (
          <Card
            size="small"
            key={keys.current[index]}
            title={`筛查样例 ${index + 1}`}
            extra={
              !disabled && (
                <Button
                  type="text"
                  danger
                  icon={<DeleteOutlined />}
                  aria-label={`移除筛查样例${index + 1}`}
                  onClick={() => {
                    keys.current.splice(index, 1);
                    onChange?.(rows.filter((_, i) => i !== index));
                  }}
                />
              )
            }
          >
            <Space direction="vertical" style={{ width: '100%' }}>
              <Input
                aria-label="样例名称"
                placeholder="样例名称与核对目的"
                value={row.name}
                disabled={disabled}
                onChange={(event) => update(index, 'name', event.target.value)}
              />
              <Space wrap>
                <Typography.Text>预期结果</Typography.Text>
                <Select
                  aria-label="预期筛查结果"
                  disabled={disabled}
                  value={row.expected}
                  placeholder="明确预期"
                  style={{ width: 160 }}
                  options={[
                    { value: 'Allow', label: '匹配筛查条件' },
                    { value: 'Block', label: '不匹配条件' },
                    { value: 'Review', label: '资料不足待复核' },
                  ]}
                  onChange={(next) => update(index, 'expected', next)}
                />
                <Typography.Text>核对时点</Typography.Text>
                {time(row.input?.as_of, (next) => input(index, 'as_of', next), '核对时点')}
              </Space>
              <Space wrap>
                <Typography.Text>就诊类型</Typography.Text>
                <Select
                  aria-label="样例就诊类型"
                  disabled={disabled}
                  value={facts.care_setting}
                  allowClear
                  placeholder="未提供"
                  style={{ width: 140 }}
                  options={[
                    { value: 'Inpatient', label: '住院' },
                    { value: 'Outpatient', label: '门诊' },
                  ]}
                  onChange={(next) => fact(index, 'care_setting', next)}
                />
                <Typography.Text>出生日期</Typography.Text>
                {time(facts.dob, (next) => fact(index, 'dob', next), '样例出生日期', true)}
                <Typography.Text>入院时间</Typography.Text>
                {time(facts.admitted_at, (next) => fact(index, 'admitted_at', next), '样例入院时间')}
              </Space>
              <Typography.Text>已知诊断标识（与规则诊断编码一致；留空表示来源缺失）</Typography.Text>
              <Select
                mode="tags"
                aria-label="样例已知诊断"
                disabled={disabled}
                value={facts.diagnoses || []}
                tokenSeparators={[',', '，']}
                style={{ width: '100%' }}
                onChange={(next) => fact(index, 'diagnoses', next)}
              />
              <Space wrap>
                <Typography.Text>体征测量时间</Typography.Text>
                {time(
                  facts.vital?.measured_at,
                  (next) => fact(index, 'vital', { ...facts.vital, measured_at: next }),
                  '体征测量时间',
                )}
                {vitals.map(([key, label]) => (
                  <Space key={key}>
                    <Typography.Text>{label}</Typography.Text>
                    <InputNumber
                      aria-label={label}
                      disabled={disabled}
                      value={facts.vital?.[key]}
                      placeholder="未提供"
                      onChange={(next) => fact(index, 'vital', { ...facts.vital, [key]: next })}
                    />
                  </Space>
                ))}
              </Space>
            </Space>
          </Card>
        );
      })}
      {!disabled && (
        <Button
          type="dashed"
          icon={<PlusOutlined />}
          disabled={rows.length >= 100}
          onClick={() => onChange?.([...rows, { name: '', input: { facts: {} } }])}
        >
          添加核对样例
        </Button>
      )}
    </Space>
  );
}

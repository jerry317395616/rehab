import { CheckCircleFilled, ClockCircleOutlined, LockOutlined, PrinterOutlined } from '@ant-design/icons';
import { ProCard, ProTable } from '@ant-design/pro-components';
import { Alert, Button, Checkbox, DatePicker, Empty, Form, Input, InputNumber, Select, Slider, Space, Tag, Timeline } from 'antd';
import dayjs from 'dayjs';
import { useEffect, useState, type ReactNode } from 'react';
import type { Row } from '../services/types';
import { fieldKey, hasStatusLabel, label, type SpecialtyView } from './contract';

export function Badge({ value }: { value: unknown }) {
  const color = ['Published', 'Passed', 'Authorized', 'Completed', 'Approved', 'Active'].includes(String(value))
    ? 'green'
    : ['Blocked', 'Rejected', 'Quarantined', 'Interrupted', 'Withdrawn'].includes(String(value))
      ? 'red'
      : ['Draft', 'Pending', 'Prepared', 'PendingReview', 'PendingTechnical'].includes(String(value))
        ? 'gold'
        : 'blue';
  return <Tag color={color}>{label(value)}</Tag>;
}

export function Panel({ title, extra, children }: { title: ReactNode; extra?: ReactNode; children: ReactNode }) {
  return <ProCard variant="outlined" title={title} extra={extra} className="sp-panel">{children}</ProCard>;
}

export function DataGrid({ columns, rows, selected, select, open, pagination }: {
  columns: string[]; rows: Row[]; selected?: string; select?: (name: string) => void;
  open?: (row: Row) => void; pagination?: Row;
}) {
  return <ProTable<Row>
    rowKey="name"
    search={false}
    options={false}
    toolBarRender={false}
    cardBordered={false}
    cardProps={{ styles: { body: { padding: 0 } } }}
    tableAlertRender={false}
    columns={columns.map((title, index) => ({
      title, key: title,
      render: (_, row) => title === '操作' && open
        ? <Button type="link" size="small" onClick={() => open(row)}>查看</Button>
        : /状态|阶段|完整性|校验|结果/.test(title) && hasStatusLabel(row.cells?.[index])
          ? <Badge value={row.cells[index]} />
          : label(row.cells?.[index]),
    }))}
    dataSource={rows}
    pagination={pagination || false}
    rowSelection={select ? { type: 'radio', selectedRowKeys: selected ? [selected] : [],
      onChange: ([key]) => { if (key) select(String(key)); } } : undefined}
    onRow={(row) => ({ onClick: (event) => {
      if (!(event.target as HTMLElement).closest('button,input,a,label')) select?.(row.name);
    } })}
    rowClassName={(row) => row.name === selected ? 'sp-selected' : ''}
    scroll={{ x: columns.length > 5 ? 770 : undefined }}
    locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无符合条件的授权记录" /> }}
  />;
}

export function Inputs({ fields, values, options, disabled }: {
  fields: SpecialtyView['fields']; values: Row; options: Record<string, { label: string; value: string }[]>;
  disabled?: boolean;
}) {
  const keys = new Set<string>();
  return <div className="sp-fields">{fields.map((field) => {
    const name = field.key || fieldKey(field.label);
    if (field.type !== 'readonly' && keys.has(name)) return null;
    if (field.type === 'readonly') {
      return <div key={field.label} className="sp-readonly"><span>{field.label}</span><div>{label(values[name] ?? values[field.label])}</div></div>;
    }
    keys.add(name);
    const className = ['textarea', 'check', 'file'].includes(field.type) ? 'sp-field-wide' : '';
    if (field.type === 'check')
      return <Form.Item key={field.label} name={name} label={field.label} valuePropName="checked" className={className}>
        <Checkbox disabled={disabled}>已核对本次业务及原始依据</Checkbox>
      </Form.Item>;
    if (field.type === 'date' || field.type === 'day')
      return <Form.Item key={field.label} name={name} label={field.label}
        getValueProps={(value) => ({ value: value ? dayjs(value) : null })}
        normalize={(value) => value?.format(field.type === 'day' ? 'YYYY-MM-DD' : 'YYYY-MM-DD HH:mm:ss.SSS')}>
        <DatePicker showTime={field.type === 'date'} disabled={disabled}
          format={field.type === 'day' ? 'YYYY-MM-DD' : 'YYYY-MM-DD HH:mm:ss'} style={{ width: '100%' }} />
      </Form.Item>;
    if (field.type === 'file')
      return <Form.Item key={field.label} name={name} label={field.label} className={className}
        getValueFromEvent={(event) => event.target.files?.[0]}>
        <input type="file" disabled={disabled} />
      </Form.Item>;
    const choices = options[name];
    const control = choices
      ? <Select showSearch optionFilterProp="label" options={choices} disabled={disabled} allowClear />
      : field.type === 'textarea' ? <Input.TextArea rows={3} maxLength={4000} disabled={disabled} />
        : field.type === 'number' ? <InputNumber disabled={disabled} style={{ width: '100%' }} />
          : <Input maxLength={2000} disabled={disabled} />;
    return <Form.Item key={field.label} name={name} label={field.label} className={className}>{control}</Form.Item>;
  })}</div>;
}

const channelColors = ['#216dc6', '#2e8e88', '#7b6cc3', '#c39432'];
export function Waveform({ part, title, history }: { part?: Row; title: string; history?: boolean }) {
  const channels = Object.entries(part?.samples?.channels || {}) as [string, number[]][];
  const lanes = Math.max(channels.length, 1);
  return <Panel title={title} extra={<Tag color="blue">{history ? '只读回放' : '原始片段'}</Tag>}>
    {channels.length ? <svg className="sp-wave" viewBox={`0 0 850 ${Math.max(194, lanes * 42 + 34)}`}
      role="img" aria-label={`${title}，${part?.unit || ''}`}>
      <text x={8} y={14} fill="#71849b" fontSize={12}>{part?.unit}</text>
      {[0, 1, 2, 3, 4].map((tick) => <line key={tick} x1={70 + 185 * tick} x2={70 + 185 * tick}
        y1={18} y2={Math.max(160, lanes * 42 + 14)} stroke="#e1e9f2" />)}
      {channels.map(([name, raw], lane) => {
        const step = Math.max(1, Math.ceil(raw.length / 1000));
        const values = raw.filter((_, index) => index % step === 0);
        const maximum = Math.max(...values.map(Math.abs), 1e-12);
        const y = 36 + 42 * lane;
        return <g key={name}><text x={8} y={y + 4} fontSize={12} fill="#71849b">{name}</text>
          <line x1={70} x2={810} y1={y} y2={y} stroke="#edf1f5" />
          <polyline points={values.map((value, index) =>
            `${70 + 740 * index / Math.max(1, values.length - 1)},${y - (value / maximum) * 16}`).join(' ')}
            fill="none" stroke={channelColors[lane % channelColors.length]} strokeWidth={1.5} /></g>;
      })}
      <text x={70} y={Math.max(184, lanes * 42 + 31)} fill="#71849b" fontSize={12}>{part?.capture_time}</text>
    </svg> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无原始信号片段" />}
    <div className="sp-caption">时间按设备原始记录显示</div>
  </Panel>;
}

export function RecordTimeline({ events }: { events: Row[] }) {
  return <Timeline items={events.map((event) => ({
    children: <><div>{label(event.title || event.action)}</div><small>{label(event.creation)}</small></>,
  }))} />;
}

export function Trend({ rows, title, labelFor, valueFor, caption }: {
  rows: Row[]; title: string; labelFor: (row: Row, index: number) => string;
  valueFor: (row: Row, index: number) => number | undefined; caption: string;
}) {
  const series = rows.map((row, index) => ({ label: labelFor(row, index), value: valueFor(row, index) }))
    .filter((point): point is { label: string; value: number } => typeof point.value === 'number' && Number.isFinite(point.value));
  const maximum = Math.max(1, ...series.map((point) => point.value));
  const x = (index: number) => 56 + 760 * index / Math.max(1, series.length - 1);
  const y = (value: number) => 150 - 120 * value / maximum;
  return <Panel title={title}>{series.length ? <svg className="sp-wave" viewBox="0 0 850 184" role="img" aria-label={title}>
    {[0, 0.5, 1].map((fraction) => <g key={fraction}>
      <line x1="56" x2="816" y1={y(maximum * fraction)} y2={y(maximum * fraction)} stroke="#dce7f3" strokeDasharray="4 4" />
      <text x="43" y={y(maximum * fraction) + 4} textAnchor="end" fill="#71849b" fontSize="11">{Math.round(maximum * fraction)}</text>
    </g>)}
    <polyline points={series.map((point, index) => `${x(index)},${y(point.value)}`).join(' ')} fill="none" stroke="#3a83dd" strokeWidth="2" />
    {series.map((point, index) => <g key={`${point.label}-${index}`}>
      <circle cx={x(index)} cy={y(point.value)} r="3.5" fill="#fff" stroke="#3a83dd" strokeWidth="2" />
      {series.length <= 10 && <text x={x(index)} y="173" fill="#71849b" textAnchor="middle" fontSize="11">{point.label}</text>}
    </g>)}
  </svg> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无实际过程数据" />}
    <div className="sp-caption">{caption}</div></Panel>;
}

export function Playback({ parts, onFrame }: { parts: Row[]; onFrame: (sequence: number) => void }) {
  const [position, setPosition] = useState(0);
  const [playing, setPlaying] = useState(false);
  const sequence = parts[position]?.sequence;
  useEffect(() => {
    if (typeof sequence === 'number') onFrame(sequence);
  }, [sequence, onFrame]);
  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => setPosition((current) => {
      if (current >= parts.length - 1) { setPlaying(false); return current; }
      return current + 1;
    }), 1000);
    return () => window.clearInterval(timer);
  }, [playing, parts.length]);
  if (!parts.length) return null;
  return <div className="sp-playback sp-playback-track">
    <Button size="small" onClick={() => {
      if (!playing && position === parts.length - 1) setPosition(0);
      setPlaying(!playing);
    }}>{playing ? '暂停回放' : '开始回放'}</Button>
    <span>{parts[position]?.capture_time}</span>
    <Slider min={0} max={Math.max(parts.length - 1, 0)} value={position} onChange={setPosition} disabled={parts.length < 2} />
    <Tag>原片段只读</Tag>
  </div>;
}

export function Report({ title, identity, children, print }: {
  title: string; identity: string; children: ReactNode; print?: () => void;
}) {
  const [zoom, setZoom] = useState(100);
  return <div className="sp-preview">
    <div className="sp-preview-tools"><span>原始报告只读预览</span>
      <Space><span>1 / 1</span><Select size="small" aria-label="报告缩放" value={zoom} onChange={setZoom}
        options={[85, 100, 115].map((value) => ({ value, label: `${value}%` }))} />
        <Button size="small" icon={<PrinterOutlined />} disabled={!print} onClick={print}>打印预览</Button></Space></div>
    <article className="sp-paper" style={{ zoom: zoom / 100 }}>
      <div className="sp-paper-header"><span>康复诊疗平台</span><span>内部使用</span></div>
      <h2>{title}</h2><p className="sp-paper-identity">{identity}</p>
      {children}
    </article>
  </div>;
}

export function ScopeNotice({ text }: { text: string }) {
  return <Alert className="sp-notice" type="info" showIcon message={text} />;
}

export function Footer({ children }: { children: ReactNode }) {
  return <footer className="sp-footer"><span><LockOutlined /> 按当前岗位及授权范围办理</span><Space wrap>{children}</Space></footer>;
}

export const statusIcon = (waiting: boolean) => waiting ? <ClockCircleOutlined /> : <CheckCircleFilled />;

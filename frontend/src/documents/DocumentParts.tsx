import { Card, Descriptions, Empty, Space, Tag, Timeline, Typography } from 'antd';
import type { ReactNode } from 'react';
import { useEffect, useRef } from 'react';
import { fieldNames, text } from '../patient/shared';
import type { Row } from '../services/types';
import { Button, CompactTable, State, stamp, t } from './shared';
import './documents.css';

export const docTypes = [
  { value: 'Assessment', label: '评估报告' },
  { value: 'Execution', label: '治疗执行记录' },
  { value: 'Consent', label: '知情同意书' },
  { value: 'Communication', label: '沟通记录' },
  { value: 'Summary', label: '康复小结' },
];
export const documentTabs = [
  { key: '', label: '全部文书' },
  { key: 'Assessment', label: '评估报告' },
  { key: 'Execution', label: '治疗记录' },
  { key: 'Consent', label: '知情同意' },
  { key: 'CommunicationSummary', label: '沟通与小结' },
];
export const docType = (value: string) =>
  docTypes.find((r) => r.value === value)?.label ||
  ({ AssessmentRevision: '评估修订报告', CareCourse: '中医疗程记录', Order: '康复医嘱' } as Row)[value] ||
  value ||
  '临床文书';
export function DocumentIdentity({ record }: { record: Row }) {
  return (
    <Card size="small" className="document-identity">
      <Space wrap size="large">
        <div>
          <Typography.Text strong>{record.patient_name || record.patient}</Typography.Text>
          <div className="document-muted">
            {record.patient} · {record.encounter_key || record.encounter || '未关联就诊'}
          </div>
        </div>
        <div>
          <div className="document-muted">文书与版本</div>
          <strong>
            {record.name} · V{record.revision || record.version || 1}
          </strong>
        </div>
        <div>
          <div className="document-muted">康复疗程</div>
          {record.patient_episode || record.episode || '未关联'}
        </div>
        <Space wrap>
          <State value={record.status} />
          <Tag>签署：{record.signature_status ? t(record.signature_status) : '待核对'}</Tag>
          <Tag>归档：{t(record.archive_status || 'Not Archived')}</Tag>
        </Space>
      </Space>
    </Card>
  );
}
export function DocumentColumns({ primary, secondary }: { primary: ReactNode; secondary: ReactNode }) {
  return (
    <div className="document-columns">
      <div>{primary}</div>
      <div>{secondary}</div>
    </div>
  );
}
export function DocumentActions({ children }: { children: ReactNode }) {
  return (
    <div className="document-actions">
      <span className="document-muted">核对当前患者、文书及版本后办理</span>
      <Space wrap>{children}</Space>
    </div>
  );
}
const bodyLabels: Record<string, string> = {
  activity: '具体诊疗活动',
  activity_name: '具体诊疗活动',
  notice: '实际告知内容',
  response: '沟通结果与回应',
  disclosure: '告知内容',
  risks: '风险与替代方案',
  questions: '患者疑问与说明',
  participants: '参与人员',
  communication_subject: '沟通事项',
  communication_content: '实际沟通内容',
  outcome: '沟通结果',
  conclusion: '专业结论',
  recommendations: '后续建议',
  content_text: '临床记录',
  body: '文书正文',
  summary: '疗程与执行',
  final_evaluation: '末期评价',
  followup: '院后安排',
  reason: '补记或修订原因',
  facts: '事实依据',
  notes: '说明',
};
export const documentFieldLabel = (key: string) =>
  (
    ({
      parameter: '评估项目',
      description: '评估说明',
      answered: '作答状态',
      minimum_score: '最低分',
      maximum_score: '最高分',
      doctype: '业务类型',
      actor_name: '实际人员',
      assigned_to_name: '节点执行人',
      assigned_role: '责任岗位',
      node_label: '节点名称',
      node_key: '节点编号',
      actual_start: '实际开始',
      actual_end: '实际结束',
      treatment_task: '治疗任务',
      therapy_type: '治疗项目',
      recorded_at: '登记时间',
      idx: '题号',
      state: '作答状态',
      score: '分值',
      reason: '说明',
    }) as Row
  )[key] ||
  fieldNames[key] ||
  key;
export const documentSectionText = (section?: Row): string => {
  if (!section) return '—';
  const rows = (section.rows || []).map(
    (row: Row, index: number) =>
      `${index + 1}. ${Object.entries(row)
        .filter(([key]) => !/digest|token|json|password/.test(key))
        .map(([key, value]) => `${documentFieldLabel(key)}：${text(value)}`)
        .join('；')}`,
  );
  return [section.text || section.content || section.value, ...rows].filter(Boolean).join('\n') || '—';
};
export function DocumentPaper({ record }: { record: Row }) {
  const content = record.body || record.content || {};
  const sections: Row[] =
    record.display_sections ||
    record.sections ||
    (typeof content === 'string'
      ? [{ title: '文书内容', text: content }]
      : Object.entries(bodyLabels)
          .filter(([key]) => typeof content[key] === 'string' && content[key])
          .map(([key, title]) => ({ title, text: content[key] })));
  return (
    <article className="document-paper" aria-label="当前版本文书正文">
      <div className="document-paper-masthead">
        <span>{record.company_name || record.company || '康复医疗文书'}</span>
        <span>{docType(record.document_type || record.doc_type || record.kind)}</span>
      </div>
      <h2>{record.title || docType(record.document_type || record.doc_type || record.kind)}</h2>
      <div className="document-paper-subtitle">
        {record.patient_name || record.patient} · {record.patient_episode || record.episode || ''} ·{' '}
        {record.name} · V{record.revision || record.version || 1}
      </div>
      {sections.length ? (
        sections.map((r: Row, i: number) => (
          <section key={r.key || `${r.title}-${i}`}>
            <h4>{r.title || r.label}</h4>
            <p>{r.text || r.content || r.value}</p>
            {r.rows?.length > 0 && (
              <CompactTable
                rows={r.rows}
                rowKey={(row: Row, index: number) => row.name || String(index)}
                columns={Array.from(new Set<string>(r.rows.flatMap((row: Row) => Object.keys(row))))
                  .filter((key) => !/digest|token|json|password/.test(key))
                  .map((key) => ({
                    title: documentFieldLabel(key),
                    dataIndex: key,
                    render: text,
                  }))}
              />
            )}
          </section>
        ))
      ) : (
        <Empty description="正文尚未生成，请回到原业务记录核对" />
      )}
      <footer>
        <span>{record.author_name || '作者待核对'}</span>
        <span>{stamp(record.occurred_at || content.occurred_at || record.creation)}</span>
      </footer>
    </article>
  );
}
export function DocumentSources({ record, onSource }: { record: Row; onSource?: () => void }) {
  return (
    <Space orientation="vertical" size="middle" style={{ width: '100%' }}>
      <Card title="文书信息与来源" size="small">
        <Descriptions
          column={1}
          size="small"
          items={[
            {
              key: 'type',
              label: '文书类型',
              children: docType(record.document_type || record.doc_type || record.kind),
            },
            {
              key: 'source',
              label: '唯一来源',
              children: record.source_name || record.source?.name || '待核对',
            },
            {
              key: 'template',
              label: '模板版本',
              children: record.template_version || record.content?.template_version || '依原业务模板',
            },
            { key: 'author', label: '作者', children: record.author_name || '未记录' },
            { key: 'version', label: '正文版本', children: `V${record.revision || record.version || 1}` },
          ]}
        />
        {onSource && <Button onClick={onSource}>定位唯一来源</Button>}
      </Card>
      {(record.sources || record.source_links)?.length > 0 && (
        <Card title="引用来源" size="small">
          {(record.sources || record.source_links).map((s: Row) => (
            <div className="document-source-row" key={s.name}>
              <strong>{s.title || s.label || s.name}</strong>
              <div>
                {s.name} <State value={s.status} />
              </div>
            </div>
          ))}
        </Card>
      )}
      {record.digest && (
        <Card title="当前正文摘要" size="small">
          <Typography.Text code style={{ wordBreak: 'break-all' }}>
            {record.digest}
          </Typography.Text>
        </Card>
      )}
    </Space>
  );
}
export function EvidenceHistory({ events = [] }: { events?: Row[] }) {
  return events.length ? (
    <Timeline
      items={events.map((e) => ({
        key: e.name,
        children: (
          <>
            <strong>{e.action_label || e.action || e.title}</strong>
            <div>
              {e.actor_name || e.signer_name || ''} · {stamp(e.creation || e.created_at || e.time)}
            </div>
            <div>{e.message || e.reason || e.status}</div>
          </>
        ),
      }))}
    />
  ) : (
    <Empty description="暂无已发生的操作记录" />
  );
}
export function SignatureCanvas({
  value,
  onChange,
  onStrokes,
  disabled = false,
}: {
  value?: string;
  onChange: (v: string) => void;
  onStrokes?: (v: Row[]) => void;
  disabled?: boolean;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const drawing = useRef(false);
  const strokes = useRef<Row[]>([]);
  useEffect(() => {
    const el = canvas.current;
    if (!el) return;
    const context = el.getContext('2d');
    if (!value) {
      context?.clearRect(0, 0, el.width, el.height);
      strokes.current = [];
    }
  }, [value]);
  const point = (e: React.PointerEvent<HTMLCanvasElement>): [number, number] => {
    const rect = e.currentTarget.getBoundingClientRect();
    return [
      Math.max(0, Math.min(900, ((e.clientX - rect.left) * 900) / rect.width)),
      Math.max(0, Math.min(260, ((e.clientY - rect.top) * 260) / rect.height)),
    ];
  };
  return (
    <div className="document-signature-pad">
      <div className="document-signature-label">
        请本人在下方手写签名
        <Button
          size="small"
          disabled={disabled}
          onClick={() => {
            strokes.current = [];
            onStrokes?.([]);
            onChange('');
          }}
        >
          清除重写
        </Button>
      </div>
      <canvas
        ref={canvas}
        width={900}
        height={260}
        aria-label="本人手写签名区域"
        style={{ touchAction: 'none' }}
        onPointerDown={(e) => {
          if (disabled) return;
          drawing.current = true;
          e.currentTarget.setPointerCapture(e.pointerId);
          const context = e.currentTarget.getContext('2d');
          if (context) {
            const [x, y] = point(e);
            strokes.current.push({ points: [{ x: x / 900, y: y / 260, t: Date.now() }] });
            context.beginPath();
            context.moveTo(x, y);
            context.lineTo(x + 1, y + 1);
            context.lineWidth = 3;
            context.lineCap = 'round';
            context.strokeStyle = '#152b46';
            context.stroke();
          }
        }}
        onPointerMove={(e) => {
          if (!drawing.current || disabled) return;
          const context = e.currentTarget.getContext('2d');
          if (context) {
            const [x, y] = point(e);
            strokes.current[strokes.current.length - 1]?.points.push({
              x: x / 900,
              y: y / 260,
              t: Date.now(),
            });
            context.lineTo(x, y);
            context.stroke();
          }
        }}
        onPointerUp={(e) => {
          if (!drawing.current) return;
          drawing.current = false;
          onChange(e.currentTarget.toDataURL('image/png'));
          onStrokes?.(strokes.current.map((s) => ({ points: [...s.points] })));
        }}
        onPointerCancel={() => {
          drawing.current = false;
        }}
      />
      {!value && <div className="document-signature-placeholder">请确认正文后，由当前签署人手写</div>}
    </div>
  );
}

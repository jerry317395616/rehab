import { LockOutlined, PrinterOutlined, ReloadOutlined, SettingOutlined } from '@ant-design/icons';
import type { FormInstance } from 'antd';
import { Alert, Breadcrumb, Card, Drawer, Empty, Modal, Select, Space, Table, Tag } from 'antd';
import type { ReactNode } from 'react';
import { useEffect, useRef, useState } from 'react';
import { PatientPicker, call as patientCall } from '../patient/shared';
import type { Row } from '../services/types';
import { CenterValue, centerFieldLabel, centerFieldOrder, centerVisibleField } from './DocumentCenterValue';
import { docType } from './DocumentParts';
import { Button, type ClinicalContext, State, stamp, t, useClinical, useRemote } from './shared';
import './document-center.css';

export function CenterHeader({ title, businessDate }: { title: string; businessDate?: string }) {
  return (
    <header className="document-center-header">
      <Breadcrumb items={[{ title: '文书与质控' }, { title: '文书中心' }, { title }]} />
      <div>
        <h1>{title}</h1>
        <span>{businessDate ? `${businessDate} · 业务日期` : '业务日期待核对'}</span>
      </div>
    </header>
  );
}
export function CenterIdentity({ record, compact = false }: { record: Row; compact?: boolean }) {
  const c = useClinical();
  const patient = record.patient_name || record.patient || '请选择患者';
  const number = record.document_name || record.source_name || record.name || '选择来源后生成';
  const revision =
    record.document_revision || (record.name?.includes('|') ? record.source_revision : record.revision);
  if (compact)
    return (
      <div className="document-center-drawer-identity">
        <strong>{patient}</strong>
        <span>{record.patient}</span>
        <span>{number}</span>
        <Tag color="blue">{revision ? `V${revision}` : '—'}</Tag>
      </div>
    );
  return (
    <div className="document-center-identity">
      <div className="document-center-patient">
        <div className="document-center-avatar">{patient.slice(0, 1)}</div>
        <div>
          <strong>{patient}</strong> <span>{record.patient}</span>
          <div>
            {record.encounter_key || record.encounter || ''}　{record.patient_episode || record.episode || ''}
          </div>
        </div>
      </div>
      <div className="document-center-id-field">
        <span>文书或业务编号</span>
        <strong>{number}</strong>
      </div>
      <div className="document-center-id-field">
        <span>当前版本</span>
        <strong>{revision ? `V${revision}` : '—'}</strong>
      </div>
      <div className="document-center-identity-end">
        <CenterState record={record} />
        <Button
          type="text"
          disabled={!record.patient}
          onClick={() =>
            c.go(
              `/02/02?p=${encodeURIComponent(record.patient)}&enc=${encodeURIComponent(record.encounter_key || record.encounter || '')}`,
            )
          }
        >
          患者档案 ›
        </Button>
      </div>
    </div>
  );
}
export function CenterState({ record }: { record: Row }) {
  if (record.display_status)
    return (
      <Tag
        color={
          /失败/.test(record.display_status)
            ? 'error'
            : /待|草稿/.test(record.display_status)
              ? 'warning'
              : undefined
        }
      >
        {record.display_status}
      </Tag>
    );
  if (record.archive_status === 'Failed') return <Tag color="error">归档失败</Tag>;
  if (record.signature_status === 'Complete' && record.archive_status !== 'Archived')
    return <span>签署完整</span>;
  return record.status ? <State value={record.status} /> : <Tag color="blue">未创建</Tag>;
}
export function CenterFooter({ children }: { children: ReactNode }) {
  return (
    <footer className="document-center-footer">
      <span>
        <LockOutlined /> 按当前岗位及授权范围办理
      </span>
      <Space wrap>{children}</Space>
    </footer>
  );
}
export function CenterColumns({
  left,
  right,
  preview = false,
}: {
  left: ReactNode;
  right: ReactNode;
  preview?: boolean;
}) {
  return (
    <div className={`document-center-columns${preview ? ' document-center-columns-preview' : ''}`}>
      <div>{left}</div>
      <div>{right}</div>
    </div>
  );
}
export function CenterTools({ reload, settings }: { reload?: () => void; settings?: () => void }) {
  return (
    <Space size={6}>
      {reload && <Button type="text" aria-label="刷新" icon={<ReloadOutlined />} onClick={reload} />}
      {settings && <Button type="text" aria-label="显示设置" icon={<SettingOutlined />} onClick={settings} />}
    </Space>
  );
}
export function CenterPaper({ record, onPrint }: { record: Row; onPrint?: () => void }) {
  const [contents, showContents] = useState(false);
  const [scale, setScale] = useState(100);
  const paper = useRef<HTMLDivElement>(null);
  const sections: Row[] = record.display_sections || record.sections || [];
  const revision =
    record.document_revision || (record.name?.includes('|') ? record.source_revision : record.revision);
  return (
    <div className="document-center-preview">
      <div className="document-center-paper-toolbar">
        <span>▤ {revision ? `V${revision}` : '原始来源'}　只读预览</span>
        <Space size={8}>
          <Button size="small" onClick={() => showContents(!contents)}>
            目录
          </Button>
          <Select
            aria-label="预览比例"
            size="small"
            value={scale}
            onChange={setScale}
            options={[80, 100, 120].map((v) => ({ value: v, label: `${v}%` }))}
          />
          <Button
            size="small"
            icon={<PrinterOutlined />}
            disabled={!onPrint}
            onClick={onPrint}
            title={onPrint ? '进入签署与归档的受控打印工作区' : '仅已形成文书并具备独立输出授权时可办理'}
          >
            打印预览
          </Button>
        </Space>
      </div>
      {contents && (
        <div className="document-center-paper-contents">
          {sections.map((r: Row) => (
            <Button
              type="link"
              key={r.key || r.title}
              onClick={() => {
                const node = Array.from(paper.current?.querySelectorAll('section') || []).find(
                  (node) => node.getAttribute('data-section-title') === r.title,
                );
                node?.scrollIntoView({ behavior: 'smooth', block: 'center' });
              }}
            >
              {r.title}
            </Button>
          ))}
        </div>
      )}
      <div
        ref={paper}
        className="document-center-paper-scale"
        style={{ zoom: scale / 100, width: `${10000 / scale}%` }}
      >
        <article className="document-paper" aria-label="当前版本文书正文">
          <div className="document-paper-masthead">
            <span>{record.company_name || record.company || '康复医疗文书'}</span>
            <span>文书预览</span>
          </div>
          <h2>{record.title || docType(record.content?.type || record.type || record.kind)}</h2>
          <div className="document-paper-subtitle">
            {record.patient_name || record.patient} · {record.patient_episode || record.episode}{' '}
            {revision ? `· V${revision}` : ''}
          </div>
          {sections.length ? (
            sections.map((section) => (
              <section key={section.key || section.title} data-section-title={section.title}>
                <h4>{section.title || section.label}</h4>
                {(section.text || section.content || section.value) && (
                  <div className="document-center-section-value">
                    <CenterValue value={section.text || section.content || section.value} />
                  </div>
                )}
                {section.rows?.length > 0 && (
                  <CenterTable
                    rows={section.rows}
                    columns={Array.from(new Set<string>(section.rows.flatMap((row: Row) => Object.keys(row))))
                      .filter(centerVisibleField)
                      .sort(centerFieldOrder)
                      .map((key) => ({
                        title: centerFieldLabel(key),
                        dataIndex: key,
                        render: (value: unknown) => <CenterValue value={value} field={key} />,
                      }))}
                  />
                )}
              </section>
            ))
          ) : (
            <Empty description="正文尚未生成，请回到唯一来源核对" />
          )}
          <footer>
            <span>{record.document_name || record.source_name || record.name}</span>
            <span>
              {record.author_name} {stamp(record.content?.occurred_at || record.creation)}
            </span>
          </footer>
        </article>
      </div>
    </div>
  );
}
export function CenterTable({ rows, columns, ...rest }: { rows: Row[]; columns: any[]; [key: string]: any }) {
  return (
    <Table
      size="small"
      dataSource={rows}
      columns={columns}
      pagination={false}
      rowKey={(r, i) => r.name || r.key || String(i)}
      locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无可核验记录" /> }}
      {...rest}
    />
  );
}
export function CenterContext({
  value,
  onChange,
}: {
  value: ClinicalContext;
  onChange: (v: ClinicalContext) => void;
}) {
  const visits = useRemote(
    () => (value.patient ? patientCall('visits', { patient: value.patient }) : Promise.resolve(undefined)),
    [value.patient],
  );
  const courses = useRemote(
    () =>
      value.patient && value.encounter && value.encounter !== 'current'
        ? patientCall('episodes', { patient: value.patient, encounter: value.encounter })
        : Promise.resolve(undefined),
    [value.patient, value.encounter],
  );
  return (
    <div className="document-center-context">
      <div className="document-center-context-field">
        患者
        <PatientPicker
          value={value.patient || undefined}
          onChange={(patient) => onChange({ patient, encounter: '', episode: '' })}
        />
      </div>
      <div className="document-center-context-field">
        本次就诊
        <Select
          aria-label="诊疗本次就诊"
          value={value.encounter || undefined}
          placeholder="选择明确关联的就诊"
          options={visits.data?.visits
            ?.filter((r: Row) => r.source_access !== false)
            .map((r: Row) => ({ value: r.key, label: `${r.name} · ${r.department || ''}` }))}
          onChange={(encounter) => onChange({ ...value, encounter, episode: '' })}
        />
      </div>
      <div className="document-center-context-field">
        康复疗程
        <Select
          aria-label="诊疗康复疗程"
          value={value.episode || undefined}
          placeholder="选择本次康复疗程"
          options={courses.data?.episodes?.map((r: Row) => ({
            value: r.name,
            label: `${r.title} · ${t(r.status)}`,
          }))}
          onChange={(episode) => onChange({ ...value, episode })}
        />
      </div>
    </div>
  );
}
export function CenterDrawer({
  title,
  open,
  onClose,
  children,
  footer,
  form,
  draft,
  cancelLabel = '取消',
}: {
  title: string;
  open: boolean;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  form?: FormInstance;
  draft?: () => Promise<void>;
  cancelLabel?: string;
}) {
  const c = useClinical();
  useEffect(() => {
    if (!open) return;
    c.registerDraft(draft);
    return () => c.registerDraft(undefined);
  }, [open, draft, c.registerDraft]);
  const close = () => {
    if (c.writing || c.pending) return;
    if (!c.dirty) {
      onClose();
      return;
    }
    Modal.confirm({
      title: '有尚未保存的内容',
      content: '保存成功后才能离开；也可放弃本次修改。',
      cancelText: '继续填写',
      footer: (_, { CancelBtn }) => (
        <Space>
          <CancelBtn />
          {draft && (
            <Button
              onClick={async () => {
                await draft();
                Modal.destroyAll();
                onClose();
              }}
            >
              保存草稿
            </Button>
          )}
          <Button
            danger
            onClick={() => {
              form?.resetFields();
              c.setDirty(false);
              Modal.destroyAll();
              onClose();
            }}
          >
            放弃修改
          </Button>
        </Space>
      ),
    });
  };
  return (
    <Drawer
      rootClassName="document-center-drawer"
      width="min(738px, 100vw)"
      title={title}
      open={open}
      onClose={close}
      maskClosable={!c.writing && !c.pending}
      keyboard={!c.writing && !c.pending}
      destroyOnHidden
      footer={
        <Space>
          {footer}
          <Button disabled={c.writing || !!c.pending} onClick={close}>
            {cancelLabel}
          </Button>
        </Space>
      }
    >
      {children}
    </Drawer>
  );
}
export function CenterInfo({
  title,
  items,
  children,
}: {
  title: string;
  items?: { label: string; value: ReactNode }[];
  children?: ReactNode;
}) {
  const content = (
    <>
      <div className="document-center-info">
        {items?.map((item) => (
          <div key={item.label}>
            <span>{item.label}</span>
            <div>{item.value || '—'}</div>
          </div>
        ))}
      </div>
      {children}
    </>
  );
  return title ? (
    <Card title={title}>{content}</Card>
  ) : (
    <div className="document-center-info-plain">{content}</div>
  );
}
export function CenterSourceRows({ record, onOpen }: { record: Row; onOpen?: () => void }) {
  const supplied = record.source_rows || record.sources || record.source_links;
  const rows = supplied?.length
    ? supplied
    : record.source?.name
      ? [
          {
            name: record.source.name,
            title: docType(record.kind),
            revision: record.source.revision,
            actor_name: record.author_name,
            status: record.workflow_status || record.status,
          },
        ]
      : [];
  return (
    <Card title={record.kind === 'Summary' ? '引用来源' : '来源记录'}>
      <CenterTable
        rows={rows}
        columns={[
          {
            title: '来源',
            render: (_: any, r: Row) => r.section || r.title || r.label || docType(r.type || r.kind),
          },
          {
            title: '记录编号',
            render: (_: any, r: Row) =>
              onOpen ? (
                <Button type="link" onClick={onOpen}>
                  {r.name || r.source_name}
                </Button>
              ) : (
                r.name || r.source_name
              ),
          },
          { title: '版本', render: (_: any, r: Row) => (r.revision ? `V${r.revision}` : '—') },
          { title: '责任人', render: (_: any, r: Row) => r.actor_name || r.author_name || '待核对' },
        ]}
      />
    </Card>
  );
}
export function CenterNotice({ children, warning = false }: { children: ReactNode; warning?: boolean }) {
  return (
    <Alert showIcon type={warning ? 'warning' : 'info'} title={children} className="document-center-notice" />
  );
}

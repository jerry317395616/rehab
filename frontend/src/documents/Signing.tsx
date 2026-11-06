import { useLocation } from '@umijs/max';
import {
  Alert,
  Card,
  Checkbox,
  Descriptions,
  Form,
  Input,
  Select,
  Space,
  Steps,
  Tabs,
  Typography,
} from 'antd';
import { useEffect, useRef, useState } from 'react';
import { ClinicalDrawer, Loading } from '../patient/shared';
import type { Row } from '../services/types';
import {
  DocumentActions,
  DocumentColumns,
  DocumentIdentity,
  DocumentPaper,
  DocumentSources,
  documentSectionText,
  EvidenceHistory,
} from './DocumentParts';
import {
  Button,
  C,
  type ClinicalContext,
  ClinicalDate,
  CompactTable,
  Notice,
  PaginationBar,
  QueryBar,
  required,
  State,
  stamp,
  TextAreaField,
  t,
  useClinical,
  useRemote,
} from './shared';

const headings: Record<string, string> = {
  preview: '签署前文书核对',
  sign: '本人电子证书签署',
  progress: '多人签署进度与结果',
  evidence: '签名验证与证据详情',
  unknown: 'CA失败或结果未知',
  revise: '已签文书修订申请',
  diff: '修订差异与重新签署',
  archive: '归档发送与完整性核对',
  archived: '归档回执详情',
  failure: '归档失败核查与重送',
  export: '授权查询与文书导出',
  output: '导出完成与下载审计',
  patient: '患者本人身份核验',
  proxy: '临床代理身份与签署范围核验',
};
const yes = [
  {
    validator: async (_: any, value: boolean) => {
      if (!value) throw new Error('请本人主动核对并勾选确认');
    },
  },
];
const configured = (value: any) =>
  value === true ||
  value?.configured === true ||
  value?.enabled === true ||
  ['Connected', 'Configured', 'Ready'].includes(value);

export function Signing(ctx: ClinicalContext) {
  const c = useClinical();
  const location = useLocation();
  const selected = new URLSearchParams(location.search).get('record') || '';
  const documentAction = new URLSearchParams(location.search).get('documentAction') || '';
  const openedPrintEntry = useRef('');
  const [view, setView] = useState('all');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [pane, setPane] = useState('preview');
  const [form] = Form.useForm();
  const [result, setResult] = useState<Row>();
  const [evidence, setEvidence] = useState('');
  const [request, setRequest] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const list = useRemote(
    () =>
      C('queue', {
        menu: '02',
        filters: {
          patient: ctx.patient,
          encounter: ctx.encounter === 'current' ? '' : ctx.encounter,
          patient_episode: ctx.episode,
          view,
          search,
        },
        page,
      }),
    [ctx.patient, ctx.encounter, ctx.episode, view, search, page],
  );
  const detail = useRemote(
    () => (selected ? C('detail', { menu: '02', name: selected }) : Promise.resolve(undefined)),
    [selected],
  );
  const record = detail.data as Row | undefined;
  const p = record?.permissions || {};
  const chain: Row[] = record?.chain || [];
  const requests: Row[] = (record?.requests || []).map((r: Row) => ({
    ...r,
    message: r.content?.response?.message || r.message,
    repair_verified: r.content?.repair_verified || r.repair_verified,
    receipt: r.content?.response?.archive_id || r.receipt,
  }));
  const evidenceDoc: Row | undefined = [...(record?.evidence || []), ...(record?.captures || [])].find(
    (r: Row) => r.name === evidence,
  );
  const prior = useRemote(
    () =>
      record?.previous_record
        ? C('detail', { menu: '02', name: record.previous_record })
        : Promise.resolve(undefined),
    [record?.previous_record],
  );
  const differences =
    record?.differences ||
    record?.diff ||
    (prior.data
      ? Array.from(
          new Set<string>([
            ...(prior.data.display_sections || prior.data.sections || []).map((r: Row) => r.title),
            ...(record?.display_sections || record?.sections || []).map((r: Row) => r.title),
          ]),
        ).map((title) => ({
          field: title,
          label: title,
          before: documentSectionText(
            (prior.data?.display_sections || prior.data?.sections)?.find((r: Row) => r.title === title),
          ),
          after: documentSectionText(
            (record?.display_sections || record?.sections)?.find((r: Row) => r.title === title),
          ),
        }))
      : []);
  const caReady = configured(record?.provider?.ca);
  const archiveReady = configured(record?.provider?.archive);
  // biome-ignore lint/correctness/useExhaustiveDependencies: object navigation invalidates all prior confirmations and evidence selection.
  useEffect(() => {
    setPane('preview');
    setResult(undefined);
    setEvidence('');
    setRequest('');
    setConfirmed(false);
    form.resetFields();
  }, [selected, form]);
  const navigate = (name = '', menu = '02') => {
    const q = new URLSearchParams(location.search);
    q.delete('record');
    q.delete('documentAction');
    if (name) q.set('record', name);
    c.go(`/07/${menu}?${q}`);
  };
  const open = (next: string) => {
    form.resetFields();
    setConfirmed(false);
    setResult(undefined);
    setPane(next);
    if (next === 'export') {
      form.setFieldsValue({ mode: p.export ? 'export' : 'print', mask: 'code_only', format: 'pdf' });
    }
  };
  useEffect(() => {
    if (documentAction !== 'print' || !selected || detail.busy || record?.name !== selected || !p.print)
      return;
    const entry = `${location.key}:${selected}`;
    if (openedPrintEntry.current === entry) return;
    openedPrintEntry.current = entry;
    form.resetFields();
    form.setFieldsValue({ mode: 'print', mask: 'code_only', format: 'pdf' });
    setConfirmed(false);
    setResult(undefined);
    setPane('export');
  }, [documentAction, selected, detail.busy, record?.name, p.print, location.key, form]);
  const source = () => {
    const url = record?.source?.url || record?.source_url;
    if (url) c.go(url.replace(/^\/rehab/, ''));
  };
  const act = async (action: string, data: Row = {}) => {
    const response = await c.perform(action, {
      name: selected,
      expected_modified: record?.modified,
      expected_digest: record?.content_digest || record?.digest || record?.source?.digest,
      ...data,
    });
    setResult(response);
    if (response.request_name) setRequest(response.request_name);
    if (!response.blocked) {
      c.setDirty(false);
      detail.reload();
      list.reload();
    }
    return response;
  };
  const beginTerminal = async (mode: 'patient' | 'proxy') => {
    const values = await form.validateFields();
    const response = await act('terminal_open', {
      identity_confirmed: values.identity_confirmed,
      identity_method: values.identity_method,
      identity_reference: values.identity_reference,
      mode,
      ...(mode === 'proxy' ? { proxy: values.proxy } : {}),
    });
    const url = response.terminal_url || response.result?.terminal_url;
    if (url) {
      setResult({ ...response, terminal_url: url });
      c.setDirty(false);
    }
  };
  const signatureColumns = [
    { title: '责任签署人', dataIndex: 'name' },
    {
      title: '责任 / 方式',
      key: 'role',
      render: (_: any, row: Row) => (
        <>
          {(
            {
              Patient: '患者本人或临床代理',
              Physician: '医师',
              Therapist: '治疗师',
              Nurse: '护士',
              Reviewer: '审核人',
              Clinician: '临床责任人',
            } as Row
          )[row.role] || t(row.role)}
          <div className="document-muted">{row.evidence_type || '本人CA证书'}</div>
        </>
      ),
    },
    { title: '时间', dataIndex: 'at', render: stamp },
    { title: '状态', dataIndex: 'status', render: (value: string) => <State value={value} /> },
    {
      title: '操作',
      key: 'action',
      render: (_: any, row: Row) =>
        row.evidence || row.evidence_name ? (
          <Button
            type="link"
            onClick={() => {
              setEvidence(row.evidence || row.evidence_name);
              open('evidence');
            }}
          >
            查看证据
          </Button>
        ) : (
          '尚无签署证据'
        ),
    },
  ];
  const requestOptions = requests
    .filter((r) => (pane === 'unknown' ? r.kind === 'SignatureRequest' : r.kind === 'ArchiveRequest'))
    .map((r) => ({
      value: r.name,
      label: `${r.name} · ${r.kind === 'SignatureRequest' ? '本人签署请求' : '病历归档请求'} · ${t(r.status)}`,
    }));
  const selectedRequest = requests.find((r) => r.name === request);
  const isDrawer = ['revise', 'export', 'patient', 'proxy'].includes(pane);
  return (
    <div className="document-workspace" data-testid="document-signing">
      {!selected ? (
        <>
          <Tabs
            activeKey={view}
            onChange={(value) => {
              setView(value);
              setPage(1);
            }}
            items={[
              { key: 'all', label: '全部文书' },
              { key: 'mine', label: '本人待签' },
              { key: 'patient', label: '患者确认中' },
              { key: 'archive', label: '待归档' },
              { key: 'archived', label: '已归档' },
              { key: 'failed', label: '异常与失败' },
            ]}
          />
          <QueryBar
            value={search}
            onSearch={(value) => {
              setSearch(value);
              setPage(1);
            }}
          />
          <Loading busy={list.busy} error={list.error} retry={list.reload}>
            <Card title="当前文书与责任" extra={<Button onClick={list.reload}>刷新</Button>}>
              <CompactTable
                rows={list.data?.rows || []}
                columns={[
                  {
                    title: '患者',
                    key: 'patient',
                    render: (_: any, r: Row) => (
                      <>
                        <Typography.Text strong>{r.patient_name}</Typography.Text>
                        <div className="document-muted">{r.patient}</div>
                      </>
                    ),
                  },
                  {
                    title: '文书与版本',
                    key: 'document',
                    render: (_: any, r: Row) => (
                      <>
                        {r.title || r.name}
                        <div className="document-muted">
                          {r.name} · V{r.revision || 1}
                        </div>
                      </>
                    ),
                  },
                  {
                    title: '所需签署',
                    dataIndex: 'signature_status',
                    render: (value: string) => <State value={value} />,
                  },
                  {
                    title: '归档状态',
                    dataIndex: 'archive_status',
                    render: (value: string) => <State value={value} />,
                  },
                  { title: '更新时间', dataIndex: 'modified', render: stamp },
                  {
                    title: '操作',
                    key: 'action',
                    render: (_: any, r: Row) => (
                      <Button type="link" onClick={() => navigate(r.name)}>
                        签前核对 / 详情
                      </Button>
                    ),
                  },
                ]}
              />
              <PaginationBar data={list.data} page={page} onChange={setPage} />
            </Card>
          </Loading>
          <Notice title="每位签署人分别留证，文书签署完整性、归档回执和费用状态独立显示。" />
        </>
      ) : (
        <Loading busy={detail.busy} error={detail.error} retry={detail.reload}>
          {record && (
            <>
              <DocumentIdentity record={record} />
              {record.fresh === false && (
                <Notice
                  warning
                  title={record.message || '原始来源已变化，请核对当前有效文书；历史签署证据继续保留。'}
                />
              )}
              <Typography.Title level={4}>{headings[pane] || '签署与归档'}</Typography.Title>
              <Space wrap className="document-toolbar">
                <Button onClick={() => open('preview')}>签前核对</Button>
                <Button onClick={() => open('progress')}>多人签署进度</Button>
                <Button onClick={() => open('evidence')}>签名证据</Button>
                <Button
                  disabled={!requests.some((r) => r.kind === 'SignatureRequest')}
                  onClick={() => open('unknown')}
                >
                  CA原请求核查
                </Button>
                <Button
                  disabled={!record.previous_record && !record.differences?.length}
                  onClick={() => open('diff')}
                >
                  修订差异
                </Button>
                <Button disabled={!p.revise} onClick={() => open('revise')}>
                  修订重签
                </Button>
                <Button disabled={!p.archive} onClick={() => open('archive')}>
                  归档发送
                </Button>
                <Button
                  disabled={!requests.some((r) => r.kind === 'ArchiveRequest')}
                  onClick={() => open('archived')}
                >
                  归档回执
                </Button>
                <Button
                  disabled={!requests.some((r) => r.kind === 'ArchiveRequest')}
                  onClick={() => open('failure')}
                >
                  失败核查
                </Button>
                <Button disabled={!p.export && !p.print} onClick={() => open('export')}>
                  授权查询与导出
                </Button>
              </Space>
              {['preview', 'patient', 'proxy', 'export', 'revise'].includes(pane) && (
                <>
                  <Notice title="本人签署只对当前正文版本有效。内容发生变化后，须重新预览核对。" />
                  <DocumentColumns
                    primary={<DocumentPaper record={record} />}
                    secondary={
                      <>
                        <DocumentSources
                          record={record}
                          onSource={record.source?.url || record.source_url ? source : undefined}
                        />
                        <Card title="责任签署链" className="clinical-gap">
                          <CompactTable rows={chain} rowKey="user" columns={signatureColumns} />
                        </Card>
                      </>
                    }
                  />
                </>
              )}
              {pane === 'sign' && (
                <>
                  <Steps
                    size="small"
                    current={1}
                    items={[
                      { title: '核对文书摘要' },
                      { title: '本人认证签署' },
                      { title: '独立验证回执' },
                      { title: '更新进度' },
                    ]}
                  />
                  {!caReady && (
                    <Alert
                      className="clinical-gap"
                      type="warning"
                      showIcon
                      title="CA签名服务尚未接通"
                      description="当前版本保持待签，接通真实服务并核验证书主体后才能提交本人签署。"
                    />
                  )}
                  <DocumentColumns
                    primary={
                      <Card title="签署前检查">
                        <Descriptions
                          column={1}
                          items={[
                            { key: 'doc', label: '当前文书', children: `${record.name} V${record.revision}` },
                            {
                              key: 'person',
                              label: '本人责任',
                              children:
                                chain
                                  .filter((r) => r.user === record.current_user || r.mine)
                                  .map((r) => r.name)
                                  .join('、') || '由服务端核对当前登录人员',
                            },
                            {
                              key: 'digest',
                              label: '正文摘要',
                              children: (
                                <Typography.Text code style={{ wordBreak: 'break-all' }}>
                                  {record.content_digest ||
                                    record.digest ||
                                    record.source?.digest ||
                                    '未冻结'}
                                </Typography.Text>
                              ),
                            },
                            {
                              key: 'provider',
                              label: '证书验证',
                              children: caReady ? '由安全签名服务核验' : '未配置，禁止签署',
                            },
                          ]}
                        />
                        <Checkbox checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)}>
                          我已核对当前全文，并使用本人的电子证书签署
                        </Checkbox>
                      </Card>
                    }
                    secondary={
                      <Card title="本人签署身份">
                        <Notice title="证书主体、当前登录人员、责任岗位及文书版本必须一致。不在页面收集私钥。" />
                        <Button disabled={!caReady} onClick={detail.reload}>
                          重新核验本人证书
                        </Button>
                      </Card>
                    }
                  />
                </>
              )}
              {pane === 'progress' && (
                <DocumentColumns
                  primary={
                    <Card title="本次签署">
                      <Descriptions
                        column={1}
                        items={[
                          {
                            key: 'sign',
                            label: '签署完整性',
                            children: <State value={record.signature_status} />,
                          },
                          {
                            key: 'archive',
                            label: '归档回执',
                            children: <State value={record.archive_status} />,
                          },
                          { key: 'revision', label: '当前版本', children: `V${record.revision}` },
                        ]}
                      />
                      <Notice title="患者确认、医师签署及其他岗位责任分别保存；签署完整后才可进入归档核验。" />
                    </Card>
                  }
                  secondary={
                    <Card title="各责任人独立签署">
                      <CompactTable rows={chain} rowKey="user" columns={signatureColumns} />
                      {(record.captures || []).map((r: Row) => (
                        <Card size="small" key={r.name}>
                          <strong>{r.signer_name || r.signer_display}</strong>
                          <div>
                            {r.content?.evidence_type || r.evidence_type} ·{' '}
                            {stamp(r.content?.captured_at || r.captured_at || r.creation)}
                          </div>
                        </Card>
                      ))}
                    </Card>
                  }
                />
              )}
              {pane === 'evidence' && (
                <DocumentColumns
                  primary={
                    <Card title="签名验证与证据">
                      <Select
                        aria-label="选择签名证据"
                        value={evidence || undefined}
                        onChange={setEvidence}
                        placeholder="选择实际已存在的签名"
                        style={{ width: '100%' }}
                        options={chain
                          .filter((r) => r.evidence || r.evidence_name)
                          .map((r) => ({
                            value: r.evidence || r.evidence_name,
                            label: `${r.name} · ${t(r.status)}`,
                          }))}
                      />
                      <CompactTable
                        rows={chain.filter(
                          (r) => !evidence || [r.evidence, r.evidence_name].includes(evidence),
                        )}
                        rowKey="user"
                        columns={signatureColumns}
                      />
                      {evidenceDoc && (
                        <Descriptions
                          column={1}
                          size="small"
                          items={[
                            { key: 'name', label: '证据编号', children: evidenceDoc.name },
                            {
                              key: 'type',
                              label: '证据类型',
                              children: evidenceDoc.content?.evidence_type || '本人CA证书签署',
                            },
                            {
                              key: 'subject',
                              label: '证书主体 / 实际签署人',
                              children:
                                evidenceDoc.content?.provider_response?.certificate_subject ||
                                evidenceDoc.content?.signer_name,
                            },
                            {
                              key: 'serial',
                              label: '证书序列号',
                              children:
                                evidenceDoc.content?.provider_response?.certificate_serial ||
                                '非CA确认不适用',
                            },
                            {
                              key: 'digest',
                              label: '绑定正文摘要',
                              children: (
                                <Typography.Text code style={{ wordBreak: 'break-all' }}>
                                  {evidenceDoc.content?.document_digest}
                                </Typography.Text>
                              ),
                            },
                            {
                              key: 'time',
                              label: '证据核验时间',
                              children: stamp(
                                evidenceDoc.content?.provider_response?.verification_time ||
                                  evidenceDoc.content?.captured_at,
                              ),
                            },
                          ]}
                        />
                      )}
                      <Button
                        disabled={!evidence || !caReady || evidenceDoc?.kind !== 'SignatureEvidence'}
                        onClick={async () => {
                          await act('sign_verify', { evidence });
                        }}
                      >
                        重新验证当前证据
                      </Button>
                      {result && (
                        <Notice
                          warning={!!result.blocked || result.verified === false}
                          title={result.message || '已读取当前证据验证结果'}
                        />
                      )}
                    </Card>
                  }
                  secondary={
                    <Card title="签名与验证历史">
                      <CompactTable
                        rows={(record.verifications || []).filter(
                          (r: Row) => r.content?.evidence === evidence,
                        )}
                        columns={[
                          { title: '核验时间', dataIndex: 'creation', render: stamp },
                          {
                            title: '本次核验结果',
                            key: 'result',
                            render: (_: any, r: Row) => <State value={r.content?.verification_status} />,
                          },
                          {
                            title: '核验说明',
                            key: 'message',
                            render: (_: any, r: Row) =>
                              r.content?.response?.message ||
                              (r.content?.verification_status === 'Verified'
                                ? '正文、签署人及证书证据核验一致'
                                : '本次未获得有效通过证据，须核查后再归档'),
                          },
                        ]}
                      />
                      <EvidenceHistory
                        events={(evidenceDoc?.events || record.events || []).filter((r: Row) =>
                          /sign|verif|签|验/i.test(r.action || r.action_label || ''),
                        )}
                      />
                      <Notice title="重新验证追加验证历史，原签名、原验证时间与结果始终保留。" />
                    </Card>
                  }
                />
              )}
              {pane === 'unknown' && (
                <>
                  <Alert
                    showIcon
                    type="warning"
                    title="原签署结果待核查"
                    description="超时不代表已签或未签；先按原请求编号查询，明确失败后才可重新办理。"
                  />
                  <Card className="clinical-gap" title="原请求与回执">
                    <Select
                      aria-label="原签署请求"
                      value={request || undefined}
                      onChange={setRequest}
                      options={requestOptions}
                      placeholder="选择原签署请求"
                      style={{ width: '100%' }}
                    />
                    <CompactTable
                      rows={requests}
                      columns={[
                        { title: '请求号', dataIndex: 'name' },
                        { title: '状态', dataIndex: 'status', render: (v: string) => <State value={v} /> },
                        { title: '结果说明', dataIndex: 'message' },
                        { title: '时间', dataIndex: 'modified', render: stamp },
                      ]}
                    />
                    <Button
                      disabled={!request}
                      onClick={async () => {
                        await act('sign_query', { request_name: request });
                      }}
                    >
                      查询原签署结果
                    </Button>
                    <Button
                      disabled={!['Failed', 'Rejected'].includes(selectedRequest?.status)}
                      onClick={() => open('sign')}
                    >
                      明确失败后重新核对签署
                    </Button>
                  </Card>
                </>
              )}
              {pane === 'diff' && (
                <DocumentColumns
                  primary={
                    <Card title="新旧正文差异">
                      <CompactTable
                        rows={differences}
                        rowKey="field"
                        columns={[
                          { title: '字段', dataIndex: 'label' },
                          { title: '原版本', dataIndex: 'before', className: 'document-diff-cell' },
                          { title: '当前修订版', dataIndex: 'after', className: 'document-diff-cell' },
                        ]}
                      />
                      <Notice title="修订必须在原业务表单完成；原正文、签署和归档证据保留，当前版本重新收齐责任签署。" />
                      {result && (
                        <Alert
                          type="success"
                          showIcon
                          title={result.message || '修订草稿已创建'}
                          description={
                            <>
                              <p>修订办理编号：{result.name}</p>
                              {result.source_url && (
                                <Button
                                  type="primary"
                                  onClick={() => c.go(result.source_url.replace(/^\/rehab/, ''))}
                                >
                                  打开唯一来源完成修订
                                </Button>
                              )}
                            </>
                          }
                        />
                      )}
                    </Card>
                  }
                  secondary={
                    <Card title="版本关系与责任">
                      <CompactTable
                        rows={record.versions || []}
                        columns={[
                          { title: '文书', dataIndex: 'name' },
                          { title: '版本', dataIndex: 'revision' },
                          { title: '状态', dataIndex: 'status', render: (v: string) => <State value={v} /> },
                        ]}
                      />
                      <Button disabled={!p.sign} onClick={() => open('sign')}>
                        本人签署修订版本
                      </Button>
                    </Card>
                  }
                />
              )}
              {pane === 'archive' && (
                <>
                  {!archiveReady && (
                    <Alert
                      type="warning"
                      showIcon
                      title="正式归档接口尚未接通"
                      description="发送与成功回执分别记录，当前不能标为正式归档成功。"
                    />
                  )}
                  <DocumentColumns
                    primary={
                      <Card title="本次发送">
                        <Descriptions
                          column={1}
                          items={[
                            {
                              key: 'name',
                              label: '文书版本',
                              children: `${record.name} · V${record.revision}`,
                            },
                            {
                              key: 'signature',
                              label: '签署完整性',
                              children: <State value={record.signature_status} />,
                            },
                            {
                              key: 'archive',
                              label: '原归档状态',
                              children: <State value={record.archive_status} />,
                            },
                          ]}
                        />
                        <Checkbox checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)}>
                          已核对完整文书、附件及对应患者和版本
                        </Checkbox>
                      </Card>
                    }
                    secondary={
                      <Card title="待归档版本核验">
                        <CompactTable
                          rows={
                            record.archive_checks || [
                              { name: '患者与就诊', value: `${record.patient} / ${record.encounter_key}` },
                              { name: '正文版本', value: `${record.name} V${record.revision}` },
                              { name: '签署责任链', value: t(record.signature_status) },
                              { name: '附件', value: record.attachment_status || '提交时重新校验' },
                            ]
                          }
                          columns={[
                            { title: '核验项', dataIndex: 'name' },
                            { title: '当前内容', dataIndex: 'value' },
                            { title: '结果', dataIndex: 'status' },
                          ]}
                        />
                      </Card>
                    }
                  />
                </>
              )}
              {pane === 'archived' && (
                <>
                  <Alert
                    type={record.archive_status === 'Archived' ? 'success' : 'info'}
                    showIcon
                    title={
                      record.archive_status === 'Archived'
                        ? '归档成功回执已核验'
                        : '归档请求已受理，等待独立回执'
                    }
                  />
                  <Card title="回执与原始请求" className="clinical-gap">
                    <CompactTable
                      rows={requests}
                      columns={[
                        { title: '请求号', dataIndex: 'name' },
                        { title: '状态', dataIndex: 'status' },
                        { title: '文书版本', dataIndex: 'revision' },
                        { title: '回执', dataIndex: 'receipt' },
                        { title: '时间', dataIndex: 'modified', render: stamp },
                      ]}
                    />
                    <Select
                      value={request || undefined}
                      onChange={setRequest}
                      options={requestOptions}
                      placeholder="选择原归档请求"
                      style={{ width: 350, maxWidth: '100%' }}
                    />
                    <Button
                      disabled={!request}
                      onClick={() => act('archive_query', { request_name: request })}
                    >
                      查询原归档回执
                    </Button>
                  </Card>
                </>
              )}
              {pane === 'failure' && (
                <DocumentColumns
                  primary={
                    <Card title="核查原请求">
                      <Form form={form} layout="vertical">
                        <Form.Item label="归档请求">
                          <Select
                            value={request || undefined}
                            onChange={setRequest}
                            options={requestOptions}
                          />
                        </Form.Item>
                        <TextAreaField name="reason" label="失败原因与核查说明" />
                        <Form.Item name="original_digest" label="待核验原附件摘要">
                          <Input placeholder="核对原始附件对应摘要" />
                        </Form.Item>
                        <Space wrap>
                          <Button
                            disabled={!request}
                            onClick={() => act('archive_query', { request_name: request })}
                          >
                            查询原回执
                          </Button>
                          <Button
                            disabled={!request || selectedRequest?.status !== 'Failed'}
                            onClick={async () => {
                              const values = form.getFieldsValue();
                              await act('archive_repair', {
                                request_name: request,
                                expected_digest:
                                  values.original_digest || record.content_digest || record.digest,
                              });
                            }}
                          >
                            取回并核验原附件
                          </Button>
                          <Button
                            disabled={!request}
                            onClick={async () => {
                              const values = await form.validateFields();
                              await act('archive_ticket', { request_name: request, reason: values.reason });
                            }}
                          >
                            提交核查工单
                          </Button>
                        </Space>
                      </Form>
                      {result && (
                        <Notice warning={!!result.blocked} title={result.message || '已取得本次核查结果'} />
                      )}
                    </Card>
                  }
                  secondary={
                    <Card title="原请求及失败事实">
                      <CompactTable
                        rows={requests}
                        columns={[
                          { title: '请求', dataIndex: 'name' },
                          { title: '状态', dataIndex: 'status' },
                          { title: '失败原因', dataIndex: 'message' },
                        ]}
                      />
                      <Notice
                        warning
                        title="结果未知先查回执；原附件缺失或摘要不一致保持失败，正文更正必须创建新版本重新签署。"
                      />
                    </Card>
                  }
                />
              )}
              {pane === 'output' && (
                <>
                  <Alert
                    showIcon
                    type={result?.download_url || result?.result?.download_url ? 'success' : 'warning'}
                    title={
                      result?.download_url || result?.result?.download_url
                        ? '导出文件已生成'
                        : '未生成可下载文件'
                    }
                  />
                  <Card title="已生成文件与下载审计" className="clinical-gap">
                    <Descriptions
                      column={1}
                      items={[
                        { key: 'request', label: '办理编号', children: result?.request_id },
                        { key: 'version', label: '文书版本', children: `${record.name} V${record.revision}` },
                        { key: 'message', label: '生成结果', children: result?.message },
                      ]}
                    />
                    <Notice title="下载时再次检查当前授权和有效期，授权撤销后不能下载。文件携带真实版本与签署状态。" />
                    {(result?.download_url || result?.result?.download_url) && (
                      <Button
                        type="primary"
                        href={result.download_url || result.result?.download_url}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        下载文件
                      </Button>
                    )}
                  </Card>
                </>
              )}
              <DocumentActions>
                {pane === 'preview' && (
                  <>
                    <Button type="primary" disabled={!p.sign || detail.busy} onClick={() => open('sign')}>
                      本人CA签署
                    </Button>
                    {(record.source?.url || record.source_url) && (
                      <Button onClick={source}>退回源表单</Button>
                    )}
                  </>
                )}
                {pane === 'sign' && (
                  <Button
                    type="primary"
                    disabled={!p.sign || !caReady || !confirmed || detail.busy || c.writing}
                    onClick={async () => {
                      const response = await act('sign_request', { confirmed: true });
                      setPane(
                        response.blocked || ['Unknown', 'Pending', 'Failed'].includes(response.status)
                          ? 'unknown'
                          : 'progress',
                      );
                    }}
                  >
                    确认本人签署
                  </Button>
                )}
                {['preview', 'progress'].includes(pane) && (
                  <>
                    <Button disabled={!p.patient_capture} onClick={() => open('patient')}>
                      开启患者确认终端
                    </Button>
                    <Button disabled={!p.proxy_capture} onClick={() => open('proxy')}>
                      代理身份核验
                    </Button>
                  </>
                )}
                {pane === 'archive' && (
                  <Button
                    type="primary"
                    disabled={!archiveReady || !p.archive || !confirmed || c.writing}
                    onClick={async () => {
                      const response = await act('archive_send', { confirmed: true });
                      if (!response.blocked) setPane('archived');
                    }}
                  >
                    提交归档并查询回执
                  </Button>
                )}
                {pane === 'failure' && (
                  <Button
                    disabled={
                      !p.archive ||
                      !archiveReady ||
                      !(
                        selectedRequest?.repair_verified ||
                        result?.repair_verified ||
                        result?.result?.repair_verified
                      )
                    }
                    onClick={() => open('archive')}
                  >
                    核验后重送
                  </Button>
                )}
                <Button onClick={() => navigate(selected, '01')}>查看文书中心</Button>
                <Button onClick={() => navigate()}>返回队列</Button>
              </DocumentActions>
              <ClinicalDrawer
                title={headings[pane] || ''}
                open={isDrawer}
                onClose={() => open('preview')}
                form={form}
                footer={
                  pane === 'revise' ? (
                    <Button
                      type="primary"
                      disabled={c.writing}
                      onClick={async () => {
                        const values = await form.validateFields();
                        const response = await act('document_revise', values);
                        if (!response.blocked) {
                          setPane('diff');
                        }
                      }}
                    >
                      创建或打开修订草稿
                    </Button>
                  ) : pane === 'export' ? (
                    <Button
                      type="primary"
                      disabled={c.writing}
                      onClick={async () => {
                        const values = await form.validateFields();
                        const response = await act('document_export', values);
                        if (!response.blocked) setPane('output');
                      }}
                    >
                      生成授权文件
                    </Button>
                  ) : (
                    <Button
                      type="primary"
                      disabled={c.writing || !!result?.terminal_url}
                      onClick={() => beginTerminal(pane === 'proxy' ? 'proxy' : 'patient')}
                    >
                      确认核验并开启专用终端
                    </Button>
                  )
                }
              >
                <DocumentIdentity record={record} />
                {result?.terminal_url ? (
                  <Alert
                    type="success"
                    showIcon
                    title="本次专用签署终端已建立"
                    description={
                      <>
                        <p>
                          请在独立患者设备或未登录医护账号的专用浏览器打开，仅供本次已核验患者或代理办理。
                        </p>
                        <Button
                          onClick={async () => {
                            await navigator.clipboard.writeText(
                              new URL(result.terminal_url, window.location.origin).href,
                            );
                          }}
                        >
                          复制本次签署链接
                        </Button>
                      </>
                    }
                  />
                ) : (
                  <Form form={form} layout="vertical" onValuesChange={() => c.setDirty(true)}>
                    {pane === 'revise' && (
                      <>
                        <TextAreaField name="reason" label="修订原因与依据" />
                        <Notice title="已有未完成修订时打开原草稿。原已签正文、签名、归档回执和临床事实保留。" />
                      </>
                    )}
                    {pane === 'export' && (
                      <>
                        <TextAreaField name="purpose" label="授权用途" />
                        <Form.Item name="mode" label="输出方式" rules={required}>
                          <Select
                            options={[
                              { value: 'export', label: '授权导出', disabled: !p.export },
                              { value: 'print', label: '授权打印', disabled: !p.print },
                            ]}
                          />
                        </Form.Item>
                        <Form.Item name="format" label="文件格式" rules={required}>
                          <Select
                            options={[
                              { value: 'pdf', label: 'PDF 文书与版本信息' },
                              { value: 'html', label: 'HTML 文书预览' },
                            ]}
                          />
                        </Form.Item>
                        <Form.Item name="mask" label="身份信息范围" rules={required}>
                          <Select
                            options={[
                              { value: 'code_only', label: '脱敏，仅保留患者编号' },
                              { value: 'full', label: '按授权显示患者姓名' },
                            ]}
                          />
                        </Form.Item>
                        <Notice title="阅读权限不自动包含导出权限，未授权字段及附件不附带输出。" />
                      </>
                    )}
                    {['patient', 'proxy'].includes(pane) && (
                      <>
                        <Form.Item name="identity_method" label="当前签署人身份核验方式" rules={required}>
                          <Select
                            options={[
                              { value: 'Document', label: '有效身份资料核对' },
                              { value: 'Wristband', label: '腕带及本人信息核对' },
                              { value: 'Hospital Identity', label: '医院认证身份核对' },
                            ]}
                          />
                        </Form.Item>
                        <TextAreaField name="identity_reference" label="身份核验记录与依据" />
                        {pane === 'proxy' && (
                          <>
                            <div className="document-filter-grid">
                              <Form.Item name={['proxy', 'name']} label="代理人真实姓名" rules={required}>
                                <Input />
                              </Form.Item>
                              <Form.Item
                                name={['proxy', 'identity']}
                                label="代理人身份资料编号"
                                rules={required}
                              >
                                <Input />
                              </Form.Item>
                              <Form.Item name={['proxy', 'relationship']} label="与患者关系" rules={required}>
                                <Input />
                              </Form.Item>
                              <Form.Item
                                name={['proxy', 'expires_at']}
                                label="本次代理有效期至"
                                rules={required}
                              >
                                <ClinicalDate time />
                              </Form.Item>
                            </div>
                            <TextAreaField name={['proxy', 'basis']} label="临床代理准入与本人委托依据" />
                            <TextAreaField name={['proxy', 'scope']} label="本次文书与具体诊疗活动范围" />
                            <Form.Item name={['proxy', 'confirmed']} valuePropName="checked" rules={yes}>
                              <Checkbox>已核对本人委托或合法代理依据、有效范围及当前版本</Checkbox>
                            </Form.Item>
                            <Notice
                              warning
                              title="家庭照护授权、关系称谓或同姓不自动赋予临床签署资格。本人和代理为互斥完成分支。"
                            />
                          </>
                        )}
                        <Form.Item name="identity_confirmed" valuePropName="checked" rules={yes}>
                          <Checkbox>已实际核验当前签署人身份，终端仅开放本次患者、本份文书与本版本</Checkbox>
                        </Form.Item>
                      </>
                    )}
                  </Form>
                )}
              </ClinicalDrawer>
            </>
          )}
        </Loading>
      )}
    </div>
  );
}

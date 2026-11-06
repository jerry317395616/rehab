import { useLocation } from '@umijs/max';
import { Alert, Card, Checkbox, Descriptions, Form, Input, Select, Tabs, Typography } from 'antd';
import { useEffect, useState } from 'react';
import { ClinicalDrawer, Loading } from '../patient/shared';
import type { Row } from '../services/types';
import {
  DocumentActions,
  DocumentColumns,
  DocumentIdentity,
  DocumentPaper,
  DocumentSources,
  docType,
  docTypes,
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
  StaffPicker,
  State,
  stamp,
  TextAreaField,
  t,
  useClinical,
  useRemote,
} from './shared';

function ActivitySource({
  patient,
  encounter,
  episode,
  value,
  onChange,
}: ClinicalContext & { value?: Row; onChange?: (v?: Row) => void }) {
  const source = useRemote(
    () =>
      patient && encounter
        ? C<Row[]>('source_options', { patient, encounter, episode })
        : Promise.resolve([]),
    [patient, encounter, episode],
  );
  return (
    <>
      <Select
        showSearch
        optionFilterProp="label"
        value={value ? `${value.doctype}|${value.name}` : undefined}
        loading={source.busy}
        placeholder="选择本次就诊的真实医嘱或治疗任务"
        options={(source.data || []).filter((r) =>
          ['Rehab Order', 'Rehab Treatment Task'].includes(r.doctype),
        )}
        onChange={(key) => {
          const row = source.data?.find((r) => r.value === key);
          onChange?.(row ? { doctype: row.doctype, name: row.name } : undefined);
        }}
      />
      {source.error && <Alert type="error" title={source.error} />}
    </>
  );
}

export function Documents(ctx: ClinicalContext) {
  const c = useClinical();
  const location = useLocation();
  const params = new URLSearchParams(location.search);
  const selected = params.get('record') || '';
  const [type, setType] = useState('');
  const [search, setSearch] = useState('');
  const [filters, setFilters] = useState<Row>({});
  const [page, setPage] = useState(1);
  const [pane, setPane] = useState('');
  const [subview, setSubview] = useState('preview');
  const [newKind, setNewKind] = useState('Communication');
  const [form] = Form.useForm();
  const [choices, setChoices] = useState<Row[]>([]);
  const [receipt, setReceipt] = useState<Row>();
  const list = useRemote(
    () =>
      C('queue', {
        menu: '01',
        filters: {
          patient: ctx.patient,
          encounter: ctx.encounter === 'current' ? '' : ctx.encounter,
          patient_episode: ctx.episode,
          type,
          search,
          ...filters,
        },
        page,
      }),
    [ctx.patient, ctx.encounter, ctx.episode, type, search, filters, page],
  );
  const detail = useRemote(
    () =>
      selected
        ? C('detail', { menu: '01', name: selected, episode: ctx.episode })
        : Promise.resolve(undefined),
    [selected, ctx.episode],
  );
  const current = detail.data as Row | undefined;
  const editorContext =
    pane === 'edit' && current
      ? { patient: current.patient, encounter: current.encounter_key, episode: current.patient_episode || '' }
      : ctx;
  const editorMeta = useRemote(
    () =>
      ['create', 'edit'].includes(pane) && editorContext.patient && editorContext.encounter
        ? C('options', {
            patient: editorContext.patient,
            encounter: editorContext.encounter,
            episode: editorContext.episode,
          })
        : Promise.resolve(undefined),
    [pane, editorContext.patient, editorContext.encounter, editorContext.episode],
  );
  const templateCompany = current?.company || editorMeta.data?.context?.company || '';
  const templates = useRemote(async () => {
    if (!['create', 'edit'].includes(pane) || newKind !== 'Consent' || !templateCompany) return [];
    const rows: Row[] = [];
    for (let pageNumber = 1; pageNumber <= 100; pageNumber++) {
      const response = await C('preview', {
        menu: '01',
        action: 'templates',
        data: { company: templateCompany, page_number: pageNumber },
      });
      rows.push(...(response.rows || []));
      if (!response.has_more) break;
      if (pageNumber === 100) throw new Error('文书模板过多，请联系管理人员核对有效模板范围。');
    }
    return rows.filter(
      (r) =>
        r.template?.status === 'Published' &&
        r.template?.purpose === 'ClinicalConsent' &&
        r.template?.company === templateCompany,
    );
  }, [pane, newKind, templateCompany]);
  const selectedTemplate = Form.useWatch('template', form);
  const templateValue = templates.data?.find((r) => r.template.name === selectedTemplate);
  // biome-ignore lint/correctness/useExhaustiveDependencies: selected document change clears all editing data.
  useEffect(() => {
    setPane('');
    setSubview('preview');
    setReceipt(undefined);
    form.resetFields();
  }, [selected, form]);
  const navigate = (name = '', menu = '01') => {
    const query = new URLSearchParams(location.search);
    query.delete('record');
    if (name) query.set('record', name);
    c.go(`/07/${menu}?${query}`);
  };
  const source = () => {
    const url = current?.source?.url || current?.source_url;
    if (url) c.go(url.replace(/^\/rehab/, ''));
  };
  const refresh = () => {
    list.reload();
    detail.reload();
  };
  const canCreate = !!ctx.patient && !!ctx.encounter && ctx.encounter !== 'current' && !!ctx.episode;
  const openEditor = (kind: string, editing = false) => {
    form.resetFields();
    setNewKind(kind);
    setReceipt(undefined);
    if (editing && current) form.setFieldsValue(current.content || {});
    else form.setFieldsValue({ type: kind });
    setPane(editing ? 'edit' : 'create');
  };
  const save = async () => {
    const values = form.getFieldsValue();
    const isEdit = pane === 'edit';
    const result = await c.perform('document_save', {
      ...(isEdit ? { name: current?.name, expected_modified: current?.modified } : {}),
      kind: newKind,
      patient: isEdit ? current?.patient : ctx.patient,
      encounter: isEdit ? current?.encounter_key : ctx.encounter,
      episode: isEdit ? current?.patient_episode : ctx.episode,
      content: values,
    });
    if (result.blocked) return;
    c.setDirty(false);
    setPane('');
    refresh();
    const name = result.name || result.result?.name;
    if (name) navigate(name);
  };
  const prepareSubmit = () => {
    form.resetFields();
    form.setFieldsValue({
      signers:
        current?.required_signers ||
        (current?.chain?.some((r: Row) => r.user)
          ? current.chain.filter((r: Row) => r.user).map((r: Row) => ({ user: r.user, role: r.role }))
          : current?.author
            ? [{ user: current.author, role: current.kind === 'Consent' ? 'Physician' : 'Clinician' }]
            : []),
      patient_required:
        !!current?.patient_required ||
        !!current?.content?.patient_required ||
        current?.kind === 'Consent' ||
        current?.content?.type === 'Consent',
      confirmed: false,
    });
    setPane('submit');
  };
  const submit = async () => {
    const values = await form.validateFields();
    const result = await c.perform(selected.includes('|') ? 'document_freeze' : 'document_submit', {
      name: selected,
      expected_modified: current?.modified,
      expected_digest: current?.source?.digest || current?.digest,
      source: current?.source || { doctype: current?.source_doctype, name: current?.source_name },
      episode: current?.patient_episode || '',
      ...values,
    });
    if (result.blocked) return;
    c.setDirty(false);
    setPane('');
    refresh();
    navigate(result.name || result.result?.name || selected, '02');
  };
  const newDocument = async () => {
    const result = await C('preview', {
      menu: '01',
      action: 'sources',
      data: { patient: ctx.patient, encounter: ctx.encounter, episode: ctx.episode },
    });
    setChoices(result.rows || []);
    setPane('source');
  };
  return (
    <div className="document-workspace" data-testid="document-center">
      {selected ? (
        <Loading busy={detail.busy} error={detail.error} retry={detail.reload}>
          {current && (
            <>
              <DocumentIdentity record={current} />
              {!current.fresh && current.fresh !== undefined && (
                <Notice
                  warning
                  title={current.message || '原业务来源已更新，请重新打开来源核对后再提交当前文书。'}
                />
              )}
              <Tabs
                activeKey={subview}
                onChange={setSubview}
                items={[
                  { key: 'preview', label: '文书预览与来源' },
                  { key: 'versions', label: '版本与修订历史' },
                  { key: 'events', label: '操作留痕' },
                ]}
              />
              {subview === 'preview' && (
                <>
                  <Notice title="文书正文引用唯一业务来源，已签内容只读，修改须建立新的修订版本。" />
                  <DocumentColumns
                    primary={<DocumentPaper record={current} />}
                    secondary={
                      <DocumentSources
                        record={current}
                        onSource={current.source?.url || current.source_url ? source : undefined}
                      />
                    }
                  />
                </>
              )}
              {subview === 'versions' && (
                <DocumentColumns
                  primary={
                    <Card title="正文版本链">
                      <CompactTable
                        rows={current.versions || []}
                        columns={[
                          { title: '版本', dataIndex: 'revision', render: (v: any) => `V${v}` },
                          {
                            title: '文书',
                            dataIndex: 'name',
                            render: (v: string) => (
                              <Button type="link" onClick={() => navigate(v)}>
                                {v}
                              </Button>
                            ),
                          },
                          { title: '状态', dataIndex: 'status', render: (v: string) => <State value={v} /> },
                          { title: '修订原因', dataIndex: 'reason' },
                          { title: '形成时间', dataIndex: 'creation', render: stamp },
                        ]}
                      />
                    </Card>
                  }
                  secondary={
                    <Card title="原件与签名保留">
                      <Typography.Paragraph>
                        每个版本独立保存正文摘要、责任签署及归档回执。新版本不继承原文书签名。
                      </Typography.Paragraph>
                      <Button onClick={() => navigate(current.name, '02')}>查看签署证据与修订入口</Button>
                    </Card>
                  }
                />
              )}
              {subview === 'events' && (
                <Card title="操作记录">
                  <EvidenceHistory events={current.events} />
                </Card>
              )}
              <DocumentActions>
                {current.permissions?.edit &&
                  ['Consent', 'Communication'].includes(current.kind || current.content?.type) && (
                    <Button onClick={() => openEditor(current.kind || current.content?.type, true)}>
                      编辑源文书
                    </Button>
                  )}
                {current.permissions?.submit && (
                  <Button
                    type="primary"
                    disabled={detail.busy || current.fresh === false}
                    onClick={prepareSubmit}
                  >
                    核对并提交待签
                  </Button>
                )}
                <Button onClick={() => navigate(current.name, '02')}>进入签署</Button>
                {(current.source?.url || current.source_url) && (
                  <Button onClick={source}>编辑唯一来源</Button>
                )}
                <Button onClick={() => setSubview('versions')}>文书版本</Button>
                <Button onClick={() => navigate()}>返回清单</Button>
              </DocumentActions>
            </>
          )}
        </Loading>
      ) : (
        <>
          <Tabs
            activeKey={type}
            onChange={(value) => {
              setType(value);
              setPage(1);
            }}
            items={[
              { key: '', label: '全部文书' },
              ...docTypes.map((r) => ({ key: r.value, label: r.label })),
            ]}
          />
          <QueryBar
            value={search}
            onSearch={(value) => {
              setSearch(value);
              setPage(1);
            }}
          >
            <Select
              aria-label="文书状态筛选"
              allowClear
              value={filters.status || undefined}
              placeholder="全部责任状态"
              style={{ width: 160 }}
              onChange={(status) => {
                setFilters((v) => ({ ...v, status }));
                setPage(1);
              }}
              options={['Draft', 'Pending Signature', 'Signed', 'Archived'].map((s) => ({
                value: s,
                label: (
                  {
                    Draft: '草稿',
                    'Pending Signature': '待签署',
                    Signed: '已签署',
                    Archived: '已归档',
                  } as Row
                )[s],
              }))}
            />
            <Button
              onClick={() => {
                form.resetFields();
                form.setFieldsValue(filters);
                setPane('filters');
              }}
            >
              更多条件
            </Button>
          </QueryBar>
          <Loading busy={list.busy} error={list.error} retry={list.reload}>
            <Card title="授权文书清单" extra={<Button onClick={list.reload}>刷新</Button>}>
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
                    title: '类型 / 来源',
                    key: 'source',
                    render: (_: any, r: Row) => (
                      <>
                        {docType(r.type || r.kind)}
                        <div className="document-muted">{r.source_name || '文书源记录'}</div>
                      </>
                    ),
                  },
                  { title: '责任状态', dataIndex: 'status', render: (v: string) => <State value={v} /> },
                  {
                    title: '签署 / 归档',
                    key: 'stage',
                    render: (_: any, r: Row) => (
                      <>
                        <State value={r.signature_status || 'Not Prepared'} />
                        <div>
                          <State value={r.archive_status || 'Not Archived'} />
                        </div>
                      </>
                    ),
                  },
                  { title: '更新时间', dataIndex: 'modified', render: stamp },
                  {
                    title: '操作',
                    key: 'actions',
                    render: (_: any, r: Row) => (
                      <Button type="link" onClick={() => navigate(r.name)}>
                        预览
                      </Button>
                    ),
                  },
                ]}
              />
              <PaginationBar data={list.data} page={page} onChange={setPage} />
            </Card>
          </Loading>
          {!canCreate && (
            <Notice title="新建文书前，请明确选择患者、本次就诊和康复疗程。全部授权文书仍可检索。" />
          )}
          <DocumentActions>
            <Button type="primary" disabled={!canCreate} onClick={newDocument}>
              新建文书
            </Button>
            <Button disabled={!canCreate} onClick={() => openEditor('Consent')}>
              知情同意
            </Button>
            <Button disabled={!canCreate} onClick={() => openEditor('Communication')}>
              沟通记录
            </Button>
            <Button
              disabled={!canCreate}
              onClick={() =>
                c.go(
                  `/03/03?p=${encodeURIComponent(ctx.patient)}&enc=${encodeURIComponent(ctx.encounter)}&ep=${encodeURIComponent(ctx.episode)}`,
                )
              }
            >
              康复小结来源
            </Button>
            <Button
              disabled={!ctx.patient}
              onClick={() => {
                form.resetFields();
                setReceipt(undefined);
                setPane('access');
              }}
            >
              授权调阅
            </Button>
          </DocumentActions>
        </>
      )}
      <ClinicalDrawer
        title="文书筛选与患者定位"
        open={pane === 'filters'}
        onClose={() => setPane('')}
        form={form}
        footer={
          <Button
            type="primary"
            onClick={async () => {
              setFilters(await form.validateFields());
              setPage(1);
              setPane('');
            }}
          >
            应用筛选
          </Button>
        }
      >
        <Form form={form} layout="vertical">
          <div className="document-filter-grid">
            <Form.Item name="starts_on" label="开始日期">
              <ClinicalDate />
            </Form.Item>
            <Form.Item name="ends_on" label="结束日期">
              <ClinicalDate />
            </Form.Item>
            <Form.Item name="status" label="文书状态">
              <Select
                allowClear
                options={['Draft', 'Pending Signature', 'Signed', 'Archived'].map((value) => ({
                  value,
                  label: t(value),
                }))}
              />
            </Form.Item>
          </div>
          <Alert showIcon type="info" title="查询会重新核验患者及文书授权范围。" />
        </Form>
      </ClinicalDrawer>
      <ClinicalDrawer
        title="新建文书与业务来源"
        open={pane === 'source'}
        onClose={() => setPane('')}
        footer={
          <>
            <Button onClick={() => openEditor('Communication')}>创建沟通记录</Button>
            <Button onClick={() => openEditor('Consent')}>知情同意书</Button>
          </>
        }
      >
        <Notice title="已有同一业务来源时打开原记录；评估、执行和康复小结由唯一来源形成。" />
        <CompactTable
          rows={choices}
          columns={[
            { title: '文书类型', dataIndex: 'type', render: docType },
            { title: '业务记录', dataIndex: 'title' },
            { title: '来源编号', dataIndex: 'name' },
            {
              title: '操作',
              key: 'action',
              render: (_: any, r: Row) => (
                <Button onClick={() => navigate(r.document || `${r.doctype}|${r.name}`)}>打开来源文书</Button>
              ),
            },
          ]}
        />
      </ClinicalDrawer>
      <ClinicalDrawer
        title={newKind === 'Consent' ? '知情同意书填写与宣读' : '沟通记录填写'}
        open={['create', 'edit'].includes(pane)}
        onClose={() => setPane('')}
        form={form}
        draft={save}
        footer={
          <Button type="primary" disabled={c.writing || !!c.pending} onClick={save}>
            保存草稿并预览
          </Button>
        }
      >
        <Form form={form} layout="vertical" onValuesChange={() => c.setDirty(true)}>
          <DocumentColumns
            primary={
              <Card title="本次填写" size="small">
                <Form.Item
                  name="occurred_at"
                  label={newKind === 'Consent' ? '实际告知时间' : '实际沟通时间'}
                  rules={required}
                >
                  <ClinicalDate time />
                </Form.Item>
                <Form.Item
                  name="participants"
                  label={newKind === 'Consent' ? '告知医护与参与人员' : '实际参与人'}
                  rules={required}
                >
                  <Input />
                </Form.Item>
                {newKind === 'Consent' ? (
                  <>
                    <Form.Item name="activity_source" label="本次具体医嘱来源" rules={required}>
                      <ActivitySource {...editorContext} />
                    </Form.Item>
                    <TextAreaField name="activity" label="具体诊疗活动及业务编号" />
                    <TextAreaField name="notice" label="实际告知内容" />
                    <TextAreaField name="risks" label="风险、替代方案与注意事项" />
                    <TextAreaField name="response" label="患者疑问与说明" />
                  </>
                ) : (
                  <>
                    <TextAreaField name="body" label="沟通事项与实际内容" />
                    <TextAreaField name="response" label="沟通结论与后续安排" />
                  </>
                )}
                <TextAreaField name="late_reason" label="补记原因与依据（补记时填写）" required={false} />
              </Card>
            }
            secondary={
              <Card title="活动与模板" size="small">
                <Descriptions
                  column={1}
                  items={[
                    { key: 'patient', label: '患者', children: current?.patient_name || ctx.patient },
                    { key: 'visit', label: '就诊', children: current?.encounter_key || ctx.encounter },
                    { key: 'course', label: '疗程', children: current?.patient_episode || ctx.episode },
                  ]}
                />
                <Form.Item
                  name="template"
                  label="院内已发布文书模板"
                  rules={newKind === 'Consent' ? required : undefined}
                >
                  {newKind === 'Consent' ? (
                    <Select
                      loading={templates.busy}
                      options={(templates.data || []).map((r) => ({
                        value: r.template.name,
                        label: `${r.template.title} · V${r.template.version}`,
                      }))}
                      placeholder="选择本机构已发布知情同意模板"
                      onChange={(name) => {
                        const selected = templates.data?.find((r) => r.template.name === name);
                        form.setFieldsValue({
                          template_version: selected ? String(selected.template.version) : '',
                          read_confirmed: false,
                        });
                      }}
                    />
                  ) : (
                    <Input placeholder="填写实际使用的沟通模板（如适用）" />
                  )}
                </Form.Item>
                <Form.Item
                  name="template_version"
                  label="模板版本"
                  rules={newKind === 'Consent' ? required : undefined}
                >
                  <Input readOnly={newKind === 'Consent'} placeholder="模板对应版本" />
                </Form.Item>
                {templates.error && <Alert type="error" title={templates.error} />}
                {newKind === 'Consent' && !templates.busy && !templates.data?.length && (
                  <Notice
                    warning
                    title="当前机构没有可用的已发布知情同意模板，须先由模板管理完成审核发布。"
                  />
                )}
                {templateValue && (
                  <Card title="已发布模板正文" size="small">
                    <Typography.Paragraph style={{ whiteSpace: 'pre-wrap' }}>
                      {templateValue.content?.body || templateValue.content?.content}
                    </Typography.Paragraph>
                  </Card>
                )}
                {newKind === 'Consent' && (
                  <Form.Item name="read_confirmed" valuePropName="checked">
                    <Checkbox>本人已完成本次活动的告知宣读，并记录患者实际回应</Checkbox>
                  </Form.Item>
                )}
                <Notice title="当前保存告知或沟通草稿，患者本人或合法代理签署须另行核验和办理。" />
              </Card>
            }
          />
        </Form>
      </ClinicalDrawer>
      <ClinicalDrawer
        title="核对文书与责任签署"
        open={pane === 'submit'}
        onClose={() => setPane('')}
        form={form}
        footer={
          <Button type="primary" disabled={c.writing || !!c.pending} onClick={submit}>
            确认当前版本并提交待签
          </Button>
        }
      >
        {current && (
          <>
            <DocumentIdentity record={current} />
            <Form form={form} layout="vertical" onValuesChange={() => c.setDirty(true)}>
              <Form.List
                name="signers"
                rules={[
                  {
                    validator: async (_, value) => {
                      if (!value?.length) throw new Error('至少指定一位医护责任签署人');
                    },
                  },
                ]}
              >
                {(fields, { add, remove }, { errors }) => (
                  <>
                    <CompactTable
                      rows={fields}
                      rowKey="key"
                      columns={[
                        {
                          title: '本人责任签署人',
                          key: 'user',
                          render: (_: any, field: Row) => (
                            <Form.Item name={[field.name, 'user']} rules={required}>
                              <StaffPicker
                                company={current.company || ''}
                                disabled={selected.includes('|')}
                              />
                            </Form.Item>
                          ),
                        },
                        {
                          title: '岗位责任',
                          key: 'role',
                          render: (_: any, field: Row) => (
                            <Form.Item name={[field.name, 'role']} rules={required}>
                              <Select
                                disabled={selected.includes('|')}
                                options={['Clinician', 'Physician', 'Therapist', 'Nurse', 'Reviewer'].map(
                                  (value) => ({
                                    value,
                                    label: (
                                      {
                                        Clinician: '临床责任人',
                                        Physician: '康复医师',
                                        Therapist: '治疗师',
                                        Nurse: '护士',
                                        Reviewer: '复核医师',
                                      } as Row
                                    )[value],
                                  }),
                                )}
                              />
                            </Form.Item>
                          ),
                        },
                        {
                          title: '',
                          key: 'remove',
                          render: (_: any, field: Row) => (
                            <Button disabled={selected.includes('|')} onClick={() => remove(field.name)}>
                              移除
                            </Button>
                          ),
                        },
                      ]}
                    />
                    <Form.ErrorList errors={errors} />
                    {!selected.includes('|') && (
                      <Button onClick={() => add({ role: 'Clinician' })}>添加责任人</Button>
                    )}
                  </>
                )}
              </Form.List>
              <Form.Item name="patient_required" valuePropName="checked">
                <Checkbox disabled={current.kind === 'Consent' || selected.includes('|')}>
                  本版本须患者本人或合法代理确认
                </Checkbox>
              </Form.Item>
              <Form.Item
                name="confirmed"
                valuePropName="checked"
                rules={[
                  {
                    validator: async (_, value) => {
                      if (!value) throw new Error('请主动核对当前正文与责任人');
                    },
                  },
                ]}
              >
                <Checkbox>已核对正文、患者、来源及签署责任，提交当前版本</Checkbox>
              </Form.Item>
            </Form>
          </>
        )}
      </ClinicalDrawer>
      <ClinicalDrawer
        title="跨疗程授权调阅申请"
        open={pane === 'access'}
        onClose={() => setPane('')}
        form={form}
        footer={
          !receipt && (
            <Button
              type="primary"
              onClick={async () => {
                const values = await form.validateFields();
                const result = await c.perform('document_access_request', {
                  ...values,
                  patient: ctx.patient,
                  encounter: ctx.encounter,
                  episode: ctx.episode,
                  scope: ['read'],
                });
                if (!result.blocked) {
                  setReceipt(result);
                  c.setDirty(false);
                }
              }}
            >
              提交授权申请
            </Button>
          )
        }
      >
        {receipt ? (
          <Alert
            type="success"
            showIcon
            title="授权申请已受理"
            description={`申请编号：${receipt.name || receipt.result?.name || '请查询原申请回执'}。批准前正文、附件及导出仍不可访问。`}
          />
        ) : (
          <Form form={form} layout="vertical" onValuesChange={() => c.setDirty(true)}>
            <Form.Item name="target" label="申请调阅的历史文书编号" rules={required}>
              <Input />
            </Form.Item>
            <TextAreaField name="purpose" label="调阅用途与必要范围" />
            <Form.Item name="expires_at" label="申请有效期至" rules={required}>
              <ClinicalDate time />
            </Form.Item>
            <Notice title="仅申请指定文书的临时阅读权限；不自动包含打印、附件导出或其他历史疗程。" />
          </Form>
        )}
      </ClinicalDrawer>
    </div>
  );
}

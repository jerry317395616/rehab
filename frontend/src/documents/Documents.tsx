import { FilterOutlined, SearchOutlined } from '@ant-design/icons';
import { useLocation } from '@umijs/max';
import { Alert, Card, Checkbox, Form, Input, Modal, Pagination, Select, Space, Tabs } from 'antd';
import dayjs from 'dayjs';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Loading } from '../patient/shared';
import type { Row } from '../services/types';
import { CenterEditor, CenterNew, CenterResponsibilities } from './DocumentCenterForms';
import {
  CenterContext,
  CenterDrawer,
  CenterFooter,
  CenterHeader,
  CenterIdentity,
  CenterInfo,
  CenterNotice,
  CenterState,
  CenterTable,
  CenterTools,
} from './DocumentCenterParts';
import { CenterPreview, CenterSummary, CenterVersions } from './DocumentCenterViews';
import { docType, docTypes, documentTabs } from './DocumentParts';
import { Button, C, type ClinicalContext, ClinicalDate, required, t, useClinical, useRemote } from './shared';

const states = [
  { value: 'Draft', label: '草稿' },
  { value: 'ClinicianPending', label: '待医护签署' },
  { value: 'PatientPending', label: '待患者确认' },
  { value: 'SignatureComplete', label: '签署完整' },
  { value: 'ArchiveFailed', label: '归档失败' },
  { value: 'Archived', label: '已归档' },
];
export const centerContextValid = (v: ClinicalContext) =>
  !!v.patient && !!v.encounter && v.encounter !== 'current' && !!v.episode;
export function Documents(ctx: ClinicalContext) {
  const c = useClinical();
  const location = useLocation();
  const params = new URLSearchParams(location.search);
  const selected = params.get('record') || '';
  const view = params.get('docView') || (selected ? 'preview' : 'list');
  const rowName = params.get('docRow') || '';
  const type = params.get('dcType') || '';
  const page = Number(params.get('dcPage')) || 1;
  const size = Number(params.get('dcSize')) || 20;
  const filters = {
    search: params.get('dcSearch') || '',
    team: params.get('dcTeam') || '',
    date: params.get('dcDate') || '',
    status: params.get('dcStatus') || '',
    starts_on: params.get('dcStart') || '',
    ends_on: params.get('dcEnd') || '',
  };
  const [search, setSearch] = useState(filters.search);
  const [pane, setPane] = useState('');
  const [form] = Form.useForm();
  const [drawerForm] = Form.useForm();
  const [receipt, setReceipt] = useState<Row>();
  const [selection, setSelection] = useState<ClinicalContext>(ctx);
  const [autoSubmit, setAutoSubmit] = useState<Row>();
  const [showColumns, setShowColumns] = useState(false);
  const [hiddenColumns, setHiddenColumns] = useState<string[]>([]);
  const list = useRemote(
    () =>
      C('queue', {
        menu: '01',
        filters: {
          patient: ctx.patient,
          encounter: ctx.encounter === 'current' ? '' : ctx.encounter,
          patient_episode: ctx.episode,
          type,
          ...filters,
        },
        page,
        page_size: size,
      }),
    [
      ctx.patient,
      ctx.encounter,
      ctx.episode,
      type,
      filters.search,
      filters.team,
      filters.date,
      filters.status,
      filters.starts_on,
      filters.ends_on,
      page,
      size,
    ],
  );
  const detail = useRemote(
    () =>
      selected
        ? C('detail', { menu: '01', name: selected, episode: ctx.episode })
        : Promise.resolve(undefined),
    [selected, ctx.episode],
  );
  // A previous request may remain visible for one render while useRemote starts
  // loading another document. Never seed or save an editor from that response.
  const current = selected && detail.data?.name === selected ? (detail.data as Row) : undefined;
  const activeRow = list.data?.rows?.find((r: Row) => r.name === rowName);
  const editing = ['consent', 'communication'].includes(view);
  const kind =
    view === 'consent'
      ? 'Consent'
      : view === 'communication'
        ? 'Communication'
        : current?.content?.type || current?.type || current?.kind;
  const editorContext =
    selected && current
      ? { patient: current.patient, encounter: current.encounter_key, episode: current.patient_episode || '' }
      : ctx;
  const meta = useRemote(
    () => C('options', centerContextValid(editorContext) ? editorContext : {}),
    [editorContext.patient, editorContext.encounter, editorContext.episode],
  );
  const company = current?.company || meta.data?.context?.company || '';
  const templates = useRemote(async () => {
    if (!company || !['new', 'consent'].includes(view)) return [];
    const rows: Row[] = [];
    for (let number = 1; number <= 100; number++) {
      const result = await C('preview', {
        menu: '01',
        action: 'templates',
        data: { company, page_number: number },
      });
      rows.push(...(result.rows || []));
      if (!result.has_more) break;
      if (number === 100) throw new Error('有效模板过多，请由医院管理员整理模板版本。');
    }
    return rows.filter(
      (r: Row) =>
        r.template?.status === 'Published' &&
        r.template?.purpose === 'ClinicalConsent' &&
        r.template?.company === company,
    );
  }, [company, view]);
  const choices = useRemote(
    () =>
      view === 'new' && centerContextValid(ctx)
        ? C('preview', { menu: '01', action: 'sources', data: ctx })
        : Promise.resolve({ rows: [] }),
    [view, ctx.patient, ctx.encounter, ctx.episode],
  );
  const summarySource =
    choices.data?.rows?.find((r: Row) => r.type === 'Summary') ||
    list.data?.rows?.find((r: Row) => (r.type || r.content?.type || r.kind) === 'Summary');
  const identity: Row = current || {
    patient: ctx.patient,
    patient_name: meta.data?.context?.patient_name || meta.data?.patient?.patient_name,
    encounter_key: ctx.encounter,
    patient_episode: ctx.episode,
  };
  const locked = c.writing || !!c.pending;
  const url = (changes: Row = {}, menu = '01') => {
    const query = new URLSearchParams(location.search);
    Object.entries(changes).forEach(([key, value]) => {
      if (value === undefined || value === null || value === '') query.delete(key);
      else query.set(key, String(value));
    });
    return `/07/${menu}?${query}`;
  };
  const go = (changes: Row = {}, menu = '01') => c.go(url(changes, menu));
  const navigate = (name = '', targetView = '', menu = '01') =>
    go({ record: name, docView: menu === '01' ? targetView || (name ? 'preview' : 'list') : '' }, menu);
  const source = () => {
    const path = current?.source?.url || current?.source_url;
    if (path) c.go(path.replace(/^\/rehab/, ''));
  };
  const sourceAvailable = !!(current?.source?.url || current?.source_url);
  const changeContext = (value: ClinicalContext) =>
    go({ p: value.patient, enc: value.encounter, ep: value.episode, record: '', docRow: '' });
  const openEditor = (nextKind: string, name = '', template = '') =>
    go({
      record: name,
      docView: nextKind === 'Consent' ? 'consent' : 'communication',
      docTemplate: template,
    });
  const openSource = (r: Row) =>
    navigate(
      r.document || (r.doctype ? `${r.doctype}|${r.name}` : r.name),
      (r.type || r.content?.type || r.kind) === 'Summary' ? 'summary' : 'preview',
    );
  const refresh = () => {
    detail.reload();
    list.reload();
    choices.reload();
  };
  const saveRef = useRef<() => Promise<void>>(async () => {});
  const seeded = useRef('');
  useEffect(() => {
    setSearch(filters.search);
  }, [filters.search]);
  useEffect(() => {
    setSelection({ patient: ctx.patient, encounter: ctx.encounter, episode: ctx.episode });
  }, [ctx.patient, ctx.encounter, ctx.episode]);
  useEffect(() => {
    if (!editing) {
      seeded.current = '';
      return;
    }
    if (selected && !current) return;
    const key = `${view}:${selected}:${ctx.patient}:${ctx.encounter}:${ctx.episode}`;
    if (seeded.current === key) return;
    seeded.current = key;
    form.resetFields();
    form.setFieldsValue(
      selected
        ? current?.content || {}
        : { type: kind, template: new URLSearchParams(location.search).get('docTemplate') || undefined },
    );
  }, [
    editing,
    selected,
    current,
    view,
    ctx.patient,
    ctx.encounter,
    ctx.episode,
    form,
    kind,
    location.search,
  ]);
  useEffect(() => {
    const row = templates.data?.find((r: Row) => r.template.name === form.getFieldValue('template'));
    if (editing && !selected && row && !form.getFieldValue('template_version'))
      form.setFieldsValue({ template_version: String(row.template.version) });
  }, [templates.data, form, editing, selected]);
  useEffect(() => {
    if (!editing) return;
    c.registerDraft(() => saveRef.current());
    return () => c.registerDraft(undefined);
  }, [editing, c.registerDraft]);
  const save = async (next: 'draft' | 'submit' = 'draft', navigating = false) => {
    if (!centerContextValid(editorContext)) throw new Error('请先选择患者、本次就诊与康复疗程。');
    if (selected && (current?.name !== selected || !current.permissions?.edit))
      throw new Error('当前文书尚未加载或不允许修改，请重新核对。');
    if (next === 'submit') await form.validateFields();
    else if (kind === 'Communication') await form.validateFields(['communication_target']);
    const medicalTemplate =
      !selected && kind === 'Communication' ? form.getFieldValue('medical_template') : undefined;
    if (
      medicalTemplate &&
      form.getFieldValue('body') &&
      medicalTemplate !== form.getFieldValue('medical_template_applied')
    )
      throw new Error('所选模板尚未填入，请点击「填入模板正文」后保存。');
    const result = await c.perform('document_save', {
      ...(selected ? { name: selected, expected_modified: current?.modified } : {}),
      ...(medicalTemplate ? { medical_template: medicalTemplate } : {}),
      kind,
      ...editorContext,
      content: Object.fromEntries(
        Object.entries(form.getFieldsValue(true)).filter(([key]) =>
          [
            'type',
            'occurred_at',
            'participants',
            'communication_target',
            'activity',
            'notice',
            'risks',
            'response',
            'body',
            'late_reason',
            'template',
            'template_version',
            'read_confirmed',
            'activity_source',
          ].includes(key),
        ),
      ),
    });
    if (result.blocked) throw new Error('本次保存尚未确认，已保留当前填写内容。');
    const name = result.name || result.result?.name;
    if (!name) throw new Error('未收到保存回执，已保留当前填写内容。');
    c.setDirty(false);
    refresh();
    if (navigating) return;
    if (next === 'submit') {
      setAutoSubmit({ name, modified: result.modified || result.result?.modified });
      navigate(name, 'preview');
    } else navigate(name, view);
  };
  saveRef.current = () => save('draft', true);
  const prepareSubmit = useCallback(() => {
    drawerForm.resetFields();
    drawerForm.setFieldsValue({
      signers:
        current?.required_signers ||
        (current?.chain?.some((r: Row) => r.user)
          ? current.chain.filter((r: Row) => r.user).map((r: Row) => ({ user: r.user, role: r.role }))
          : current?.author
            ? [{ user: current.author, role: kind === 'Consent' ? 'Physician' : 'Clinician' }]
            : []),
      patient_required:
        !!current?.patient_required || !!current?.content?.patient_required || kind === 'Consent',
      confirmed: false,
    });
    setPane('submit');
  }, [current, drawerForm, kind]);
  useEffect(() => {
    if (
      autoSubmit &&
      current &&
      current?.name === autoSubmit.name &&
      (!autoSubmit.modified || current.modified === autoSubmit.modified)
    ) {
      setAutoSubmit(undefined);
      prepareSubmit();
    }
  }, [autoSubmit, current, prepareSubmit]);
  const submit = async () => {
    const values = await drawerForm.validateFields();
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
    navigate(result.name || result.result?.name || selected, '', '02');
  };
  const sign = () => {
    if (current?.permissions?.submit) prepareSubmit();
    else navigate(selected, '', '02');
  };
  const applyFilters = async () => {
    const values = await drawerForm.validateFields();
    go({
      p: selection.patient,
      enc: selection.encounter,
      ep: selection.episode,
      dcType: values.type,
      dcStatus: values.status,
      dcStart: values.starts_on,
      dcEnd: values.ends_on,
      dcDate: '',
      dcPage: 1,
      docView: 'list',
    });
  };
  const drawer = ['filters', 'source', 'access'].includes(view);
  useEffect(() => {
    if (view === 'filters') {
      drawerForm.resetFields();
      drawerForm.setFieldsValue({
        type,
        status: filters.status,
        starts_on: filters.starts_on || filters.date,
        ends_on: filters.ends_on || filters.date,
      });
    }
    if (view === 'access') {
      drawerForm.resetFields();
      setReceipt(undefined);
    }
  }, [view, drawerForm, type, filters.status, filters.starts_on, filters.ends_on, filters.date]);
  const titles: Row = {
    list: '文书中心',
    new: '新建文书',
    consent: '知情同意告知记录',
    communication: '沟通记录填写',
    summary: '疗程结束评价与康复小结',
    'summary-source': '小结来源与未完成事项',
    versions: '文书版本与签署历史',
    filters: '文书筛选与患者定位',
    source: '评估来源定位',
    access: '跨疗程授权调阅申请',
  };
  const title =
    titles[view] ||
    (kind === 'Consent'
      ? '同意书预览与告知核对'
      : kind === 'Summary'
        ? titles.summary
        : ['Assessment', 'AssessmentRevision'].includes(kind)
          ? '康复评估报告预览'
          : `${docType(kind)}预览`);
  const queueColumns = [
    {
      title: '患者',
      key: 'patient',
      width: '19%',
      render: (_: any, r: Row) => `${r.patient_name} ${r.patient}`,
    },
    {
      title: '文书版本',
      key: 'document',
      width: '22%',
      render: (_: any, r: Row) =>
        r.document_name
          ? `${r.document_name} V${r.document_revision || r.revision || 1}`
          : r.name?.includes('|')
            ? `${r.source_name}（待生成）`
            : `${r.name} V${r.revision || 1}`,
    },
    {
      title: '类型 / 来源',
      key: 'source',
      width: '23%',
      render: (_: any, r: Row) => `${docType(r.type || r.content?.type || r.kind)} ${r.source_name || ''}`,
    },
    {
      title: '当前状态',
      key: 'status',
      width: '16%',
      render: (_: any, r: Row) => <CenterState record={r} />,
    },
    {
      title: '更新时间',
      key: 'modified',
      width: '13%',
      dataIndex: 'modified',
      render: (v: string) => (v ? dayjs(v).format('MM-DD HH:mm') : '—'),
    },
    {
      title: '操作',
      key: 'action',
      width: '7%',
      render: (_: any, r: Row) => (
        <Button type="link" onClick={() => navigate(r.name)}>
          预览
        </Button>
      ),
    },
  ];
  return (
    <div className="document-center" data-testid="document-center">
      <CenterHeader title={title} businessDate={meta.data?.date} />
      {view !== 'list' && view !== 'filters' && <CenterIdentity record={identity} />}
      <main className="document-center-body" data-testid={`document-center-${view}`}>
        {view === 'list' && (
          <>
            <Tabs
              activeKey={type}
              items={documentTabs}
              onChange={(value) => go({ dcType: value, dcPage: 1, docRow: '' })}
            />
            <div className="document-center-query">
              <Input
                prefix={<SearchOutlined />}
                aria-label="文书检索"
                placeholder="患者姓名 / 患者号 / 业务编号"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                onPressEnter={() => go({ dcSearch: search, dcPage: 1 })}
              />
              <Select
                aria-label="责任团队"
                placeholder="全部责任团队"
                allowClear
                value={filters.team || undefined}
                options={meta.data?.teams || []}
                onChange={(value) => go({ dcTeam: value, dcPage: 1 })}
              />
              <ClinicalDate
                aria-label="文书日期"
                value={filters.date}
                onChange={(value) => go({ dcDate: value, dcStart: '', dcEnd: '', dcPage: 1 })}
              />
              <Button type="primary" onClick={() => go({ dcSearch: search, dcPage: 1 })}>
                查询
              </Button>
              <Button
                onClick={() => {
                  setSearch('');
                  go({
                    dcSearch: '',
                    dcTeam: '',
                    dcDate: '',
                    dcStatus: '',
                    dcStart: '',
                    dcEnd: '',
                    dcPage: 1,
                    docRow: '',
                  });
                }}
              >
                重置
              </Button>
              <Button icon={<FilterOutlined />} onClick={() => go({ docView: 'filters' })}>
                更多条件
              </Button>
            </div>
            <Loading busy={list.busy} error={list.error} retry={list.reload}>
              <Card
                className="document-center-queue"
                title="授权文书清单"
                extra={
                  <Space size={3}>
                    <Button size="small" onClick={() => openEditor('Communication')}>
                      沟通记录
                    </Button>
                    <CenterTools reload={list.reload} settings={() => setShowColumns(true)} />
                  </Space>
                }
              >
                <CenterTable
                  rows={list.data?.rows || []}
                  columns={queueColumns.filter((column) => !hiddenColumns.includes(column.key))}
                  rowSelection={{
                    type: 'radio',
                    selectedRowKeys: rowName ? [rowName] : [],
                    onChange: (keys: React.Key[]) => go({ docRow: String(keys[0] || '') }),
                  }}
                  onRow={(r: Row) => ({
                    onClick: (e: React.MouseEvent) => {
                      if (
                        !(e.target as HTMLElement).closest(
                          'button,a,input,.ant-table-selection-column,.ant-radio-wrapper,[role="radio"]',
                        )
                      )
                        go({ docRow: r.name });
                    },
                  })}
                  scroll={{ x: 880 }}
                />
                <div className="document-center-pagination">
                  <Pagination
                    size="small"
                    current={page}
                    pageSize={size}
                    total={list.data?.total || 0}
                    showTotal={(total) => `共 ${total} 条`}
                    showSizeChanger
                    pageSizeOptions={[20, 50, 100]}
                    onChange={(nextPage, nextSize) => go({ dcPage: nextPage, dcSize: nextSize })}
                  />
                </div>
                <div className="document-center-context-note">
                  {activeRow
                    ? `当前${activeRow.patient_name || '患者'}所选${docType(activeRow.type || activeRow.kind)}：${activeRow.display_status || t(activeRow.status)}；`
                    : '请选择授权清单中的文书后办理。'}
                  末期评价具备后才能办理康复小结。
                </div>
              </Card>
            </Loading>
            <CenterFooter>
              <Button type="primary" disabled={!activeRow} onClick={() => navigate(activeRow.name)}>
                文书预览
              </Button>
              <Button onClick={() => navigate('', 'new')}>新建文书</Button>
              <Button onClick={() => openEditor('Consent')}>知情同意</Button>
              <Button disabled={!summarySource} onClick={() => openSource(summarySource)}>
                康复小结
              </Button>
              <Button disabled={!ctx.patient && !activeRow} onClick={() => go({ docView: 'access' })}>
                授权调阅
              </Button>
            </CenterFooter>
          </>
        )}
        {view === 'new' && (
          <CenterNew
            ctx={ctx}
            identity={identity}
            templates={templates}
            choices={choices}
            summarySource={summarySource}
            changeContext={changeContext}
            openEditor={openEditor}
            openSource={openSource}
          />
        )}
        {editing && (
          <Loading busy={!!selected && detail.busy} error={detail.error} retry={detail.reload}>
            <CenterEditor
              kind={kind}
              form={form}
              current={current}
              identity={identity}
              ctx={editorContext}
              templates={templates}
              locked={locked || (!!selected && (detail.busy || !current?.permissions?.edit))}
              changeContext={changeContext}
              save={save}
              cancel={() => navigate()}
            />
          </Loading>
        )}
        {drawer && (
          <>
            <Tabs
              activeKey="current"
              items={[
                { key: 'current', label: '当前业务' },
                { key: 'history', label: '办理记录', disabled: !selected },
              ]}
              onChange={(value) => {
                if (value === 'history' && selected) go({ docView: 'versions' });
              }}
            />
            <Card
              title={view === 'filters' ? '检索范围' : view === 'access' ? '申请范围' : '字段与唯一源记录'}
            >
              <CenterTable
                rows={
                  view === 'source'
                    ? current?.source_rows || []
                    : [
                        { name: 'patient', item: '患者', value: identity.patient_name || ctx.patient },
                        { name: 'episode', item: '就诊 / 疗程', value: `${ctx.encounter} · ${ctx.episode}` },
                        { name: 'scope', item: '受限历史', value: '仅可申请调阅' },
                      ]
                }
                columns={[
                  { title: '条件', render: (_: any, r: Row) => r.item || r.section || r.title },
                  { title: '当前值', render: (_: any, r: Row) => r.value || r.name },
                ]}
              />
            </Card>
          </>
        )}
        {!['list', 'new', 'consent', 'communication', 'filters', 'source', 'access'].includes(view) && (
          <Loading busy={detail.busy} error={detail.error} retry={detail.reload}>
            {current &&
              (view === 'versions' ? (
                <CenterVersions current={current} navigate={navigate} reload={detail.reload} />
              ) : view === 'summary-source' ? (
                <CenterSummary current={current} source={source} sign={sign} reload={detail.reload} />
              ) : (
                <CenterPreview
                  current={current}
                  kind={kind}
                  navigate={navigate}
                  go={go}
                  sign={sign}
                  openEditor={openEditor}
                />
              ))}
          </Loading>
        )}
      </main>
      <CenterDrawer
        title="文书筛选与患者定位"
        open={view === 'filters'}
        onClose={() => go({ docView: 'list' })}
        form={drawerForm}
        footer={
          <Button type="primary" onClick={applyFilters}>
            应用筛选
          </Button>
        }
      >
        <CenterIdentity compact record={activeRow || identity} />
        <Form form={drawerForm} layout="vertical">
          <div className="document-center-filter-grid">
            <Form.Item name="type" label="文书类型">
              <Select allowClear options={docTypes} />
            </Form.Item>
            <Form.Item name="status" label="文书状态">
              <Select allowClear options={states} />
            </Form.Item>
            <Form.Item
              name="starts_on"
              label="开始日期"
              dependencies={['ends_on']}
              rules={[
                {
                  validator: async (_, value) => {
                    const end = drawerForm.getFieldValue('ends_on');
                    if (!!value !== !!end) throw new Error('请同时填写开始日期和结束日期。');
                    if (value && end && dayjs(value).isAfter(dayjs(end), 'day'))
                      throw new Error('开始日期不能晚于结束日期。');
                  },
                },
              ]}
            >
              <ClinicalDate />
            </Form.Item>
            <Form.Item
              name="ends_on"
              label="结束日期"
              dependencies={['starts_on']}
              rules={[
                {
                  validator: async (_, value) => {
                    const start = drawerForm.getFieldValue('starts_on');
                    if (!!value !== !!start) throw new Error('请同时填写开始日期和结束日期。');
                    if (value && start && dayjs(start).isAfter(dayjs(value), 'day'))
                      throw new Error('结束日期不能早于开始日期。');
                  },
                },
              ]}
            >
              <ClinicalDate />
            </Form.Item>
          </div>
          <CenterContext value={selection} onChange={setSelection} />
          <h3>检索范围</h3>
          <CenterTable
            rows={[
              {
                name: 'patient',
                condition: '患者',
                value: selection.patient || '全部授权患者',
                note: '为空时检索全部授权患者',
              },
              {
                name: 'episode',
                condition: '就诊 / 疗程',
                value: `${selection.encounter || '未选择'} · ${selection.episode || '未选择'}`,
                note: '切换患者后重新加载',
              },
              { name: 'history', condition: '受限历史', value: '未开放', note: '仅可申请调阅' },
            ]}
            columns={[
              { title: '条件', dataIndex: 'condition' },
              { title: '当前值', dataIndex: 'value' },
              { title: '说明', dataIndex: 'note' },
            ]}
          />
          <CenterNotice>查询时重新核验患者范围；返回保留筛选和所选行。</CenterNotice>
        </Form>
      </CenterDrawer>
      <CenterDrawer
        title="评估来源定位"
        cancelLabel="返回预览"
        open={view === 'source'}
        onClose={() => go({ docView: 'preview' })}
        footer={
          <Button type="primary" disabled={!sourceAvailable} onClick={source}>
            编辑源评估
          </Button>
        }
      >
        <CenterIdentity compact record={identity} />
        <CenterInfo
          title=""
          items={[
            {
              label: '当前版本',
              value: current?.name?.includes('|')
                ? `${current.source_name || '来源记录'} · 原始来源${current.source_revision ? ` V${current.source_revision}` : ''}`
                : `${current?.document_name || current?.name || ''} ${current?.revision ? `V${current.revision}` : ''}`,
            },
            { label: '编辑范围', value: '仅本人授权题项和审核内容' },
            { label: '已签内容', value: '只读；更正须新版本修订' },
          ]}
        />
        <h3>字段与唯一源记录</h3>
        <CenterTable
          rows={current?.source_rows || []}
          columns={[
            { title: '报告分区', dataIndex: 'section' },
            { title: '源记录', dataIndex: 'name' },
            { title: '责任人', dataIndex: 'actor_name' },
            { title: '状态', dataIndex: 'status', render: t },
          ]}
        />
        <CenterNotice>打开源表单携带当前患者与疗程，不另建一份可独立编辑的报告。</CenterNotice>
      </CenterDrawer>
      <CenterDrawer
        title="跨疗程授权调阅申请"
        open={view === 'access'}
        onClose={() => go({ docView: 'list' })}
        form={drawerForm}
        footer={
          !receipt && (
            <Button
              type="primary"
              disabled={locked}
              onClick={async () => {
                const values = await drawerForm.validateFields();
                const result = await c.perform('document_access_request', {
                  ...values,
                  patient: ctx.patient || activeRow?.patient,
                  encounter: ctx.encounter || activeRow?.encounter_key,
                  episode: ctx.episode || activeRow?.patient_episode,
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
        <CenterIdentity compact record={activeRow || identity} />
        {receipt ? (
          <Alert
            type="success"
            showIcon
            title="授权申请已受理"
            description={`申请编号：${receipt.name || receipt.result?.name}。批准前不展示历史正文与附件。`}
          />
        ) : (
          <Form form={drawerForm} layout="vertical" onValuesChange={() => c.setDirty(true)}>
            <Form.Item name="target" label="指定历史文书编号" rules={required}>
              <Input placeholder="填写申请范围内的准确文书编号" />
            </Form.Item>
            <Form.Item name="purpose" label="调阅用途" rules={required}>
              <Input.TextArea rows={2} />
            </Form.Item>
            <div className="document-center-filter-grid">
              <Form.Item name="expires_at" label="申请期限" rules={required}>
                <ClinicalDate time />
              </Form.Item>
              <div>
                申请人<p>当前登录医护本人</p>
              </div>
            </div>
            <h3>申请范围</h3>
            <CenterTable
              rows={[
                {
                  name: 'patient',
                  object: '患者',
                  scope: identity.patient_name || ctx.patient,
                  rights: '按当前诊疗关系核验',
                },
                {
                  name: 'document',
                  object: '指定历史文书',
                  scope: '仅申请中填写的准确文书',
                  rights: '待批准',
                },
                { name: 'type', object: '文书类型', scope: '指定文书', rights: '仅只读调阅' },
                { name: 'output', object: '导出及附件', scope: '不在申请范围', rights: '不开放' },
              ]}
              columns={[
                { title: '对象', dataIndex: 'object' },
                { title: '限定范围', dataIndex: 'scope' },
                { title: '权限', dataIndex: 'rights' },
              ]}
            />
            <CenterNotice>批准前不展示历史正文和附件；获批后重新核验授权范围和会话。</CenterNotice>
          </Form>
        )}
      </CenterDrawer>
      <CenterDrawer
        title="核对文书与责任签署"
        open={pane === 'submit'}
        onClose={() => setPane('')}
        form={drawerForm}
        footer={
          <Button type="primary" disabled={locked} onClick={submit}>
            确认当前版本并提交待签
          </Button>
        }
      >
        {current && (
          <CenterResponsibilities
            current={current}
            kind={kind}
            form={drawerForm}
            source={selected.includes('|')}
          />
        )}
      </CenterDrawer>
      <Modal
        title="清单显示设置"
        open={showColumns}
        onCancel={() => setShowColumns(false)}
        onOk={() => setShowColumns(false)}
      >
        <Checkbox.Group
          value={queueColumns
            .filter((column) => !hiddenColumns.includes(column.key))
            .map((column) => column.key)}
          options={queueColumns.map((column) => ({ label: column.title, value: column.key }))}
          onChange={(values) =>
            setHiddenColumns(queueColumns.map((column) => column.key).filter((key) => !values.includes(key)))
          }
        />
      </Modal>
    </div>
  );
}

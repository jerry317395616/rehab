import { type ProColumns, ProTable } from '@ant-design/pro-components';
import { useLocation } from '@umijs/max';
import {
  Alert,
  Card,
  Checkbox,
  Empty,
  Form,
  Input,
  InputNumber,
  Popconfirm,
  Select,
  Space,
  Tabs,
  Tag,
  Typography,
} from 'antd';
import dayjs from 'dayjs';
import { useEffect, useState } from 'react';
import type { Row } from './shared';
import {
  ActionBar,
  AuditTrail,
  Button,
  C,
  ClinicalDate,
  ClinicalDrawer,
  CompactTable,
  Facts,
  Loading,
  money,
  ReviewFields,
  required,
  StaffPicker,
  State,
  useBilling,
  useRemote,
} from './shared';
import './catalog.css';
import { SourceEvidence } from './SourceEvidence';

function SourceSelect({
  company,
  kind,
  value,
  therapyType,
  billableOnly,
  onChange,
  ...props
}: {
  company: string;
  kind: string;
  value?: string;
  therapyType?: string;
  billableOnly?: boolean;
  onChange?: (v: string | undefined) => void;
  [key: string]: any;
}) {
  const [search, setSearch] = useState('');
  const remote = useRemote(
    () =>
      kind === 'catalog' && !therapyType
        ? Promise.resolve([])
        : C<Row[]>('preview', {
            menu: '03',
            action: 'catalog.options',
            data: {
              company,
              kind,
              search,
              selected: value,
              therapy_type: therapyType,
              billable_only: billableOnly,
            },
          }),
    [company, kind, search, value, therapyType, billableOnly],
  );
  return (
    <Select
      {...props}
      showSearch
      filterOption={false}
      onSearch={setSearch}
      loading={remote.busy}
      value={value}
      onChange={onChange}
      options={remote.data || []}
      placeholder={remote.error || props.placeholder || '检索真实来源记录'}
    />
  );
}

function MappingImpacts({ rows = [] }: { rows?: Row[] }) {
  return (
    <Card size="small" title="受影响映射与历史边界">
      <CompactTable
        rows={Array.isArray(rows) ? rows : []}
        columns={[
          { title: '项目', dataIndex: 'therapy_type' },
          { title: '原目录版本', dataIndex: 'previous_catalog' },
          { title: '新目录版本', dataIndex: 'next_catalog' },
          { title: '生效时间', dataIndex: 'effective_from' },
          { title: '待处理原因', dataIndex: 'reason' },
          { title: '历史费用', dataIndex: 'history' },
        ]}
      />
    </Card>
  );
}

export function Catalog({ company, refresh }: { company: string; refresh: number }) {
  const ui = useBilling();
  const location = useLocation();
  const initialTherapy = new URLSearchParams(location.search).get('therapy_type') || undefined;
  const [tab, setTab] = useState(initialTherapy ? 'rehab' : 'catalog');
  const [therapyType, setTherapyType] = useState(initialTherapy);
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState('');
  const [effectiveOn, setEffectiveOn] = useState('');
  const [versionScope, setVersionScope] = useState('current');
  const [page, setPage] = useState(1);
  const [revision, setRevision] = useState(0);
  const [selected, setSelected] = useState('');
  const [mode, setMode] = useState('');
  const [editing, setEditing] = useState<Row>();
  const [trial, setTrial] = useState<Row>();
  const [trialError, setTrialError] = useState('');
  const [sourceReference, setSourceReference] = useState<Row>();
  const [form] = Form.useForm();
  const [reviewForm] = Form.useForm();
  const [submitForm] = Form.useForm();
  const [quantityForm] = Form.useForm();
  const reviewDecision = Form.useWatch('decision', reviewForm);
  const reviewReason = Form.useWatch('reason', reviewForm);
  const reviewConfirmed = Form.useWatch('confirmed', reviewForm);
  const selectedCatalogue = Form.useWatch('catalog_record', form);
  const selectedTherapy = Form.useWatch('therapy_type', form);
  const previousMapping = Form.useWatch('previous', form);
  const catalogSnapshot = useRemote(
    () =>
      selectedCatalogue && ['edit', 'edit-trial'].includes(mode)
        ? C<Row>('preview', { menu: '03', action: 'catalog.snapshot', data: { name: selectedCatalogue } })
        : Promise.resolve(undefined),
    [selectedCatalogue, mode, revision],
  );
  const queue = useRemote(
    () =>
      C<Row>('queue', {
        menu: '03',
        filters: {
          company,
          tab,
          search,
          status,
          therapy_type: therapyType,
          effective_on: effectiveOn,
          version_scope: versionScope,
        },
        page,
      }),
    [company, tab, search, status, therapyType, effectiveOn, versionScope, page, refresh, revision],
  );
  const detail = useRemote(
    () => (selected ? C<Row>('detail', { menu: '03', name: selected }) : Promise.resolve(undefined)),
    [selected, refresh, revision],
  );
  useEffect(() => {
    if (!effectiveOn && queue.data?.server_now) setEffectiveOn(queue.data.server_now);
  }, [effectiveOn, queue.data?.server_now]);
  const nextEffective = () =>
    queue.data?.server_now ? dayjs(queue.data.server_now).add(1, 'hour').format('YYYY-MM-DD HH:mm:ss') : '';
  const record = detail.data?.record?.name === selected ? detail.data.record : undefined;
  const body = record?.content || {};
  const row = body.row || {};
  const syncRows = Array.isArray(body.rows) ? body.rows : [];
  const sourceRow = catalogSnapshot.data?.row || {};
  const trialQuote = trial?.quote || {};
  const trialCatalogue = trial?.catalog || {};
  const canManage = queue.data?.can_manage;
  const mappingView = tab === 'rehab' || tab === 'tcm';
  const reviewReady = !ui.writing && !ui.pending && !!String(reviewReason || '').trim() && !!reviewConfirmed;
  const approveReady =
    reviewReady &&
    reviewDecision === 'approve' &&
    !(mode === 'review' && body.category === 'TCM' && !body.clinical_review);
  const approveText =
    mode === 'clinical-review' ? '确认专业审核' : body.category === 'TCM' ? '发布中医映射' : '审核并发布';
  const returnText = body.category === 'TCM' ? '退回中医映射' : '退回修改';
  const changed = () => ui.setDirty(true);
  const close = () => {
    setMode('');
    ui.setDirty(false);
  };
  const reload = (name?: string) => {
    setRevision((v) => v + 1);
    if (name) setSelected(name);
  };
  const act = async (action: string, data: Row) => {
    const result = await ui.perform(action, { company, ...data });
    if (result) {
      ui.setDirty(false);
      reload(result.name);
    }
    return result;
  };
  const openEdit = (value?: Row, next = false, category?: string) => {
    setEditing(next ? undefined : value);
    setTrial(undefined);
    setTrialError('');
    form.resetFields();
    form.setFieldsValue({
      category: category || (tab === 'tcm' ? 'TCM' : 'Rehab'),
      therapy_type: therapyType,
      units_per_charge: '1',
      valid_from: nextEffective(),
      ...(value?.content || {}),
      ...(next ? { valid_from: nextEffective(), valid_to: '' } : {}),
      previous: next ? value?.name : undefined,
    });
    setMode('edit');
  };
  const save = async () => {
    const values = await form.validateFields();
    const result = await act('catalog.mapping_save', {
      ...values,
      ...(editing ? { name: editing.name, expected_modified: String(editing.modified || '') } : {}),
    });
    if (result) {
      setEditing(result);
      setTab(result.content?.category === 'TCM' ? 'tcm' : 'rehab');
      if (therapyType) setTherapyType(result.content?.therapy_type);
      form.setFieldsValue(result.content || values);
    }
    return result;
  };
  const openTrial = async () => {
    const values = mode === 'edit' ? await form.validateFields() : undefined;
    setTrial(undefined);
    setTrialError('');
    quantityForm.resetFields();
    quantityForm.setFieldsValue({ unit: values?.source_unit || body.source_unit });
    setMode(mode === 'edit' ? 'edit-trial' : 'trial');
  };
  const calculate = async () => {
    const facts = await quantityForm.validateFields();
    try {
      const data =
        mode === 'edit-trial'
          ? { ...form.getFieldsValue(true), ...facts, company }
          : { name: record?.name, ...facts, company };
      setTrial(await C('preview', { menu: '03', action: 'catalog.quantity', data }));
      setTrialError('');
    } catch (error) {
      setTrial(undefined);
      setTrialError((error as Error).message);
    }
  };
  const submit = async () => {
    const values = await submitForm.validateFields();
    const result = await act('catalog.mapping_submit', {
      ...values,
      name: record?.name,
      expected_modified: String(record?.modified || ''),
    });
    if (result) close();
  };
  const review = async () => {
    const values = await reviewForm.validateFields();
    const result = await act(
      mode === 'clinical-review' ? 'catalog.mapping_clinical_review' : 'catalog.mapping_review',
      { ...values, name: record?.name, expected_modified: String(record?.modified || '') },
    );
    if (result) close();
  };
  const importPreview = async () => {
    const result = await act('catalog.import_preview', {});
    if (result) {
      reviewForm.resetFields();
      setTab('sync');
      setMode('import');
    }
  };
  const cols: ProColumns<Row>[] =
    tab === 'catalog'
      ? [
          {
            title: 'HIS编码',
            render: (_: any, r: Row) => (
              <Button type="link" onClick={() => setSelected(r.name)}>
                {r.content?.row?.code || '目录资料待核对'}
              </Button>
            ),
          },
          { title: '收费名称', render: (_: any, r: Row) => r.content?.row?.label },
          { title: '单位', render: (_: any, r: Row) => r.content?.row?.uom },
          {
            title: '目录单价',
            render: (_: any, r: Row) => `${money(r.content?.row?.rate)} ${r.content?.row?.currency || ''}`,
          },
          { title: '来源版本', render: (_: any, r: Row) => r.content?.row?.source_version },
          { title: '生效时间', render: (_: any, r: Row) => r.content?.row?.effective_from },
          {
            title: '状态',
            render: (_: any, r: Row) => <State value={r.effective_status} />,
          },
        ]
      : tab === 'sync'
        ? [
            {
              title: '同步批次',
              dataIndex: 'title',
              render: (_, r) => (
                <Button type="link" onClick={() => setSelected(r.name)}>
                  {r.title}
                </Button>
              ),
            },
            {
              title: '来源系统',
              render: (_: any, r: Row) => r.content?.source?.source_system || '来源待核对',
            },
            { title: '接收时间', render: (_: any, r: Row) => r.content?.source?.received_at || r.creation },
            {
              title: '成功 / 异常 / 去重',
              render: (_: any, r: Row) =>
                r.content?.counts
                  ? `${r.content.counts.Completed || 0} / ${r.content.counts.Failed || 0} / ${r.content.counts.Duplicate || 0}`
                  : '待核对',
            },
            {
              title: '状态',
              dataIndex: 'status',
              render: (_, r) => <State value={r.effective_status || r.status} />,
            },
          ]
        : [
            {
              title: '康复项目',
              render: (_: any, r: Row) => (
                <Button type="link" onClick={() => setSelected(r.name)}>
                  {r.content?.therapy_type || '映射资料待核对'}
                </Button>
              ),
            },
            {
              title: 'HIS收费项目',
              render: (_: any, r: Row) => `${r.content?.code || '待核对'} · ${r.content?.label || ''}`,
            },
            {
              title: '实际量 / 计费单位',
              render: (_: any, r: Row) =>
                `${r.content?.units_per_charge || '待核对'} ${r.content?.source_unit || ''} → 1 ${r.content?.billing_unit || '待核对'}`,
            },
            { title: '科室范围', dataIndex: 'department', render: (_, r) => r.department || '全机构' },
            { title: '版本', dataIndex: 'revision' },
            { title: '生效时间', render: (_: any, r: Row) => r.content?.valid_from },
            {
              title: '状态',
              dataIndex: 'status',
              render: (_, r) => <State value={r.effective_status || r.status} />,
            },
          ];
  const mappingFacts = (
    <Facts
      items={[
        { label: '康复项目', value: body.therapy_type },
        { label: 'HIS收费项目', value: `${body.code || ''} ${body.label || ''}` },
        { label: '来源目录', value: body.catalog_version },
        {
          label: '权威单价',
          value: `${money(body.price)} ${body.currency || ''} / ${body.billing_unit || ''}`,
        },
        {
          label: '实际量换算',
          value: `${body.units_per_charge || ''} ${body.source_unit || ''} → 1 ${body.billing_unit || ''}`,
        },
        { label: '生效时点', value: body.valid_from },
        { label: '适用范围', value: record?.department || '全机构' },
        { label: '后续使用', value: body.disabled ? '申请停用后续选择与计费' : '按审核范围参与计费' },
        { label: '变更依据', value: body.reason },
        { label: '收费审核人', value: record?.reviewer_name },
        {
          label: '专业审核',
          value: body.clinical_review
            ? `${body.clinical_review.actor_name || body.clinical_reviewer_name || '姓名待核对'} · ${body.clinical_review.at} · ${body.clinical_review.reason}`
            : body.category === 'TCM'
              ? '待独立专业审核'
              : '康复项目收费审核',
        },
        {
          label: '收费审核依据',
          value: body.price_review
            ? `${body.price_review.actor_name || record?.reviewer_name || '姓名待核对'} · ${body.price_review.at} · ${body.price_review.reason}`
            : '待独立收费审核',
        },
      ]}
    />
  );

  return (
    <div className="billing-catalog">
      <div className="catalog-heading">
        <div>
          <Typography.Title level={4}>收费目录与有效版本</Typography.Title>
          <Typography.Text type="secondary">HIS 权威目录 · 实际执行量 · 独立审核映射</Typography.Text>
        </div>
        <Tag>08-03</Tag>
      </div>
      <Tabs
        activeKey={tab}
        onChange={(v) => {
          setTab(v);
          setStatus('');
          setPage(1);
          setSelected('');
        }}
        items={[
          { key: 'catalog', label: '全部目录' },
          { key: 'rehab', label: '康复映射' },
          { key: 'tcm', label: '中医映射' },
          { key: 'sync', label: '同步记录' },
        ]}
      />
      {queue.data?.connected === false && (
        <Alert
          type="info"
          showIcon
          title="HIS 收费目录接口尚未接通"
          description="接入后可预览真实目录增量；已保存的历史版本持续保留。"
        />
      )}
      <Card size="small">
        <Space wrap>
          {mappingView && (
            <SourceSelect
              aria-label="按治疗项目筛选"
              placeholder="按治疗项目筛选"
              style={{ width: 240 }}
              allowClear
              company={company}
              kind="therapy"
              value={therapyType}
              onChange={(value) => {
                setTherapyType(value);
                setPage(1);
                setSelected('');
              }}
            />
          )}
          <Input.Search
            placeholder="收费项目 / HIS编码 / 版本"
            allowClear
            onSearch={(v) => {
              setSearch(v);
              setPage(1);
            }}
            style={{ width: 280 }}
          />
          <Select
            aria-label="目录状态"
            style={{ width: 180 }}
            value={status}
            onChange={(v) => {
              setStatus(v);
              setPage(1);
            }}
            options={[
              { value: '', label: '全部状态' },
              ...(tab === 'sync'
                ? ['Prepared', 'Completed', 'Partial']
                : tab === 'catalog'
                  ? ['Published']
                  : ['Draft', 'Pending Review', 'Returned', 'Published', 'Cancelled']
              ).map((value) => ({
                value,
                label: (
                  {
                    Draft: '草稿',
                    'Pending Review': '待审核',
                    Returned: '退回',
                    Published: '已发布',
                    Cancelled: '已作废',
                    Prepared: '待导入',
                    Completed: '同步完成',
                    Partial: '部分成功',
                  } as Row
                )[value],
              })),
            ]}
          />
          <Button onClick={() => reload()}>刷新</Button>
          {tab === 'catalog' && (
            <>
              <Select
                aria-label="目录版本范围"
                value={versionScope}
                onChange={(v) => {
                  setVersionScope(v);
                  setPage(1);
                }}
                options={[
                  { value: 'current', label: '指定时点有效版本' },
                  { value: 'all', label: '全部历史与未来版本' },
                ]}
              />
              <ClinicalDate
                time
                value={effectiveOn}
                onChange={(v) => {
                  setEffectiveOn(v);
                  setPage(1);
                }}
              />
            </>
          )}
        </Space>
      </Card>
      <Loading busy={queue.busy} error={queue.error} retry={queue.reload}>
        <ProTable<Row>
          headerTitle={
            tab === 'catalog'
              ? 'HIS收费目录'
              : tab === 'sync'
                ? '目录增量与异常回执'
                : tab === 'tcm'
                  ? '中医实际量映射'
                  : '康复项目收费映射'
          }
          size="small"
          rowKey="name"
          dataSource={queue.data?.rows || []}
          columns={cols}
          search={false}
          options={false}
          scroll={{ x: mappingView ? 1000 : 'max-content' }}
          pagination={{
            current: page,
            pageSize: 20,
            total: queue.data?.total || 0,
            onChange: setPage,
            showSizeChanger: false,
          }}
        />
      </Loading>
      {selected && (
        <Loading busy={detail.busy} error={detail.error} retry={detail.reload}>
          {record && (
            <div className="catalog-details">
              <Card
                size="small"
                title={
                  <Space>
                    {record.title}
                    <State value={record.effective_status || record.status} />
                  </Space>
                }
                extra={
                  <Button type="link" onClick={() => setSelected('')}>
                    收起详情
                  </Button>
                }
              >
                {record.kind === 'Mapping' ? (
                  <>
                    {mappingFacts}
                    <Space wrap className="catalog-inline-actions">
                      {record.can_edit && <Button onClick={() => openEdit(record)}>编辑映射</Button>}
                      {record.can_edit && (
                        <Button
                          type="primary"
                          onClick={() => {
                            submitForm.resetFields();
                            setMode('submit');
                          }}
                        >
                          提交审核
                        </Button>
                      )}
                      {record.can_edit && (
                        <Popconfirm
                          title="作废这条未发布映射？"
                          description="该草稿将退出默认列表，作废记录可供查询。"
                          okText="确认作废"
                          cancelText="返回"
                          okButtonProps={{ danger: true }}
                          disabled={ui.writing || !!ui.pending}
                          onConfirm={async () => {
                            await act('catalog.mapping_discard', {
                              name: record.name,
                              expected_modified: String(record.modified || ''),
                            });
                          }}
                        >
                          <Button danger disabled={ui.writing || !!ui.pending}>
                            作废草稿
                          </Button>
                        </Popconfirm>
                      )}
                      {record.can_review && (
                        <Button
                          type="primary"
                          onClick={() => {
                            reviewForm.resetFields();
                            setMode('review');
                          }}
                        >
                          收费审核
                        </Button>
                      )}
                      {record.can_clinical_review && (
                        <Button
                          type="primary"
                          onClick={() => {
                            reviewForm.resetFields();
                            setMode('clinical-review');
                          }}
                        >
                          专业审核
                        </Button>
                      )}
                      {record.status !== 'Cancelled' && <Button onClick={openTrial}>预览计费量</Button>}
                      {record.status === 'Published' && canManage && (
                        <Button onClick={() => openEdit(record, true)}>创建下一版本</Button>
                      )}
                      <Button onClick={() => setMode('history')}>版本与历史引用</Button>
                      {body.category === 'TCM' && record.status === 'Published' && (
                        <Button onClick={() => setMode('history')}>查看执行量来源</Button>
                      )}
                    </Space>
                  </>
                ) : record.kind === 'CatalogItem' ? (
                  <Facts
                    items={[
                      { label: 'HIS编码', value: row.code },
                      { label: '收费名称', value: row.label },
                      { label: '来源系统', value: body.source?.source_system },
                      { label: '原始回执', value: body.source?.source_receipt },
                      { label: '目录版本', value: row.source_version },
                      { label: '计费单位', value: row.uom },
                      { label: '权威单价', value: `${money(row.rate)} ${row.currency}` },
                      { label: '生效时间', value: row.effective_from },
                      { label: '原生收费项目', value: row.native_item },
                    ]}
                  />
                ) : (
                  <>
                    <Alert
                      type={record.status === 'Partial' ? 'warning' : 'info'}
                      showIcon
                      title={
                        record.status === 'Prepared'
                          ? '请核对目录增量和异常清单后确认导入'
                          : '目录同步完成，异常行保留并隔离'
                      }
                    />
                    <CompactTable
                      rows={syncRows}
                      rowKey="index"
                      columns={[
                        { title: '行号', dataIndex: 'index' },
                        { title: 'HIS编码', render: (_: any, r: Row) => r.row?.code || r.code },
                        { title: '变更', dataIndex: 'change' },
                        { title: '结果', dataIndex: 'status', render: (v: string) => <State value={v} /> },
                        { title: '异常原因', dataIndex: 'reason' },
                      ]}
                    />
                    <MappingImpacts rows={body.impacts} />
                    {record.status === 'Prepared' && canManage && (
                      <Button
                        type="primary"
                        onClick={() => {
                          reviewForm.resetFields();
                          setMode('import');
                        }}
                      >
                        核对并导入目录
                      </Button>
                    )}
                    <Space wrap>
                      <Button
                        onClick={() => {
                          setTab('rehab');
                          setSelected('');
                        }}
                      >
                        处理受影响映射
                      </Button>
                      <Button onClick={() => setMode('sync-log')}>查看接口日志</Button>
                    </Space>
                  </>
                )}
              </Card>
              <Card size="small" title="版本与操作留痕">
                <AuditTrail rows={detail.data?.events || []} />
              </Card>
            </div>
          )}
        </Loading>
      )}
      <ActionBar>
        <Button
          type="primary"
          disabled={!company || !canManage || queue.data?.connected === false || ui.writing || !!ui.pending}
          onClick={importPreview}
        >
          同步预览
        </Button>
        <Button
          disabled={!canManage}
          onClick={() => {
            setTab('rehab');
            setStatus('');
            setPage(1);
            openEdit(undefined, false, 'Rehab');
          }}
        >
          新建康复映射
        </Button>
        <Button
          disabled={!canManage}
          onClick={() => {
            setTab('tcm');
            setStatus('');
            setPage(1);
            openEdit(undefined, false, 'TCM');
          }}
        >
          新建中医映射
        </Button>
      </ActionBar>

      <ClinicalDrawer
        title={form.getFieldValue('category') === 'TCM' ? '中医项目实际量与收费映射' : '康复项目收费映射编辑'}
        open={mode === 'edit'}
        onClose={close}
        form={form}
        draft={async () => {
          await save();
        }}
        footer={
          <>
            <Button onClick={openTrial}>预览计费量</Button>
            <Button
              type="primary"
              disabled={ui.writing || !!ui.pending}
              onClick={async () => {
                if (await save()) close();
              }}
            >
              保存映射草稿
            </Button>
          </>
        }
      >
        <Alert
          type="info"
          showIcon
          title="来源目录单价只读；本页维护实际量与收费单位的对应关系"
          description="同一范围不能发布冲突映射；已入账费用始终保留原版本。"
        />
        <Form
          form={form}
          layout="vertical"
          onValuesChange={(values) => {
            if ('therapy_type' in values) form.setFieldValue('catalog_record', undefined);
            changed();
          }}
          preserve
        >
          <Form.Item name="previous" hidden>
            <Input />
          </Form.Item>
          <div className="catalog-form-grid">
            <Form.Item name="category" label="项目类别" rules={required}>
              <Select
                options={[
                  { value: 'Rehab', label: '康复项目' },
                  { value: 'TCM', label: '中医项目' },
                ]}
              />
            </Form.Item>
            <Form.Item name="therapy_type" label="原生康复项目" rules={required}>
              <SourceSelect
                company={company}
                kind="therapy"
                billableOnly
                disabled={!!editing || !!previousMapping}
              />
            </Form.Item>
            <Form.Item name="catalog_record" label="HIS收费目录版本" rules={required}>
              <SourceSelect
                company={company}
                kind="catalog"
                therapyType={selectedTherapy}
                disabled={!selectedTherapy}
              />
            </Form.Item>
            <Form.Item name="department" label="适用科室（空为全机构）">
              <SourceSelect
                company={company}
                kind="department"
                allowClear
                disabled={!!editing || !!previousMapping}
              />
            </Form.Item>
            <Form.Item name="source_unit" label="实际记录量单位" rules={required}>
              <SourceSelect company={company} kind="unit" />
            </Form.Item>
            <Form.Item name="units_per_charge" label="每1个计费单位对应的实际量" rules={required}>
              <InputNumber stringMode min="0.000001" max="1000000000" style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="valid_from" label="生效时间" rules={required}>
              <ClinicalDate time />
            </Form.Item>
            <Form.Item name="valid_to" label="结束时间（可选）">
              <ClinicalDate time />
            </Form.Item>
          </div>
          <Form.Item name="disabled" valuePropName="checked">
            <Checkbox>申请停用后续使用（仍需审核，历史费用保留）</Checkbox>
          </Form.Item>
          <Form.Item name="reason" label="变更依据与数量来源" rules={required}>
            <Input.TextArea
              rows={4}
              placeholder="说明真实执行记录字段、部位或时长依据及单位转换，不从模板默认量推算"
            />
          </Form.Item>
        </Form>
        {catalogSnapshot.error && <Alert type="error" title={catalogSnapshot.error} />}
        {catalogSnapshot.data && (
          <Card size="small" title="来源目录与本次映射核对">
            <Facts
              items={[
                { label: 'HIS编码', value: sourceRow.code },
                { label: '目录版本', value: sourceRow.source_version },
                {
                  label: '目录单价',
                  value: `${money(sourceRow.rate)} ${sourceRow.currency || ''}`,
                },
                { label: '目录单位', value: sourceRow.uom },
                { label: '来源回执', value: catalogSnapshot.data.record?.content?.source?.source_receipt },
                { label: '历史费用影响', value: '仅新生效范围参与核对，历史费用不重算' },
              ]}
            />
          </Card>
        )}
      </ClinicalDrawer>
      <ClinicalDrawer
        title="映射换算预览与单位核对"
        open={['trial', 'edit-trial'].includes(mode)}
        onClose={() => {
          setMode(mode === 'edit-trial' ? 'edit' : '');
        }}
        footer={
          <>
            <Button type="primary" onClick={calculate}>
              核对单位并重算
            </Button>
            <Button onClick={() => setMode(mode === 'edit-trial' ? 'edit' : '')}>返回映射</Button>
          </>
        }
      >
        <Alert type="info" showIcon title="试算仅验证规则，不生成治疗执行或费用事实" />
        <Form
          form={quantityForm}
          layout="vertical"
          onValuesChange={() => {
            setTrial(undefined);
            setTrialError('');
          }}
        >
          <div className="catalog-form-grid">
            <Form.Item name="amount" label="试算实际量" rules={required}>
              <InputNumber stringMode min="0.000001" />
            </Form.Item>
            <Form.Item name="unit" label="实际量单位" rules={required}>
              <SourceSelect company={company} kind="unit" />
            </Form.Item>
          </div>
        </Form>
        {trialError && <Alert type="error" showIcon title="单位或来源核对未通过" description={trialError} />}
        {trial && (
          <Card size="small" title="实际量与收费量对应">
            <Facts
              items={[
                {
                  label: '实际量',
                  value: `${trialQuote.actual_quantity || '待核对'} ${trialQuote.actual_unit || ''}`,
                },
                { label: '计费量', value: `${trialQuote.quantity || '待核对'} ${trialQuote.unit || ''}` },
                { label: '目录单价', value: `${money(trialQuote.price)} ${trialQuote.currency || ''}` },
                { label: '试算金额', value: `${money(trialQuote.amount)} ${trialQuote.currency || ''}` },
                {
                  label: '目录来源',
                  value: `${trialCatalogue.code || '待核对'} · ${trialCatalogue.source_version || '待核对'}`,
                },
                { label: '正式费用', value: '未生成，仍需真实执行和费用前置核验' },
              ]}
            />
          </Card>
        )}
      </ClinicalDrawer>
      <ClinicalDrawer
        title="指定独立审核人"
        open={mode === 'submit'}
        onClose={close}
        form={submitForm}
        footer={
          <Button type="primary" onClick={submit} disabled={ui.writing || !!ui.pending}>
            提交审核
          </Button>
        }
      >
        <Form form={submitForm} layout="vertical" onValuesChange={changed}>
          <Form.Item name="reviewer" label="收费审核人" rules={required}>
            <StaffPicker company={company} capability="catalog_review" />
          </Form.Item>
          {body.category === 'TCM' && (
            <Form.Item name="clinical_reviewer" label="独立中医专业审核人" rules={required}>
              <StaffPicker company={company} capability="catalog_clinical" />
            </Form.Item>
          )}
        </Form>
        {mappingFacts}
      </ClinicalDrawer>
      <ClinicalDrawer
        title={mode === 'clinical-review' ? '中医实际量专业审核' : '映射审核与定时生效'}
        open={['review', 'clinical-review'].includes(mode)}
        onClose={close}
        form={reviewForm}
        footer={
          <>
            <Button danger onClick={review} disabled={!reviewReady || reviewDecision !== 'return'}>
              {returnText}
            </Button>
            <Button type="primary" onClick={review} disabled={!approveReady}>
              {approveText}
            </Button>
          </>
        }
      >
        {mappingFacts}
        <Alert showIcon type="info" title="专业意见与收费审核分别留存，发布后按指定时点生效" />
        <Form form={reviewForm} layout="vertical" onValuesChange={changed}>
          <ReviewFields
            form={reviewForm}
            approveLabel={mode === 'clinical-review' ? '同意实际量和单位依据' : '同意按范围发布'}
          />
        </Form>
      </ClinicalDrawer>
      <ClinicalDrawer
        title="HIS目录增量预览与确认"
        open={mode === 'import'}
        onClose={close}
        form={reviewForm}
        footer={
          <Button
            type="primary"
            disabled={ui.writing || !!ui.pending || record?.status !== 'Prepared' || !reviewConfirmed}
            onClick={async () => {
              const values = await reviewForm.validateFields();
              if (
                await act('catalog.import_confirm', {
                  name: record?.name,
                  expected_modified: String(record?.modified || ''),
                  ...values,
                })
              )
                close();
            }}
          >
            确认导入目录
          </Button>
        }
      >
        <Facts
          items={[
            { label: '来源系统', value: body.source?.source_system },
            { label: '来源版本', value: body.source?.version },
            { label: '来源回执', value: body.source?.source_receipt },
            {
              label: '待导入 / 异常 / 去重',
              value: `${body.counts?.Ready || 0} / ${body.counts?.Failed || 0} / ${body.counts?.Duplicate || 0}`,
            },
          ]}
        />
        <CompactTable
          rows={syncRows}
          rowKey="index"
          columns={[
            { title: '来源编码', render: (_: any, r: Row) => r.row?.code || r.code },
            { title: '变更', dataIndex: 'change' },
            { title: '收费名称', render: (_: any, r: Row) => r.row?.label || '待核实' },
            {
              title: '单位 / 单价',
              render: (_: any, r: Row) => (r.row ? `${r.row.uom} / ${money(r.row.rate)}` : '—'),
            },
            { title: '异常', dataIndex: 'reason' },
          ]}
        />
        <Form form={reviewForm} onValuesChange={changed}>
          <Form.Item
            name="confirmed"
            valuePropName="checked"
            rules={[
              {
                validator: (_, v) =>
                  v ? Promise.resolve() : Promise.reject(new Error('请核对增量及异常影响')),
              },
            ]}
          >
            <Checkbox>已核对新增、修改、停用及异常行；仅导入有效行，历史费用不重算</Checkbox>
          </Form.Item>
        </Form>
        <MappingImpacts rows={body.impacts} />
      </ClinicalDrawer>
      <ClinicalDrawer title="本次目录同步回执" open={mode === 'sync-log'} onClose={close}>
        <Alert
          type="info"
          showIcon
          title="本次同步的来源与异常证据"
          description="完整接口运维日志仍按接口岗位权限管理。本页仅显示当前目录批次已授权的回执与留痕。"
        />
        <Facts
          items={[
            { label: '来源系统', value: body.source?.source_system },
            { label: '来源版本', value: body.source?.version },
            { label: '原始回执标识', value: body.source?.source_receipt },
            { label: '接收时间', value: body.source?.received_at },
            {
              label: '成功 / 异常 / 去重',
              value: `${body.counts?.Completed || 0} / ${body.counts?.Failed || 0} / ${body.counts?.Duplicate || 0}`,
            },
            { label: '当前处理状态', value: record?.status },
          ]}
        />
        <CompactTable
          rows={syncRows}
          rowKey="index"
          columns={[
            { title: '行号', dataIndex: 'index' },
            { title: 'HIS编码', render: (_: any, r: Row) => r.row?.code || r.code },
            { title: '变更', dataIndex: 'change' },
            { title: '处理结果', dataIndex: 'status', render: (v: string) => <State value={v} /> },
            { title: '异常原因', dataIndex: 'reason' },
          ]}
        />
        <Card size="small" title="本次同步操作留痕">
          <AuditTrail rows={detail.data?.events || []} />
        </Card>
      </ClinicalDrawer>
      <ClinicalDrawer title="映射版本与历史引用" open={mode === 'history'} onClose={close}>
        <Alert type="info" showIcon title="历史映射只读，已入账费用继续引用原版本" />
        <CompactTable
          rows={detail.data?.versions || []}
          columns={[
            { title: '版本', dataIndex: 'revision' },
            { title: '来源目录', render: (_: any, r: Row) => r.content?.catalog_version },
            {
              title: '计量关系',
              render: (_: any, r: Row) =>
                `${r.content?.units_per_charge || '待核对'} ${r.content?.source_unit || ''} → 1 ${r.content?.billing_unit || '待核对'}`,
            },
            { title: '生效时间', render: (_: any, r: Row) => r.content?.valid_from },
            { title: '结束时间', render: (_: any, r: Row) => r.content?.valid_to || '持续有效至下一版本' },
            { title: '适用科室', dataIndex: 'department', render: (v: string) => v || '全机构' },
            { title: '收费审核人', dataIndex: 'reviewer_name' },
            {
              title: '专业审核人',
              render: (_: any, r: Row) => r.content?.clinical_review?.actor_name || '—',
            },
            {
              title: '状态',
              dataIndex: 'status',
              render: (v: string, r: Row) => <State value={r.effective_status || v} />,
            },
          ]}
        />
        <Card size="small" title="本版本费用引用与执行量来源">
          <Typography.Paragraph type="secondary">
            按真实费用逐条回看原治疗执行记录；尚未使用的版本不产生执行量来源。
          </Typography.Paragraph>
          {detail.data?.references?.limited ? (
            <Alert type="warning" title={detail.data.references.notice} />
          ) : (
            <CompactTable
              rows={detail.data?.references?.rows || []}
              columns={[
                { title: '原费用', dataIndex: 'name' },
                { title: '患者', dataIndex: 'patient_name' },
                {
                  title: '实际量来源',
                  render: (_: any, r: Row) => (
                    <Button type="link" disabled={!r.task} onClick={() => setSourceReference(r)}>
                      查看原执行
                    </Button>
                  ),
                },
                {
                  title: '状态',
                  dataIndex: 'status',
                  render: (v: string, r: Row) => <State value={r.effective_status || v} />,
                },
              ]}
            />
          )}
        </Card>
        {!detail.data?.versions?.length && <Empty description="暂无可读取版本" />}
      </ClinicalDrawer>
      <SourceEvidence
        open={!!sourceReference}
        onClose={() => setSourceReference(undefined)}
        fee={sourceReference?.name}
        task={sourceReference?.task}
      />
    </div>
  );
}
export default Catalog;

import {
  Alert,
  Card,
  Checkbox,
  DatePicker,
  Descriptions,
  Form,
  Input,
  Pagination,
  Select,
  Space,
  Steps,
  Tabs,
  Typography,
} from 'antd';
import dayjs from 'dayjs';
import { useEffect, useState } from 'react';
import type { Row } from '../services/types';
import {
  Assignments,
  SafeButton as Button,
  ClinicalDrawer,
  ClinicianPicker,
  CompactTable,
  call,
  Evidence,
  Loading,
  legacy,
  RequiredConfirm,
  Status,
  serializeAssignments,
  stamp,
  text,
  useClinical,
  useRemote,
} from './shared';

export function Screening() {
  const c = useClinical();
  const [company, setCompany] = useState('');
  const [department, setDepartment] = useState('');
  const [kind, setKind] = useState('inpatient');
  const [page, setPage] = useState(1);
  const [dimension, setDimension] = useState('risk');
  const [axis, setAxis] = useState('');
  const [tab, setTab] = useState('board');
  const [dates, setDates] = useState<string[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [pane, setPane] = useState<string | undefined>(() =>
    new URLSearchParams(window.location.search).get('case') ? 'evidence' : undefined,
  );
  const [row, setRow] = useState<Row | undefined>(() => {
    const q = new URLSearchParams(window.location.search);
    return q.get('case') ? { name: q.get('case'), kind: q.get('kind') || 'inpatient' } : undefined;
  });
  const [form] = Form.useForm();
  const [preview, setPreview] = useState<Row>();
  const [payload, setPayload] = useState<Row>();
  const [receipt, setReceipt] = useState<Row>();
  const options = useRemote(() => call('options'), []);
  useEffect(() => {
    if (!company && options.data?.companies.length) setCompany(options.data.companies[0].name);
  }, [options.data, company]);
  const result = useRemote(
    () =>
      company
        ? call('screening_queue', {
            company,
            department,
            kind,
            page,
            dimension,
            [dimension]: axis,
            starts_on: dates[0] || '',
            ends_on: dates[1] || '',
          })
        : Promise.resolve(undefined),
    [company, department, kind, page, dates, dimension, axis],
  );
  const reports = useRemote(
    () => (tab === 'reports' ? call('export_jobs') : Promise.resolve(undefined)),
    [tab, receipt?.operation],
  );
  const evidence = useRemote(
    () =>
      row && ['evidence', 'defer'].includes(pane || '')
        ? call('screening_evidence', { kind: row.kind, name: row.name })
        : Promise.resolve(undefined),
    [row?.name, row?.kind, pane],
  );
  const chosen = result.data?.rows.filter((r: Row) => selected.includes(r.name)) || [];
  const assignment = useRemote(
    () =>
      pane === 'assign' && chosen.length
        ? call('assignment_options', { patient: chosen[0].patient })
        : Promise.resolve(undefined),
    [pane, selected.join(',')],
  );
  const open = (next: string, record?: Row) => {
    form.resetFields();
    setPreview(undefined);
    setPayload(undefined);
    setRow(record);
    setPane(next);
    if (next === 'assign') form.setFieldsValue({ stage: 'Initial', assignments: [{}] });
    if (next === 'export')
      form.setFieldsValue({
        fields: ['patient', 'risk', 'rule_version', 'status'],
        mask: 'code_only',
        starts_on: dates[0] ? dayjs(dates[0]) : dayjs(options.data?.date),
        ends_on: dates[1] ? dayjs(dates[1]) : dayjs(options.data?.date),
      });
  };
  const close = () => {
    setPane(undefined);
    c.setDirty(false);
    form.resetFields();
  };
  const submit = async () => {
    const values = await form.validateFields();
    let response: Row;
    if (pane === 'evidence' && row)
      response = await c.perform('screen_confirm', {
        kind: row.kind,
        name: row.name,
        expected_modified: evidence.data?.case.modified,
        source_digest: evidence.data?.current.source_digest,
        reason: values.reason,
      });
    else if (pane === 'defer' && row)
      response = await c.perform('screen_defer', {
        kind: row.kind,
        name: row.name,
        expected_modified: evidence.data?.case.modified,
        source_digest: evidence.data?.current.source_digest,
        reason: values.reason,
        condition: values.condition,
        reason_category: values.reason_category,
        responsible: values.responsible,
        review_due: values.review_due.format('YYYY-MM-DD'),
      });
    else if (pane === 'assign') {
      if (!preview) {
        const next = {
          responsible_team: values.responsible_team,
          items: chosen.map((r: Row) => ({ kind: r.kind, name: r.name })),
          assignments: serializeAssignments(values.assignments || []),
          stage: values.stage,
          due_date: values.due_date.format('YYYY-MM-DD'),
          remarks: values.remarks || '',
        };
        const data = await call('screening_assign_preview', next);
        setPayload(next);
        setPreview(data);
        return;
      }
      response = await c.perform('screen_assign', { ...payload, token: preview.token });
      setSelected([]);
    } else if (pane === 'export') {
      response = await c.perform('screen_export', {
        company,
        department,
        kind,
        starts_on: values.starts_on.format('YYYY-MM-DD'),
        ends_on: values.ends_on.format('YYYY-MM-DD'),
        fields: values.fields,
        mask: values.mask,
        purpose: values.purpose,
        [dimension]: axis,
      });
    } else return;
    c.setDirty(false);
    setReceipt(response);
    setPane(undefined);
    result.reload();
  };
  const record = async (source: Row, rule: Row) => {
    const response = await c.perform('screen_record', {
      kind,
      source: source.admission || source.encounter,
      rule: rule.rule || rule.name,
    });
    setReceipt(response);
    result.reload();
    setTab('cases');
  };
  const caseColumns = [
    {
      title: '患者',
      render: (_: any, r: Row) => (
        <>
          <Typography.Text strong>{r.patient_name}</Typography.Text>
          <div className="patient-subtext">{r.patient}</div>
        </>
      ),
    },
    { title: '来源科室', dataIndex: 'department' },
    { title: '就诊号', render: (_: any, r: Row) => r.encounter_key?.slice(3) },
    { title: '风险维度', render: (_: any, r: Row) => text(r.risk) },
    { title: '处理状态', render: (_: any, r: Row) => <Status value={r.status} /> },
    {
      title: '操作',
      render: (_: any, r: Row) => (
        <Space>
          <Button type="link" onClick={() => open('evidence', r)}>
            核实证据
          </Button>
          <Button type="link" disabled={!r.can_review} onClick={() => open('defer', r)}>
            暂缓
          </Button>
        </Space>
      ),
    },
  ];
  const v = evidence.data;
  return (
    <div data-testid="patient-screening">
      <div className="patient-searchbar">
        <Select
          aria-label="筛查机构"
          placeholder="选择院区 / 机构"
          value={company || undefined}
          options={options.data?.companies.map((r: Row) => ({ value: r.name, label: r.name }))}
          onChange={(value) => {
            setCompany(value);
            setPage(1);
            setSelected([]);
          }}
        />
        <Select
          allowClear
          aria-label="筛查科室"
          placeholder="全部授权科室"
          value={department || undefined}
          options={options.data?.departments.map((r: Row) => ({
            value: r.name,
            label: r.department || r.name,
          }))}
          onChange={(value) => {
            setDepartment(value || '');
            setPage(1);
            setSelected([]);
          }}
        />
        <Select
          aria-label="筛查就诊类型"
          value={kind}
          options={[
            { value: 'inpatient', label: '住院筛查' },
            { value: 'outpatient', label: '门诊筛查' },
          ]}
          onChange={(value) => {
            setKind(value);
            setPage(1);
            setSelected([]);
          }}
        />
        <DatePicker.RangePicker
          aria-label="筛查日期范围"
          onChange={(values) => {
            setDates(values ? values.map((v) => v?.format('YYYY-MM-DD') || '') : []);
            setPage(1);
          }}
        />
        <Button type="primary" onClick={result.reload}>
          查询
        </Button>
        <Button disabled={!company} onClick={() => open('export')}>
          筛查结果导出
        </Button>
      </div>
      <Loading busy={result.busy || options.busy} error={result.error || options.error} retry={result.reload}>
        <Space wrap className="patient-section-gap">
          <Select
            aria-label="分布维度"
            value={dimension}
            options={[
              { value: 'risk', label: '风险分布' },
              { value: 'region', label: '身体部位' },
              { value: 'disease_group', label: '病种组' },
            ]}
            onChange={(v) => {
              setDimension(v);
              setAxis('');
              setPage(1);
              setSelected([]);
            }}
          />
          <Input
            aria-label="维度筛选"
            placeholder="输入具体风险 / 部位 / 病种"
            value={axis}
            onChange={(e) => {
              setAxis(e.target.value);
              setPage(1);
              setSelected([]);
            }}
          />
          <Button onClick={() => c.go(legacy('rehab-screening'))}>筛查规则与版本管理</Button>
        </Space>
        <div className="patient-stats-grid">
          {(result.data?.dimensions || []).slice(0, 2).map((r: Row) => (
            <Card key={r.label}>
              <span>{text(r.label)}</span>
              <strong>{r.count} 人</strong>
              <small>当前完整筛选范围，患者去重</small>
            </Card>
          ))}
          <Card>
            <span>待人工核实</span>
            <strong>{result.data?.pending ?? '待查询'}</strong>
            <small>按线索处理，不作为诊断</small>
          </Card>
          <Card>
            <span>台账明细</span>
            <strong>{result.data?.total ?? '待查询'} 条</strong>
            <small>当前完整筛选范围</small>
          </Card>
        </div>
        <Tabs
          activeKey={tab}
          onChange={setTab}
          items={[
            { key: 'board', label: '风险分布看板' },
            { key: 'cases', label: '高风险患者清单' },
            { key: 'radar', label: '来源患者与触发线索' },
            { key: 'reports', label: '筛查报表中心' },
          ]}
        />
        <Alert showIcon type="info" title={result.data?.notice || '请选择当前授权机构后读取真实筛查记录。'} />
        {tab === 'reports' ? (
          <Card title="本人筛查报表与受控下载" className="patient-section-gap">
            <Loading busy={reports.busy} error={reports.error}>
              <Alert showIcon title={reports.data?.notice} />
              <CompactTable
                rows={reports.data?.rows}
                columns={[
                  { title: '报表', dataIndex: 'title' },
                  {
                    title: '授权机构 / 科室',
                    render: (_: any, r: Row) => `${r.company} · ${r.department || '当前授权科室'}`,
                  },
                  { title: '生成时间', render: (_: any, r: Row) => stamp(r.created_at) },
                  { title: '导出用途', dataIndex: 'purpose' },
                  { title: '线索数', dataIndex: 'count' },
                  {
                    title: '下载',
                    render: (_: any, r: Row) => <Button href={r.download_url}>重新核验并下载</Button>,
                  },
                ]}
              />
            </Loading>
          </Card>
        ) : tab !== 'radar' ? (
          <div
            className={tab === 'board' ? 'patient-risk-layout patient-section-gap' : 'patient-section-gap'}
          >
            <Card
              title="待核实筛查提示"
              extra={
                <Button type="link" onClick={() => setTab('cases')}>
                  高风险清单
                </Button>
              }
            >
              <CompactTable
                rows={result.data?.rows}
                columns={caseColumns}
                rowSelection={
                  tab === 'cases'
                    ? { selectedRowKeys: selected, onChange: (keys: string[]) => setSelected(keys) }
                    : undefined
                }
              />
              <div className="patient-table-footer">
                <Pagination
                  simple
                  current={page}
                  total={result.data?.total || 0}
                  pageSize={20}
                  onChange={(value) => {
                    setPage(value);
                    setSelected([]);
                  }}
                />
                <Button
                  type="primary"
                  disabled={!selected.length || !options.data?.can_assign || c.writing || !!c.pending}
                  onClick={() => open('assign')}
                >
                  批量转评估（{selected.length}）
                </Button>
              </div>
            </Card>
            {tab === 'board' && (
              <Card title="分布与处理顺序">
                <CompactTable
                  rows={result.data?.dimensions.map((r: Row) => ({ ...r, name: r.label }))}
                  columns={[
                    { title: '维度', dataIndex: 'label' },
                    { title: '患者人数', dataIndex: 'count' },
                  ]}
                />
                <Steps
                  orientation="vertical"
                  current={1}
                  items={[
                    { title: '来源数据触发线索', description: '保留原始输入与规则版本' },
                    { title: '专业人员核实', description: '检查临床资料和排除条件' },
                    { title: '转评估或暂缓', description: '明确实际责任人和复核期限' },
                  ]}
                />
                <Typography.Paragraph type="secondary" className="patient-section-gap">
                  数据时间 {stamp(result.data?.as_of)}
                </Typography.Paragraph>
              </Card>
            )}
          </div>
        ) : (
          <Card title="当前授权来源患者" className="patient-section-gap">
            <Alert
              type="info"
              title={result.data?.radar?.scope || '当前页来源线索，未匹配不代表没有康复风险。'}
            />
            <CompactTable
              rows={result.data?.radar?.rows?.map((r: Row) => ({ ...r, name: r.admission || r.encounter }))}
              columns={[
                {
                  title: '患者',
                  render: (_: any, r: Row) => (
                    <>
                      {r.patient_name}
                      <div className="patient-subtext">{r.patient}</div>
                    </>
                  ),
                },
                { title: '来源就诊', dataIndex: 'name' },
                { title: '科室', dataIndex: 'department' },
                { title: '线索', render: (_: any, r: Row) => <Status value={r.state} /> },
                {
                  title: '规则 / 操作',
                  render: (_: any, r: Row) => (
                    <>
                      {r.matches?.map((rule: Row, i: number) => (
                        <div key={rule.rule || i}>
                          {rule.title} · V{rule.version}{' '}
                          <Button
                            size="small"
                            type="link"
                            disabled={rule.state !== 'Matched' || c.writing || !!c.pending}
                            onClick={() => record(r, rule)}
                          >
                            登记线索
                          </Button>
                        </div>
                      ))}
                    </>
                  ),
                },
              ]}
            />
          </Card>
        )}
        {receipt && (
          <Card title="本次介入处理结果与追踪" className="patient-section-gap">
            <Alert type="success" showIcon title={receipt.message} />
            {receipt.rows && (
              <CompactTable
                rows={receipt.rows}
                columns={[
                  { title: '原线索', dataIndex: 'name' },
                  {
                    title: '实际结果',
                    render: (_: any, r: Row) =>
                      r.success ? (
                        `新建 ${r.created.length} 项 / 引用 ${r.reused.length} 项`
                      ) : (
                        <Typography.Text type="danger">{r.reason}</Typography.Text>
                      ),
                  },
                  {
                    title: '评估任务',
                    render: (_: any, r: Row) =>
                      r.tasks?.map((t: Row) => (
                        <Button
                          key={t.name}
                          type="link"
                          onClick={() => c.go(legacy('rehab-assessments', { task: t.name }))}
                        >
                          {t.name}
                        </Button>
                      )),
                  },
                ]}
              />
            )}
            {receipt.download_url && (
              <Button className="patient-section-gap" href={receipt.download_url}>
                受控下载台账（{receipt.count} 条）
              </Button>
            )}
          </Card>
        )}
      </Loading>
      <ClinicalDrawer
        open={!!pane}
        title={
          pane === 'evidence'
            ? '触发证据与规则来源'
            : pane === 'defer'
              ? '暂不介入与重新筛查条件'
              : pane === 'assign'
                ? '批量转评估与重复任务核验'
                : '筛查台账授权导出'
        }
        form={form}
        onClose={close}
        footer={
          <Button
            type="primary"
            loading={c.writing}
            disabled={!!c.pending || (pane === 'evidence' && !v?.can_review)}
            onClick={submit}
          >
            {pane === 'assign'
              ? preview
                ? '确认逐人派工'
                : '逐人提交检查'
              : pane === 'defer'
                ? '保存暂缓及复核条件'
                : pane === 'export'
                  ? '生成导出任务'
                  : '保存专业核实'}
          </Button>
        }
      >
        <Form
          form={form}
          layout="vertical"
          onValuesChange={(changed) => {
            c.setDirty(true);
            if (pane === 'assign' && !('confirmed' in changed)) setPreview(undefined);
          }}
        >
          {['evidence', 'defer'].includes(pane || '') && (
            <Loading busy={evidence.busy} error={evidence.error}>
              <Descriptions
                bordered
                column={2}
                items={[
                  { key: 'patient', label: '患者', children: row?.patient_name },
                  { key: 'visit', label: '就诊号', children: row?.encounter_key?.slice(3) },
                  { key: 'rule', label: '筛查规则', children: v?.rule.title },
                  { key: 'version', label: '规则版本', children: v?.rule.version },
                ]}
              />
              {pane === 'evidence' ? (
                <>
                  <Alert
                    className="patient-section-gap"
                    showIcon
                    type={v?.review_stale ? 'warning' : 'info'}
                    title={
                      v?.review_stale
                        ? '临床来源已变化，须重新专业核实。'
                        : '请核对原始输入、数据时间和排除条件，确认人须具备临床审核岗位。'
                    }
                  />
                  <Card size="small" title="当前临床输入" className="patient-section-gap">
                    <Evidence value={v?.current.source} />
                  </Card>
                  <Card size="small" title="规则判定与待补齐项" className="patient-section-gap">
                    <Evidence value={v?.current.match} />
                  </Card>
                  <Card size="small" title="原版本证据与协作过程" className="patient-section-gap">
                    <Tabs
                      items={[
                        {
                          key: 'snapshots',
                          label: '已冻结原始输入',
                          children: <Evidence value={{ snapshots: v?.snapshots }} />,
                        },
                        {
                          key: 'events',
                          label: '核实与分派历史',
                          children: <Evidence value={{ events: v?.history }} />,
                        },
                      ]}
                    />
                  </Card>
                  <Form.Item
                    name="reason"
                    label="实际核实意见"
                    className="patient-section-gap"
                    rules={[{ required: true }]}
                  >
                    <Input.TextArea rows={4} maxLength={2000} />
                  </Form.Item>
                  <RequiredConfirm label="已核对来源、规则版本和排除条件，当前结论只用于筛查分派" />
                  {v?.deferred && (
                    <Alert
                      title="本条有暂缓复核记录"
                      description={`${v.deferred.condition} · ${v.deferred.review_due}`}
                    />
                  )}
                </>
              ) : (
                <>
                  <Form.Item
                    name="reason"
                    label="暂缓介入原因"
                    className="patient-section-gap"
                    rules={[{ required: true }]}
                  >
                    <Input.TextArea rows={3} maxLength={2000} />
                  </Form.Item>
                  <Form.Item name="reason_category" label="暂缓原因类别" rules={[{ required: true }]}>
                    <Select
                      options={['临床条件待稳定', '临床资料待补齐', '患者暂缓参与', '其他'].map((value) => ({
                        value,
                        label: value,
                      }))}
                    />
                  </Form.Item>
                  <Form.Item name="condition" label="重新筛查条件" rules={[{ required: true }]}>
                    <Input.TextArea rows={3} maxLength={2000} />
                  </Form.Item>
                  <div className="patient-form-grid">
                    <Form.Item name="review_due" label="复核日期" rules={[{ required: true }]}>
                      <DatePicker />
                    </Form.Item>
                    <Form.Item name="responsible" label="复核责任人" rules={[{ required: true }]}>
                      <ClinicianPicker
                        patient={v?.case.patient || row?.patient || ''}
                        encounter={
                          v?.case.inpatient_record
                            ? `ip:${v.case.inpatient_record}`
                            : v?.case.patient_encounter
                              ? `pe:${v.case.patient_encounter}`
                              : row?.encounter_key || ''
                        }
                      />
                    </Form.Item>
                  </div>
                  <RequiredConfirm />
                  <Alert showIcon title="暂缓原因、复核日期、责任人与原规则版本共同留痕，不删除筛查事实。" />
                </>
              )}
            </Loading>
          )}
          {pane === 'assign' && (
            <Loading busy={assignment.busy} error={assignment.error}>
              {!preview ? (
                <>
                  <Alert
                    showIcon
                    title={`本批次选择 ${chosen.length} 条已授权线索；每位患者都会独立核验就诊、量表、执行人及重复任务。`}
                  />
                  <div className="patient-form-grid patient-section-gap">
                    <Form.Item name="stage" label="评估阶段" rules={[{ required: true }]}>
                      <Select
                        options={['Initial', 'Interim', 'Final'].map((value) => ({
                          value,
                          label: text(value),
                        }))}
                      />
                    </Form.Item>
                    <Form.Item name="due_date" label="预计完成日期" rules={[{ required: true }]}>
                      <DatePicker />
                    </Form.Item>
                  </div>
                  <Form.Item name="responsible_team" label="责任团队" rules={[{ required: true }]}>
                    <Select
                      options={options.data?.teams
                        .filter((t: Row) => t.company === company)
                        .map((t: Row) => ({ value: t.name, label: t.team_name }))}
                    />
                  </Form.Item>
                  <Form.Item name="assignments" label="量表与实际执行人" rules={[{ required: true }]}>
                    <Assignments options={assignment.data || {}} />
                  </Form.Item>
                  <Form.Item name="remarks" label="分派说明">
                    <Input.TextArea rows={3} maxLength={2000} />
                  </Form.Item>
                </>
              ) : (
                <>
                  <CompactTable
                    rows={preview.rows}
                    columns={[
                      { title: '患者', dataIndex: 'patient_name' },
                      { title: '就诊及授权', render: (_: any, r: Row) => (r.valid ? '已核验' : r.reason) },
                      {
                        title: '本次处理',
                        render: (_: any, r: Row) =>
                          r.valid
                            ? r.duplicate_of
                              ? '与本批同一就诊共用评估，不重复创建'
                              : `新建 ${r.new_count} 项 / 引用 ${r.existing.length} 项`
                            : '不会创建任务',
                      },
                    ]}
                  />
                  <Alert className="patient-section-gap" title={preview.notice} />
                  <RequiredConfirm label="已逐人核对量表、责任人及重复任务，按本次检查结果派工" />
                  <Button onClick={() => setPreview(undefined)}>返回调整</Button>
                </>
              )}
            </Loading>
          )}
          {pane === 'export' && (
            <>
              <Alert
                type="info"
                showIcon
                description={`${company} · ${department || '当前授权科室'} · ${text(dimension)}：${axis || '全部'} · 每条筛查线索一行`}
                title="导出与患者读取分别授权，下载时再次核验本次来源范围；姓名和联系方式不会默认导出。"
              />
              <div className="patient-form-grid patient-section-gap">
                <Form.Item name="starts_on" label="统计起始日期" rules={[{ required: true }]}>
                  <DatePicker />
                </Form.Item>
                <Form.Item name="ends_on" label="统计结束日期" rules={[{ required: true }]}>
                  <DatePicker />
                </Form.Item>
                <Form.Item name="mask" label="脱敏方式" rules={[{ required: true }]}>
                  <Select
                    options={[
                      { value: 'code_only', label: '仅患者编码，不导出姓名' },
                      { value: 'full', label: '按授权字段导出姓名' },
                    ]}
                  />
                </Form.Item>
              </div>
              <Form.Item name="fields" label="导出字段" rules={[{ required: true }]}>
                <Checkbox.Group
                  options={[
                    { value: 'patient', label: '患者编码' },
                    { value: 'patient_name', label: '患者姓名（需独立授权）' },
                    { value: 'risk', label: '风险维度' },
                    { value: 'rule_version', label: '规则版本' },
                    { value: 'status', label: '处理状态' },
                    { value: 'department', label: '来源科室' },
                  ]}
                />
              </Form.Item>
              <Form.Item name="purpose" label="导出用途" rules={[{ required: true }]}>
                <Input.TextArea rows={3} maxLength={2000} />
              </Form.Item>
              <RequiredConfirm label="已核对字段、脱敏方式和实际用途，在授权范围内生成台账" />
            </>
          )}
        </Form>
      </ClinicalDrawer>
    </div>
  );
}

import { useLocation } from '@umijs/max';
import {
  Alert,
  Card,
  Checkbox,
  Descriptions,
  Empty,
  Form,
  Input,
  InputNumber,
  Select,
  Space,
  Tabs,
  Timeline,
  Typography,
} from 'antd';
import { useEffect, useState } from 'react';
import { ClinicalDrawer, Loading } from '../patient/shared';
import type { Row } from '../services/types';
import {
  Button,
  C,
  type ClinicalContext,
  ClinicalDate,
  CompactTable,
  Notice,
  PaginationBar,
  QueryBar,
  RecordIdentity,
  required,
  StaffPicker,
  State,
  stamp,
  TextAreaField,
  t,
  useClinical,
  useRemote,
} from './shared';

export function Reports(ctx: ClinicalContext & { options?: Row }) {
  const c = useClinical();
  const location = useLocation();
  const q = new URLSearchParams(location.search);
  const selected = q.get('record') || q.get('task') || '';
  const [view, setView] = useState('reports');
  const [search, setSearch] = useState('');
  const [stage, setStage] = useState('');
  const [filters, setFilters] = useState<Row>({});
  const [page, setPage] = useState(1);
  const [chosen, setChosen] = useState<Row[]>([]);
  const [pane, setPane] = useState('');
  const [form] = Form.useForm();
  const correctScores = Form.useWatch('correct_scores', form);
  const [comparison, setComparison] = useState<Row>();
  const [impact, setImpact] = useState<Row>();
  const [output, setOutput] = useState<Row>();
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new selected record resets its modal context.
  useEffect(() => {
    setPane('');
    form.resetFields();
    setImpact(undefined);
    setOutput(undefined);
  }, [selected, form]);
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
          stage,
          ...filters,
        },
        page,
      }),
    [ctx.patient, ctx.encounter, ctx.episode, view, search, stage, filters, page],
  );
  const source = useRemote(
    () => (selected ? C('detail', { menu: '02', name: selected }) : Promise.resolve(undefined)),
    [selected],
  );
  const current = source.data as Row;
  const original = current?.kind === 'ReportChange' ? current.original : current;
  const task = original?.task;
  const open = (id: string) => {
    const query = new URLSearchParams(location.search);
    query.delete('record');
    query.delete('task');
    query.set('record', id);
    c.go(`/03/02?${query}`);
  };
  const back = () => {
    const query = new URLSearchParams(location.search);
    query.delete('record');
    query.delete('task');
    c.go(`/03/02?${query}`);
  };
  const change = async (kind: string) => {
    form.resetFields();
    setImpact(await C('preview', { menu: '02', action: 'impact', data: { name: task.name } }));
    form.setFieldsValue({
      change_type: kind,
      reason: '',
      facts: '',
      occurred_at: '',
      conclusion: task.conclusion || '',
      recommendations: task.recommendations || '',
    });
    setPane('change');
  };
  const compare = async (names: string[]) => {
    setComparison(await C('preview', { menu: '02', action: 'comparison', data: { names } }));
    setPane('comparison');
  };
  const print = async () => {
    form.resetFields();
    form.setFieldsValue({ mask: 'code_only', mode: 'print', format: 'pdf' });
    setOutput(undefined);
    setPane('output');
  };
  return (
    <div data-testid="clinical-reports">
      {selected ? (
        <Loading busy={source.busy} error={source.error}>
          {original && (
            <>
              <RecordIdentity
                record={{
                  patient: task.patient,
                  patient_name: task.patient_name,
                  encounter_key: original.encounter_key,
                  status:
                    current.kind === 'ReportChange'
                      ? current.status
                      : original.workspace_report?.status || '内部已归档',
                }}
              />
              <div className="clinical-section-actions">
                <Button onClick={back}>返回报告检索</Button>
                {current.kind !== 'ReportChange' && (
                  <>
                    <Button onClick={() => change('Revision')}>申请修订</Button>
                    <Button danger onClick={() => change('Void')}>
                      申请作废
                    </Button>
                    <Button onClick={print}>打印与授权导出</Button>
                  </>
                )}
                <Button
                  onClick={() =>
                    c.go(
                      `/03/03?p=${encodeURIComponent(task.patient)}&enc=${encodeURIComponent(original.encounter_key)}`,
                    )
                  }
                >
                  目标与方案
                </Button>
              </div>
              {current.kind === 'ReportChange' && (
                <Card
                  title={`${t(current.content.change_type)}申请 · V${current.revision}`}
                  className="clinical-gap"
                >
                  <Descriptions
                    column={2}
                    items={[
                      { key: 'status', label: '办理状态', children: <State value={current.status} /> },
                      { key: 'author', label: '申请人', children: current.author_name },
                      { key: 'reason', label: '具体原因', children: current.content.reason },
                      { key: 'facts', label: '事实依据', children: current.content.facts },
                      { key: 'time', label: '事实发生时间', children: stamp(current.content.occurred_at) },
                      { key: 'reviewer', label: '复核医师', children: current.reviewer_name },
                    ]}
                  />
                  {current.content.change_type === 'Revision' && (
                    <CompactTable
                      dataSource={[
                        { name: '专业结论', before: task.conclusion, after: current.content.conclusion },
                        {
                          name: '后续建议',
                          before: task.recommendations,
                          after: current.content.recommendations,
                        },
                        {
                          name: '总分',
                          before: task.total_score,
                          after: current.content.proposed_score?.total ?? '不调整原分数',
                        },
                      ]}
                      columns={[
                        { title: '字段', dataIndex: 'name' },
                        { title: '原件 V1', dataIndex: 'before' },
                        { title: '申请版本', dataIndex: 'after' },
                      ]}
                    />
                  )}
                  <Space wrap className="clinical-gap">
                    {['Draft', 'Returned'].includes(current.status) && (
                      <>
                        <Button
                          onClick={() => {
                            form.setFieldsValue(
                              Object.fromEntries(
                                [
                                  'change_type',
                                  'reason',
                                  'facts',
                                  'occurred_at',
                                  'conclusion',
                                  'recommendations',
                                  'reviewer',
                                  'answers',
                                ].map((k) => [k, current.content[k]]),
                              ),
                            );
                            form.setFieldValue('correct_scores', !!current.content.answers);
                            setPane('change');
                          }}
                        >
                          补充原申请
                        </Button>
                        <Button
                          type="primary"
                          onClick={() => {
                            form.resetFields();
                            setPane('submit-change');
                          }}
                        >
                          提交复核
                        </Button>
                      </>
                    )}
                    {current.can_review && (
                      <Button
                        type="primary"
                        onClick={async () => {
                          setImpact(
                            await C('preview', {
                              menu: '02',
                              action: 'impact',
                              data: { name: current.source_name },
                            }),
                          );
                          form.resetFields();
                          setPane('review-change');
                        }}
                      >
                        复核本申请
                      </Button>
                    )}
                    {current.status === 'Pending Signature' && (
                      <Button
                        onClick={() =>
                          c.perform('signature_request', {
                            name: current.name,
                            expected_modified: current.modified,
                          })
                        }
                      >
                        进入本人重新签署
                      </Button>
                    )}
                    <Button
                      onClick={async () => {
                        setImpact(await C('history', { name: current.name }));
                        setPane('history');
                      }}
                    >
                      版本与审核链
                    </Button>
                  </Space>
                </Card>
              )}
              <div className="clinical-columns">
                <section className="clinical-report">
                  <Typography.Text type="secondary">{task.company} · 康复医学科</Typography.Text>
                  <Typography.Title level={3}>康复功能评估报告</Typography.Title>
                  <Descriptions
                    size="small"
                    column={2}
                    items={[
                      { key: 'patient', label: '患者', children: task.patient_name },
                      { key: 'record', label: '报告编号', children: task.name },
                      { key: 'date', label: '实际评估时间', children: stamp(task.assessed_at) },
                      { key: 'stage', label: '评估阶段', children: t(task.stage) },
                    ]}
                  />
                  <Notice
                    warning
                    title={
                      original.validity.status === 'Voided'
                        ? '本原件已作废，仅供历史调阅，原答案与签名保留。'
                        : original.signature.notice
                    }
                  />
                  <CompactTable
                    dataSource={task.responses}
                    rowKey="idx"
                    columns={[
                      { title: '题项', dataIndex: 'parameter' },
                      { title: '本次分值', render: (_: any, r: Row) => (r.answered ? r.score : '未评') },
                      { title: '评分依据', dataIndex: 'description' },
                    ]}
                  />
                  <Typography.Title level={5}>专业结论</Typography.Title>
                  <Typography.Paragraph style={{ whiteSpace: 'pre-wrap' }}>
                    {task.conclusion}
                  </Typography.Paragraph>
                  <Typography.Title level={5}>后续建议</Typography.Title>
                  <Typography.Paragraph style={{ whiteSpace: 'pre-wrap' }}>
                    {task.recommendations}
                  </Typography.Paragraph>
                </section>
                <aside className="clinical-side">
                  <Card title="签署与归档">
                    <Descriptions
                      column={1}
                      items={[
                        { key: 'archive', label: '内部数据', children: '已冻结归档' },
                        {
                          key: 'phase',
                          label: '报告流程',
                          children: <State value={original.workspace_report?.status || '内部已归档'} />,
                        },
                        {
                          key: 'ca',
                          label: 'CA验证',
                          children: original.signature.verified ? '已验证' : '尚未验证',
                        },
                        { key: 'emr', label: '医院正式归档', children: '须核对真实归档回执' },
                        { key: 'rule', label: '原量表规则', children: task.score_algorithm },
                      ]}
                    />
                  </Card>
                  <Card title="修订与作废历史">
                    {original.amendments?.length ? (
                      <Space direction="vertical">
                        {original.amendments.map((r: Row) => (
                          <Button type="link" key={r.name} onClick={() => open(r.name)}>
                            {t(r.content.change_type)} · {t(r.status)} · {stamp(r.creation)}
                          </Button>
                        ))}
                      </Space>
                    ) : (
                      <Empty description="暂无申请" />
                    )}
                  </Card>
                </aside>
              </div>
            </>
          )}
        </Loading>
      ) : (
        <>
          <Tabs
            activeKey={view}
            onChange={(v) => {
              setView(v);
              setPage(1);
            }}
            items={[
              { key: 'reports', label: '评估报告' },
              { key: 'changes', label: '修订与作废申请' },
            ]}
          />
          <QueryBar
            onSearch={(s) => {
              setSearch(s);
              setPage(1);
            }}
          >
            <Select
              aria-label="报告量表"
              allowClear
              placeholder="全部量表"
              options={ctx.options?.assessment_templates?.map((r: Row) => ({
                value: r.name,
                label: r.assessment_name || r.name,
              }))}
              onChange={(v) => {
                setFilters({ ...filters, assessment_template: v });
                setPage(1);
              }}
            />
            <ClinicalDate
              aria-label="报告日期起"
              value={filters.starts_on}
              onChange={(v) => {
                setFilters({ ...filters, starts_on: v });
                setPage(1);
              }}
            />
            <ClinicalDate
              aria-label="报告日期止"
              value={filters.ends_on}
              onChange={(v) => {
                setFilters({ ...filters, ends_on: v });
                setPage(1);
              }}
            />
            <Select
              aria-label="报告评估阶段"
              allowClear
              placeholder="全部评估阶段"
              value={stage || undefined}
              onChange={(v) => {
                setStage(v || '');
                setPage(1);
              }}
              options={['Initial', 'Interim', 'Final'].map((value) => ({ value, label: t(value) }))}
            />
            <Button
              disabled={chosen.length < 2 || view === 'changes'}
              onClick={() => compare(chosen.map((r) => r.name))}
            >
              多周期对比
            </Button>
          </QueryBar>
          <Loading busy={list.busy} error={list.error}>
            <Card title={view === 'changes' ? '独立修订与作废审核' : '评估报告检索'}>
              <CompactTable
                dataSource={list.data?.rows || []}
                rowSelection={
                  view === 'changes'
                    ? undefined
                    : {
                        selectedRowKeys: chosen.map((r) => r.name),
                        onChange: (_: any, rows: Row[]) => setChosen(rows),
                      }
                }
                columns={[
                  { title: '患者', dataIndex: 'patient_name' },
                  { title: '报告 / 申请号', dataIndex: 'name' },
                  { title: '量表 / 名称', render: (_: any, r: Row) => r.assessment_template || r.title },
                  { title: '阶段', dataIndex: 'stage', render: t },
                  {
                    title: '状态',
                    render: (_: any, r: Row) => (
                      <State
                        value={r.report_validity === 'Voided' ? 'Voided' : r.report_status || r.status}
                      />
                    ),
                  },
                  {
                    title: '操作',
                    render: (_: any, r: Row) => (
                      <Button type="link" onClick={() => open(r.name)}>
                        查看{view === 'changes' ? '申请' : '报告'}
                      </Button>
                    ),
                  },
                ]}
              />
              <PaginationBar data={list.data} page={page} onChange={setPage} />
            </Card>
          </Loading>
        </>
      )}
      <ClinicalDrawer
        title={
          pane === 'change'
            ? form.getFieldValue('change_type') === 'Void'
              ? '评估作废申请与原件保留'
              : '已签及内部冻结报告修订申请'
            : pane === 'comparison'
              ? '同量表多周期对比'
              : pane === 'output'
                ? '报告打印与授权导出'
                : pane === 'history'
                  ? '修订版本与审核链'
                  : pane === 'review-change'
                    ? '独立复核与引用影响确认'
                    : '指定复核医师'
        }
        open={!!pane}
        onClose={() => {
          setPane('');
          c.setDirty(false);
        }}
        form={form}
        footer={
          <Space>
            {['change', 'submit-change', 'review-change', 'output'].includes(pane) &&
              !output?.download_url && (
                <Button
                  type="primary"
                  loading={c.writing}
                  onClick={async () => {
                    const data = await form.validateFields();
                    let result: Row;
                    if (pane === 'change') {
                      const editable = Object.fromEntries(
                        [
                          'change_type',
                          'reason',
                          'facts',
                          'occurred_at',
                          'conclusion',
                          'recommendations',
                        ].map((k) => [k, data[k] || '']),
                      );
                      if (data.correct_scores) editable.answers = data.answers;
                      result = await c.perform(
                        current?.kind === 'ReportChange' ? 'report_update_change' : 'report_request_change',
                        {
                          ...(current?.kind === 'ReportChange'
                            ? { name: current.name, expected_modified: current.modified }
                            : {}),
                          source: task.name,
                          content: editable,
                        },
                      );
                      c.setDirty(false);
                      setPane('');
                      open(result.name);
                    } else if (pane === 'submit-change') {
                      result = await c.perform('report_submit_change', {
                        name: current.name,
                        expected_modified: current.modified,
                        reviewer: data.reviewer,
                        note: data.note || '',
                      });
                      c.setDirty(false);
                      setPane('');
                      source.reload();
                    } else if (pane === 'review-change') {
                      result = await c.perform('report_review', {
                        name: current.name,
                        expected_modified: current.modified,
                        decision: data.decision,
                        note: data.note,
                        token: impact?.token,
                      });
                      c.setDirty(false);
                      setPane('');
                      source.reload();
                    } else {
                      const preview = await C('preview', {
                        menu: '02',
                        action: 'output',
                        data: { name: task.name, ...data },
                      });
                      result = await c.perform('report_output', {
                        name: task.name,
                        ...data,
                        token: preview.token,
                      });
                      setOutput(result);
                      c.setDirty(false);
                    }
                  }}
                >
                  {' '}
                  {pane === 'change'
                    ? '保存申请草稿'
                    : pane === 'submit-change'
                      ? '提交独立复核'
                      : pane === 'review-change'
                        ? '确认复核结论'
                        : '生成输出文件'}{' '}
                </Button>
              )}
          </Space>
        }
      >
        <Form form={form} layout="vertical" onValuesChange={() => c.setDirty(true)}>
          {pane === 'change' && (
            <>
              <Notice warning title="修订与作废分别审核；申请不覆盖原答案、原签名、原件或历史执行。" />
              <Form.Item name="change_type" label="申请类型">
                <Select
                  disabled
                  options={['Revision', 'Void'].map((value) => ({ value, label: t(value) }))}
                />
              </Form.Item>
              <Form.Item name="occurred_at" label="事实发生时间" rules={required}>
                <ClinicalDate time />
              </Form.Item>
              <TextAreaField name="reason" label="具体申请原因" />
              <TextAreaField name="facts" label="事实与原始依据" />
              {form.getFieldValue('change_type') === 'Revision' && (
                <>
                  <TextAreaField name="conclusion" label="拟修订的专业结论" />
                  <TextAreaField name="recommendations" label="拟补充的后续建议" required={false} />
                  <Form.Item name="correct_scores" valuePropName="checked">
                    <Checkbox
                      onChange={(e) => {
                        if (e.target.checked && !form.getFieldValue('answers'))
                          form.setFieldValue(
                            'answers',
                            task.responses.map((r: Row) => ({
                              idx: r.idx,
                              state: 'Answered',
                              score: r.score,
                              reason: '',
                            })),
                          );
                      }}
                    >
                      申请逐项评分更正
                    </Checkbox>
                  </Form.Item>
                  {correctScores &&
                    original.definition.parameters.map((p: Row, i: number) => (
                      <Card key={p.idx} size="small" title={`${p.idx}. ${p.parameter}`}>
                        <Form.Item name={['answers', i, 'idx']} hidden>
                          <Input />
                        </Form.Item>
                        <Form.Item name={['answers', i, 'state']} hidden>
                          <Input />
                        </Form.Item>
                        <Form.Item
                          name={['answers', i, 'score']}
                          label="拟更正分值（原件保留）"
                          rules={required}
                        >
                          {p.allowed_scores?.length ? (
                            <Select
                              options={p.allowed_scores.map((o: Row) => ({
                                value: o.score,
                                label: `${o.score} 分 · ${o.label}`,
                              }))}
                            />
                          ) : (
                            <InputNumber precision={0} min={p.minimum_score} max={p.maximum_score} />
                          )}
                        </Form.Item>
                        <Form.Item name={['answers', i, 'reason']} label="逐项更正依据" rules={required}>
                          <Input.TextArea />
                        </Form.Item>
                      </Card>
                    ))}
                  <Notice title="更正须符合原冻结计分规则并独立复核；通过后进入重新签署，原答案和原件持续保留。" />
                </>
              )}
              {impact?.rows && <Impact rows={impact.rows} />}
            </>
          )}
          {pane === 'submit-change' && (
            <>
              <Form.Item name="reviewer" label="实际复核医师" rules={required}>
                <StaffPicker company={task.company} professional />
              </Form.Item>
              <TextAreaField name="note" label="提交说明" required={false} />
            </>
          )}
          {pane === 'review-change' && (
            <>
              <Impact rows={impact?.rows || []} />
              <Form.Item name="decision" label="复核结论" rules={required}>
                <Select
                  options={[
                    {
                      value: 'approve',
                      label:
                        current?.content.change_type === 'Void'
                          ? '批准作废并通知引用处'
                          : '通过修订，进入重新签署',
                    },
                    { value: 'return', label: '退回补充' },
                  ]}
                />
              </Form.Item>
              <TextAreaField name="note" label="复核意见" />
              <Notice
                warning
                title="作废保留原件；修订通过后仍需重新签署，原现行版本在新签署生效前持续保留。"
              />
            </>
          )}
          {pane === 'history' && (
            <Timeline
              items={impact?.versions?.flatMap((v: Row) =>
                v.events.map((e: Row) => ({
                  children: (
                    <>
                      <strong>
                        V{v.revision} · {t(v.status)}
                      </strong>
                      <div>
                        {e.action} · {e.actor_name} · {stamp(e.creation)}
                      </div>
                      <div>{e.note}</div>
                    </>
                  ),
                })),
              )}
            />
          )}
          {pane === 'output' &&
            (output?.download_url ? (
              <>
                <Notice title="受控文件已生成，下载时再次校验原始版本和当前授权。" />
                <Button type="primary" href={output.download_url}>
                  下载本次输出文件
                </Button>
              </>
            ) : (
              <>
                <Form.Item name="mode" label="输出方式" rules={required}>
                  <Select
                    options={[
                      { value: 'print', label: '打印准备' },
                      { value: 'export', label: '授权导出' },
                    ]}
                  />
                </Form.Item>
                <Form.Item name="format" label="文件格式" rules={required}>
                  <Select
                    options={[
                      { value: 'pdf', label: 'PDF 文件' },
                      { value: 'html', label: '打印预览文件' },
                    ]}
                  />
                </Form.Item>
                <Form.Item name="mask" label="身份字段" rules={required}>
                  <Select
                    options={[
                      { value: 'code_only', label: '仅患者编码' },
                      { value: 'full', label: '姓名与患者编码' },
                    ]}
                  />
                </Form.Item>
                <TextAreaField name="purpose" label="具体输出用途" />
                <Notice warning title="未验证签署的报告明确标记；作废原件带历史标记，不作为现行正式报告。" />
              </>
            ))}
        </Form>
        {pane === 'comparison' && comparison && (
          <>
            {comparison.comparable ? (
              <>
                <Trend reports={comparison.reports} />
                <CompactTable
                  dataSource={comparison.reports.map((r: Row) => r.task)}
                  columns={[
                    { title: '报告', dataIndex: 'name' },
                    { title: '阶段', dataIndex: 'stage', render: t },
                    { title: '实际时间', dataIndex: 'assessed_at', render: stamp },
                    { title: '原总分', dataIndex: 'total_score' },
                  ]}
                />
                <Card title="同版本题项差异" className="clinical-gap">
                  <CompactTable
                    dataSource={comparison.reports[0].task.responses.map((r: Row, i: number) => ({
                      name: r.parameter,
                      values: comparison.reports.map((v: Row) => v.task.responses[i]),
                    }))}
                    columns={[
                      { title: '题项', dataIndex: 'name' },
                      ...comparison.reports.map((r: Row, i: number) => ({
                        title: `${t(r.task.stage)} · ${stamp(r.task.assessed_at)}`,
                        render: (_: any, row: Row) =>
                          row.values[i].answered ? row.values[i].score : '无法形成分值',
                      })),
                    ]}
                  />
                </Card>
              </>
            ) : (
              <Alert showIcon type="warning" title="报告版本或范围不一致" description={comparison.notice} />
            )}
            <Notice title={comparison.notice} />
            <Space wrap>
              {comparison.reports.map((r: Row) => (
                <Button
                  key={r.task.name}
                  onClick={() => {
                    setPane('');
                    open(r.task.name);
                  }}
                >
                  阅读原报告 {t(r.task.stage)}
                </Button>
              ))}
            </Space>
          </>
        )}
      </ClinicalDrawer>
    </div>
  );
}
function Impact({ rows }: { rows: Row[] }) {
  return (
    <Card size="small" title="实际引用影响">
      <CompactTable
        dataSource={rows}
        columns={[
          { title: '引用记录', dataIndex: 'title' },
          { title: '类别', dataIndex: 'kind', render: t },
          { title: '状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
        ]}
      />
      <Notice title="通知只建立核对事项，不删除既往治疗、费用或原始签名。" />
    </Card>
  );
}
function Trend({ reports }: { reports: Row[] }) {
  const values = reports.map((r) => Number(r.task.total_score));
  const lo = Math.min(0, ...values);
  const hi = Math.max(lo + 1, ...values);
  const x = (i: number) => 60 + i * (640 / Math.max(1, values.length - 1));
  const y = (v: number) => 190 - ((v - lo) / (hi - lo)) * 150;
  return (
    <Card title="同量表同版本原分值趋势">
      <svg className="clinical-trend" viewBox="0 0 760 235" role="img" aria-label="同版本评估原分值趋势">
        <line x1="55" y1="190" x2="720" y2="190" stroke="#cbd6e1" />
        <polyline
          points={values.map((v, i) => `${x(i)},${y(v)}`).join(' ')}
          fill="none"
          stroke="#1668dc"
          strokeWidth="3"
        />
        {values.map((v, i) => (
          <g key={reports[i]?.task.name}>
            <circle cx={x(i)} cy={y(v)} r="5" fill="#1668dc" />
            <text x={x(i)} y={y(v) - 12} textAnchor="middle" fill="#17324a">
              {v}
            </text>
            <text x={x(i)} y="220" textAnchor="middle" fontSize="12" fill="#657b8e">
              {t(reports[i]?.task.stage)}
            </text>
          </g>
        ))}
      </svg>
      <Typography.Text type="secondary">数值变化不自动解释为诊断或疗效。</Typography.Text>
    </Card>
  );
}

import { Alert, Card, Form, Input, Select, Space, Tabs, Typography } from 'antd';
import { useEffect, useState } from 'react';
import { ClinicalDrawer, Loading } from '../patient/shared';
import type { Row } from '../services/types';
import {
  QCBack,
  QCConfirm,
  QCError,
  QCFacts,
  QCFilter,
  QCHistory,
  QCIdentity,
  QCList,
  QCPage,
  QCPeriod,
  QCSource,
  QCState,
  QCStats,
  qtext,
  ruleTypes,
  useQC,
} from './QualitySupport';
import type { ClinicalContext } from './shared';
import { Button, C, CompactTable, required, SourcePicker, StaffPicker, stamp, useRemote } from './shared';

const categoryState: Record<string, string> = {
  assessment_timeliness: '02',
  order_execution: '03',
  tcm_node: '04',
  document_completeness: '05',
  risk_verification: '06',
};
export function Quality(ctx: ClinicalContext & { options?: Row }) {
  const [kind, setKind] = useState('QCHit');
  const [category, setCategory] = useState('');
  const w = useQC('03', ctx, kind, { rule_type: category });
  const { c, record, content, cap } = w;
  const [pane, setPane] = useState('');
  const [form] = Form.useForm();
  const [error, setError] = useState<string>();
  const [saved, setSaved] = useState<Row>();
  const [targetBatch, setTargetBatch] = useState<Row>();
  const [ruleSearch, setRuleSearch] = useState('');
  const rules = useRemote(
    () =>
      w.company && pane === 'run'
        ? C('queue', {
            menu: '05',
            filters: {
              kind: 'QCRule',
              company: w.company,
              department: ctx.options?.context?.department || undefined,
              status: 'Effective',
              search: ruleSearch,
            },
            page: 1,
          })
        : Promise.resolve(undefined),
    [w.company, ctx.options?.context?.department, ruleSearch, pane],
  );
  const originalHit = useRemote(
    () =>
      record?.kind === 'QCExclusion' && content.hit_name
        ? C('detail', { menu: '03', name: content.hit_name })
        : Promise.resolve(undefined),
    [record?.kind, content.hit_name],
  );
  // biome-ignore lint/correctness/useExhaustiveDependencies: changing the selected object resets its form and preserves isolation.
  useEffect(() => {
    setPane('');
    setError(undefined);
    setSaved(undefined);
    form.resetFields();
  }, [w.selected, form]);
  const open = (mode: string) => {
    setPane(mode);
    setError(undefined);
    setSaved(undefined);
    form.resetFields();
    if (mode === 'exclusion')
      form.setFieldsValue({
        hit: record?.kind === 'QCExclusion' ? content.hit_name : record?.name,
        reason: record?.kind === 'QCExclusion' ? content.reason : '',
        evidence: record?.kind === 'QCExclusion' ? content.evidence : [],
      });
  };
  const act = async (action: string, data: Row, close = true) => {
    try {
      setError(undefined);
      const r = await c.perform(action, data);
      c.setDirty(false);
      setSaved(r);
      await w.refresh();
      if (close) setPane('');
      return r;
    } catch (e) {
      setError((e as Error).message);
      throw e;
    }
  };
  const base = () => ({ name: record?.name, expected_modified: record?.modified });
  const hitContent = record?.kind === 'QCExclusion' ? originalHit.data?.content || {} : content;
  const currentSource =
    record?.kind === 'QCExclusion' ? originalHit.data?.current_source : w.detail.data?.current_source;
  const sourceGap = record?.kind === 'QCExclusion' ? originalHit.data?.source_gap : w.detail.data?.source_gap;
  const selectedCategory = hitContent.rule_type || category;
  const batch = record?.kind === 'QCCheck';
  const hits = w.detail.data?.hits || content.hits || [];
  const filtered = w.list.data?.rows || [];
  const saveExclusion = async () => {
    const v = form.getFieldsValue();
    const r = await act(
      'qc_exclusion_save',
      {
        name: saved?.name || (record?.kind === 'QCExclusion' ? record.name : undefined),
        expected_modified: saved?.modified || (record?.kind === 'QCExclusion' ? record.modified : undefined),
        hit: record?.kind === 'QCExclusion' ? content.hit_name : record?.name,
        reason: v.reason,
        evidence: v.evidence || [],
      },
      false,
    );
    return r;
  };
  return (
    <QCPage
      id={`07-03-${record?.kind === 'QCExclusion' ? '08' : batch ? '07' : record ? categoryState[selectedCategory] || '01' : '01'}`}
      title={
        record?.kind === 'QCExclusion'
          ? '检查误报复核与排除'
          : batch
            ? '运行质控检查与结果预览'
            : record
              ? `${qtext(selectedCategory)}检查详情`
              : '康复质控工作台'
      }
      actions={
        <>
          <Button
            type="primary"
            disabled={
              !w.company || (w.detail.data?.capabilities || w.list.data?.capabilities)?.can_run !== true
            }
            onClick={() => open('run')}
          >
            运行检查
          </Button>
          {record && <Button onClick={() => w.show('')}>返回质控</Button>}
          {record?.kind === 'QCHit' && (
            <>
              <QCSource source={w.detail.data?.current_source || content.source} label="打开原业务" />
              <Button
                disabled={cap.can_run !== true}
                onClick={async () => {
                  const issue = w.detail.data?.issue_names?.[0];
                  if (issue) {
                    c.go(`/07/04?record=${encodeURIComponent(issue)}`);
                    return;
                  }
                  const batchDetail = await C('detail', { menu: '03', name: record.source_name });
                  setTargetBatch(batchDetail.record);
                  open('generate-hit');
                }}
              >
                分派整改
              </Button>
              <Button disabled={cap.can_exclude === false} onClick={() => open('exclusion')}>
                误报复核
              </Button>
            </>
          )}
          {batch && (
            <>
              <Button onClick={() => w.refresh()}>刷新批次状态</Button>
              <Button disabled={cap.can_retry !== true} onClick={() => act('qc_retry', base())}>
                恢复原批次
              </Button>
              <Button
                type="primary"
                disabled={!['Succeeded', 'Partial'].includes(record.status) || cap.can_generate === false}
                onClick={() => open('generate')}
              >
                确认生成问题
              </Button>
            </>
          )}
        </>
      }
    >
      <Alert
        className="qc-gap"
        showIcon
        type="info"
        title="检查快照、规则版本与原始命中持续保留；后续整改和关闭不改变当时的临床事实。"
      />
      <QCError error={error} />
      {!record && (
        <>
          <Tabs
            activeKey={kind}
            onChange={(v) => {
              setKind(v);
              w.setPage(1);
            }}
            items={[
              { key: 'QCHit', label: '当前问题与全部历史' },
              { key: 'QCCheck', label: '检查批次' },
              { key: 'QCExclusion', label: '误报复核' },
            ]}
          />
          <QCFilter
            search={w.search}
            onSearch={(v) => {
              w.setSearch(v);
              w.setPage(1);
            }}
            company={w.company}
            onCompany={w.setCompany}
            options={ctx.options}
            status={w.status}
            onStatus={w.setStatus}
            extra={
              <Select
                aria-label="检查类型"
                allowClear
                placeholder="全部检查类型"
                value={category || undefined}
                options={ruleTypes}
                onChange={(v) => setCategory(v || '')}
                style={{ minWidth: 150 }}
              />
            }
          />
          {w.list.data?.summary && (
            <QCStats
              items={Object.entries(w.list.data.summary)
                .filter(([k]) => ['total', 'open', 'overdue', 'closed'].includes(k))
                .map(([k, v]) => [
                  ({ total: '关联问题', open: '待处理', overdue: '整改逾期', closed: '已关闭' } as Row)[k],
                  v,
                ])}
            />
          )}
          <Loading busy={w.list.busy} error={w.list.error} retry={w.list.reload}>
            <QCList
              rows={filtered}
              selected={w.selected}
              onSelect={(r) => w.show(r.name)}
              page={w.page}
              data={w.list.data}
              onPage={w.setPage}
              columns={[
                { title: '问题 / 批次编号', dataIndex: 'name' },
                {
                  title: '患者与检查内容',
                  render: (_: any, r: Row) => (
                    <>
                      <strong>{r.patient_name || r.title}</strong>
                      <div>{qtext(r.content?.rule_type)}</div>
                    </>
                  ),
                },
                {
                  title: '规则版本 / 取数时点',
                  render: (_: any, r: Row) => (
                    <>
                      {r.content?.rule_code ||
                        r.content?.rule_name ||
                        (r.content?.rules || [])
                          .map((x: Row) => x.definition?.rule_code || x.name)
                          .join('；') ||
                        '—'}
                      <div>{stamp(r.content?.as_of || r.creation)}</div>
                    </>
                  ),
                },
                { title: '整改截止', render: (_: any, r: Row) => stamp(r.content?.due_at) },
                { title: '状态', dataIndex: 'status', render: (v: string) => <QCState value={v} /> },
                {
                  title: '操作',
                  render: (_: any, r: Row) => (
                    <Button type="link" onClick={() => w.show(r.name)}>
                      详情与证据
                    </Button>
                  ),
                },
              ]}
            />
          </Loading>
        </>
      )}
      {w.selected && (
        <Loading busy={w.detail.busy} error={w.detail.error} retry={w.detail.reload}>
          {record && (
            <>
              <QCIdentity record={record} />
              <div className="qc-columns">
                <QCFacts
                  title={batch ? '本次检查范围' : '原命中快照'}
                  items={[
                    [
                      '检查批次',
                      batch ? record.name : originalHit.data?.record?.source_name || record.source_name,
                    ],
                    [
                      '规则版本',
                      batch
                        ? (content.rules || [])
                            .map((r: Row) => `${r.definition?.rule_code || ''} · ${r.name}`)
                            .join('；')
                        : hitContent.rule_name,
                    ],
                    ['原命中时点', stamp(hitContent.check_at || hitContent.as_of || record.creation)],
                    ['原业务截止', stamp(hitContent.facts?.due_at)],
                    ['检查开始', hitContent.starts_on],
                    ['检查结束', hitContent.ends_on],
                    ['命中结论', hitContent.reason || hitContent.message],
                    ['检查状态', <QCState key="status" value={record.status} />],
                  ]}
                />
                <QCFacts
                  title="当前对象与办理条件"
                  items={[
                    [
                      '原业务编号',
                      batch
                        ? `已冻结 ${content.source_refs?.length || 0} 项已检查来源`
                        : hitContent.source_ref?.name || hitContent.source_refs?.[0]?.name,
                    ],
                    ['来源当前状态', batch ? qtext(record.status) : qtext(currentSource?.status)],
                    ['来源当前版本', batch ? stamp(content.completed_at) : currentSource?.modified],
                    ['责任人', record.responsible_name],
                    ['原始命中', batch ? `${hits.length} 项` : hitContent.reason],
                    [
                      '数据缺口',
                      (content.gaps || [])
                        .map((g: any) => (typeof g === 'string' ? g : g.reason || g.message))
                        .join('；') || '—',
                    ],
                  ]}
                />
              </div>
              {sourceGap && <Alert type="warning" showIcon title={sourceGap} className="qc-gap" />}
              {hitContent.facts && (
                <HitFacts
                  facts={hitContent.facts}
                  names={
                    (record?.kind === 'QCExclusion' ? originalHit.data : w.detail.data)?.staff_names || {}
                  }
                />
              )}
              {content.gaps?.length > 0 && (
                <Alert
                  type="warning"
                  showIcon
                  className="qc-gap"
                  title="存在未检查范围或来源不可用，不能视为全部通过"
                  description={content.gaps
                    .map((g: any) => (typeof g === 'string' ? g : g.reason || g.message))
                    .join('；')}
                />
              )}
              {batch && (
                <Card title="本次命中与去重结果" size="small">
                  <CompactTable
                    rows={hits}
                    columns={[
                      {
                        title: '原业务',
                        render: (_: any, r: Row) =>
                          r.content?.source_ref?.name || r.content?.source_refs?.[0]?.name || r.name,
                      },
                      {
                        title: '检查类型',
                        render: (_: any, r: Row) => qtext(r.rule_type || r.content?.rule_type),
                      },
                      { title: '命中依据', render: (_: any, r: Row) => r.reason || r.content?.reason },
                      {
                        title: '问题生成状态',
                        render: (_: any, r: Row) => <QCState value={r.status} />,
                      },
                      {
                        title: '处理',
                        render: (_: any, r: Row) => (
                          <Button type="link" disabled={!r.name} onClick={() => w.show(r.name)}>
                            查看命中
                          </Button>
                        ),
                      },
                    ]}
                  />
                </Card>
              )}
              {batch && content.results?.length > 0 && (
                <Card size="small" title="本次规则预警与真实通知回执" className="qc-gap-top">
                  <CompactTable
                    rows={content.results}
                    rowKey="rule_name"
                    columns={[
                      { title: '规则版本', dataIndex: 'rule_name' },
                      {
                        title: '本次结果',
                        render: (_: any, r: Row) =>
                          r.rate === null ? '无法计算' : `${r.numerator}/${r.denominator} · ${r.rate}%`,
                      },
                      { title: '预警动作', render: (_: any, r: Row) => r.warning?.mode || '—' },
                      {
                        title: '登记状态',
                        render: (_: any, r: Row) =>
                          (
                            ({
                              'Not Evaluated': '数据不完整，未判断',
                              'Not Triggered': '未触发',
                              Registered: '已登记站内通知',
                              'Delivery Failed': '站内登记失败',
                              Deduplicated: '已按原事件去重',
                            }) as Row
                          )[r.warning?.status] || '未取得预警回执',
                      },
                      { title: '通知回执', render: (_: any, r: Row) => r.warning?.delivery?.name || '—' },
                    ]}
                  />
                  <Typography.Paragraph type="secondary">
                    站内登记不等于外部送达。阻断信号不修改临床事实，实际放行仍由源工作站核验。
                  </Typography.Paragraph>
                </Card>
              )}
              {record.kind === 'QCExclusion' && (
                <Card title="误报复核决定" size="small">
                  <Typography.Paragraph>{content.reason}</Typography.Paragraph>
                  <Space>
                    <Button disabled={cap.can_submit !== true} onClick={() => open('exclusion')}>
                      补充核查草稿
                    </Button>
                    <Button
                      disabled={cap.can_review === false || record.status !== 'Pending Review'}
                      onClick={() => open('review')}
                    >
                      本人独立复核
                    </Button>
                    <Button
                      disabled={cap.can_submit === false || !['Draft', 'Returned'].includes(record.status)}
                      onClick={() => open('submit-exclusion')}
                    >
                      提交误报复核
                    </Button>
                  </Space>
                </Card>
              )}
              <QCHistory rows={w.detail.data?.history} />
            </>
          )}
        </Loading>
      )}
      <ClinicalDrawer
        open={!!pane}
        onClose={() => setPane('')}
        title={
          (
            {
              run: '运行质控检查',
              generate: '确认生成整改问题',
              'generate-hit': '确认当前命中并建立整改问题',
              exclusion: '检查误报复核与排除',
              review: '独立误报复核',
              'submit-exclusion': '提交误报复核',
            } as Row
          )[pane] || ''
        }
        form={form}
        draft={
          pane === 'exclusion'
            ? async () => {
                await saveExclusion();
              }
            : undefined
        }
        footer={
          <Space>
            <QCBack onBack={() => setPane('')}>取消</QCBack>
            {pane === 'exclusion' && (
              <Button loading={c.writing} onClick={saveExclusion}>
                保存核查草稿
              </Button>
            )}
            <Button
              type="primary"
              loading={c.writing}
              onClick={async () => {
                const v = await form.validateFields();
                if (pane === 'run') {
                  const r = await act('qc_run', {
                    ...v,
                    company: w.company,
                    patient: ctx.patient || undefined,
                  });
                  if (r.name) w.show(r.name);
                } else if (pane === 'generate') await act('qc_generate_issues', { ...base(), ...v });
                else if (pane === 'generate-hit') {
                  const r = await act('qc_generate_issues', {
                    name: targetBatch?.name,
                    expected_modified: targetBatch?.modified,
                    hit_names: [record?.name],
                    ...v,
                  });
                  if (r.issue_names?.[0]) c.go(`/07/04?record=${encodeURIComponent(r.issue_names[0])}`);
                } else if (pane === 'exclusion') {
                  const r = await saveExclusion();
                  await act('qc_exclusion_submit', {
                    name: r.name,
                    expected_modified: r.modified,
                    reviewer: v.reviewer,
                    confirmed: v.confirmed,
                  });
                } else if (pane === 'submit-exclusion') await act('qc_exclusion_submit', { ...base(), ...v });
                else await act('qc_exclusion_review', { ...base(), ...v });
              }}
            >
              {pane === 'run'
                ? '运行并预览'
                : pane === 'generate' || pane === 'generate-hit'
                  ? '确认生成问题'
                  : pane === 'review'
                    ? '保存复核决定'
                    : '提交复核'}
            </Button>
          </Space>
        }
      >
        <QCIdentity record={record} />
        <QCError error={error} />
        <Form
          form={form}
          layout="vertical"
          onValuesChange={(changed) => {
            c.setDirty(true);
            if ('decision' in changed) form.setFieldsValue({ note: '', confirmed: false });
          }}
        >
          {pane === 'run' && (
            <>
              <QCPeriod />
              <Form.Item name="rule_names" label="已生效检查规则" rules={required}>
                <Select
                  mode="multiple"
                  showSearch
                  filterOption={false}
                  onSearch={setRuleSearch}
                  options={rules.data?.rows?.map((r: Row) => ({
                    value: r.name,
                    label: `${r.title} · V${r.revision}`,
                  }))}
                />
              </Form.Item>
              <Alert showIcon type="info" title="后台检查返回批次编号，预览完成后需另外确认生成问题。" />
            </>
          )}
          {(pane === 'generate' || pane === 'generate-hit') && (
            <>
              <Typography.Paragraph>
                将本批次已确认的命中关联至整改任务。同一对象、规则版本和范围按服务端去重；缺失来源不会生成虚假缺项。
              </Typography.Paragraph>
              <QCConfirm />
            </>
          )}
          {pane === 'exclusion' && (
            <>
              <Loading busy={originalHit.busy} error={originalHit.error} retry={originalHit.reload}>
                <HitEvidenceComparison
                  snapshot={record?.kind === 'QCExclusion' ? originalHit.data?.content || {} : content}
                  current={
                    record?.kind === 'QCExclusion'
                      ? originalHit.data?.current_source
                      : w.detail.data?.current_source
                  }
                  sourceGap={
                    record?.kind === 'QCExclusion' ? originalHit.data?.source_gap : w.detail.data?.source_gap
                  }
                />
              </Loading>
              <Form.Item name="reason" label="核查说明与排除依据" rules={required}>
                <Input.TextArea rows={4} />
              </Form.Item>
              <Form.Item name="evidence" label="原始证据关联" rules={required}>
                <SourcePicker
                  patient={record?.patient || ''}
                  encounter={record?.encounter_key || ''}
                  episode={record?.patient_episode || ''}
                  multiple
                />
              </Form.Item>
              <Form.Item name="reviewer" label="独立复核人" rules={required}>
                <StaffPicker company={record?.company || w.company} professional />
              </Form.Item>
              <QCConfirm label="原命中、现状及证据差异已核对，后续补齐不作为消除原逾期的依据" />
            </>
          )}
          {pane === 'submit-exclusion' && (
            <>
              <Form.Item name="reviewer" label="独立复核人" rules={required}>
                <StaffPicker company={record?.company || w.company} professional />
              </Form.Item>
              <QCConfirm />
            </>
          )}
          {pane === 'review' && (
            <>
              <Loading busy={originalHit.busy} error={originalHit.error} retry={originalHit.reload}>
                <HitEvidenceComparison
                  snapshot={originalHit.data?.content || {}}
                  current={originalHit.data?.current_source}
                  sourceGap={originalHit.data?.source_gap}
                />
              </Loading>
              <Form.Item name="decision" label="复核决定" rules={required}>
                <Select
                  options={[
                    { value: 'approve', label: '证据充分，复核排除' },
                    { value: 'return', label: '证据不足，退回补充' },
                  ]}
                />
              </Form.Item>
              <Form.Item name="note" label="独立复核意见" rules={required}>
                <Input.TextArea rows={4} />
              </Form.Item>
              <QCConfirm />
            </>
          )}
        </Form>
      </ClinicalDrawer>
    </QCPage>
  );
}
function HitFacts({ facts, names }: { facts: Row; names: Row }) {
  const labels: Record<string, string> = {
    due_at: '原业务截止',
    completed_at: '原完成时间',
    status: '原业务状态',
    order: '原医嘱',
    order_status: '医嘱状态',
    signature_verified: '验签事实',
    execution_status: '执行状态',
    classification: '风险与实际执行分类',
    fee_state: '费用状态',
    started: '是否实际开始',
    verification_digest: '核验摘要',
    body_present: '正文是否存在',
    document_status: '文书状态',
    signature_status: '签署状态',
    archive_status: '归档状态',
    outcome_present: '疗效结论是否已填写',
    execution: '执行记录',
    risk_changed: '当前风险是否变化',
    requires_reverification: '是否须重新核验',
    historical_check_valid: '原执行核验是否有效',
    current_risk_disposition: '当前风险处置',
  };
  const scalarFacts = Object.entries(facts).filter(
    ([, value]) => value === null || typeof value !== 'object',
  );
  const evaluations = Array.isArray(facts.evaluations) ? facts.evaluations : [];
  const missing = new Set((facts.missing_nodes || []).map((r: Row) => r.node_key));
  const nodes = (facts.nodes || facts.missing_nodes || []).map((r: Row) => ({
    ...r,
    evaluation: evaluations.find((e: Row) => e.node_key === r.node_key && e.status === 'Submitted'),
    missing: missing.has(r.node_key),
  }));
  return (
    <>
      <QCFacts
        title="命中时的业务证据"
        items={scalarFacts.map(([key, value]) => [labels[key] || key, qtext(value)])}
      />
      {facts.progress && (
        <QCFacts
          title="命中时疗程进度"
          items={[
            ['已完成治疗次数', facts.progress.completed],
            ['剩余次数', facts.progress.remaining],
            ['最近实际完成', stamp(facts.progress.last_end)],
          ]}
        />
      )}
      {nodes.length > 0 && (
        <Card title="批准疗效节点与实际评价证据" size="small" className="qc-gap-top">
          <CompactTable
            rows={nodes}
            rowKey="node_key"
            columns={[
              { title: '节点', render: (_: any, r: Row) => r.node_label || r.node_key },
              {
                title: '阶段 / 次序',
                render: (_: any, r: Row) => `${qtext(r.stage)} · 第 ${r.session_number} 次`,
              },
              {
                title: '责任岗位 / 人员',
                render: (_: any, r: Row) =>
                  `${qtext(r.assigned_role)} · ${names[r.assigned_to] || '姓名待核对'}`,
              },
              { title: '原评价记录', render: (_: any, r: Row) => r.evaluation?.name || '尚无已提交评价' },
              {
                title: '实际评价 / 提交时间',
                render: (_: any, r: Row) =>
                  `${stamp(r.evaluation?.observed_at)} / ${stamp(r.evaluation?.submitted_at)}`,
              },
              {
                title: '原快照结论',
                render: (_: any, r: Row) => (
                  <QCState
                    value={r.missing ? '必需节点缺项' : r.evaluation ? '已提交' : '未到本次必检进度'}
                  />
                ),
              },
            ]}
          />
        </Card>
      )}
    </>
  );
}
function HitEvidenceComparison({
  snapshot,
  current,
  sourceGap,
}: {
  snapshot: Row;
  current?: Row;
  sourceGap?: string;
}) {
  const original = snapshot.source_ref || snapshot.source_refs?.[0] || {};
  const same = current && original.digest === current.digest && original.modified === current.modified;
  const rows = [
    {
      key: 'check_at',
      label: '原命中时点',
      old: stamp(snapshot.check_at || snapshot.as_of),
      current: '保持原检查时点',
      result: '不变',
    },
    {
      key: 'due_at',
      label: '原业务截止',
      old: stamp(snapshot.facts?.due_at),
      current: '由原业务保存，补录不改写原快照',
      result: '不随整改延期',
    },
    {
      key: 'completed_at',
      label: '命中时完成情况',
      old: stamp(snapshot.facts?.completed_at),
      current: current ? `${qtext(current.status)}；具体完成时间查源记录` : '来源不可用',
      result: '后续补齐不消除原逾期',
    },
    {
      key: 'source',
      label: '唯一源记录',
      old: original.name,
      current: current?.name || '来源不可用',
      result: current && current.name === original.name ? '同一对象' : '须核对',
    },
    {
      key: 'version',
      label: '源记录版本',
      old: original.modified,
      current: current?.modified || '来源不可用',
      result: same ? '版本一致' : current ? '版本已变化，须复核' : '未检查',
    },
    {
      key: 'digest',
      label: '证据摘要',
      old: original.digest,
      current: current?.digest || '来源不可用',
      result:
        current && current.digest === original.digest
          ? '内容一致'
          : current
            ? '内容已变化，须复核'
            : '未检查',
    },
    {
      key: 'rule',
      label: '原规则版本',
      old: snapshot.rule_name,
      current: '沿用命中时规则与排除条件',
      result: '本次核查不修改规则',
    },
  ];
  return (
    <Card size="small" title="原问题证据核查" className="qc-gap">
      {sourceGap && <Alert showIcon type="warning" title={sourceGap} />}
      <CompactTable
        rows={rows}
        rowKey="key"
        columns={[
          { title: '核查项', dataIndex: 'label', width: 130 },
          {
            title: '原始值',
            render: (_: any, r: Row) => (
              <Typography.Text title={String(r.old || '')}>
                {r.key === 'digest' ? String(r.old || '—').slice(0, 16) : qtext(r.old)}
              </Typography.Text>
            ),
          },
          {
            title: '当前核查',
            render: (_: any, r: Row) => (
              <Typography.Text title={String(r.current || '')}>
                {r.key === 'digest' ? String(r.current || '—').slice(0, 16) : qtext(r.current)}
              </Typography.Text>
            ),
          },
          { title: '结论', dataIndex: 'result', width: 170 },
        ]}
      />
      <QCSource source={current} label="核对原业务与后续完成事实" />
    </Card>
  );
}

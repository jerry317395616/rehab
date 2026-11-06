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
  const rules = useRemote(
    () =>
      w.company
        ? C('queue', {
            menu: '05',
            filters: { kind: 'QCRule', company: w.company, status: 'Effective' },
            page: 1,
          })
        : Promise.resolve(undefined),
    [w.company],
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
  const selectedCategory = content.rule_type || content.rule?.rule_type || category;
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
      id={`07-03-${batch ? '07' : record ? categoryState[selectedCategory] || '01' : '01'}`}
      title={
        batch ? '运行质控检查与结果预览' : record ? `${qtext(selectedCategory)}检查详情` : '康复质控工作台'
      }
      actions={
        <>
          <Button
            type="primary"
            disabled={!w.company || ctx.options?.capabilities?.can_run === false}
            onClick={() => open('run')}
          >
            运行检查
          </Button>
          {record && <Button onClick={() => w.show('')}>返回质控</Button>}
          {record?.kind === 'QCHit' && (
            <>
              <QCSource source={w.detail.data?.current_source || content.source} label="打开原业务" />
              <Button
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
                  ({ total: '检查命中', open: '待处理', overdue: '整改逾期', closed: '已关闭' } as Row)[k],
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
                      {r.content?.rule_code || r.content?.rule_name || '—'} · V
                      {r.content?.rule_revision || r.revision}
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
                    ['检查批次', content.batch || record.name],
                    ['规则版本', content.rule_code || content.rule_name || content.rule?.name],
                    ['原命中时点', stamp(content.check_at || content.as_of || record.creation)],
                    ['原业务截止', stamp(content.facts?.due_at || content.original_due_at)],
                    ['检查开始', content.starts_on],
                    ['检查结束', content.ends_on],
                    ['命中结论', content.reason || content.message],
                    ['检查状态', <QCState key="status" value={record.status} />],
                  ]}
                />
                <QCFacts
                  title="当前对象与办理条件"
                  items={[
                    [
                      '原业务编号',
                      content.source_ref?.name || content.source_refs?.[0]?.name || record.source_name,
                    ],
                    ['来源当前状态', qtext(w.detail.data?.current_source?.status)],
                    ['来源当前版本', w.detail.data?.current_source?.modified],
                    ['责任人', record.responsible_name],
                    ['原始命中', content.reason],
                    [
                      '数据缺口',
                      (content.gaps || [])
                        .map((g: any) => (typeof g === 'string' ? g : g.reason || g.message))
                        .join('；') || '—',
                    ],
                  ]}
                />
              </div>
              {content.facts && (
                <QCFacts
                  title="命中时的业务证据"
                  items={Object.entries(content.facts).map(([k, v]) => [
                    (
                      {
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
                      } as Row
                    )[k] || '原始依据',
                    qtext(v),
                  ])}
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
                        title: '已有问题',
                        render: (_: any, r: Row) => r.issue || r.content?.issue || '待确认',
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
                : pane === 'generate'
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

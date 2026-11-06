import { Alert, Card, Form, Input, Select, Space, Steps, Tabs, Typography } from 'antd';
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
  QCSource,
  QCState,
  qtext,
  useQC,
} from './QualitySupport';
import type { ClinicalContext } from './shared';
import {
  Button,
  C,
  ClinicalDate,
  CompactTable,
  required,
  SourcePicker,
  StaffPicker,
  stamp,
  useRemote,
} from './shared';

const titles: Record<string, string> = {
  assign: '问题分派与责任确认',
  feedback: '整改反馈与证据提交',
  review: '独立复核与证据对照',
  return: '复核退回补充',
  close: '问题关闭确认',
  history: '整改闭环历史',
  remind: '逾期催办与升级',
  reopen: '问题重开决定',
};
const ids: Record<string, string> = {
  assign: '02',
  feedback: '03',
  review: '05',
  return: '06',
  close: '07',
  history: '08',
  remind: '09',
};
export function Rectification(ctx: ClinicalContext & { options?: Row }) {
  const w = useQC('04', ctx, 'QCIssue');
  const { c, record, content, cap } = w;
  const [pane, setPane] = useState('');
  const [form] = Form.useForm();
  const [error, setError] = useState<string>();
  const [validationFailed, setValidationFailed] = useState(false);
  const [decision, setDecision] = useState('');
  const evidence = useRemote(
    () =>
      record
        ? C('preview', { menu: '04', action: 'issue_evidence_options', data: { name: record.name } })
        : Promise.resolve(undefined),
    [record?.name, record?.modified],
  );
  // biome-ignore lint/correctness/useExhaustiveDependencies: a different problem must never retain another patient's form input.
  useEffect(() => {
    setPane('');
    setError(undefined);
    form.resetFields();
    setDecision('');
    setValidationFailed(false);
  }, [w.selected, form]);
  const base = () => ({ name: record?.name, expected_modified: record?.modified });
  const begin = (mode: string) => {
    form.resetFields();
    setError(undefined);
    setDecision('');
    setValidationFailed(false);
    const f = content.feedback || {};
    form.setFieldsValue(
      mode === 'feedback'
        ? {
            cause: f.cause,
            measures: f.measures,
            completed_at: f.completed_at,
            evidence: f.evidence || [],
            attachments: (f.attachments || []).map((r: Row) => r.name),
          }
        : mode === 'assign'
          ? { responsible: record?.responsible, reviewer: record?.reviewer, due_at: content.due_at }
          : {},
    );
    setPane(mode);
  };
  const submit = async (action: string, data: Row, close = true) => {
    try {
      setError(undefined);
      const result = await c.perform(action, data);
      c.setDirty(false);
      await w.refresh();
      if (close) setPane('');
      return result;
    } catch (e) {
      setError((e as Error).message);
      throw e;
    }
  };
  const feedbackData = (v: Row) => ({
    ...base(),
    ...v,
    attachments: (v.attachments || []).map((name: string) => {
      const f = evidence.data?.files?.find((x: Row) => x.name === name);
      return { name, digest: f?.digest, source_digest: f?.source_digest };
    }),
  });
  const saveFeedback = async () => submit('issue_feedback_save', feedbackData(form.getFieldsValue()), false);
  const perform = async () => {
    try {
      const v = await form.validateFields();
      setValidationFailed(false);
      if (pane === 'feedback') {
        const saved = await submit('issue_feedback_save', feedbackData(v), false);
        await submit('issue_feedback_submit', {
          name: saved.name,
          expected_modified: saved.modified,
          confirmed: v.confirmed,
        });
      } else if (pane === 'review' || pane === 'return')
        await submit('issue_review', {
          ...base(),
          ...v,
          decision: pane === 'return' ? 'return' : v.decision,
        });
      else if (pane === 'remind')
        await submit('issue_remind', { ...base(), ...v, event_id: crypto.randomUUID() });
      else
        await submit(
          ({ assign: 'issue_assign', close: 'issue_close', reopen: 'issue_reopen' } as Row)[pane],
          { ...base(), ...v },
        );
    } catch (e) {
      if (pane === 'feedback') setValidationFailed(true);
      throw e;
    }
  };
  const inDrawer = ['assign', 'return', 'close', 'reopen'].includes(pane);
  const allow = (key: string) => cap[key] === true;
  const actions = (
    <>
      <Button disabled={!allow('can_assign')} onClick={() => begin('assign')}>
        分派问题
      </Button>
      <Button disabled={!allow('can_accept')} onClick={() => begin('accept')}>
        本人确认责任
      </Button>
      <Button type="primary" disabled={!allow('can_feedback')} onClick={() => begin('feedback')}>
        填写整改
      </Button>
      <Button disabled={!allow('can_review')} onClick={() => begin('review')}>
        独立复核
      </Button>
      <Button disabled={!allow('can_close')} onClick={() => begin('close')}>
        关闭问题
      </Button>
      <Button disabled={!allow('can_remind')} onClick={() => begin('remind')}>
        逾期催办
      </Button>
      {record && <Button onClick={() => begin('history')}>闭环历史</Button>}
    </>
  );
  const panelActions = (
    <>
      <QCBack onBack={() => setPane('')}>返回问题</QCBack>
      {pane === 'feedback' && (
        <Button onClick={saveFeedback} loading={c.writing}>
          保存草稿
        </Button>
      )}
      {pane !== 'history' && (
        <Button type="primary" onClick={perform} loading={c.writing}>
          {
            (
              {
                assign: '确认分派',
                feedback: '提交复核',
                review: decision === 'return' ? '退回补充' : '复核通过',
                return: '确认退回',
                close: '确认关闭',
                remind: '发送催办',
                reopen: '确认重开',
              } as Row
            )[pane]
          }
        </Button>
      )}
      {pane === 'history' && <QCSource source={w.detail.data?.current_source} label="查看源记录" />}
    </>
  );
  const feedback = content.feedback || {};
  const evidenceRows = feedback.evidence || [];
  const fields = (
    <>
      <QCError error={error} />
      <Form
        form={form}
        layout="vertical"
        onValuesChange={(values) => {
          c.setDirty(true);
          if ('decision' in values) {
            setDecision(values.decision);
            form.setFieldsValue({ note: '', confirmed: false });
          }
        }}
      >
        {pane === 'assign' && (
          <>
            <div className="qc-form-grid">
              <Form.Item name="responsible" label="整改责任人" rules={required}>
                <StaffPicker
                  company={record?.company || ''}
                  patient={record?.patient}
                  encounter={record?.encounter_key}
                />
              </Form.Item>
              <Form.Item name="reviewer" label="独立复核人" rules={required}>
                <StaffPicker company={record?.company || ''} professional />
              </Form.Item>
              <Form.Item name="due_at" label="整改截止" rules={required}>
                <ClinicalDate time />
              </Form.Item>
            </div>
            <Form.Item name="note" label="整改要求" rules={required}>
              <Input.TextArea rows={4} />
            </Form.Item>
            <Alert showIcon type="info" title="分派保留原命中与原业务截止，责任人须以本人身份确认责任。" />
          </>
        )}
        {pane === 'feedback' && (
          <div className="qc-columns">
            <Card size="small" title={validationFailed ? '请修正以下内容' : '本次填写'}>
              <Form.Item name="cause" label="原因分析" rules={required}>
                <Input.TextArea rows={3} />
              </Form.Item>
              <Form.Item name="measures" label="整改措施" rules={required}>
                <Input.TextArea rows={4} />
              </Form.Item>
              <Form.Item name="completed_at" label="实际完成时间" rules={required}>
                <ClinicalDate time />
              </Form.Item>
              <Form.Item name="evidence" label="源记录与版本" rules={required}>
                <SourcePicker
                  patient={record?.patient || ''}
                  encounter={record?.encounter_key || ''}
                  episode={record?.patient_episode || ''}
                  multiple
                />
              </Form.Item>
              <Form.Item name="attachments" label="私有证据文件">
                <Select
                  mode="multiple"
                  placeholder="选择本问题可调阅的已上传证据"
                  options={evidence.data?.files?.map((r: Row) => ({
                    value: r.name,
                    label: r.file_name || r.name,
                  }))}
                />
              </Form.Item>
              {evidence.error && <Alert showIcon type="warning" title={evidence.error} />}
              <QCConfirm label="已核对源记录、附件版本和实际完成时间，本人提交整改反馈" />
            </Card>
            <Card size="small" title="已关联的源记录与证据">
              <CompactTable
                rows={evidenceRows}
                rowKey={(r: Row) => `${r.doctype}|${r.name}`}
                columns={[
                  { title: '来源记录', dataIndex: 'name' },
                  { title: '源版本', dataIndex: 'modified', render: stamp },
                  {
                    title: '摘要核验',
                    render: (_: any, r: Row) => (r.digest ? '已记录来源版本' : '待核对'),
                  },
                ]}
              />
              <QCFacts
                title="本次提交与审核"
                items={[
                  ['整改责任人', record?.responsible_name],
                  ['独立复核人', record?.reviewer_name],
                  ['原业务截止', stamp(content.original_due_at)],
                  ['整改截止', stamp(content.due_at)],
                  ['前次退回意见', content.return_note || content.review?.note],
                ]}
              />
            </Card>
          </div>
        )}
        {(pane === 'review' || pane === 'return') && (
          <div className="qc-columns">
            <Card size="small" title="本次独立复核">
              <QCFacts
                title="责任分离"
                items={[
                  ['整改责任人', record?.responsible_name],
                  ['独立复核人', record?.reviewer_name],
                  ['整改提交时间', stamp(content.feedback_submitted_at)],
                ]}
              />
              {pane === 'review' && (
                <Form.Item name="decision" label="复核决定" rules={required}>
                  <Select
                    options={[
                      { value: 'approve', label: '通过' },
                      { value: 'return', label: '退回补充' },
                    ]}
                  />
                </Form.Item>
              )}
              <Form.Item
                name="note"
                label={pane === 'return' || decision === 'return' ? '具体缺项与补充要求' : '独立复核意见'}
                rules={required}
              >
                <Input.TextArea rows={4} />
              </Form.Item>
              {(pane === 'return' || decision === 'return') && (
                <Form.Item name="supplement_due_at" label="补充截止" rules={required}>
                  <ClinicalDate time />
                </Form.Item>
              )}
              <QCConfirm label="本人不是本问题整改责任人，已逐项核对源记录与本轮证据" />
            </Card>
            <Card size="small" title="源记录与提交证据对照">
              <Typography.Paragraph>{feedback.measures}</Typography.Paragraph>
              <CompactTable
                rows={w.detail.data?.evidence_comparison || evidenceRows}
                rowKey={(r: Row) => r.name || r.field}
                columns={[
                  { title: '核查项', render: (_: any, r: Row) => r.field_label || r.name },
                  { title: '提交版本', render: (_: any, r: Row) => r.submitted_version || r.modified },
                  {
                    title: '当前版本',
                    render: (_: any, r: Row) => r.current_version || r.current_modified || '请核对原件',
                  },
                  {
                    title: '结果',
                    render: (_: any, r: Row) => <QCState value={r.result || r.status || 'Pending'} />,
                  },
                ]}
              />
              <QCSource source={w.detail.data?.current_source} label="查看原业务" />
            </Card>
          </div>
        )}
        {pane === 'close' && (
          <>
            <Form.Item name="note" label="关闭意见" rules={required}>
              <Input.TextArea rows={4} />
            </Form.Item>
            <QCFacts
              title="关闭前逐项核对"
              items={[
                ['独立复核', qtext(record?.status)],
                ['复核人员', record?.reviewer_name],
                ['复核时间', stamp(record?.reviewed_at)],
                ['原始命中', content.hit || record?.source_name],
                [
                  '未完成关联任务',
                  content.open_tasks?.length ?? w.detail.data?.open_tasks?.length ?? '服务端提交时复核',
                ],
              ]}
            />
            <QCConfirm label="本人确认独立复核通过，关联临床任务及证据均满足关闭条件" />
          </>
        )}
        {pane === 'remind' && (
          <div className="qc-columns">
            <Card size="small" title="本次催办">
              <Form.Item name="escalation_to" label="升级责任人">
                <StaffPicker company={record?.company || ''} />
              </Form.Item>
              <Form.Item name="note" label="催办内容与升级原因" rules={required}>
                <Input.TextArea rows={5} />
              </Form.Item>
              <Alert showIcon type="info" title="站内通知按事件编号记录真实发送结果，催办不延长原期限。" />
            </Card>
            <QCFacts
              title="当前所选逾期问题"
              items={[
                ['问题编号', record?.name],
                ['责任人', record?.responsible_name],
                ['整改截止', stamp(content.due_at)],
                ['当前状态', qtext(record?.status)],
              ]}
            />
          </div>
        )}
        {pane === 'reopen' && (
          <>
            <Form.Item name="note" label="重开原因" rules={required}>
              <Input.TextArea rows={4} />
            </Form.Item>
            <Alert showIcon type="warning" title="沿原问题追加新一轮决定，原关闭记录持续保留。" />
          </>
        )}
      </Form>
    </>
  );
  return (
    <QCPage
      id={`07-04-${validationFailed ? '04' : ids[pane] || '01'}`}
      title={validationFailed ? '整改提交校验失败' : titles[pane] || '整改任务清单'}
      actions={pane && !inDrawer ? panelActions : actions}
    >
      <Alert
        showIcon
        className="qc-gap"
        type="info"
        title="整改提交、独立复核通过和问题关闭分别办理；原逾期事实及临床记录持续保留。"
      />
      {!record && (
        <>
          <Tabs
            activeKey={w.status || 'all'}
            onChange={(v) => {
              w.setStatus(v === 'all' ? '' : v);
              w.setPage(1);
            }}
            items={[
              { key: 'all', label: '全部问题' },
              { key: 'Unassigned', label: '待分派' },
              { key: 'In Progress', label: '整改中' },
              { key: 'Pending Review', label: '待复核' },
              { key: 'Closed', label: '已关闭' },
            ]}
          />
          <QCFilter
            search={w.search}
            onSearch={w.setSearch}
            company={w.company}
            onCompany={w.setCompany}
            options={ctx.options}
            status={w.status}
            onStatus={w.setStatus}
          />
          <Loading busy={w.list.busy} error={w.list.error} retry={w.list.reload}>
            <QCList
              rows={w.list.data?.rows}
              onSelect={(r) => w.show(r.name)}
              page={w.page}
              data={w.list.data}
              onPage={w.setPage}
              columns={[
                { title: '问题编号', dataIndex: 'name' },
                {
                  title: '患者与问题',
                  render: (_: any, r: Row) => (
                    <>
                      {r.patient_name}
                      <div>{r.title}</div>
                    </>
                  ),
                },
                { title: '责任人', dataIndex: 'responsible_name' },
                {
                  title: '整改截止',
                  render: (_: any, r: Row) => (
                    <>
                      {stamp(r.content?.due_at)}
                      {r.overdue || r.content?.overdue ? <QCState value="逾期" /> : null}
                    </>
                  ),
                },
                { title: '状态', dataIndex: 'status', render: (v: string) => <QCState value={v} /> },
                {
                  title: '操作',
                  render: (_: any, r: Row) => (
                    <Button type="link" onClick={() => w.show(r.name)}>
                      办理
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
              <Steps
                className="qc-gap"
                size="small"
                current={Math.max(
                  0,
                  ['Unassigned', 'Assigned', 'In Progress', 'Pending Review', 'Approved', 'Closed'].indexOf(
                    record.status,
                  ),
                )}
                items={['待分派', '责任确认', '整改反馈', '独立复核', '待关闭', '已关闭'].map((title) => ({
                  title,
                }))}
              />
              {!pane && (
                <>
                  <div className="qc-columns">
                    <QCFacts
                      title="原问题与证据"
                      items={[
                        ['问题要求', content.requirement || content.reason || record.title],
                        ['原命中时点', stamp(content.hit_at || content.as_of || record.creation)],
                        ['原业务截止', stamp(content.original_due_at)],
                        ['整改截止', stamp(content.due_at)],
                        ['来源记录', record.source_name || content.source?.name],
                        ['规则版本', content.rule_name || content.rule_code],
                      ]}
                    />
                    <QCFacts
                      title="当前责任与办理条件"
                      items={[
                        ['责任人', record.responsible_name],
                        ['独立复核人', record.reviewer_name],
                        ['当前状态', qtext(record.status)],
                        ['已提交反馈', feedback.measures],
                        ['复核意见', content.review?.note || content.return_note],
                      ]}
                    />
                  </div>
                  <Space>
                    <Button onClick={() => w.show('')}>返回列表</Button>
                    <QCSource source={w.detail.data?.current_source} label="查看源记录" />
                    {allow('can_reopen') && <Button onClick={() => begin('reopen')}>重开问题</Button>}
                  </Space>
                </>
              )}
              {pane === 'history' && (
                <div className="qc-columns">
                  <QCHistory rows={w.detail.data?.history} />
                  <QCFacts
                    title="关闭与责任事实"
                    items={[
                      ['原业务截止', stamp(content.original_due_at)],
                      ['整改截止', stamp(content.due_at)],
                      ['实际完成', stamp(feedback.completed_at)],
                      ['复核时间', stamp(record.reviewed_at)],
                      ['关闭时间', stamp(content.closed_at)],
                      ['关闭意见', content.close_note],
                    ]}
                  />
                </div>
              )}
              {pane && !inDrawer && pane !== 'history' && pane !== 'accept' && fields}
            </>
          )}
        </Loading>
      )}
      <ClinicalDrawer
        title={titles[pane] || '本人确认责任'}
        open={inDrawer || pane === 'accept'}
        onClose={() => setPane('')}
        form={form}
        footer={
          pane === 'accept' ? (
            <Button
              type="primary"
              onClick={async () => {
                const v = await form.validateFields();
                await submit('issue_accept', { ...base(), ...v });
              }}
            >
              本人确认接收
            </Button>
          ) : (
            panelActions
          )
        }
      >
        <QCIdentity record={record} />
        {pane === 'accept' ? (
          <Form form={form} layout="vertical" onValuesChange={() => c.setDirty(true)}>
            <QCConfirm label="本人确认接收本次整改责任与期限" />
          </Form>
        ) : (
          fields
        )}
      </ClinicalDrawer>
    </QCPage>
  );
}

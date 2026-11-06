import { Alert, Card, Form, Input, InputNumber, Select, Space, Tabs, Typography } from 'antd';
import { useEffect, useState } from 'react';
import { Loading } from '../patient/shared';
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
  definition: '指标定义与计算口径',
  warning: '预警触发与责任配置',
  trial: '规则试算与样本核对',
  submit: '规则发布申请与版本比较',
  report: '质控报表与明细钻取',
  history: '规则历史与撤回影响',
  package: '评审任务与材料范围',
  package_check: '评审材料校验与缺项',
  package_result: '评审材料包与交付清单',
  denominator: '质控报表分母明细',
  review: '独立专业审核与生效决定',
  withdraw: '撤回待审版本',
  disable: '停用规则版本',
};
const ids: Record<string, string> = {
  definition: '02',
  warning: '03',
  trial: '04',
  submit: '05',
  report: '06',
  history: '07',
  package: '08',
  package_check: '09',
  package_result: '10',
  denominator: '11',
  review: '12',
};

export function Metrics(ctx: ClinicalContext & { options?: Row }) {
  const [kind, setKind] = useState('QCRule');
  const w = useQC('05', ctx, kind);
  const { c, record, content, cap } = w;
  const [pane, setPane] = useState('');
  const [creating, setCreating] = useState(false);
  const [form] = Form.useForm();
  const [error, setError] = useState<string>();
  const [receipt, setReceipt] = useState<Row>();
  const [packCheck, setPackCheck] = useState<Row>();
  const [packInput, setPackInput] = useState<Row>();
  const [decision, setDecision] = useState('');
  const [sampleSearch, setSampleSearch] = useState('');
  const [samplePage, setSamplePage] = useState(1);
  const [materialSearch, setMaterialSearch] = useState('');
  const materials = useRemote(async () => {
    if (!w.company || pane !== 'package') return [];
    const lists = await Promise.all(
      ['QCRule', 'QCReport'].map((kind) =>
        C('queue', {
          menu: '05',
          filters: {
            kind,
            company: w.company,
            department: ctx.options?.context?.department || undefined,
            search: materialSearch,
          },
          page: 1,
        }),
      ),
    );
    return lists.flatMap((r) => r.rows || []);
  }, [w.company, ctx.options?.context?.department, materialSearch, pane]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: selection changes invalidate the current form, preview and receipt.
  useEffect(() => {
    setPane('');
    setCreating(false);
    setError(undefined);
    setReceipt(undefined);
    setPackCheck(undefined);
    setPackInput(undefined);
    setDecision('');
    setSamplePage(1);
    setSampleSearch('');
    form.resetFields();
  }, [w.selected, form]);
  const base = () => ({ name: record?.name, expected_modified: record?.modified });
  const begin = (mode: string) => {
    setCreating(false);
    setPane(mode);
    setError(undefined);
    setReceipt(undefined);
    setDecision('');
    form.resetFields();
    if (mode === 'definition' || mode === 'warning')
      form.setFieldsValue({
        ...content,
        title: record?.title,
        responsible: content.responsible || record?.responsible,
        warning: content.warning || { channel: '站内通知' },
        confirmed: false,
      });
    if (mode === 'package') form.setFieldsValue({ records: [], excluded: [] });
  };
  const submit = async (action: string, data: Row, close = true) => {
    try {
      setError(undefined);
      const result = await c.perform(action, data);
      setReceipt(result);
      c.setDirty(false);
      await w.refresh();
      if (close) setPane('');
      return result;
    } catch (e) {
      setError((e as Error).message);
      throw e;
    }
  };
  const saveRule = async (validate = true) => {
    const v = validate ? await form.validateFields() : form.getFieldsValue();
    const editable = !creating && record && ['Draft', 'Returned'].includes(record.status);
    const result = await submit(
      'metric_save',
      {
        ...(creating ? {} : content),
        ...v,
        company: record?.company || w.company,
        ...(editable ? base() : !creating && record ? { previous: record.name } : {}),
      },
      false,
    );
    if (result.name !== record?.name) w.show(result.name);
    return result;
  };
  const ruleName = record?.kind === 'QCRule' ? record.name : content.rule_name;
  const sample = record && ['QCTrial', 'QCReport'].includes(record.kind);
  const mode =
    pane ||
    (record?.kind === 'QCTrial'
      ? 'trial'
      : record?.kind === 'QCReport'
        ? 'report'
        : record?.kind === 'QCPackage'
          ? 'package_result'
          : '');
  const can = (key: string) => cap[key] === true;
  const dataRows = content.rows || [];
  const previousRule = (w.detail.data?.versions || []).find((r: Row) => r.name === record?.previous_record);
  const trials: Row[] = w.detail.data?.trials || [];
  const trialEvidence =
    trials
      .map(
        (r) =>
          `${r.name} · ${qtext(r.status)} · ${r.content?.numerator ?? '—'}/${r.content?.denominator ?? '—'}`,
      )
      .join('；') || '尚无试算';
  const foundRows = dataRows.filter(
    (r: Row) =>
      !sampleSearch ||
      [r.name, r.patient_name, r.patient, r.source_ref?.name].some((v) =>
        String(v || '').includes(sampleSearch),
      ),
  );
  const sampleRows = foundRows.slice((samplePage - 1) * 20, samplePage * 20);
  const sampleColumns = [
    {
      title: '源任务 / 患者',
      render: (_: any, r: Row) => (
        <>
          {r.patient_name || r.patient || '—'}
          <div>{r.source_ref?.name || r.source_name || r.name}</div>
        </>
      ),
    },
    { title: '原业务截止', render: (_: any, r: Row) => stamp(r.facts?.due_at) },
    { title: '完成 / 审核时间', render: (_: any, r: Row) => stamp(r.facts?.completed_at) },
    {
      title: '排除判断',
      render: (_: any, r: Row) =>
        r.unavailable ? (
          <TagText text="来源不可用，未检查" />
        ) : !r.included ? (
          <TagText text={r.reason || '排除'} />
        ) : (
          '不排除'
        ),
    },
    { title: '纳入分母', render: (_: any, r: Row) => (r.unavailable ? '未检查，不纳入' : qtext(r.included)) },
    {
      title: '分子判断',
      render: (_: any, r: Row) =>
        r.unavailable
          ? '未检查'
          : !r.included
            ? '排除，不评价'
            : qtext(r.in_numerator ?? r.numerator ?? r.passed),
    },
    { title: '依据', render: (_: any, r: Row) => r.reason || r.message },
    { title: '定位', render: (_: any, r: Row) => <QCSource source={r.source || r} label="查看源任务" /> },
  ];
  const generalActions = (
    <>
      <Button
        type="primary"
        disabled={!w.company || w.list.data?.capabilities?.can_create !== true}
        onClick={() => {
          begin('definition');
          setCreating(true);
          form.resetFields();
          form.setFieldsValue({ warning: { channel: '站内通知' } });
        }}
      >
        新增指标
      </Button>
      <Button disabled={!record || !can('can_edit')} onClick={() => begin('definition')}>
        编辑指标口径
      </Button>
      <Button disabled={!record || !can('can_revise')} onClick={() => begin('definition')}>
        建立新版本
      </Button>
      <Button disabled={!record} onClick={() => begin('history')}>
        历史版本
      </Button>
      <Button disabled={!record || !can('can_edit')} onClick={() => begin('warning')}>
        预警规则
      </Button>
      <Button disabled={!record || !can('can_trial')} onClick={() => begin('trial')}>
        试算预览
      </Button>
      <Button disabled={!record || !can('can_submit')} onClick={() => begin('submit')}>
        版本发布申请
      </Button>
      <Button disabled={!record || !can('can_report')} onClick={() => begin('report')}>
        质控报表
      </Button>
      <Button
        disabled={!w.company || w.list.data?.capabilities?.can_package !== true}
        onClick={() => begin('package')}
      >
        评审归集
      </Button>
      <Button disabled={!record || !can('can_review')} onClick={() => begin('review')}>
        专业审核待办
      </Button>
    </>
  );
  const back = () => {
    setPane('');
    setError(undefined);
  };
  const pageActions =
    mode === 'definition' || mode === 'warning' ? (
      <>
        <QCBack onBack={back}>返回目录</QCBack>
        <Button loading={c.writing} onClick={() => saveRule()}>
          保存草稿
        </Button>
        <Button
          type="primary"
          loading={c.writing}
          onClick={async () => {
            const r = await saveRule();
            if (r.name !== record?.name) w.show(r.name);
            else begin('trial');
          }}
        >
          保存并预览试算
        </Button>
      </>
    ) : mode === 'trial' && sample ? (
      <>
        <Button onClick={() => w.refresh()}>刷新计算状态</Button>
        <Button onClick={() => ruleName && w.show(ruleName)}>返回规则与提交审核</Button>
        <Button onClick={() => w.show('')}>返回目录</Button>
      </>
    ) : mode === 'trial' || (mode === 'report' && !sample) ? (
      <>
        <QCBack onBack={back}>返回规则</QCBack>
        <Button
          type="primary"
          loading={c.writing}
          onClick={async () => {
            const v = await form.validateFields();
            const r = await submit(mode === 'trial' ? 'metric_trial' : 'metric_report', { ...base(), ...v });
            if (r.name) w.show(r.name);
          }}
        >
          {' '}
          {mode === 'trial' ? '运行试算' : '生成正式报表快照'}
        </Button>
      </>
    ) : mode === 'submit' ? (
      <>
        <QCBack onBack={back}>返回修改</QCBack>
        <Button onClick={() => begin('history')} disabled={c.dirty}>
          查看历史版本
        </Button>
        <Button
          type="primary"
          loading={c.writing}
          disabled={!can('can_submit')}
          onClick={async () => {
            const v = await form.validateFields();
            await submit('metric_submit', { ...base(), ...v }, false);
          }}
        >
          提交独立专业审核
        </Button>
      </>
    ) : mode === 'review' ? (
      <>
        <QCBack onBack={back}>返回待审目录</QCBack>
        <Button
          type="primary"
          loading={c.writing}
          disabled={!can('can_review')}
          onClick={async () => {
            const v = await form.validateFields();
            await submit('metric_review', { ...base(), ...v }, false);
          }}
        >
          {decision === 'return' ? '退回补充' : '批准并安排生效'}
        </Button>
      </>
    ) : mode === 'history' || mode === 'withdraw' || mode === 'disable' ? (
      <>
        <QCBack onBack={back}>返回目录</QCBack>
        {mode === 'history' ? (
          <>
            <Button disabled={!can('can_withdraw')} onClick={() => begin('withdraw')}>
              撤回待审版本
            </Button>
            <Button disabled={!can('can_disable')} onClick={() => begin('disable')}>
              停用已生效版本
            </Button>
          </>
        ) : (
          <Button
            type="primary"
            loading={c.writing}
            onClick={async () => {
              const v = await form.validateFields();
              await submit(mode === 'withdraw' ? 'metric_withdraw' : 'metric_disable', { ...base(), ...v });
            }}
          >
            确认{mode === 'withdraw' ? '撤回' : '停用'}
          </Button>
        )}
      </>
    ) : mode === 'package' ? (
      <>
        <QCBack onBack={back}>取消</QCBack>
        <Button
          type="primary"
          loading={c.writing}
          onClick={async () => {
            const v = await form.validateFields();
            const input = {
              ...v,
              company: w.company,
              records: [
                ...(v.records || []),
                ...(v.knowledge_records || []).map((name: string) => ({
                  doctype: 'Rehab Knowledge Article',
                  name,
                })),
                ...(v.quality_records || []).map((name: string) => ({
                  doctype: 'Rehab Document Workspace',
                  name,
                })),
              ],
            };
            setPackInput(input);
            try {
              setError(undefined);
              const check = await C('preview', { menu: '05', action: 'metric_package_preview', data: input });
              setPackCheck(check);
              setPane('package_check');
              c.setDirty(false);
              form.resetFields();
            } catch (e) {
              setError((e as Error).message);
              throw e;
            }
          }}
        >
          预览材料清单
        </Button>
      </>
    ) : mode === 'package_check' ? (
      <>
        <Button
          disabled={c.dirty}
          onClick={() => {
            setPane('package');
            form.setFieldsValue(packInput);
          }}
        >
          返回任务
        </Button>
        <Button
          type="primary"
          loading={c.writing}
          onClick={async () => {
            const v = await form.validateFields();
            const excluded = (v.excluded || []).map((name: string) => ({ name, reason: v.exclusion_reason }));
            const adjusted = {
              ...packInput,
              records: (packInput?.records || []).filter(
                (ref: Row) => !excluded.some((e: Row) => e.name === ref.name),
              ),
              excluded,
            };
            const check = await C('preview', {
              menu: '05',
              action: 'metric_package_preview',
              data: adjusted,
            });
            setPackCheck(check);
            if (check.gaps?.length) throw new Error('仍有未授权或缺项材料，请调整范围后重新核对。');
            const r = await submit('metric_package_generate', {
              ...adjusted,
              scope_digest: check.scope_digest,
              excluded,
              confirmed: v.confirmed,
            });
            if (r.name) w.show(r.name);
          }}
        >
          调整范围并生成
        </Button>
      </>
    ) : mode === 'package_result' ? (
      <>
        <Button
          disabled={!w.detail.data?.download_url && !content.download_url}
          href={w.detail.data?.download_url || content.download_url}
        >
          下载材料包
        </Button>
        <Button onClick={() => begin('package')}>返回任务</Button>
        <Button onClick={() => c.go('/12/06')}>查看审计</Button>
      </>
    ) : mode === 'report' || mode === 'denominator' ? (
      <>
        <Button onClick={() => w.refresh()}>刷新报表状态</Button>
        <Button onClick={() => setPane(mode === 'denominator' ? '' : 'denominator')}>
          {mode === 'denominator' ? '返回报表' : '查看指标明细'}
        </Button>
        <Button disabled={!w.detail.data?.download_url} href={w.detail.data?.download_url}>
          导出报表
        </Button>
        <Button onClick={() => begin('package')}>评审材料归集</Button>
        <Button onClick={() => w.show('')}>返回目录</Button>
      </>
    ) : (
      generalActions
    );
  return (
    <QCPage id={`07-05-${ids[mode] || '01'}`} title={titles[mode] || '指标规则目录'} actions={pageActions}>
      <Alert
        showIcon
        className="qc-gap"
        type="info"
        title="有效规则与待审版本分别展示；试算、专业审核和正式报表沿用明确版本，历史快照不会被新规则改写。"
      />
      <QCError error={error} />
      {receipt && (
        <Alert
          showIcon
          type="success"
          className="qc-gap"
          title={receipt.message || '本次办理已记录'}
          description={`业务编号 ${receipt.name || receipt.operation}。当前状态：${qtext(receipt.status)}。请按下一环节继续核对。`}
        />
      )}
      {!mode && (
        <>
          <Tabs
            activeKey={kind}
            onChange={(v) => {
              setKind(v);
              w.setPage(1);
            }}
            items={[
              { key: 'QCRule', label: '指标与规则版本' },
              { key: 'QCTrial', label: '试算记录' },
              { key: 'QCReport', label: '正式报表' },
              { key: 'QCPackage', label: '评审材料包' },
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
              selected={w.selected}
              onSelect={(r) => w.show(r.name)}
              page={w.page}
              data={w.list.data}
              onPage={w.setPage}
              columns={[
                { title: '指标 / 任务编号', render: (_: any, r: Row) => r.content?.rule_code || r.name },
                { title: '名称', dataIndex: 'title' },
                { title: '版本', render: (_: any, r: Row) => `V${r.revision}` },
                { title: '适用范围', render: (_: any, r: Row) => r.content?.department || r.company },
                { title: '状态', dataIndex: 'status', render: (v: string) => <QCState value={v} /> },
                {
                  title: '生效时间 / 生成时间',
                  render: (_: any, r: Row) => stamp(r.effective_at || r.content?.as_of || r.creation),
                },
                {
                  title: '操作',
                  render: (_: any, r: Row) => (
                    <Button type="link" onClick={() => w.show(r.name)}>
                      查看与办理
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
              {!creating && <QCIdentity record={record} />}
              {!mode && (
                <div className="qc-columns">
                  <QCFacts
                    title="当前所选规则定义"
                    items={[
                      ['指标编码', content.rule_code],
                      ['规则类型', qtext(content.rule_type)],
                      ['分子', content.numerator],
                      ['分母', content.denominator],
                      ['排除条件', content.exclusions],
                      ['时间口径', content.time_basis],
                      ['去重口径', content.deduplication],
                    ]}
                  />
                  <QCFacts
                    title="版本与审核事实"
                    items={[
                      ['申请人', record.author_name],
                      ['独立审核人', record.reviewer_name],
                      ['当前版本', `V${record.revision}`],
                      ['生效时间', stamp(record.effective_at)],
                      ['真实试算', trialEvidence],
                      ['基准版本', record.previous_record],
                    ]}
                  />
                </div>
              )}
            </>
          )}
        </Loading>
      )}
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
        {mode === 'definition' && (
          <div className="qc-columns">
            <Card size="small" title="本次填写">
              <div className="qc-form-grid">
                <Form.Item name="title" label="指标名称" rules={required}>
                  <Input maxLength={160} />
                </Form.Item>
                <Form.Item name="rule_code" label="指标编码" rules={required}>
                  <Input maxLength={80} />
                </Form.Item>
              </div>
              <Form.Item name="rule_type" label="检查业务类型" rules={required}>
                <Select options={ruleTypes} />
              </Form.Item>
              <Form.Item name="numerator" label="分子定义" rules={required}>
                <Input.TextArea rows={2} />
              </Form.Item>
              <Form.Item name="denominator" label="分母定义" rules={required}>
                <Input.TextArea rows={2} />
              </Form.Item>
              <Form.Item name="exclusions" label="排除条件（无排除也需明确说明）" rules={required}>
                <Input.TextArea rows={2} />
              </Form.Item>
              <Form.Item name="deduplication" label="去重口径" rules={required}>
                <Input.TextArea rows={2} />
              </Form.Item>
              <div className="qc-form-grid">
                <Form.Item name="time_basis" label="统计时间口径" rules={required}>
                  <Select
                    options={[
                      { value: 'due_date', label: '原任务应完成时间' },
                      { value: 'actual', label: '实际完成时间' },
                      { value: 'recorded', label: '实际录入时间' },
                    ]}
                  />
                </Form.Item>
                <Form.Item name="threshold_hours" label="允许时限（小时）" rules={required}>
                  <InputNumber min={0} max={8760} />
                </Form.Item>
                <Form.Item name="responsible" label="规则责任人" rules={required}>
                  <StaffPicker company={w.company} />
                </Form.Item>
                <Form.Item name="department" label="适用科室">
                  <Input maxLength={140} />
                </Form.Item>
              </div>
              <Typography.Title level={5}>同版预警配置</Typography.Title>
              <WarningFields company={w.company} />
            </Card>
            <div>
              <QCFacts
                title="口径来源与责任"
                items={[
                  ['原版本', record ? `${content.rule_code} V${record.revision}` : '新建'],
                  ['当前状态', qtext(record?.status)],
                  ['原分子', content.numerator],
                  ['原分母', content.denominator],
                  ['原排除口径', content.exclusions],
                  ['历史报表', '保存草稿不会变更已生成的正式快照'],
                ]}
              />
              <Alert
                className="qc-gap-top"
                showIcon
                type="info"
                title="维护权限不包含专业批准权。保存后执行试算，再提交指定专业人员审核。"
              />
            </div>
          </div>
        )}
        {mode === 'warning' && (
          <div className="qc-columns">
            <Card size="small" title="本版预警子配置">
              <Form.Item name={['warning', 'mode']} label="触发动作" rules={required}>
                <Select options={['提示', '阻断', '升级'].map((value) => ({ value, label: value }))} />
              </Form.Item>
              <Form.Item name={['warning', 'threshold']} label="触发阈值" rules={required}>
                <InputNumber min={0} max={100} />
              </Form.Item>
              <Form.Item name={['warning', 'recipient']} label="责任接收人" rules={required}>
                <StaffPicker company={record?.company || w.company} />
              </Form.Item>
              <Form.Item name={['warning', 'channel']} label="通知渠道" rules={required}>
                <Select options={[{ value: '站内通知', label: '站内通知' }]} />
              </Form.Item>
              <Form.Item name={['warning', 'dedupe_hours']} label="同一事件去重间隔（小时）" rules={required}>
                <InputNumber min={1} max={8760} />
              </Form.Item>
              <Form.Item name="responsible" label="规则责任人" rules={required}>
                <StaffPicker company={record?.company || w.company} />
              </Form.Item>
            </Card>
            <QCFacts
              title="同一规则对象与版本"
              items={[
                ['规则', `${content.rule_code} V${record?.revision}`],
                ['申请状态', qtext(record?.status)],
                ['计算口径', content.time_basis],
                ['正式动作', '专业审核并到达生效时间后启用'],
                ['原始业务', '预警不代填临床内容或更改完成状态'],
              ]}
            />
          </div>
        )}
        {((mode === 'trial' && !sample) || (mode === 'report' && !sample)) && (
          <div className="qc-columns">
            <Card size="small" title={mode === 'trial' ? '本次试算时间窗' : '正式报表统计范围'}>
              <QCPeriod />
              {mode === 'report' && (
                <Form.Item name="reason" label="生成或重算原因" rules={required}>
                  <Input.TextArea rows={3} />
                </Form.Item>
              )}
            </Card>
            <QCFacts
              title="固定计算版本"
              items={[
                ['规则', content.rule_code],
                ['版本', `V${record?.revision}`],
                ['当前状态', qtext(record?.status)],
                ['分子', content.numerator],
                ['分母', content.denominator],
                ['排除', content.exclusions],
              ]}
            />
          </div>
        )}
        {mode === 'submit' && (
          <div className="qc-columns">
            <div>
              <RuleComparison record={record} content={content} previous={previousRule} />
              <QCFacts
                title="本版真实试算依据"
                items={[
                  ['申请版本', `${content.rule_code} V${record?.revision}`],
                  [
                    '试算批次',
                    (w.detail.data?.trials || [])
                      .map((r: Row) => `${r.name} · ${qtext(r.status)}`)
                      .join('；') || '尚无试算',
                  ],
                  ['生效影响', '独立审核并到达生效时间后启用；原任务与报表继续引用原版本'],
                ]}
              />
            </div>
            <Card size="small" title="本次变更与审核">
              <Form.Item name="reviewer" label="指定独立专业审核人" rules={required}>
                <StaffPicker company={record?.company || w.company} professional />
              </Form.Item>
              <Form.Item name="note" label="变更说明与申请依据" rules={required}>
                <Input.TextArea rows={5} />
              </Form.Item>
              <QCConfirm label="本人提交的是发布申请；待独立专业审核通过并到达生效时间后启用" />
            </Card>
          </div>
        )}
        {mode === 'review' && (
          <div className="qc-columns">
            <Card size="small" title="独立专业审核决定">
              <QCFacts
                title="申请与本人责任"
                items={[
                  ['申请人', record?.author_name],
                  ['指定审核人', record?.reviewer_name],
                  ['规则版本', `${content.rule_code} V${record?.revision}`],
                ]}
              />
              <Form.Item name="decision" label="审核决定" rules={required}>
                <Select
                  options={[
                    { value: 'approve', label: '批准并安排生效' },
                    { value: 'return', label: '退回补充' },
                  ]}
                />
              </Form.Item>
              <Form.Item name="note" label="专业审核意见" rules={required}>
                <Input.TextArea rows={4} />
              </Form.Item>
              {decision === 'approve' && (
                <Form.Item name="effective_at" label="生效时间" rules={required}>
                  <ClinicalDate time />
                </Form.Item>
              )}
              <QCConfirm label="本人为指定专业审核人且不是申请人，已复核本版定义、预警配置和试算依据" />
            </Card>
            <div>
              <RuleComparison record={record} content={content} previous={previousRule} />
              <QCFacts
                title="本版本专业核对依据"
                items={[
                  ['试算证据', trialEvidence],
                  ['历史任务', '保留任务原规则版本'],
                ]}
              />
            </div>
          </div>
        )}
        {(mode === 'withdraw' || mode === 'disable') && (
          <Card size="small" title={titles[mode]}>
            <Form.Item name="note" label="原因与影响说明" rules={required}>
              <Input.TextArea rows={4} />
            </Form.Item>
            {mode === 'disable' && (
              <Form.Item name="replacement" label="后续有效规则版本编号" rules={required}>
                <Input placeholder="填写经确认的后续有效规则版本" />
              </Form.Item>
            )}
            <Alert showIcon type="info" title="原检查、责任任务和报表继续引用其形成时的规则版本。" />
          </Card>
        )}
        {mode === 'package' && (
          <div className="qc-columns">
            <Card size="small" title="本次评审范围">
              <Form.Item name="title" label="评审任务名称" rules={required}>
                <Input maxLength={160} />
              </Form.Item>
              <Form.Item name="purpose" label="材料用途与范围说明" rules={required}>
                <Input.TextArea rows={3} />
              </Form.Item>
              <Form.Item name="quality_records" label="规则与报表材料">
                <Select
                  mode="multiple"
                  showSearch
                  filterOption={false}
                  onSearch={setMaterialSearch}
                  placeholder="选择已授权的制度口径或报表快照"
                  options={materials.data?.map((r: Row) => ({
                    value: r.name,
                    label: `${r.title} · V${r.revision} · ${qtext(r.status)}`,
                  }))}
                />
              </Form.Item>
              <Form.Item name="knowledge_records" label="培训、制度与系统说明材料">
                <KnowledgeMaterials company={w.company} />
              </Form.Item>
              <Form.Item name="records" label="患者来源材料">
                <SourcePicker
                  patient={ctx.patient}
                  encounter={ctx.encounter}
                  episode={ctx.episode}
                  multiple
                />
              </Form.Item>
              <Typography.Paragraph type="secondary">
                按当前患者与本次就诊选择明确来源；下一步逐项核对授权、缺项和来源版本。
              </Typography.Paragraph>
            </Card>
            <QCFacts
              title="归集范围与交付条件"
              items={[
                ['机构', w.company],
                ['患者', ctx.patient],
                ['本次就诊', ctx.encounter],
                ['康复疗程', ctx.episode],
                ['来源时点', '按预览后批准的清单冻结'],
                ['材料用途', '证据归集不等同正式评级或认证'],
              ]}
            />
          </div>
        )}
        {mode === 'package_check' && (
          <div className="qc-columns">
            <Card size="small" title="本次范围调整">
              <Form.Item name="excluded" label="排除未授权或缺项材料">
                <Select
                  mode="multiple"
                  options={[...(packCheck?.items || []), ...(packCheck?.gaps || [])].map((r: Row) => ({
                    value: r.name || r.source?.name,
                    label: `${r.title || r.name || r.source?.name} · ${r.reason || qtext(r.status)}`,
                  }))}
                />
              </Form.Item>
              <Form.Item name="exclusion_reason" label="范围调整与缺项说明" rules={required}>
                <Input.TextArea rows={4} />
              </Form.Item>
              <QCConfirm label="本人确认按当前授权和材料版本生成，排除项及缺项如实列入清单" />
            </Card>
            <Card size="small" title="归集候选材料校验">
              <CompactTable
                rows={packCheck?.items || []}
                rowKey={(r: Row) => r.name || r.source?.name}
                columns={[
                  { title: '材料', render: (_: any, r: Row) => r.title || r.name || r.source?.name },
                  { title: '来源版本', render: (_: any, r: Row) => r.modified || r.source?.modified },
                  {
                    title: '核验结果',
                    render: (_: any, r: Row) => <QCState value={r.status || r.result || '授权核验通过'} />,
                  },
                  { title: '缺项 / 授权说明', dataIndex: 'reason' },
                ]}
              />
              {packCheck?.gaps?.length > 0 && (
                <Alert
                  showIcon
                  type="warning"
                  title="存在未成功项"
                  description={packCheck?.gaps
                    .map((r: any) => (typeof r === 'string' ? r : r.reason || r.message))
                    .join('；')}
                />
              )}
            </Card>
          </div>
        )}
      </Form>
      {sample && (mode === 'trial' || mode === 'report' || mode === 'denominator') && (
        <>
          <QCStats
            items={[
              ['有效分母', content.denominator],
              ['及时 / 符合分子', content.numerator],
              ['排除数', Array.isArray(content.excluded) ? content.excluded.length : content.excluded],
              ['结果', content.rate === null || content.rate === undefined ? '无法计算' : `${content.rate}%`],
            ]}
          />
          <QCFacts
            title="固定快照与统计口径"
            items={[
              ['规则版本', content.rule_name],
              ['分子定义', content.definition?.numerator],
              ['分母定义', content.definition?.denominator],
              ['排除口径', content.definition?.exclusions],
              ['时间口径', content.definition?.time_basis],
              ['统计开始', content.starts_on],
              ['统计结束', content.ends_on],
              ['取数时点', stamp(content.as_of)],
              ['生成时间', stamp(record.creation)],
              [
                '数据缺口',
                (content.gaps || [])
                  .map((x: any) => (typeof x === 'string' ? x : x.reason || x.message))
                  .join('；') || '—',
              ],
            ]}
          />
          {content.gaps?.length > 0 && (
            <Alert
              showIcon
              type="warning"
              className="qc-gap-top"
              title="存在数据缺口；当前结果只覆盖明确可检查范围"
            />
          )}
          <Card
            size="small"
            className="qc-gap-top"
            title={mode === 'trial' ? '逐项试算依据' : '正式报表固定分母明细'}
          >
            <Input.Search
              placeholder="源任务 / 患者"
              aria-label="报表分母明细检索"
              value={sampleSearch}
              onChange={(e) => {
                setSampleSearch(e.target.value);
                setSamplePage(1);
              }}
            />
            <CompactTable
              rows={sampleRows}
              rowKey={(r: Row) => r.source_ref?.name || r.name || r.source?.name}
              columns={sampleColumns}
            />
            <Space>
              <Button disabled={samplePage === 1} onClick={() => setSamplePage((p) => p - 1)}>
                上一页
              </Button>
              <span>
                第 {samplePage} 页 / 共 {foundRows.length} 条
              </span>
              <Button
                disabled={samplePage * 20 >= foundRows.length}
                onClick={() => setSamplePage((p) => p + 1)}
              >
                下一页
              </Button>
            </Space>
          </Card>
        </>
      )}
      {mode === 'history' && (
        <>
          <QCFacts
            title="本版本与历史影响"
            items={[
              ['当前版本', `${content.rule_code} V${record?.revision}`],
              ['基准版本', record?.previous_record],
              ['已生效时间', stamp(record?.effective_at)],
              ['当前状态', qtext(record?.status)],
              ['历史引用', '保留检查、试算及报表形成时的原规则版本'],
            ]}
          />
          <QCHistory rows={w.detail.data?.history} />
          <Card size="small" title="规则版本与生效区间">
            <CompactTable
              rows={w.detail.data?.versions || []}
              columns={[
                { title: '版本', render: (_: any, r: Row) => `V${r.revision}` },
                { title: '状态', dataIndex: 'status', render: (v: string) => <QCState value={v} /> },
                { title: '生效时间', dataIndex: 'effective_at', render: stamp },
                { title: '审核人', dataIndex: 'reviewer_name' },
                {
                  title: '操作',
                  render: (_: any, r: Row) => (
                    <Button type="link" onClick={() => w.show(r.name)}>
                      查看此版本
                    </Button>
                  ),
                },
              ]}
            />
          </Card>
        </>
      )}
      {mode === 'package_result' && record && (
        <div className="qc-columns">
          <article className="qc-paper">
            <Typography.Title level={4}>康复质量评审材料清单</Typography.Title>
            <Typography.Paragraph>任务：{record.title}</Typography.Paragraph>
            <Typography.Paragraph>{content.purpose}</Typography.Paragraph>
            <Typography.Title level={5}>归集范围</Typography.Title>
            <Typography.Paragraph>
              本材料包按申请时确定的来源对象与版本生成。各项材料与实际文件对应如下。
            </Typography.Paragraph>
            <CompactTable
              rows={content.items || content.records || []}
              rowKey={(r: Row) => r.name || r.source?.name}
              columns={[
                { title: '材料', render: (_: any, r: Row) => r.title || r.name || r.source?.name },
                { title: '来源版本', render: (_: any, r: Row) => r.modified || r.source?.modified },
                { title: '状态', render: (_: any, r: Row) => <QCState value={r.status || 'Prepared'} /> },
              ]}
            />
            <Typography.Title level={5}>未纳入与缺项</Typography.Title>
            {(content.excluded || content.gaps || []).map((r: any, i: number) => (
              <Typography.Paragraph key={r.name || i}>
                {typeof r === 'string' ? r : `${r.name || ''}：${r.reason || r.message}`}
              </Typography.Paragraph>
            ))}
          </article>
          <div>
            <QCFacts
              title="文件信息与来源"
              items={[
                ['材料包编号', record.name],
                ['生成时间', stamp(record.creation)],
                ['申请人', record.author_name],
                ['文件状态', qtext(record.status)],
                [
                  '下载',
                  (w.detail.data?.history || []).some((h: Row) => h.action === 'Package Downloaded')
                    ? '已有真实下载记录，详见下方办理轨迹'
                    : '尚无已核验下载记录',
                ],
              ]}
            />
            <Alert
              showIcon
              type="info"
              className="qc-gap-top"
              title="下载时重新核验授权、文件版本与批准范围，并记录实际下载行为。"
            />
            <QCHistory rows={w.detail.data?.history} />
          </div>
        </div>
      )}
    </QCPage>
  );
}
function RuleComparison({ record, content, previous }: { record?: Row; content: Row; previous?: Row }) {
  const before = previous?.content || {};
  const fields: [string, string][] = [
    ['title', '指标名称'],
    ['rule_code', '指标编码'],
    ['rule_type', '检查业务类型'],
    ['numerator', '分子定义'],
    ['denominator', '分母定义'],
    ['exclusions', '排除条件'],
    ['time_basis', '统计时间口径'],
    ['deduplication', '去重口径'],
    ['threshold_hours', '允许时限（小时）'],
    ['responsible', '规则责任人'],
    ['department', '适用科室'],
    ['warning.mode', '预警动作'],
    ['warning.threshold', '预警阈值'],
    ['warning.recipient', '预警责任人'],
    ['warning.channel', '通知渠道'],
    ['warning.dedupe_hours', '同一事件去重间隔（小时）'],
  ];
  const value = (object: Row, key: string) => key.split('.').reduce((v: any, k) => v?.[k], object);
  const rows = fields.map(([key, label]) => {
    const oldValue = key === 'title' ? previous?.title : value(before, key);
    const newValue = key === 'title' ? record?.title : value(content, key);
    return {
      key,
      label,
      oldValue,
      newValue,
      result: !record?.previous_record
        ? '首次创建'
        : !previous
          ? '基准版本不可用'
          : String(oldValue ?? '') === String(newValue ?? '')
            ? '未变化'
            : '已变更',
    };
  });
  return (
    <Card size="small" title="规则版本逐字段比较" className="qc-gap">
      <Typography.Paragraph>
        基准版本：
        {previous
          ? `${previous.name} · V${previous.revision}`
          : record?.previous_record || '首次创建，无旧版'}
        {'；'}申请版本：{record?.name} · V{record?.revision}
      </Typography.Paragraph>
      {record?.previous_record && !previous && (
        <Alert type="warning" showIcon title="基准版本未能读取，不能默认口径一致；请先核对原版本。" />
      )}
      <CompactTable
        rows={rows}
        rowKey="key"
        columns={[
          { title: '变更项', dataIndex: 'label', width: 135 },
          {
            title: '基准版本旧值',
            render: (_: any, r: Row) =>
              previous ? qtext(r.oldValue) : record?.previous_record ? '待核对' : '首次创建',
          },
          { title: '当前版本新值', render: (_: any, r: Row) => qtext(r.newValue) },
          {
            title: '差异',
            render: (_: any, r: Row) => (
              <Typography.Text type={r.result === '已变更' ? 'warning' : undefined}>
                {r.result}
              </Typography.Text>
            ),
            width: 90,
          },
        ]}
      />
    </Card>
  );
}
function TagText({ text }: { text: string }) {
  return <Typography.Text type="warning">{text}</Typography.Text>;
}
function KnowledgeMaterials({
  company,
  value,
  onChange,
}: {
  company: string;
  value?: string[];
  onChange?: (v: string[]) => void;
}) {
  const [search, setSearch] = useState('');
  const options = useRemote(
    () =>
      company
        ? C('preview', { menu: '05', action: 'metric_material_options', data: { company, search } })
        : Promise.resolve(undefined),
    [company, search],
  );
  return (
    <>
      <Select
        mode="multiple"
        value={value}
        onChange={onChange}
        onSearch={setSearch}
        showSearch
        filterOption={false}
        placeholder="检索已发布并获授权的培训、制度与系统资料"
        loading={options.busy}
        options={options.data?.rows?.map((r: Row) => ({
          value: r.name,
          label: `${r.title} · ${r.category || '已发布资料'} · V${r.version || 1}`,
          disabled: r.export_allowed === false,
        }))}
      />
      {options.error && <Alert showIcon type="warning" title={options.error} />}
    </>
  );
}
function WarningFields({ company }: { company: string }) {
  return (
    <div className="qc-form-grid">
      <Form.Item name={['warning', 'mode']} label="预警动作" rules={required}>
        <Select options={['提示', '阻断', '升级'].map((value) => ({ value, label: value }))} />
      </Form.Item>
      <Form.Item name={['warning', 'threshold']} label="预警阈值（0–100）" rules={required}>
        <InputNumber min={0} max={100} />
      </Form.Item>
      <Form.Item name={['warning', 'recipient']} label="预警责任人" rules={required}>
        <StaffPicker company={company} />
      </Form.Item>
      <Form.Item name={['warning', 'channel']} label="通知渠道" rules={required}>
        <Select options={[{ value: '站内通知', label: '站内通知' }]} />
      </Form.Item>
      <Form.Item name={['warning', 'dedupe_hours']} label="同一事件去重间隔（小时）" rules={required}>
        <InputNumber min={1} max={8760} />
      </Form.Item>
    </div>
  );
}

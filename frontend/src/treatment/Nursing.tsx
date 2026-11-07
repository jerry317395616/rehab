import { Card, Checkbox, Descriptions, Form, InputNumber, Select, Space, Statistic, Tabs } from 'antd';
import { useState } from 'react';
import type { Row } from '../services/types';
import {
  Button,
  ClinicalDate,
  ClinicalDrawer,
  CompactTable,
  EvidenceTimeline,
  Loading,
  Notice,
  PaginationBar,
  PreviewEvidence,
  type Props,
  QueryBar,
  RecordIdentity,
  required,
  StaffPicker,
  State,
  stamp,
  T,
  TaskFacts,
  TextAreaField,
  useTreatmentPage,
} from './Support';

export function Nursing(ctx: Props) {
  const p = useTreatmentPage('05', ctx);
  const { c, current } = p;
  const [pane, setPane] = useState('');
  const [target, setTarget] = useState<Row>();
  const [preview, setPreview] = useState<Row>();
  const [output, setOutput] = useState<Row>();
  const [form] = Form.useForm();
  const nursing = current?.nursing || current?.task;
  const task = current?.nursing ? current.task : current?.treatment_task || current?.task;
  const close = () => {
    setPane('');
    setPreview(undefined);
    setOutput(undefined);
    c.setDirty(false);
  };
  const open = (kind: string, row?: Row) => {
    setPane(kind);
    setTarget(row);
    setPreview(undefined);
    setOutput(undefined);
    form.resetFields();
    if (kind === 'observation') form.setFieldsValue(row?.content || { phase: 'Before' });
    if (kind === 'handover') form.setFieldsValue({ observation: row?.name });
    if (kind === 'print') form.setFieldsValue({ copies: 1, mask: 'code_only' });
  };
  const observation = async (submit = false) => {
    const v = submit ? await form.validateFields() : form.getFieldsValue(true);
    const result = await c.perform(submit ? 'nursing_observation_submit' : 'nursing_observation_save', {
      task: nursing?.name,
      name: target?.name || '',
      expected_modified: target?.modified || '',
      observed_at: v.observed_at || '',
      phase: v.phase || '',
      facts: v.facts || '',
      vitals: v.vitals || {},
      late_reason: v.late_reason || '',
    });
    c.setDirty(false);
    setTarget(result.record || result);
    p.refresh();
    if (submit) close();
  };
  const submit = async () => {
    const v = await form.validateFields();
    if (pane === 'observation') {
      await observation(true);
      return;
    }
    if (pane === 'check') {
      await c.perform('nursing_check', {
        nursing_task: nursing?.name,
        expected_modified: nursing?.modified,
        identity_checked: v.identity_checked,
        project_checked: v.project_checked,
        frequency_checked: v.frequency_checked,
        note: v.note || '',
      });
    } else if (pane === 'handover') {
      await c.perform('nursing_handover', {
        task: nursing?.name,
        observation: v.observation || '',
        occurred_at: v.occurred_at,
        facts: v.facts,
        handling: v.handling,
        recipient: v.recipient,
      });
    } else if (['accept', 'review', 'recheck'].includes(pane)) {
      await c.perform(`nursing_handover_${pane}`, {
        name: target?.name,
        task: nursing?.name,
        expected_modified: target?.modified,
        note: v.note,
        acknowledged: v.acknowledged ? 1 : 0,
      });
    } else if (pane === 'print') {
      const data = {
        task: nursing?.name,
        purpose: v.purpose,
        copies: v.copies,
        mask: v.mask,
        reprint_reason: v.reprint_reason || '',
      };
      const checked = await T('preview', { menu: '05', action: 'nursing_print', data });
      setPreview(checked);
      setOutput(await c.perform('nursing_print', { ...data, token: checked.token }));
      c.setDirty(false);
      return;
    }
    close();
    p.refresh();
  };
  const titles: Record<string, string> = {
    check: '护理医嘱逐项核对',
    observation: '治疗前后护理观察',
    handover: '护理风险交接',
    accept: '本人接收风险交接',
    review: '专业复核处理',
    recheck: '护理复看与结果记录',
    print: '护理条码预览与打印',
  };
  return (
    <div data-testid="treatment-nursing">
      {p.selected ? (
        <Loading busy={p.source.busy} error={p.source.error} retry={p.source.reload}>
          {nursing && (
            <>
              <RecordIdentity
                record={{
                  ...nursing,
                  patient_name: current?.identity?.patient_name || nursing.patient_name,
                  encounter_key: current?.encounter_key || ctx.encounter,
                  patient_episode: current?.patient_episode || ctx.episode,
                }}
              />
              <div className="treatment-support-actions">
                <Button onClick={() => p.open()}>返回护理工作站</Button>
                <Button onClick={p.refresh}>刷新状态</Button>
                <Button onClick={() => c.go(`/04/03?task=${encodeURIComponent(task?.name || '')}`)}>
                  查看治疗状态
                </Button>
                <Button
                  disabled={!current?.capabilities?.can_verify}
                  type="primary"
                  onClick={() => open('check')}
                >
                  医嘱核对
                </Button>
                <Button disabled={!current?.can_observe} onClick={() => open('observation')}>
                  新增护理观察
                </Button>
                <Button disabled={!current?.can_observe} onClick={() => open('handover')}>
                  风险交接
                </Button>
                <Button onClick={() => open('print')}>护理条码打印</Button>
              </div>
              <Notice title="护理核对、观察与治疗师执行分别记录责任。核对与打印不产生治疗执行或费用。" />
              <Tabs
                items={[
                  {
                    key: 'check',
                    label: '护理医嘱核对',
                    children: (
                      <div className="treatment-support-layout">
                        <Card title="本次护理责任与医嘱">
                          <TaskFacts
                            task={task}
                            order={current?.order}
                            extra={[
                              { key: 'nursing', label: '护理任务', children: nursing.name },
                              {
                                key: 'checker',
                                label: '核对责任人',
                                children: nursing.checked_by_name || nursing.assigned_name || '—',
                              },
                              { key: 'checked', label: '实际核对时间', children: stamp(nursing.checked_at) },
                            ]}
                          />
                          <Descriptions
                            className="treatment-support-gap"
                            bordered
                            size="small"
                            column={1}
                            items={[
                              {
                                key: 'identity',
                                label: '身份',
                                children: checkLabel(nursing.identity_checked),
                              },
                              {
                                key: 'project',
                                label: '项目',
                                children: checkLabel(nursing.project_checked),
                              },
                              {
                                key: 'frequency',
                                label: '频次',
                                children: checkLabel(nursing.frequency_checked),
                              },
                              { key: 'note', label: '核对说明', children: nursing.check_note || '—' },
                            ]}
                          />
                        </Card>
                        <Card title="来源与核验范围">
                          <Notice
                            warning={!current?.his_connected}
                            title={
                              current?.his_connected
                                ? 'HIS 对照结果以本次实际来源版本为准。'
                                : 'HIS 接口尚未接通，当前仅核对已授权的康复医嘱，不显示 HIS 核对成功。'
                            }
                          />
                          <State value={nursing.status} />
                          <p>{current?.execution?.reason || current?.execution?.message}</p>
                          <EvidenceTimeline rows={current?.events} />
                        </Card>
                      </div>
                    ),
                  },
                  {
                    key: 'assessments',
                    label: '护理协同评估',
                    children: (
                      <Card title="本人获授权的护理评估题项">
                        <Notice title="只填写护士职责内题项；护理子表提交不自动完成整份报告。" />
                        <CompactTable
                          dataSource={current?.assessments || []}
                          columns={[
                            { title: '评估任务', dataIndex: 'name' },
                            {
                              title: '量表',
                              render: (_: any, r: Row) => r.template_name_snapshot || r.assessment_template,
                            },
                            { title: '阶段', dataIndex: 'stage' },
                            { title: '状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
                            {
                              title: '操作',
                              render: (_: any, r: Row) => (
                                <Button
                                  onClick={() =>
                                    c.go(
                                      `/03/01?task=${encodeURIComponent(r.name)}&p=${encodeURIComponent(nursing.patient)}&enc=${encodeURIComponent(current?.encounter_key || ctx.encounter)}`,
                                    )
                                  }
                                >
                                  填写授权题项 / 草稿
                                </Button>
                              ),
                            },
                          ]}
                        />
                      </Card>
                    ),
                  },
                  {
                    key: 'observation',
                    label: '治疗前后观察',
                    children: (
                      <Card title="实际观察与录入时间">
                        <Notice title="保留实际观察和录入时间，补录填写原因。生命体征阈值按医院已审核规则解释，本页不自动作诊疗判断。" />
                        <CompactTable
                          dataSource={current?.observations || []}
                          expandable={{ expandedRowRender: (r: Row) => <ObservationFacts value={r} /> }}
                          columns={[
                            { title: '记录', dataIndex: 'name' },
                            { title: '观察阶段', render: (_: any, r: Row) => phase(r.content?.phase) },
                            {
                              title: '实际观察时间',
                              render: (_: any, r: Row) => stamp(r.content?.observed_at),
                            },
                            { title: '录入时间', dataIndex: 'creation', render: stamp },
                            { title: '责任护士', dataIndex: 'author_name' },
                            { title: '状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
                            {
                              title: '事实 / 操作',
                              render: (_: any, r: Row) => (
                                <>
                                  <p className="treatment-support-prose">{r.content?.facts}</p>
                                  {r.status === 'Draft' ? (
                                    <Button
                                      disabled={!current?.can_observe || r.can_edit === false}
                                      onClick={() => open('observation', r)}
                                    >
                                      继续草稿
                                    </Button>
                                  ) : (
                                    <Button
                                      disabled={!current?.can_observe}
                                      onClick={() => open('handover', r)}
                                    >
                                      关联风险交接
                                    </Button>
                                  )}
                                </>
                              ),
                            },
                          ]}
                        />
                      </Card>
                    ),
                  },
                  {
                    key: 'handover',
                    label: '风险交接与回执',
                    children: (
                      <Card title="接收、专业复核与护士复看">
                        <Notice
                          warning
                          title="通知送达只表示消息送达。每个责任人实际办理后才追加接收或处理证据。"
                        />
                        <CompactTable
                          dataSource={current?.handovers || []}
                          expandable={{
                            expandedRowRender: (r: Row) => (
                              <>
                                <p>{r.content?.facts}</p>
                                <p>{r.content?.handling}</p>
                                {r.observation && <ObservationFacts value={r.observation} />}
                                <EvidenceTimeline rows={r.events || r.content?.events || []} />
                              </>
                            ),
                          }}
                          columns={[
                            { title: '交接号', dataIndex: 'name' },
                            { title: '接收人', dataIndex: 'responsible_name' },
                            {
                              title: '事实发生时间',
                              render: (_: any, r: Row) => stamp(r.content?.occurred_at),
                            },
                            { title: '状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
                            {
                              title: '本人办理',
                              render: (_: any, r: Row) => (
                                <Space wrap>
                                  <Button disabled={!r.can_accept} onClick={() => open('accept', r)}>
                                    本人接收
                                  </Button>
                                  <Button disabled={!r.can_review} onClick={() => open('review', r)}>
                                    专业处理
                                  </Button>
                                  <Button disabled={!r.can_recheck} onClick={() => open('recheck', r)}>
                                    护理复看
                                  </Button>
                                </Space>
                              ),
                            },
                          ]}
                        />
                      </Card>
                    ),
                  },
                  { key: 'workload', label: '独立工作量', children: <Workload value={current?.workload} /> },
                ]}
              />
            </>
          )}
        </Loading>
      ) : (
        <>
          <Tabs
            activeKey={p.view}
            onChange={p.setView}
            items={[
              { key: 'all', label: '护理责任任务' },
              { key: 'verify', label: '待核对' },
              { key: 'mismatch', label: '核对异常' },
              { key: 'observations', label: '护理观察' },
              { key: 'handovers', label: '风险交接' },
              { key: 'workload', label: '护理工作量' },
            ]}
          />
          <QueryBar value={p.filters.search} onSearch={(search) => p.change({ search })}>
            <ClinicalDate
              aria-label="护理日期起"
              value={p.filters.starts_on}
              onChange={(v) => p.change({ starts_on: v })}
            />
            <ClinicalDate
              aria-label="护理日期止"
              value={p.filters.ends_on}
              onChange={(v) => p.change({ ends_on: v })}
            />
            <Select
              aria-label="护理责任范围"
              placeholder="本人责任"
              style={{ width: 150 }}
              value={p.filters.scope || (ctx.options?.capabilities?.manager ? 'visible' : 'mine')}
              onChange={(scope) => p.change({ scope })}
              options={[
                { value: 'mine', label: '本人责任' },
                { value: 'visible', label: '授权可见范围' },
              ]}
            />
            <Button onClick={p.list.reload}>刷新</Button>
          </QueryBar>
          <Loading busy={p.list.busy} error={p.list.error} retry={p.list.reload}>
            {p.view === 'workload' ? (
              <Workload value={p.list.data} />
            ) : (
              <Card title="护理责任与协作清单">
                <CompactTable
                  dataSource={p.list.data?.rows || []}
                  columns={[
                    { title: '患者', dataIndex: 'patient_name' },
                    { title: '护理任务 / 记录', dataIndex: 'name' },
                    { title: '项目', render: (_: any, r: Row) => r.therapy_type || r.title },
                    {
                      title: '责任人员',
                      render: (_: any, r: Row) =>
                        r.assigned_name || r.author_name || r.responsible_name || '—',
                    },
                    {
                      title: '时间',
                      render: (_: any, r: Row) => stamp(r.due_at || r.content?.observed_at || r.creation),
                    },
                    { title: '状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
                    {
                      title: '操作',
                      render: (_: any, r: Row) => (
                        <Button
                          type="link"
                          onClick={() => p.open(r.nursing_task || r.content?.task || r.source_name || r.name)}
                        >
                          核对与办理
                        </Button>
                      ),
                    },
                  ]}
                />
                <PaginationBar data={p.list.data} page={p.page} onChange={p.setPage} />
              </Card>
            )}
          </Loading>
        </>
      )}
      <ClinicalDrawer
        title={titles[pane] || '护理办理'}
        open={!!pane}
        form={form}
        onClose={close}
        draft={pane === 'observation' ? () => observation(false) : undefined}
        footer={
          <Space>
            {pane === 'observation' && (
              <Button loading={c.writing} onClick={() => observation(false)}>
                暂存护理草稿
              </Button>
            )}
            {output?.download_url ? (
              <Button type="primary" href={output.download_url}>
                打开受控打印文件
              </Button>
            ) : (
              <Button type="primary" loading={c.writing} onClick={submit}>
                {pane === 'check'
                  ? '保存逐项核对结果'
                  : pane === 'print'
                    ? '生成护理条码打印文件'
                    : pane === 'observation'
                      ? '保存正式护理观察'
                      : '确认提交'}
              </Button>
            )}
          </Space>
        }
      >
        <Form form={form} layout="vertical" onValuesChange={() => c.setDirty(true)}>
          {pane === 'check' && (
            <>
              <Notice
                warning={!current?.his_connected}
                title={
                  current?.his_connected
                    ? '逐项核对本次医嘱。发现不一致须保存异常并交接，不能强行通过。'
                    : 'HIS 未接通。请按院内原始来源核对当前康复医嘱；未核实项选择待核实。'
                }
              />
              <TaskFacts task={task} order={current?.order} />
              {[
                ['identity_checked', '患者与本次就诊身份'],
                ['project_checked', '医嘱项目及版本'],
                ['frequency_checked', '频次与有效范围'],
              ].map(([name, label]) => (
                <Form.Item key={name} name={name} label={label} rules={required}>
                  <Select
                    options={[
                      { value: 1, label: '已逐项核对一致' },
                      { value: 0, label: '存在不一致 / 尚未核实' },
                    ]}
                  />
                </Form.Item>
              ))}
              <TextAreaField name="note" label="核对依据与不一致说明" />
              <Button
                onClick={async () => {
                  const v = await form.validateFields();
                  await c.perform('nursing_check', {
                    nursing_task: nursing?.name,
                    expected_modified: nursing?.modified,
                    identity_checked: v.identity_checked,
                    project_checked: v.project_checked,
                    frequency_checked: v.frequency_checked,
                    note: v.note || '',
                  });
                  c.setDirty(false);
                  p.refresh();
                  open('handover');
                }}
              >
                保存核对结果并填写风险交接
              </Button>
            </>
          )}
          {pane === 'observation' && (
            <>
              <div className="treatment-support-form-grid">
                <Form.Item name="observed_at" label="实际观察时间" rules={required}>
                  <ClinicalDate time />
                </Form.Item>
                <Form.Item name="phase" label="观察阶段" rules={required}>
                  <Select
                    options={[
                      { value: 'Before', label: '治疗前' },
                      { value: 'During', label: '治疗中' },
                      { value: 'After', label: '治疗后' },
                    ]}
                  />
                </Form.Item>
              </div>
              <TextAreaField name="facts" label="观察事实与患者主诉" />
              <Card size="small" title="生命体征（有实际测量时填写）">
                <div className="treatment-support-form-grid">
                  {(
                    [
                      ['temperature', '体温（℃）'],
                      ['pulse', '脉搏（次/分）'],
                      ['respiration', '呼吸（次/分）'],
                      ['systolic', '收缩压（mmHg）'],
                      ['diastolic', '舒张压（mmHg）'],
                      ['spo2', '血氧饱和度（%）'],
                    ] as const
                  ).map(([name, label]) => (
                    <Form.Item<{ vitals: Record<string, number> }>
                      key={name}
                      name={['vitals', name]}
                      label={label}
                    >
                      <InputNumber style={{ width: '100%' }} />
                    </Form.Item>
                  ))}
                </div>
              </Card>
              <TextAreaField
                name="late_reason"
                label="补录原因与原始依据（非即时记录时必填）"
                required={false}
              />
              <Notice title="录入时间由系统独立留存，观察不替代治疗执行；未填写的生命体征不自动补零。" />
            </>
          )}
          {pane === 'handover' && (
            <>
              <Form.Item name="observation" label="关联护理观察">
                <Select
                  allowClear
                  options={current?.observations
                    ?.filter((r: Row) => r.status !== 'Draft')
                    .map((r: Row) => ({
                      value: r.name,
                      label: `${stamp(r.content?.observed_at)} · ${r.name}`,
                    }))}
                />
              </Form.Item>
              <Form.Item name="occurred_at" label="事实发生时间" rules={required}>
                <ClinicalDate time />
              </Form.Item>
              <TextAreaField name="facts" label="具体异常事实与来源" />
              <TextAreaField name="handling" label="已采取处理与待交接事项" />
              <Form.Item name="recipient" label="实际接收医师" rules={required}>
                <StaffPicker
                  company={nursing?.company || ''}
                  patient={nursing?.patient}
                  encounter={current?.encounter_key || ctx.encounter}
                  professional
                />
              </Form.Item>
              <Notice title="提交后进入待接收，接收、专业处理与护理复看分别由本人完成。" />
            </>
          )}
          {['accept', 'review', 'recheck'].includes(pane) && (
            <>
              <p>{target?.content?.facts}</p>
              <p>{target?.content?.handling}</p>
              <TextAreaField
                name="note"
                label={
                  pane === 'review'
                    ? '专业复核及实际处理意见'
                    : pane === 'recheck'
                      ? '护理复看事实与结果'
                      : '本人接收说明'
                }
              />
              <Form.Item
                name="acknowledged"
                valuePropName="checked"
                rules={[
                  { validator: (_, v) => (v ? Promise.resolve() : Promise.reject(new Error('请本人确认'))) },
                ]}
              >
                <Checkbox>本人已核对原事实，确认保存本次实际办理记录</Checkbox>
              </Form.Item>
            </>
          )}
          {pane === 'print' && (
            <>
              <Notice title="条码绑定当前就诊及原医嘱版本，打印不改变核对、治疗或费用状态。" />
              <TaskFacts task={task} order={current?.order} />
              <Form.Item name="copies" label="打印份数" rules={required}>
                <InputNumber min={1} max={10} />
              </Form.Item>
              <Form.Item name="mask" label="身份字段" rules={required}>
                <Select
                  options={[
                    { value: 'code_only', label: '仅患者编码' },
                    { value: 'full', label: '姓名与患者编码' },
                  ]}
                />
              </Form.Item>
              <TextAreaField name="purpose" label="本次打印用途" />
              <TextAreaField name="reprint_reason" label="重打原因（重打时填写）" required={false} />
              <PreviewEvidence value={preview} />
              {output?.download_url && (
                <Notice title="文件已生成，打开时重新校验当前授权。请在打印预览中确认打印机；本系统不会提前标记物理打印成功。" />
              )}
            </>
          )}
        </Form>
      </ClinicalDrawer>
    </div>
  );
}
function ObservationFacts({ value }: { value: Row }) {
  const v = value.content || {};
  const labels: Record<string, string> = {
    temperature: '体温（℃）',
    pulse: '脉搏（次/分）',
    respiration: '呼吸（次/分）',
    systolic: '收缩压（mmHg）',
    diastolic: '舒张压（mmHg）',
    spo2: '血氧饱和度（%）',
  };
  return (
    <Descriptions
      bordered
      size="small"
      column={{ xs: 1, sm: 2 }}
      items={[
        { key: 'fact', label: '原始观察事实', children: v.facts || '尚未填写' },
        { key: 'late', label: '补录原因与原始依据', children: v.late_reason || '未登记补录原因' },
        { key: 'actual', label: '实际观察时间', children: stamp(v.observed_at) },
        { key: 'entry', label: '系统录入时间', children: stamp(value.creation) },
        ...Object.entries(v.vitals || {}).map(([key, number]) => ({
          key,
          label: labels[key] || key,
          children: String(number),
        })),
      ]}
    />
  );
}
function checkLabel(value: any) {
  return value === 1 || value === true ? '本次已核对一致' : value === 0 ? '不一致 / 待核实' : '尚未核对';
}
function phase(value: any) {
  return ({ Before: '治疗前', During: '治疗中', After: '治疗后' } as Row)[value] || '未记录';
}
function Workload({ value }: { value?: Row }) {
  return (
    <Card title="护理与治疗工作量分开核对">
      <Notice
        title={value?.basis || '按实际责任、业务类型与唯一记录编号分别计数；护理核对与观察不叠加为治疗次数。'}
      />
      <div className="treatment-support-metrics">
        {(value?.summary || []).map((r: Row) => (
          <Card size="small" key={r.kind || r.name}>
            <Statistic title={r.label || r.title} value={r.count} />
          </Card>
        ))}
      </div>
      <CompactTable
        dataSource={value?.rows || []}
        columns={[
          { title: '记录类型', render: (_: any, r: Row) => r.label || r.kind },
          { title: '唯一记录', dataIndex: 'name' },
          { title: '实际责任人', render: (_: any, r: Row) => r.actor_name || r.author_name },
          { title: '发生时间', render: (_: any, r: Row) => stamp(r.occurred_at || r.creation) },
          { title: '统计类别', render: (_: any, r: Row) => r.category || r.label },
        ]}
      />
    </Card>
  );
}

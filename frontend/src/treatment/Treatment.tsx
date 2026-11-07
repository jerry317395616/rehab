import { useLocation, useModel } from '@umijs/max';
import {
  Alert,
  App,
  Card,
  Checkbox,
  Descriptions,
  Form,
  Input,
  InputNumber,
  Radio,
  Select,
  Space,
  Steps,
  Tabs,
  Tag,
  Timeline,
  Typography,
} from 'antd';
import dayjs from 'dayjs';
import { useEffect, useRef, useState } from 'react';
import { clearEncrypted, readEncrypted, saveEncrypted } from '../clinical/offline';
import { Button, ClinicalDate, PaginationBar, required, StaffPicker } from '../clinical/shared';
import { MedicalTemplateInput, medicalTemplateForSave } from '../components/MedicalTemplateInput';
import { ClinicalDrawer, CompactTable, Loading, text, useClinical, useRemote } from '../patient/shared';
import type { Bootstrap, Row } from '../services/types';
import { type Context, Feedback, IdentityStrip, preview, rowsOf, StateTag, T } from './workbenchA';
import './schedule.css';

const draftFields = [
  'time_mode',
  'actual_end',
  'entry_reason',
  'amount',
  'unit',
  'result',
  'reaction',
  'medical_template',
];
export function Treatment(ctx: Context) {
  const c = useClinical();
  const location = useLocation();
  const { message } = App.useApp();
  const { initialState } = useModel('@@initialState');
  const actor = (initialState as Bootstrap)?.user || '';
  const query = new URLSearchParams(location.search);
  const selected = query.get('record') || query.get('task') || '';
  const [date, setDate] = useState(ctx.options?.date || dayjs().format('YYYY-MM-DD'));
  const [tab, setTab] = useState('');
  const [scope, setScope] = useState(() =>
    actor === 'Administrator' || (initialState as Bootstrap)?.roles?.includes('Rehab Manager')
      ? 'visible'
      : 'mine',
  );
  const [project, setProject] = useState<string>();
  const [page, setPage] = useState(1);
  const [bedside, setBedside] = useState(false);
  const [pane, setPane] = useState('');
  const supplementOpened = useRef('');
  const [receipt, setReceipt] = useState<Row>();
  const [form] = Form.useForm();
  const [episode, setEpisode] = useState(ctx.episode);
  // biome-ignore lint/correctness/useExhaustiveDependencies: clear a locally chosen episode when its patient or encounter changes, including to a blank episode.
  useEffect(() => {
    setEpisode(ctx.episode);
  }, [ctx.patient, ctx.encounter, ctx.episode]);
  const [phrase, setPhrase] = useState('');
  const [localDraft, setLocalDraft] = useState<Row>();
  const [offlineSaved, setOfflineSaved] = useState(false);
  const [mergeChoices, setMergeChoices] = useState<Record<string, string>>({});
  const [online, setOnline] = useState(navigator.onLine);
  const list = useRemote(
    () =>
      T('queue', {
        menu: '03',
        filters: {
          date,
          tab,
          view: tab || (scope === 'mine' ? 'mine' : 'visible'),
          scope,
          therapy_type: project,
          patient: ctx.patient,
          encounter: ctx.encounter === 'current' ? '' : ctx.encounter,
          episode: ctx.episode,
          care_setting: bedside ? 'Bedside' : '',
        },
        page,
      }),
    [date, tab, scope, project, ctx.patient, ctx.encounter, ctx.episode, page, bedside],
  );
  const detail = useRemote(
    () =>
      selected
        ? T('detail', { menu: '03', name: selected, episode: episode || ctx.episode })
        : Promise.resolve(undefined),
    [selected, episode],
  );
  const d = detail.data;
  const task = d?.task;
  const runInfo = d?.run || {};
  const run = runInfo.execution;
  const onsite = d?.onsite || {};
  const effectiveEpisode = episode || d?.episode || ctx.episode;
  useEffect(() => {
    const update = () => setOnline(navigator.onLine);
    window.addEventListener('online', update);
    window.addEventListener('offline', update);
    return () => {
      window.removeEventListener('online', update);
      window.removeEventListener('offline', update);
    };
  }, []);
  // biome-ignore lint/correctness/useExhaustiveDependencies: changing the selected task clears prior patient input.
  useEffect(() => {
    setPane('');
    setReceipt(undefined);
    setLocalDraft(undefined);
    setOfflineSaved(false);
    setPhrase('');
    setMergeChoices({});
    form.resetFields();
  }, [selected, form]);
  const show = (row: Row) => {
    const q = new URLSearchParams(location.search);
    q.set('record', row.name);
    q.delete('task');
    q.delete('action');
    c.go(`/04/03?${q}`);
  };
  const open = (mode: string) => {
    setPane(mode);
    setReceipt(undefined);
    form.resetFields();
    if (mode === 'supplement') {
      const prior = [...(d?.supplements || [])]
        .filter((r: Row) => r.kind === 'LateEntry')
        .sort((a: Row, b: Row) => b.revision - a.revision)[0];
      if (prior && ['Returned', 'Rejected'].includes(prior.status))
        form.setFieldsValue({ ...prior.content, reviewer: prior.reviewer, previous: prior.name });
    }
    if (mode === 'finish')
      form.setFieldsValue({
        ...runInfo.draft?.content,
        medical_template_applied: runInfo.draft?.content?.medical_template,
        time_mode: runInfo.draft?.content?.time_mode || 'Now',
      });
  };
  useEffect(() => {
    if (query.get('action') === 'supplement' && d?.can_supplement && supplementOpened.current !== selected) {
      supplementOpened.current = selected;
      open('supplement');
    }
  });
  const payload = () => ({
    name: task.name,
    expected_modified: task.modified,
    episode: effectiveEpisode,
    patient: task.patient,
    encounter: d?.visit?.key,
  });
  const perform = async (action: string, data: Row) => {
    const result = await c.perform(action, data);
    setReceipt(result);
    c.setDirty(false);
    detail.reload();
    list.reload();
    return result;
  };
  const saveDraft = async () => {
    const raw = form.getFieldsValue(true);
    const content = Object.fromEntries(draftFields.map((key) => [key, String(raw[key] ?? '')]));
    content.medical_template = medicalTemplateForSave(form, 'result') || '';
    content.time_mode = content.time_mode || 'Now';
    await perform('execution_draft_save', {
      name: task.name,
      expected_modified: run.modified,
      form_kind: 'End',
      content_json: JSON.stringify(content),
      draft_revision: runInfo.draft?.name || '',
    });
  };
  useEffect(() => {
    if (pane === 'finish' && run?.status === 'Running') c.registerDraft(saveDraft);
    else c.registerDraft(undefined);
    return () => c.registerDraft(undefined);
  });
  const submit = async () => {
    const v = await form.validateFields();
    let result: Row | undefined;
    if (pane === 'claim') result = await perform('execution_claim', { ...payload(), note: v.note || '' });
    if (pane === 'identity')
      result = await perform('execution_identity', {
        ...payload(),
        ...v,
        face_confirmed: v.face_confirmed ? 1 : 0,
        task_id: task.name,
        episode_id: effectiveEpisode,
        encounter: d?.visit?.key,
      });
    if (pane === 'risk')
      result = await perform('execution_risk', {
        ...payload(),
        identity_check: onsite.identity?.name,
        keys: v.keys || [],
        onsite_clear: v.onsite_clear ? 1 : 0,
      });
    if (pane === 'start')
      result = await perform('execution_start', {
        ...payload(),
        identity_check: onsite.identity?.name,
        risk_check: onsite.risk_check?.name,
        actual_location: v.actual_location,
        location_confirmed: v.location_confirmed ? 1 : 0,
      });
    if (pane === 'observe')
      result = await perform('execution_observe', {
        name: task.name,
        expected_modified: run.modified,
        content: v.content,
      });
    if (pane === 'finish')
      result = await perform('execution_finish', {
        name: task.name,
        expected_modified: run.modified,
        ...v,
        amount: String(v.amount),
        time_mode: v.time_mode || 'Now',
        actual_end: v.time_mode === 'Recorded' ? v.actual_end : '',
        entry_reason: v.time_mode === 'Recorded' ? v.entry_reason : '',
        draft_revision: runInfo.draft?.name || '',
        medical_template: medicalTemplateForSave(form, 'result'),
      });
    if (pane === 'supplement')
      result = await perform('execution_supplement', { ...payload(), ...v, amount: String(v.amount) });
    if (pane === 'patient')
      result = await perform('execution_patient_confirm', {
        ...payload(),
        status: v.mode,
        reason: v.reason || '',
        execution: run?.name,
      });
    if (result?.validation_errors) {
      form.setFields(result.validation_errors.map((e: Row) => ({ name: e.field, errors: [e.message] })));
      c.setDirty(true);
    }
  };
  const saveOffline = async () => {
    if (!task || !actor) throw new Error('请选择本人任务。');
    await saveEncrypted(actor, `treatment:${task.name}`, phrase, {
      task: task.name,
      episode: effectiveEpisode,
      version: run?.modified,
      base: runInfo.draft?.content || {},
      content: form.getFieldsValue(true),
      saved_at: new Date().toISOString(),
    });
    setOfflineSaved(true);
    message.success('现场草稿已加密保存在本设备，尚未同步。');
  };
  const recoverOffline = async () => {
    const value = await readEncrypted(actor, `treatment:${task.name}`, phrase);
    if (value.task !== task.name || value.episode !== effectiveEpisode)
      throw new Error('草稿与本次任务或疗程不一致。');
    const current = await T('detail', { menu: '03', name: task.name, episode: effectiveEpisode });
    if (current.run?.execution?.status !== 'Running')
      throw new Error('服务器已结束或锁定此记录，请调阅原执行，不能覆盖。');
    setLocalDraft(value);
    setMergeChoices({});
    detail.reload();
  };
  const mergeOffline = () => {
    if (!localDraft) return;
    const remote = runInfo.draft?.content || {};
    const merged: Row = {};
    for (const field of draftFields) {
      const base = String(localDraft.base?.[field] ?? '');
      const local = String(localDraft.content?.[field] ?? '');
      const server = String(remote[field] ?? '');
      const conflict = local !== server && local !== base && server !== base;
      if (conflict && !mergeChoices[field]) throw new Error('请逐项选择冲突字段的保留内容。');
      merged[field] = conflict
        ? mergeChoices[field] === 'local'
          ? local
          : server
        : local === base
          ? server
          : local;
    }
    const paired = [localDraft.content, remote].some(
      (source) =>
        String(source?.medical_template || '') === merged.medical_template &&
        String(source?.result || '') === merged.result,
    );
    form.setFieldsValue({
      ...merged,
      medical_template_applied: paired ? merged.medical_template : undefined,
    });
    c.setDirty(true);
    setLocalDraft(undefined);
    message.info('已填入核对后的草稿，请再次核对并提交。');
  };
  const steps =
    run?.status === 'Ended'
      ? 4
      : run?.status === 'Running'
        ? 3
        : onsite.risk_check
          ? 2
          : onsite.identity
            ? 1
            : 0;
  return (
    <div className={`v9-main ${bedside ? 'v9-mobile-execution' : ''}`} data-testid="treatment-workstation">
      <Tabs
        activeKey={tab}
        onChange={(v) => {
          setTab(v);
          setPage(1);
        }}
        items={[
          ['', '当前任务'],
          ['pending', '待领取'],
          ['running', '执行中'],
          ['unfinished', '待处理'],
          ['completed', '已完成'],
        ].map(([key, label]) => ({ key: key || '', label }))}
      />
      <div className="v9-toolbar">
        <ClinicalDate value={date} onChange={setDate} />
        <Select
          value={scope}
          onChange={setScope}
          options={[
            { value: 'mine', label: '本人责任任务' },
            { value: 'visible', label: '授权可见任务' },
          ]}
        />
        <Select
          aria-label="筛选治疗项目"
          placeholder="筛选治疗项目"
          allowClear
          popupMatchSelectWidth={440}
          showSearch={{ optionFilterProp: 'label' }}
          value={project}
          options={list.data?.projects || []}
          style={{ minWidth: 220 }}
          onChange={(value) => {
            setProject(value);
            setPage(1);
          }}
        />
        <Checkbox checked={bedside} onChange={(e) => setBedside(e.target.checked)}>
          床旁移动视图
        </Checkbox>
        <Button onClick={() => list.reload()}>刷新任务</Button>
      </div>
      <Loading busy={list.busy} error={list.error}>
        <Card title="我的治疗任务">
          <CompactTable
            rows={rowsOf(list.data)}
            rowSelection={{
              type: 'radio',
              selectedRowKeys: selected ? [selected] : [],
              onChange: (_: any, r: Row[]) => r[0] && show(r[0]),
            }}
            columns={[
              { title: '任务', dataIndex: 'name' },
              { title: '患者', dataIndex: 'patient_name' },
              {
                title: '项目',
                render: (_: unknown, row: Row) => (
                  <Space size={4} wrap>
                    {row.therapy_type}
                    {row.tcm?.category_name && <Tag color="processing">{row.tcm.category_name}</Tag>}
                  </Space>
                ),
              },
              { title: '计划时间', render: (_: any, r: Row) => r.starts_at?.slice(11, 16) },
              { title: '状态', render: (_: any, r: Row) => r.state_label || <StateTag value={r.status} /> },
              { title: '责任人', dataIndex: 'assigned_to_name' },
              {
                title: '操作',
                render: (_: any, r: Row) => (
                  <Button type="link" onClick={() => show(r)}>
                    执行前核验
                  </Button>
                ),
              },
            ]}
          />
          <PaginationBar data={list.data} page={page} onChange={setPage} />
        </Card>
      </Loading>
      {selected && (
        <Loading busy={detail.busy} error={detail.error}>
          {d && (
            <>
              <IdentityStrip data={d} />
              {task?.tcm?.category_name && <Tag color="processing">{task.tcm.category_name}</Tag>}
              {!online && (
                <Alert
                  showIcon
                  type="warning"
                  message="网络不可用：开始、提交、签署均暂停。现场输入可保存为本设备加密草稿。"
                />
              )}
              <Steps
                size="small"
                current={steps}
                items={['任务责任', '身份核验', '风险核验', '实际执行', '结束与签署'].map((title) => ({
                  title,
                }))}
              />
              <div className="v9-toolbar">
                <span>本次康复疗程</span>
                <Select
                  style={{ minWidth: 240 }}
                  value={effectiveEpisode || undefined}
                  onChange={setEpisode}
                  options={(d.episodes || []).map((r: Row) => ({
                    value: r.name,
                    label: `${r.title || r.name} · ${text(r.status)}`,
                  }))}
                />
                <StateTag value={run?.status || task.status} />
              </div>
              <div className="v9-two-columns">
                <Card title={run ? '实际执行与观察' : '患者任务与有效医嘱'}>
                  <Descriptions
                    column={1}
                    items={[
                      { key: 'task', label: '任务', children: task.name },
                      {
                        key: 'order',
                        label: '医嘱',
                        children: (
                          <>
                            {task.rehab_order} <StateTag value={d.order?.status} />
                            <div>版本更新 {d.order?.modified || '待核对'}</div>
                          </>
                        ),
                      },
                      { key: 'owner', label: '责任治疗师', children: d.responsible_name },
                      ...(run?.mentor_name
                        ? [{ key: 'mentor', label: '当次带教老师', children: run.mentor_name }]
                        : []),
                      { key: 'plan', label: '计划时段', children: `${task.starts_at} — ${task.ends_at}` },
                      { key: 'start', label: '实际开始', children: run?.actual_start || '尚未开始' },
                      { key: 'end', label: '实际结束', children: run?.actual_end || '尚未登记' },
                      {
                        key: 'quantity',
                        label: '实际量',
                        children: run ? `${run.amount ?? '待记录'} ${run.unit || ''}` : '—',
                      },
                    ]}
                  />
                  <Timeline
                    items={(runInfo.observations || []).map((r: Row) => ({
                      key: r.name,
                      children: (
                        <>
                          <b>
                            {r.observed_at} · {r.actor_name}
                          </b>
                          <p>{r.content}</p>
                        </>
                      ),
                    }))}
                  />
                  {run?.reaction && <Typography.Paragraph>患者反应：{run.reaction}</Typography.Paragraph>}
                  {run?.medical_template_snapshot && (
                    <Alert
                      type="info"
                      title={`生成模板 ${run.medical_template_snapshot.title} V${run.medical_template_snapshot.revision}`}
                    />
                  )}
                </Card>
                <Card title="当次风险、核验与临床条件">
                  <Alert
                    showIcon
                    type={onsite.clinical_ready ? 'info' : 'warning'}
                    message={
                      onsite.reason || task.execution?.reason || d.preflight_notice || '核对本次现场信息'
                    }
                  />
                  <Descriptions
                    column={1}
                    items={[
                      { key: 'qualification', label: '岗位资质', children: d.qualification?.reason },
                      {
                        key: 'identity',
                        label: '身份核验',
                        children: onsite.identity
                          ? `${onsite.identity.checked_at} · ${onsite.identity.actor_name}`
                          : '待核对',
                      },
                      {
                        key: 'risk',
                        label: '风险核验',
                        children: onsite.risk_check
                          ? `${onsite.risk_check.checked_at} · ${onsite.risk_check.actor_name}`
                          : '待核对',
                      },
                      { key: 'allergy', label: '过敏来源', children: onsite.risk?.allergies || '执行前核对' },
                    ]}
                  />
                  {onsite.risk?.checks?.map((r: Row) => (
                    <p key={r.key}>
                      {r.label || r.title || r.key}：{r.text || r.value || r.note || r.finding}
                    </p>
                  ))}
                  {run?.clinical_notice && <Alert type="warning" message={run.clinical_notice} />}
                  {(d.specialty_records || []).map((item: Row) => (
                    <p key={item.name}>
                      <Button
                        type="link"
                        onClick={() =>
                          c.go(
                            `/05/${item.menu}?view=${({ '01': '11', '02': '09', '03': '08', '05': '10' } as Row)[item.menu] || '01'}&record=${encodeURIComponent(item.name)}`,
                          )
                        }
                      >
                        {item.title}
                      </Button>
                      {item.result}
                    </p>
                  ))}
                </Card>
              </div>
              <div className="v9-footer">
                <Button disabled={!d.capabilities?.can_accept || !online} onClick={() => open('claim')}>
                  领取任务
                </Button>
                <Button
                  disabled={!onsite.can_verify || !effectiveEpisode || !online || !!run}
                  onClick={() => open('identity')}
                >
                  患者任务二次核对
                </Button>
                <Button disabled={!onsite.identity || !online || !!run} onClick={() => open('risk')}>
                  风险逐项核验
                </Button>
                <Button
                  type="primary"
                  disabled={!onsite.risk_check || !online || !!run}
                  onClick={() => open('start')}
                >
                  开始{bedside ? '床旁' : ''}治疗
                </Button>
                <Button disabled={!runInfo.can_record} onClick={() => open('observe')}>
                  暂存过程观察
                </Button>
                <Button disabled={!runInfo.can_record} type="primary" onClick={() => open('finish')}>
                  结束并登记实际量
                </Button>
                <Button
                  onClick={() =>
                    c.go(
                      `/04/04?task=${encodeURIComponent(task.name)}&p=${encodeURIComponent(task.patient)}&enc=${encodeURIComponent(d.visit?.key || '')}&ep=${encodeURIComponent(effectiveEpisode || '')}`,
                    )
                  }
                >
                  未完成 / 中断并交接
                </Button>
                <Button disabled={!d.can_supplement} onClick={() => open('supplement')}>
                  跨日补录复核
                </Button>
              </div>
              {run && (
                <Card title="签署、患者确认、归档与费用">
                  <Alert
                    showIcon
                    message="执行事实、本人签署、患者确认、归档与费用分别跟踪。费用失败不回退已完成治疗。"
                  />
                  <Descriptions
                    column={{ xs: 1, md: 3 }}
                    items={[
                      { key: 'run', label: '执行流水', children: run.name },
                      {
                        key: 'signature',
                        label: '本人签署',
                        children: <StateTag value={d.documents?.document?.status || '待本人签署核对'} />,
                      },
                      {
                        key: 'patient',
                        label: '患者确认',
                        children: (
                          <StateTag
                            value={
                              d.supplements?.find((r: Row) => r.kind === 'PatientConfirmation')?.status ||
                              '待患者本人确认'
                            }
                          />
                        ),
                      },
                      {
                        key: 'archive',
                        label: '档案回执',
                        children: <StateTag value={d.documents?.archive?.label || '归档回执待核对'} />,
                      },
                      {
                        key: 'fee',
                        label: '费用状态',
                        children: <StateTag value={d.documents?.fee?.label || '费用结果待独立核对'} />,
                      },
                      {
                        key: 'fee_intent',
                        label: '费用核对意图',
                        children: d.fee_intent
                          ? `${d.fee_intent.name} · 未计费，待签署及费用核对`
                          : '尚无已登记的费用核对意图',
                      },
                    ]}
                  />
                  <Space wrap>
                    <Button onClick={() => open('patient')}>患者确认及无法确认说明</Button>
                    <Button
                      onClick={async () =>
                        setReceipt(
                          await perform('execution_signature_request', { ...payload(), execution: run.name }),
                        )
                      }
                    >
                      进入本人签署
                    </Button>
                    <Button onClick={() => c.go(`/04/06?task=${encodeURIComponent(task.name)}`)}>
                      执行记录与原始回执
                    </Button>
                    <Button
                      onClick={async () => setReceipt(await preview('03', 'signature', { name: task.name }))}
                    >
                      核对签署与费用来源
                    </Button>
                  </Space>
                  <Feedback value={receipt} />
                </Card>
              )}
            </>
          )}
        </Loading>
      )}
      <ClinicalDrawer
        open={!!pane}
        onClose={() => setPane('')}
        title={
          {
            claim: '领取当前任务',
            identity: '治疗前患者任务二次核对',
            risk: '风险注意事项与授权确认',
            start: '确认实际开始治疗',
            observe: '治疗过程观察',
            finish: '结束治疗并记录实际量',
            supplement: '跨日补录与实际时间说明',
            patient: '患者本人确认与无法确认说明',
          }[pane] || ''
        }
      >
        <IdentityStrip data={d} />
        <Form
          form={form}
          layout="vertical"
          className="v9-clinical-form"
          onValuesChange={() => {
            c.setDirty(true);
            setReceipt(undefined);
          }}
        >
          {pane === 'claim' && (
            <>
              <Alert
                showIcon
                message={d?.qualification?.reason || '提交时重查当前责任、岗位资质和任务版本。'}
              />
              <Form.Item name="note" label="责任确认说明">
                <Input.TextArea rows={3} />
              </Form.Item>
              <Form.Item
                name="ack"
                valuePropName="checked"
                rules={[
                  {
                    validator: (_, v) =>
                      v ? Promise.resolve() : Promise.reject(new Error('请确认本人责任')),
                  },
                ]}
              >
                <Checkbox>由本人承担本次治疗任务，已核对责任范围</Checkbox>
              </Form.Item>
            </>
          )}
          {pane === 'identity' && (
            <>
              <Alert
                showIcon
                message="签到不替代本次治疗核验。身份不符仅保存核验异常，不显示或写入其他患者资料。"
              />
              <Form.Item name="method" label="核验方式" initialValue="Manual" rules={required}>
                <Radio.Group
                  options={[
                    { value: 'Manual', label: '当面人工核对' },
                    { value: 'Code', label: '受控就诊码' },
                  ]}
                />
              </Form.Item>
              <Form.Item noStyle shouldUpdate>
                {() =>
                  form.getFieldValue('method') === 'Code' ? (
                    <Form.Item name="code" label="扫描当前就诊码" rules={required}>
                      <Input.Password autoComplete="off" visibilityToggle={false} />
                    </Form.Item>
                  ) : (
                    <>
                      <Form.Item name="patient_id" label="患者主索引 / 患者号" rules={required}>
                        <Input autoComplete="off" />
                      </Form.Item>
                      <Form.Item name="patient_name" label="患者本人姓名" rules={required}>
                        <Input autoComplete="off" />
                      </Form.Item>
                      <Form.Item name="note" label="人工核验原因与方式" rules={required}>
                        <Input.TextArea rows={3} />
                      </Form.Item>
                    </>
                  )
                }
              </Form.Item>
              <Form.Item
                name="face_confirmed"
                valuePropName="checked"
                rules={[
                  {
                    validator: (_, v) =>
                      v ? Promise.resolve() : Promise.reject(new Error('请完成当面核对')),
                  },
                ]}
              >
                <Checkbox>已核对本人、当前任务、就诊与医嘱</Checkbox>
              </Form.Item>
            </>
          )}
          {pane === 'risk' && (
            <>
              <Alert showIcon message="风险变化后须重新核对。禁止条件不能用已读确认解除。" />
              <Form.Item name="keys" label="本次风险清单" rules={required}>
                <Checkbox.Group
                  style={{ display: 'grid', gap: 12 }}
                  options={(onsite.risk?.checks || []).map((r: Row) => ({
                    value: r.key,
                    label: r.label || r.title || r.text || r.key,
                  }))}
                />
              </Form.Item>
              <Form.Item
                name="onsite_clear"
                valuePropName="checked"
                rules={[
                  {
                    validator: (_, v) =>
                      v ? Promise.resolve() : Promise.reject(new Error('请核对现场情况')),
                  },
                ]}
              >
                <Checkbox>已核查当前现场情况，无新增未处理风险或禁止条件</Checkbox>
              </Form.Item>
            </>
          )}
          {pane === 'start' && (
            <>
              <Alert
                showIcon
                message="实际开始采用本次在线确认的院内时间；落库成功后显示执行中。补录使用独立入口。"
              />
              <Form.Item name="actual_location" label="实际执行地点" rules={required}>
                <Input />
              </Form.Item>
              <Form.Item
                name="location_confirmed"
                valuePropName="checked"
                rules={[
                  {
                    validator: (_, v) =>
                      v ? Promise.resolve() : Promise.reject(new Error('请确认实际地点')),
                  },
                ]}
              >
                <Checkbox>本人已核对现场地点、身份、风险与当前任务</Checkbox>
              </Form.Item>
            </>
          )}
          {pane === 'observe' && (
            <>
              <Typography.Paragraph>
                实际开始：{run?.actual_start}。达到计划时长不会自动结束治疗。
              </Typography.Paragraph>
              <Form.Item name="content" label="观察内容与患者反应" rules={required}>
                <Input.TextArea rows={5} maxLength={4000} showCount />
              </Form.Item>
            </>
          )}
          {['finish', 'supplement'].includes(pane) && (
            <>
              <Alert
                showIcon
                message={
                  pane === 'supplement'
                    ? '独立补录申请保留实际、录入和复核时间，不补造当时在线身份核验或签署。已有执行时返回原记录。'
                    : '实际量须人工填写，不能以计划量替代。提交后签名与费用分别流转。'
                }
              />
              {pane === 'supplement' ? (
                <Form.Item name="actual_start" label="实际开始" rules={required}>
                  <ClinicalDate time />
                </Form.Item>
              ) : (
                <Form.Item name="time_mode" label="结束时间来源" initialValue="Now">
                  <Radio.Group
                    options={[
                      { value: 'Now', label: '现场结束，采用本次服务器时间' },
                      { value: 'Recorded', label: '补录已发生的实际结束' },
                    ]}
                  />
                </Form.Item>
              )}
              <Form.Item noStyle shouldUpdate>
                {() =>
                  pane === 'supplement' || form.getFieldValue('time_mode') === 'Recorded' ? (
                    <>
                      <Form.Item
                        name="actual_end"
                        label="实际结束"
                        rules={[
                          ...required,
                          {
                            validator: (_, v) =>
                              !v || !run?.actual_start || dayjs(v).isAfter(dayjs(run.actual_start))
                                ? Promise.resolve()
                                : Promise.reject(new Error('实际结束须晚于实际开始')),
                          },
                        ]}
                      >
                        <ClinicalDate time />
                      </Form.Item>
                      <Form.Item name="entry_reason" label="补录原因" rules={required}>
                        <Input.TextArea rows={3} />
                      </Form.Item>
                    </>
                  ) : null
                }
              </Form.Item>
              <Form.Item name="amount" label="实际执行量" rules={required}>
                <InputNumber min={0} stringMode style={{ width: '100%' }} />
              </Form.Item>
              <Form.Item name="unit" label="执行量单位" rules={required}>
                <Select
                  options={(runInfo.units || ['分钟', '次', '组']).map((value: string) => ({
                    value,
                    label: value,
                  }))}
                />
              </Form.Item>
              {pane === 'finish' && (
                <MedicalTemplateInput
                  form={form}
                  task={task?.name}
                  context={{
                    patient: task?.patient || '',
                    encounter: run?.encounter_key || '',
                    episode: effectiveEpisode,
                  }}
                  kind="Treatment"
                  field="result"
                  frozen={runInfo.draft?.medical_template_snapshot}
                  canChoose={run?.status === 'Running'}
                  disabled={!online || c.writing || !!c.pending}
                  changed={() => c.setDirty(true)}
                />
              )}
              <Form.Item name="result" label="完成情况与实际内容" rules={required}>
                <Input.TextArea rows={3} />
              </Form.Item>
              <Form.Item name="reaction" label="患者反应" rules={required}>
                <Input.TextArea rows={3} />
              </Form.Item>
              {pane === 'supplement' && (
                <Form.Item name="reviewer" label="独立临床复核人" rules={required}>
                  <StaffPicker company={task?.company || ctx.options?.context?.company} professional />
                </Form.Item>
              )}
              {pane === 'finish' && (
                <Card title="床旁加密草稿与联网核对">
                  <Input.Password
                    value={phrase}
                    onChange={(e) => setPhrase(e.target.value)}
                    placeholder="本设备草稿解锁口令，至少10个字符"
                    autoComplete="new-password"
                  />
                  <Space wrap style={{ marginTop: 12 }}>
                    <Button onClick={saveOffline}>保存现场加密草稿</Button>
                    <Button disabled={!online || !!c.pending} onClick={recoverOffline}>
                      联网核对本地草稿
                    </Button>
                    <Button
                      onClick={async () => {
                        await clearEncrypted(actor, `treatment:${task.name}`);
                        setOfflineSaved(false);
                        setLocalDraft(undefined);
                      }}
                    >
                      清除本设备草稿
                    </Button>
                  </Space>
                  {offlineSaved && <Alert type="warning" message="本地草稿待同步；尚未提交、签署或计费。" />}
                  {localDraft && (
                    <>
                      <Alert message="请核对当前服务器版本。原请求结果未知时先通过页面回执核查，不重复提交。" />
                      <CompactTable
                        rows={draftFields.map((field) => ({
                          name: field,
                          local: String(localDraft.content?.[field] ?? ''),
                          server: String(runInfo.draft?.content?.[field] ?? ''),
                          base: String(localDraft.base?.[field] ?? ''),
                        }))}
                        columns={[
                          { title: '字段', dataIndex: 'name' },
                          { title: '本地输入', dataIndex: 'local' },
                          { title: '服务器输入', dataIndex: 'server' },
                          {
                            title: '保留内容',
                            render: (_: any, r: Row) =>
                              r.local !== r.server && r.local !== r.base && r.server !== r.base ? (
                                <Radio.Group
                                  value={mergeChoices[r.name]}
                                  onChange={(e) =>
                                    setMergeChoices({ ...mergeChoices, [r.name]: e.target.value })
                                  }
                                  options={[
                                    { value: 'local', label: '本地' },
                                    { value: 'server', label: '服务器' },
                                  ]}
                                />
                              ) : (
                                '无冲突'
                              ),
                          },
                        ]}
                      />
                      <Button onClick={mergeOffline}>确认逐项合并到当前输入</Button>
                    </>
                  )}
                </Card>
              )}
            </>
          )}
          {pane === 'patient' && (
            <>
              <Alert
                showIcon
                message="治疗师不能代患者签名。可申请患者本人确认，或如实记录无法确认原因；本人电子签署独立办理。"
              />
              <Form.Item name="mode" label="患者确认处理" rules={required}>
                <Select
                  options={[
                    { value: 'requested', label: '请求患者本人确认' },
                    { value: 'unable', label: '患者无法确认' },
                  ]}
                />
              </Form.Item>
              <Form.Item name="reason" label="实际情况与无法确认原因" rules={required}>
                <Input.TextArea rows={4} />
              </Form.Item>
            </>
          )}
          <Feedback value={receipt} />
          {receipt?.matched === false && (
            <Alert
              type="error"
              showIcon
              message="身份不一致，禁止继续。清除扫描内容并重新当面核验。"
              action={
                <Button
                  onClick={() => {
                    form.resetFields();
                    setReceipt(undefined);
                  }}
                >
                  清除并重新核验
                </Button>
              }
            />
          )}
          <div className="v9-footer">
            <Button onClick={() => setPane('')}>返回</Button>
            {pane === 'finish' && (
              <Button disabled={!online || !!c.pending || !!receipt} onClick={saveDraft}>
                保存服务器草稿
              </Button>
            )}
            <Button
              type="primary"
              disabled={!online || c.writing || !!c.pending || (!!receipt && !receipt.validation_errors)}
              onClick={submit}
            >
              {pane === 'finish' ? '提交实际执行记录' : pane === 'supplement' ? '提交补录复核' : '确认保存'}
            </Button>
          </div>
        </Form>
      </ClinicalDrawer>
    </div>
  );
}

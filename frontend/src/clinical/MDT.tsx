import { useLocation, useModel } from '@umijs/max';
import { Card, Checkbox, Descriptions, Form, Input, Select, Space, Tabs, Typography } from 'antd';
import dayjs from 'dayjs';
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
  SourcePicker,
  StaffPicker,
  State,
  stamp,
  TextAreaField,
  t,
  useClinical,
  useRemote,
} from './shared';

export function MDT(ctx: ClinicalContext & { options?: Row }) {
  const c = useClinical();
  const { initialState } = useModel('@@initialState');
  const location = useLocation();
  const q = new URLSearchParams(location.search);
  const selected = q.get('record') || '';
  const [view, setView] = useState('meetings');
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState('');
  const [pane, setPane] = useState('');
  const [form] = Form.useForm();
  const [editing, setEditing] = useState<Row>();
  const [check, setCheck] = useState<Row>();
  const [summary, setSummary] = useState<Row>();
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new selected record resets its modal context.
  useEffect(() => {
    setPane('');
    form.resetFields();
    setCheck(undefined);
  }, [selected, form]);
  const [company, setCompany] = useState('');
  const institution = ctx.options?.context?.company || company || '';
  const [week, setWeek] = useState(() => dayjs(ctx.options?.date).startOf('week').add(1, 'day'));
  const list = useRemote(
    () =>
      C('queue', {
        menu: '06',
        filters: {
          view,
          patient: ctx.patient,
          encounter: ctx.encounter === 'current' ? '' : ctx.encounter,
          patient_episode: ctx.episode,
          company: institution,
          search,
        },
        page,
      }),
    [view, ctx.patient, ctx.encounter, ctx.episode, institution, search, page],
  );
  const source = useRemote(
    () => (selected ? C('detail', { menu: '06', name: selected }) : Promise.resolve(undefined)),
    [selected],
  );
  const calendar = useRemote(
    () =>
      view === 'calendar'
        ? C('preview', {
            menu: '06',
            action: 'calendar',
            data: {
              starts_at: week.format('YYYY-MM-DD 00:00:00'),
              ends_at: week.add(7, 'day').format('YYYY-MM-DD 00:00:00'),
              company: institution,
            },
          })
        : Promise.resolve(undefined),
    [view, week, institution],
  );
  const current = source.data as Row;
  const actionOwner = current?.responsible === initialState?.user;
  const actionManager = actionOwner || current?.author === initialState?.user;
  const show = (name: string) => {
    const query = new URLSearchParams(location.search);
    query.set('record', name);
    c.go(`/03/06?${query}`);
  };
  const open = (mode: string, value?: Row) => {
    setEditing(value || current);
    form.resetFields();
    setCheck(undefined);
    setPane(mode);
  };
  const saveMeeting = async (draft = false) => {
    const v = draft ? form.getFieldsValue(true) : await form.validateFields();
    const result = await c.perform('mdt_save', {
      patient: ctx.patient,
      encounter: ctx.encounter,
      episode: ctx.episode,
      name: editing?.name,
      expected_modified: editing?.modified,
      save_as_draft: draft,
      content: v,
    });
    c.setDirty(false);
    setPane('');
    list.reload();
    source.reload();
    show(result.name);
  };
  const completeContext = !!ctx.patient && ctx.encounter !== 'current' && !!ctx.episode;
  return (
    <div data-testid="clinical-mdt">
      {selected && source.error && (
        <Loading busy={false} error={source.error}>
          {null}
        </Loading>
      )}
      <Tabs
        activeKey={view}
        onChange={(v) => {
          setView(v);
          setPage(1);
        }}
        items={[
          { key: 'meetings', label: '病例与团队会议' },
          { key: 'calendar', label: '本周会议安排' },
          { key: 'actions', label: '会后责任任务' },
          { key: 'archive', label: '已归档会议' },
        ]}
      />
      <QueryBar
        onSearch={(s) => {
          setSearch(s);
          setPage(1);
        }}
      >
        <Select
          aria-label="多学科协作所属机构"
          placeholder="全部授权机构"
          allowClear
          disabled={!!ctx.options?.context?.company}
          value={institution || undefined}
          onChange={(value) => {
            setCompany(value || '');
            setPage(1);
          }}
          options={ctx.options?.companies?.map((r: Row) => ({ value: r.name, label: r.name }))}
        />
        <Button
          type="primary"
          disabled={!completeContext || !ctx.options?.capabilities.doctor}
          onClick={() => {
            open('meeting', {});
            form.setFieldsValue({ participants: [], case_pack: [] });
          }}
        >
          预约病例讨论
        </Button>
      </QueryBar>
      {current && (
        <Loading busy={source.busy} error={source.error}>
          <Card title={current.title} className="clinical-gap">
            <RecordIdentity record={current} />
            {current.kind === 'MDT' && (
              <>
                <Descriptions
                  column={2}
                  items={[
                    { key: 'host', label: '主持医师', children: current.responsible_name },
                    {
                      key: 'time',
                      label: '会议时间',
                      children: `${stamp(current.content.starts_at)} 至 ${stamp(current.content.ends_at)}`,
                    },
                    { key: 'location', label: '地点', children: current.content.location },
                    { key: 'objectives', label: '讨论目标', children: current.content.objectives },
                  ]}
                />
                <div className="clinical-section-actions">
                  {['Draft', 'Scheduled'].includes(current.status) &&
                    current.author === initialState?.user && (
                      <Button
                        onClick={() => {
                          open('meeting', current);
                          form.setFieldsValue(current.content);
                        }}
                      >
                        编辑会议预约
                      </Button>
                    )}
                  {current.status === 'Scheduled' && current.can_host && (
                    <Button type="primary" onClick={() => open('start')}>
                      开始会议
                    </Button>
                  )}
                  {current.status === 'In Progress' && (
                    <>
                      <Button type="primary" onClick={() => open('opinion')}>
                        本人专业意见
                      </Button>
                      {current.can_host && (
                        <>
                          <Button
                            onClick={() => {
                              open('minutes');
                              form.setFieldsValue({
                                conclusion: current.content.host_conclusion || '',
                                disagreements: current.content.disagreements || '',
                              });
                            }}
                          >
                            保存主持结论草稿
                          </Button>
                          <Button
                            onClick={() => {
                              open('decision');
                              form.setFieldsValue({
                                decisions: [],
                                conclusion: current.content.host_conclusion || '',
                                disagreements: current.content.disagreements || '',
                              });
                            }}
                          >
                            决策与责任任务分派
                          </Button>
                        </>
                      )}
                    </>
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
                      进入本人纪要签署
                    </Button>
                  )}
                  {current.can_host && (
                    <Button
                      onClick={() => {
                        open('summary');
                        const draft = current.summaries?.find(
                          (r: Row) => r.status === 'Draft' && r.author === initialState?.user,
                        );
                        setSummary(draft);
                        form.setFieldsValue(draft?.content || {});
                      }}
                    >
                      独立协作小结
                    </Button>
                  )}
                  <Button onClick={source.reload}>刷新实际办理结果</Button>
                </div>
                <Card size="small" title="会前病例资料包与冻结版本" className="clinical-gap">
                  <Typography.Paragraph>{current.content.clinical_summary}</Typography.Paragraph>
                  <CompactTable
                    dataSource={current.case_pack || []}
                    rowKey={(r: Row) => r.frozen.name}
                    columns={[
                      { title: '原始资料', render: (_: any, r: Row) => r.frozen.name },
                      { title: '冻结时来源更新时间', render: (_: any, r: Row) => stamp(r.frozen.modified) },
                      {
                        title: '当前核对',
                        render: (_: any, r: Row) =>
                          r.changed ? '来源更新或授权变化，原快照保留' : '与原冻结依据一致',
                      },
                    ]}
                  />
                  <Notice title="病例资料保留当时版本，源数据更新不会自动替换会议依据；邀请不扩大患者资料权限。" />
                </Card>
                <Card size="small" title="各专业本人意见与分歧" className="clinical-gap">
                  <CompactTable
                    dataSource={current.opinions || []}
                    columns={[
                      { title: '专业', render: (_: any, r: Row) => r.content.discipline },
                      { title: '实际发言人', dataIndex: 'author_name' },
                      { title: '专业意见', render: (_: any, r: Row) => r.content.opinion },
                      { title: '待协调分歧', render: (_: any, r: Row) => r.content.disagreement || '—' },
                      { title: '本人确认时间', render: (_: any, r: Row) => stamp(r.content.confirmed_at) },
                    ]}
                  />
                  <Typography.Paragraph>
                    主持结论：{current.content.host_conclusion || '待主持医师记录'}
                  </Typography.Paragraph>
                  <Typography.Paragraph>
                    待协调分歧：{current.content.disagreements || '—'}
                  </Typography.Paragraph>
                </Card>
                <Card size="small" title="会后任务与真实完成证据">
                  <ActionTable rows={current.actions || []} onOpen={(r) => show(r.name)} />
                  <Notice
                    warning
                    title="任务已建立、通知已读与业务已完成分别记录。临床建议不直接开立已确认医嘱。"
                  />
                </Card>
                {!!current.summaries?.length && (
                  <Card size="small" title="独立协作小结" className="clinical-gap">
                    <CompactTable
                      dataSource={current.summaries}
                      columns={[
                        { title: '小结编号', dataIndex: 'name' },
                        { title: '状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
                        { title: '协作结论', render: (_: any, r: Row) => r.content.conclusion },
                      ]}
                    />
                  </Card>
                )}
              </>
            )}
            {current.kind === 'MDTAction' && (
              <>
                <Descriptions
                  column={2}
                  items={[
                    { key: 'person', label: '当前责任人', children: current.responsible_name },
                    { key: 'due', label: '完成期限', children: stamp(current.content.due_at) },
                    { key: 'evidence', label: '完成证据要求', children: current.content.required_evidence },
                    {
                      key: 'actual',
                      label: '已关联原始业务',
                      children: current.content.reference?.name || '待核对',
                    },
                    {
                      key: 'transfer',
                      label: '责任转交',
                      children:
                        current.content.transfer?.state === 'Offered'
                          ? '待指定接收人确认，原责任继续保留'
                          : current.content.transfer?.state === 'Accepted'
                            ? '接收人已本人确认'
                            : '无转交',
                    },
                  ]}
                />
                <Space wrap className="clinical-gap">
                  {actionManager && current.status !== 'Completed' && (
                    <>
                      <Button onClick={() => open('remind')}>具体催办</Button>
                      <Button onClick={() => open('transfer')}>申请责任转交</Button>
                    </>
                  )}
                  {actionOwner && current.status !== 'Completed' && (
                    <Button type="primary" onClick={() => open('evidence')}>
                      核对实际完成证据
                    </Button>
                  )}
                  {current.can_accept_transfer && (
                    <Button
                      type="primary"
                      onClick={async () => {
                        await c.perform('mdt_accept_transfer', {
                          name: current.name,
                          expected_modified: current.modified,
                        });
                        source.reload();
                        list.reload();
                      }}
                    >
                      本人确认接收责任
                    </Button>
                  )}
                  <Button onClick={() => show(current.content.meeting)}>查看关联病例会议</Button>
                </Space>
                <Notice title="转交接收前原责任人持续负责；实际业务未完成时，催办或已读不能完成此任务。" />
              </>
            )}
            {current.kind === 'Summary' && (
              <Descriptions
                column={1}
                items={[
                  { key: 'conclusion', label: '协作结论', children: current.content.conclusion },
                  { key: 'unfinished', label: '未结事项', children: current.content.unfinished },
                  { key: 'followup', label: '后续安排', children: current.content.followup },
                ]}
              />
            )}
          </Card>
        </Loading>
      )}
      {view === 'calendar' ? (
        <Loading busy={calendar.busy} error={calendar.error}>
          <Card
            title={`${week.format('YYYY年MM月DD日')} 至 ${week.add(6, 'day').format('MM月DD日')}`}
            extra={
              <Space>
                <Button onClick={() => setWeek(week.subtract(7, 'day'))}>上一周</Button>
                <Button onClick={() => setWeek(dayjs(ctx.options?.date).startOf('week').add(1, 'day'))}>
                  本周
                </Button>
                <Button onClick={() => setWeek(week.add(7, 'day'))}>下一周</Button>
              </Space>
            }
          >
            <div style={{ overflowX: 'auto' }}>
              <table style={{ width: '100%', minWidth: 720, borderCollapse: 'collapse' }}>
                <thead>
                  <tr>
                    {Array.from({ length: 7 }, (_, i) => (
                      <th
                        key={week.add(i, 'day').format('YYYY-MM-DD')}
                        style={{ padding: 12, background: '#f4f7fb' }}
                      >
                        {week.add(i, 'day').format('MM-DD ddd')}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    {Array.from({ length: 7 }, (_, i) => (
                      <td
                        key={week.add(i, 'day').format('YYYY-MM-DD')}
                        style={{
                          verticalAlign: 'top',
                          padding: 8,
                          minHeight: 300,
                          border: '1px solid #e5ebf1',
                        }}
                      >
                        {calendar.data?.rows
                          ?.filter(
                            (r: Row) =>
                              dayjs(r.starts_at).format('YYYY-MM-DD') ===
                              week.add(i, 'day').format('YYYY-MM-DD'),
                          )
                          .map((r: Row) => (
                            <Button
                              type="text"
                              block
                              className="clinical-calendar-event"
                              key={r.name}
                              onClick={() => show(r.name)}
                            >
                              {r.title}
                              <br />
                              {dayjs(r.starts_at).format('HH:mm')} · {r.location}
                            </Button>
                          ))}
                      </td>
                    ))}
                  </tr>
                </tbody>
              </table>
            </div>
            <Typography.Text type="secondary">医院时间：{ctx.options?.timezone}</Typography.Text>
          </Card>
        </Loading>
      ) : (
        <Loading busy={list.busy} error={list.error}>
          <Card title={view === 'actions' ? '会后责任任务' : '病例与团队会议'}>
            {view === 'actions' ? (
              <ActionTable rows={list.data?.rows || []} onOpen={(r) => show(r.name)} />
            ) : (
              <CompactTable
                dataSource={list.data?.rows || []}
                columns={[
                  {
                    title: '会议主题 / 编号',
                    render: (_: any, r: Row) => (
                      <>
                        <strong>{r.title}</strong>
                        <div className="clinical-evidence-label">{r.name}</div>
                      </>
                    ),
                  },
                  { title: '患者', dataIndex: 'patient_name' },
                  { title: '主持医师', dataIndex: 'responsible_name' },
                  { title: '状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
                  {
                    title: '操作',
                    render: (_: any, r: Row) => (
                      <Button type="link" onClick={() => show(r.name)}>
                        进入病例协作
                      </Button>
                    ),
                  },
                ]}
              />
            )}
            <PaginationBar data={list.data} page={page} onChange={setPage} />
          </Card>
        </Loading>
      )}
      <ClinicalDrawer
        title={
          pane === 'meeting'
            ? '会议预约与参会范围'
            : pane === 'opinion'
              ? '本人专业意见与出席确认'
              : pane === 'decision'
                ? '会议决策与责任任务分派'
                : pane === 'remind'
                  ? '原责任任务具体催办'
                  : pane === 'transfer'
                    ? '责任转交与接收确认'
                    : pane === 'evidence'
                      ? '关联实际完成证据'
                      : pane === 'summary'
                        ? '独立协作小结'
                        : pane === 'minutes'
                          ? '主持结论与待协调分歧草稿'
                          : '开始会议与病例资料核对'
        }
        open={!!pane}
        onClose={() => setPane('')}
        form={form}
        draft={pane === 'meeting' ? () => saveMeeting(true) : undefined}
        footer={
          <Space>
            {pane === 'meeting' && <Button onClick={() => saveMeeting(true)}>保存会议草稿</Button>}
            <Button
              type="primary"
              loading={c.writing}
              onClick={async () => {
                if (pane === 'meeting') {
                  await saveMeeting(false);
                  return;
                }
                const values = await form.validateFields();
                const identity = { name: current.name, expected_modified: current.modified };
                if (pane === 'start')
                  await c.perform('mdt_start', {
                    ...identity,
                    early_reason: values.early_reason || '',
                  });
                else if (pane === 'opinion') await c.perform('mdt_opinion', { ...identity, ...values });
                else if (pane === 'minutes') await c.perform('mdt_save_minutes', { ...identity, ...values });
                else if (pane === 'decision') {
                  if (!check) {
                    setCheck(
                      await C('preview', {
                        menu: '06',
                        action: 'decision',
                        data: { name: current.name, decisions: values.decisions },
                      }),
                    );
                    return;
                  }
                  await c.perform('mdt_decide', { ...identity, ...values, token: check.token });
                } else if (pane === 'remind') await c.perform('mdt_remind', { ...identity, ...values });
                else if (pane === 'transfer') await c.perform('mdt_transfer', { ...identity, ...values });
                else if (pane === 'evidence')
                  await c.perform('mdt_link_evidence', { ...identity, ...values });
                else
                  await c.perform('mdt_summary', {
                    ...identity,
                    content: values,
                    submit: !!values.submit,
                    summary_name: summary?.name,
                    summary_modified: summary?.modified,
                  });
                c.setDirty(false);
                setPane('');
                source.reload();
                list.reload();
                if (pane === 'summary') source.reload();
              }}
            >
              {' '}
              {pane === 'meeting'
                ? '保存并发站内邀请'
                : pane === 'decision'
                  ? check
                    ? '确认决策与责任分派'
                    : '核对本人意见与任务'
                  : pane === 'opinion'
                    ? '本人确认意见'
                    : pane === 'evidence'
                      ? '核对证据并回写任务'
                      : '保存本次办理'}{' '}
            </Button>
          </Space>
        }
      >
        <Form
          form={form}
          layout="vertical"
          onValuesChange={() => {
            c.setDirty(true);
            setCheck(undefined);
          }}
          disabled={c.writing || !!c.pending}
        >
          {pane === 'meeting' && (
            <>
              <Notice title="临时参会范围不扩大原患者授权；实际人员、岗位和资料有效期逐项核验。" />
              <Form.Item name="title" label="会议主题" rules={required}>
                <Input />
              </Form.Item>
              <div className="clinical-form-grid">
                <Form.Item name="starts_at" label="开始时间（医院时间）" rules={required}>
                  <ClinicalDate time />
                </Form.Item>
                <Form.Item name="ends_at" label="结束时间" rules={required}>
                  <ClinicalDate time />
                </Form.Item>
                <Form.Item name="location" label="会议地点" rules={required}>
                  <Input />
                </Form.Item>
                <Form.Item name="host" label="实际主持医师" rules={required}>
                  <StaffPicker company={institution} professional />
                </Form.Item>
              </div>
              <TextAreaField name="objectives" label="本次讨论目标" />
              <TextAreaField name="clinical_summary" label="按当前授权整理的病例摘要" />
              <Form.Item name="case_pack" label="会前原始资料包">
                <SourcePicker {...ctx} multiple />
              </Form.Item>
              <Form.List name="participants">
                {(fields, { add, remove }) => (
                  <>
                    {fields.map((f) => (
                      <Card
                        className="clinical-editor-card"
                        key={f.key}
                        size="small"
                        title={`实际参会人员 ${f.name + 1}`}
                        extra={<Button onClick={() => remove(f.name)}>移除邀请</Button>}
                      >
                        <div className="clinical-form-grid">
                          <Form.Item name={[f.name, 'user']} label="实际人员" rules={required}>
                            <StaffPicker company={institution} />
                          </Form.Item>
                          <Form.Item name={[f.name, 'role']} label="本人的实际临床岗位" rules={required}>
                            <Select
                              options={[
                                'Rehab Physician',
                                'Rehab Clinical Reviewer',
                                'Rehab Therapist',
                                'Rehab Nurse',
                                'Rehab Manager',
                              ].map((value) => ({ value, label: t(value) }))}
                            />
                          </Form.Item>
                          <Form.Item name={[f.name, 'discipline']} label="参会专业" rules={required}>
                            <Input />
                          </Form.Item>
                          <Form.Item name={[f.name, 'expires_at']} label="跨科资料查看期限">
                            <ClinicalDate time />
                          </Form.Item>
                          <Form.Item name={[f.name, 'required']} valuePropName="checked">
                            <Checkbox>本次必需本人确认意见</Checkbox>
                          </Form.Item>
                        </div>
                      </Card>
                    ))}
                    <Button onClick={() => add({ required: true })}>增加参会人员</Button>
                  </>
                )}
              </Form.List>
            </>
          )}
          {pane === 'start' && (
            <>
              <Notice
                warning
                title="开始前核对冻结病例资料与当前来源变化。参会意见由本人记录，主持人不能代签。"
              />
              <TextAreaField name="early_reason" label="提前开始时的实际原因" required={false} />
            </>
          )}
          {pane === 'opinion' && (
            <>
              <TextAreaField name="opinion" label="本人专业意见" />
              <TextAreaField name="disagreement" label="本人提出的分歧与待协调问题" required={false} />
              <Form.Item
                name="attended"
                valuePropName="checked"
                rules={[
                  {
                    validator: (_, v) =>
                      v ? Promise.resolve() : Promise.reject(new Error('请由本人确认实际参会')),
                  },
                ]}
              >
                <Checkbox>本人实际参会，并核对以上意见属于本人</Checkbox>
              </Form.Item>
              <Notice title="本人意见确认与会议纪要的CA签署分别保留，不能代其他人员确认。" />
            </>
          )}
          {['minutes', 'decision'].includes(pane) && (
            <>
              <TextAreaField
                name="conclusion"
                label={pane === 'minutes' ? '主持结论草稿' : '主持医师最终决策'}
              />
              <TextAreaField name="disagreements" label="待协调分歧与处理安排" required={false} />
            </>
          )}
          {pane === 'decision' && (
            <>
              <Form.List name="decisions">
                {(fields, { add, remove }) => (
                  <>
                    {fields.map((f) => (
                      <div className="clinical-form-list" key={f.key}>
                        <TextAreaField name={[f.name, 'title']} label="具体责任任务" />
                        <Form.Item name={[f.name, 'responsible']} label="实际责任人" rules={required}>
                          <StaffPicker company={institution} />
                        </Form.Item>
                        <Form.Item name={[f.name, 'due_at']} label="实际完成期限" rules={required}>
                          <ClinicalDate time />
                        </Form.Item>
                        <TextAreaField
                          name={[f.name, 'required_evidence']}
                          label="应提交的原始业务完成证据"
                        />
                        <Button onClick={() => remove(f.name)}>移除此任务</Button>
                      </div>
                    ))}
                    <Button onClick={() => add({})}>增加会后责任任务</Button>
                  </>
                )}
              </Form.List>
              {check && (
                <Notice
                  warning={!check.ready}
                  title={
                    check.ready
                      ? '必需意见已本人确认，可冻结本次纪要并建立责任任务。'
                      : `尚需本人确认意见：${check.missing.map((r: Row) => r.name).join('、')}`
                  }
                />
              )}
            </>
          )}
          {pane === 'remind' && (
            <>
              <TextAreaField name="reason" label="本次具体催办说明" />
              <Notice title="原任务四小时内不重复催办；站内提醒不等于外部消息送达或任务完成。" />
            </>
          )}
          {pane === 'transfer' && (
            <>
              <Form.Item name="recipient" label="实际新接收人" rules={required}>
                <StaffPicker company={current?.company || institution} />
              </Form.Item>
              <TextAreaField name="reason" label="具体责任转交原因" />
              <Notice warning title="接收人确认前，原责任关系继续有效；确认时再次核对岗位与患者范围。" />
            </>
          )}
          {pane === 'evidence' && (
            <>
              <Form.Item name="reference" label="已实际完成的原始业务" rules={required}>
                <SourcePicker
                  patient={current?.patient || ctx.patient}
                  encounter={current?.encounter_key || ctx.encounter}
                  episode={current?.patient_episode || ctx.episode}
                />
              </Form.Item>
              <TextAreaField name="note" label="实际完成事实与证据对应说明" />
            </>
          )}
          {pane === 'summary' && (
            <>
              <TextAreaField name="conclusion" label="独立协作结论" />
              <TextAreaField name="unfinished" label="未结事项与责任" />
              <TextAreaField name="followup" label="后续安排" />
              <Form.Item name="submit" valuePropName="checked">
                <Checkbox disabled={current?.status !== 'Completed'}>
                  会议纪要已签归档，独立小结提交本人签署
                </Checkbox>
              </Form.Item>
              <Notice warning title="协作小结、会议纪要与疗程结束小结分别成文；纪要未签时可先保留草稿。" />
            </>
          )}
        </Form>
      </ClinicalDrawer>
    </div>
  );
}
function ActionTable({ rows, onOpen }: { rows: Row[]; onOpen: (r: Row) => void }) {
  return (
    <CompactTable
      dataSource={rows}
      columns={[
        {
          title: '具体任务 / 编号',
          render: (_: any, r: Row) => (
            <>
              <strong>{r.title}</strong>
              <div className="clinical-evidence-label">{r.name}</div>
            </>
          ),
        },
        { title: '当前实际责任人', dataIndex: 'responsible_name' },
        { title: '期限', render: (_: any, r: Row) => stamp(r.content?.due_at || r.due_at) || '查看任务详情' },
        { title: '业务状态', dataIndex: 'status', render: (v: any) => <State value={v} /> },
        { title: '原始完成证据', render: (_: any, r: Row) => r.content?.reference?.name || '待核对' },
        {
          title: '操作',
          render: (_: any, r: Row) => (
            <Button type="link" onClick={() => onOpen(r)}>
              办理与完整追溯
            </Button>
          ),
        },
      ]}
    />
  );
}

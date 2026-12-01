import {
  ApartmentOutlined,
  DiffOutlined,
  FileTextOutlined,
  SafetyCertificateOutlined,
  ScheduleOutlined,
  SwapOutlined,
} from '@ant-design/icons';
import {
  Alert,
  App,
  Button,
  Checkbox,
  Empty,
  Form,
  Input,
  Popconfirm,
  Select,
  Space,
  Spin,
  Table,
  Tabs,
  Tag,
} from 'antd';
import { useEffect, useRef, useState } from 'react';
import { errorMessage } from '../ChargeCatalog/feedback';
import { ClinicalSection } from '../PatientIntake/ClinicalSection';
import styles from '../PatientIntake/clinical.module.css';
import { compareAssessments } from './comparisons';
import * as S from './service';

export type OutcomeProps = {
  patient: string;
  encounterKey: string;
  onActivityChange?: (state: S.Activity) => void;
};
const states: Record<string, string> = {
  Active: '进行中',
  Closed: '已结案',
  Draft: '草稿',
  Archived: '已归档',
  Returned: '已退回',
  'Pending Signature': '待签署',
};
const stages: Record<string, string> = {
  Initial: '初评',
  Interim: '中期评估',
  Final: '末评',
};
const blank = { title: '', ...S.emptySummary };
const wide = { width: '100%' } as const;
const workSections = [
  {
    key: 'chart',
    label: '患者文书',
    title: '医患沟通记录',
    icon: <FileTextOutlined />,
  },
  {
    key: 'compare',
    label: '评估对照',
    title: '疗程评估对照',
    icon: <DiffOutlined />,
  },
  {
    key: 'summary',
    label: '疗程小结',
    title: '本疗程小结',
    icon: <ScheduleOutlined />,
  },
  {
    key: 'close',
    label: '疗程结案',
    title: '结案核对',
    icon: <SafetyCertificateOutlined />,
  },
  {
    key: 'handoff',
    label: '随访交接',
    title: '随访安排',
    icon: <SwapOutlined />,
  },
];

export default function PatientOutcome(props: OutcomeProps) {
  return (
    <EpisodePicker
      key={JSON.stringify([props.patient, props.encounterKey])}
      {...props}
    />
  );
}

function EpisodePicker({
  patient,
  encounterKey,
  onActivityChange,
}: OutcomeProps) {
  const { modal } = App.useApp();
  const [episodes, setEpisodes] = useState<S.Episode[]>();
  const [selected, setSelected] = useState('');
  const [error, setError] = useState('');
  const [version, retry] = useState(0);
  const [activity, setActivity] = useState<S.Activity>('idle');
  useEffect(() => {
    let alive = true;
    setError('');
    S.courses(patient, encounterKey)
      .then((rows) => {
        if (!alive) return;
        setEpisodes(rows);
        setSelected(rows.length === 1 ? rows[0].name : '');
      })
      .catch((e) => {
        if (alive) setError(errorMessage(e));
      });
    return () => {
      alive = false;
    };
  }, [patient, encounterKey, version]);
  function report(next: S.Activity) {
    setActivity(next);
    onActivityChange?.(next);
  }
  function switchTo(fn: () => void) {
    if (activity === 'saving') return;
    if (activity === 'dirty') {
      modal.confirm({
        title: '放弃尚未保存的修改？',
        okText: '放弃修改',
        cancelText: '继续编辑',
        onOk: () => {
          report('idle');
          fn();
        },
      });
    } else fn();
  }
  if (error)
    return (
      <Alert
        showIcon
        type="error"
        title={error}
        action={<Button onClick={() => retry((v) => v + 1)}>重试</Button>}
      />
    );
  if (!episodes) return <Spin />;
  if (!episodes.length)
    return (
      <Empty description="本次就诊尚无可查看的康复疗程，请先在疗程与计划中建立疗程。" />
    );
  return (
    <div className={styles.workspace}>
      <ClinicalSection icon={<ApartmentOutlined />} title="当前康复疗程">
        <Select
          aria-label="选择康复疗程"
          style={wide}
          placeholder="选择本次就诊的康复疗程"
          value={selected || undefined}
          disabled={activity === 'saving'}
          options={episodes.map((r) => ({
            value: r.name,
            label: `${r.title} · ${r.name}`,
          }))}
          onChange={(name) => switchTo(() => setSelected(name))}
        />
      </ClinicalSection>
      {selected && (
        <Work
          key={selected}
          patient={patient}
          encounter={encounterKey}
          episode={selected}
          activity={activity}
          report={report}
          switchTo={switchTo}
        />
      )}
    </div>
  );
}

type WorkProps = S.Context & {
  activity: S.Activity;
  report: (s: S.Activity) => void;
  switchTo: (fn: () => void) => void;
};
function Work({
  patient,
  encounter,
  episode,
  activity,
  report,
  switchTo,
}: WorkProps) {
  const { message } = App.useApp();
  const [value, setValue] = useState<S.Workspace>();
  const [error, setError] = useState('');
  const [tab, setTab] = useState('chart');
  const [revision, reload] = useState(0);
  const [loading, setLoading] = useState(true);
  const [id, setId] = useState('');
  const [draft, setDraft] = useState(blank);
  const [participants, setParticipants] = useState<string[]>([]);
  const [recipients, setRecipients] = useState<S.Option[]>();
  const [text, setText] = useState<S.ChartText>(S.emptyChart);
  const [template, setTemplate] = useState('');
  const [reason, setReason] = useState('');
  const [verified, verify] = useState(false);
  const [follow, setFollow] = useState<S.Followup>();
  const [followForm, setFollowForm] = useState({
    title: '',
    template: '',
    starts_on: '',
    assignee: '',
    contact_basis: '',
  });
  const [followReceipt, setFollowReceipt] = useState('');
  const [followError, setFollowError] = useState('');
  const [documentState, setDocumentState] = useState<S.DocumentState>();
  const last = useRef<{ fingerprint: string; uuid: string } | undefined>(
    undefined,
  );
  const busy = useRef(false);
  const scope = { patient, encounter, episode };
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    S.workspace({ patient, encounter, episode })
      .then((v) => {
        if (active) setValue(v);
      })
      .catch((e) => {
        if (active) setError(errorMessage(e));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [patient, encounter, episode, revision]);
  useEffect(() => {
    if (tab !== 'handoff' || !encounter.startsWith('ip:')) return;
    let active = true;
    setFollowError('');
    S.followupOptions({ patient, encounter, episode })
      .then((f) => {
        if (active) setFollow(f);
      })
      .catch((e) => {
        if (active) setFollowError(errorMessage(e));
      });
    return () => {
      active = false;
    };
  }, [tab, patient, encounter, episode, revision]);
  const chart = value?.documents?.find((r) => r.name === id);
  const note = value?.summaries.find((r) => r.name === id);
  useEffect(() => {
    const n = tab === 'summary' ? note : undefined;
    const d = tab === 'chart' ? chart : undefined;
    setDraft(n ? { title: n.payload.title, ...n.payload.summary } : blank);
    setParticipants(n?.payload.participants || []);
    setText(
      d
        ? (Object.fromEntries(
            Object.keys(S.emptyChart).map((k) => [
              k,
              d.content[k as keyof S.ChartText] || '',
            ]),
          ) as S.ChartText)
        : S.emptyChart,
    );
  }, [tab, note, chart]);
  useEffect(() => {
    if (tab !== 'summary' || !value?.can_write_summary || recipients) return;
    let active = true;
    S.recipients({ patient, encounter, episode })
      .then((rows) => {
        if (active)
          setRecipients(
            rows.map((r) => ({ value: r.name, label: r.full_name || r.name })),
          );
      })
      .catch((e) => {
        if (active) setError(errorMessage(e));
      });
    return () => {
      active = false;
    };
  }, [tab, value?.can_write_summary, recipients, patient, encounter, episode]);
  useEffect(() => {
    setDocumentState(undefined);
    if (
      tab !== 'chart' ||
      !chart ||
      ['Draft', 'Returned'].includes(chart.status)
    )
      return;
    let active = true;
    S.documentState({ patient, encounter, episode }, chart.name)
      .then((s) => {
        if (active) setDocumentState(s);
      })
      .catch((e) => {
        if (active) setError(errorMessage(e));
      });
    return () => {
      active = false;
    };
  }, [patient, encounter, episode, tab, chart]);
  const signed =
    documentState?.name === id && documentState.expected === chart?.modified
      ? documentState
      : undefined;
  function select(key: string) {
    setId(key);
    verify(false);
    setTemplate('');
    setReason('');
    setFollowForm({
      title: '',
      template: '',
      starts_on: '',
      assignee: '',
      contact_basis: '',
    });
    if (!key) {
      setText(S.emptyChart);
      setDraft(blank);
      setParticipants([]);
    }
    setError('');
  }
  async function submit(action: string, data: Record<string, unknown>) {
    if (busy.current) return;
    const previous = activity;
    busy.current = true;
    report('saving');
    setError('');
    const fingerprint = JSON.stringify([scope, action, data]);
    if (last.current?.fingerprint !== fingerprint)
      last.current = { fingerprint, uuid: crypto.randomUUID() };
    try {
      if (action === 'handoff') {
        const result = await S.handoff(scope, data, last.current.uuid);
        setFollowReceipt(result.message || '随访交接已保存');
      } else {
        const result = await S.apply(scope, action, data, last.current.uuid);
        if (result.message) message.info(result.message);
        if (
          result.name &&
          (action === 'save_document' || action === 'save_summary')
        )
          setId(result.name);
      }
      setTemplate('');
      verify(false);
      setReason('');
      last.current = undefined;
      message.success('已保存');
      report('idle');
      reload((v) => v + 1);
    } catch (e) {
      setError(errorMessage(e));
      report(previous);
    } finally {
      busy.current = false;
    }
  }
  async function fillTemplate(key: string) {
    if (busy.current) return;
    const previous = activity;
    busy.current = true;
    report('saving');
    try {
      const snap = await S.renderTemplate(scope, key);
      setText({ ...text, body: snap.rendered });
      setTemplate(key);
      report('dirty');
    } catch (e) {
      setError(errorMessage(e));
      report(previous);
    } finally {
      busy.current = false;
    }
  }
  const dirty = () => report('dirty');
  function editText(k: keyof S.ChartText, v: string) {
    setText({ ...text, [k]: v });
    dirty();
  }
  const disabled = loading || activity === 'saving';
  const docEdit = Boolean(
    value?.can_write_document &&
      (!id ||
        (chart?.author === value.actor &&
          ['Draft', 'Returned'].includes(chart.status))),
  );
  const noteEdit = Boolean(value?.can_write_summary && (!id || note?.can_edit));
  const ack = (
    <Checkbox checked={verified} onChange={(e) => verify(e.target.checked)}>
      已核对当前患者、疗程和保存的内容
    </Checkbox>
  );
  if (!value)
    return error ? (
      <Alert
        type="error"
        title={error}
        action={<Button onClick={() => reload((v) => v + 1)}>重试</Button>}
      />
    ) : (
      <Spin />
    );
  const selectRecord = (options: S.Option[], hint: string) => (
    <Select
      aria-label={hint}
      placeholder={hint}
      style={wide}
      value={id || undefined}
      allowClear
      options={options}
      onChange={(v) => switchTo(() => select(v || ''))}
    />
  );
  const section =
    workSections.find((item) => item.key === tab) || workSections[0];
  const chartFields: Record<keyof S.ChartText, string> = {
    communication_target: '沟通对象',
    participants: '实际参与人',
    occurred_at: '实际发生时间（医院时间）',
    body: '沟通内容',
    late_reason: '补记原因',
  };
  return (
    <div className={styles.workspace}>
      {error && (
        <Alert
          showIcon
          type="error"
          title={error}
          action={
            activity === 'idle' ? (
              <Button onClick={() => reload((v) => v + 1)}>刷新</Button>
            ) : undefined
          }
        />
      )}
      <Tabs
        activeKey={tab}
        onChange={(k) =>
          switchTo(() => {
            select('');
            setTab(k);
          })
        }
        items={workSections.map(({ key, label }) => ({ key, label, disabled }))}
      />
      <ClinicalSection
        title={section.title}
        icon={section.icon}
        extra={
          <Tag
            color={value.episode.status === 'Active' ? 'processing' : 'default'}
          >
            {states[value.episode.status] || value.episode.status}
          </Tag>
        }
      >
        {value.episode.close_reason && (
          <p>结案原因 · {value.episode.close_reason}</p>
        )}
        <Form layout="vertical" disabled={disabled}>
          {tab === 'chart' && (
            <>
              {selectRecord(
                (value.documents || []).map((r) => ({
                  value: r.name,
                  label:
                    '医患沟通记录 · ' +
                    r.name +
                    ' · ' +
                    (states[r.status] || r.status),
                })),
                '查看已保存的医患沟通记录',
              )}
              {chart && (
                <p>
                  {signed?.signature === 'Complete'
                    ? '院内已确认'
                    : states[chart.status] || chart.status}
                  {chart.content.medical_template_snapshot &&
                    ' · ' +
                      chart.content.medical_template_snapshot.title +
                      ' V' +
                      chart.content.medical_template_snapshot.revision}
                </p>
              )}
              {signed && (
                <Space orientation="vertical">
                  {signed.signature === 'Complete' && (
                    <span>
                      {signed.archive === 'Archived'
                        ? '医院病案已归档'
                        : signed.archive === 'Not Archived'
                          ? '医院病案尚未归档'
                          : `医院病案归档回执 · ${signed.archive}`}
                    </span>
                  )}
                  {signed.can_sign && (
                    <Popconfirm
                      title="确认已核对当前版本的医患沟通正文，以本人院内账号确认？"
                      onConfirm={() =>
                        submit('sign_document', {
                          name: id,
                          expected: signed.expected,
                          digest: signed.digest,
                          confirmed: true,
                        })
                      }
                    >
                      <Button disabled={disabled}>本人确认文书</Button>
                    </Popconfirm>
                  )}
                  {signed.can_archive &&
                    !signed.archive_ready &&
                    signed.archive !== 'Archived' && (
                      <Alert type="info" title="医院病案归档接口尚未配置" />
                    )}
                  {signed.can_archive &&
                    signed.archive_ready &&
                    signed.archive === 'Not Archived' && (
                      <Popconfirm
                        title="确认向医院病案系统提交本版本正文和确认记录？"
                        onConfirm={() =>
                          submit('archive_document', {
                            name: id,
                            expected: signed.expected,
                            confirmed: true,
                          })
                        }
                      >
                        <Button disabled={disabled}>提交医院病案归档</Button>
                      </Popconfirm>
                    )}
                  {signed.can_query && signed.archive !== 'Archived' && (
                    <Button
                      disabled={disabled}
                      onClick={() =>
                        submit('query_archive', {
                          name: id,
                          request_name: signed.request_name,
                        })
                      }
                    >
                      查询医院归档回执
                    </Button>
                  )}
                </Space>
              )}
              {!chart && !docEdit && (
                <Empty description="当前没有可新建的文书，请选择已有记录查看" />
              )}
              {(chart || docEdit) && (
                <>
                  {!id && value.templates.length > 0 && (
                    <Form.Item label="套用已发布的医患沟通模板">
                      <Select
                        value={template || undefined}
                        aria-label="医患沟通模板"
                        placeholder="选择模板填入正文"
                        options={value.templates}
                        disabled={disabled || !!text.body}
                        onChange={fillTemplate}
                      />
                    </Form.Item>
                  )}
                  <div className={styles.formColumns}>
                    {(
                      Object.entries(chartFields) as [
                        keyof S.ChartText,
                        string,
                      ][]
                    ).map(([k, label]) => (
                      <Form.Item
                        key={k}
                        label={label}
                        className={k === 'body' ? styles.fullWidth : undefined}
                      >
                        {k === 'body' ? (
                          <Input.TextArea
                            aria-label={label}
                            rows={7}
                            readOnly={!docEdit}
                            value={text[k]}
                            onChange={(e) => editText(k, e.target.value)}
                          />
                        ) : (
                          <Input
                            aria-label={label}
                            type={
                              k === 'occurred_at' ? 'datetime-local' : 'text'
                            }
                            readOnly={!docEdit}
                            value={
                              k === 'occurred_at'
                                ? text[k].replace(' ', 'T')
                                : text[k]
                            }
                            onChange={(e) =>
                              editText(
                                k,
                                k === 'occurred_at'
                                  ? e.target.value.replace('T', ' ')
                                  : e.target.value,
                              )
                            }
                          />
                        )}
                      </Form.Item>
                    ))}
                  </div>
                  {docEdit && (
                    <Space wrap>
                      <Button
                        type="primary"
                        disabled={disabled || !text.communication_target.trim()}
                        onClick={() =>
                          submit('save_document', {
                            name: id || undefined,
                            expected: chart?.modified,
                            template: template || undefined,
                            content: text,
                          })
                        }
                      >
                        保存文书草稿
                      </Button>
                      {chart && activity === 'idle' && (
                        <>
                          {ack}
                          <Button
                            disabled={!verified || disabled}
                            onClick={() =>
                              submit('submit_document', {
                                name: id,
                                expected: chart.modified,
                                confirmed: verified,
                              })
                            }
                          >
                            提交文书待签署
                          </Button>
                        </>
                      )}
                    </Space>
                  )}
                </>
              )}
            </>
          )}
          {tab === 'compare' && (
            <>
              <Table
                title={() => <strong>同版本初评与末评</strong>}
                scroll={{ x: 520 }}
                size="small"
                rowKey={(p) => p.final.name}
                pagination={false}
                dataSource={compareAssessments(value.assessments || [])}
                locale={{ emptyText: '本疗程暂无可对照的同版本初评、末评' }}
                columns={[
                  {
                    title: '本疗程对照',
                    render: (_, p) =>
                      p.final.template_name_snapshot ||
                      p.final.assessment_template,
                  },
                  {
                    title: '初评（最近一次）',
                    render: (_, p) =>
                      `${p.initial.total_score ?? '—'} 分 · ${p.initial.assessed_at}`,
                  },
                  {
                    title: '末评',
                    render: (_, p) =>
                      `${p.final.total_score ?? '—'} 分 · ${p.final.assessed_at}`,
                  },
                ]}
              />
              <Table
                size="small"
                rowKey="name"
                title={() => <strong>本次就诊评估报告</strong>}
                dataSource={value.assessments || []}
                pagination={{ pageSize: 8 }}
                scroll={{ x: 630 }}
                locale={{
                  emptyText: value.assessments
                    ? '本次就诊尚无可核对的已提交评估'
                    : '当前账号无权读取评估',
                }}
                columns={[
                  {
                    title: '评估阶段',
                    dataIndex: 'stage',
                    render: (v) => stages[v] || v,
                  },
                  {
                    title: '评估量表',
                    render: (_, a) =>
                      a.template_name_snapshot || a.assessment_template,
                  },
                  { title: '评估时间', dataIndex: 'assessed_at' },
                  {
                    title: '实际得分',
                    render: (_, a) =>
                      a.total_score == null ? '—' : a.total_score,
                  },
                  { title: '评估结论', dataIndex: 'conclusion' },
                  {
                    title: '报告状态',
                    dataIndex: 'validity',
                    render: (v: S.Assessment['validity']) =>
                      ({
                        Current: '现行',
                        Superseded: '历史 · 已替代',
                        Voided: '历史 · 已作废',
                      })[v],
                  },
                  {
                    title: '所属疗程',
                    render: (_, a) =>
                      a.linked ? (
                        '本疗程'
                      ) : value.can_manage && a.validity === 'Current' ? (
                        <Popconfirm
                          title="确认将本次就诊的这份评估关联到当前疗程？"
                          onConfirm={() =>
                            submit('link_assessment', {
                              name: a.name,
                              confirmed: true,
                            })
                          }
                        >
                          <Button size="small" disabled={disabled}>
                            关联本疗程
                          </Button>
                        </Popconfirm>
                      ) : (
                        '尚未关联'
                      ),
                  },
                ]}
              />
            </>
          )}
          {tab === 'summary' && (
            <>
              {selectRecord(
                value.summaries.map((r) => ({
                  value: r.name,
                  label: `${r.payload.title} · ${states[r.status] || r.status}`,
                })),
                '查看已保存的疗程小结',
              )}
              {note || noteEdit ? (
                <>
                  <Form.Item label="小结标题">
                    <Input
                      aria-label="小结标题"
                      value={draft.title}
                      readOnly={!noteEdit}
                      onChange={(e) => {
                        setDraft({ ...draft, title: e.target.value });
                        dirty();
                      }}
                    />
                  </Form.Item>
                  <div className={styles.formColumns}>
                    {(
                      Object.entries(S.summaryLabels) as [
                        keyof S.Summary,
                        string,
                      ][]
                    ).map(([k, label]) => (
                      <Form.Item key={k} label={label}>
                        <Input.TextArea
                          aria-label={label}
                          rows={3}
                          value={draft[k]}
                          readOnly={!noteEdit}
                          onChange={(e) => {
                            setDraft({ ...draft, [k]: e.target.value });
                            dirty();
                          }}
                        />
                      </Form.Item>
                    ))}
                  </div>
                  {noteEdit && (
                    <Form.Item label="共同参与及交接人员">
                      <Select
                        mode="multiple"
                        aria-label="共同参与及交接人员"
                        placeholder="选择有权接收本疗程小结的人员"
                        options={recipients?.filter(
                          (r) => r.value !== value.actor,
                        )}
                        value={participants.filter((u) => u !== value.actor)}
                        onChange={(v) => {
                          setParticipants([value.actor, ...v]);
                          dirty();
                        }}
                      />
                    </Form.Item>
                  )}
                  {!noteEdit && note && (
                    <p>参与人员　{note.payload.participants.join('、')}</p>
                  )}
                  {noteEdit && (
                    <Space wrap>
                      <Button
                        type="primary"
                        disabled={disabled || !draft.title.trim()}
                        onClick={() => {
                          const { title, ...summary } = draft;
                          submit('save_summary', {
                            name: id || undefined,
                            revision: note?.revision,
                            title,
                            summary,
                            participants: Array.from(
                              new Set([value.actor, ...participants]),
                            ),
                            confirmed: true,
                          });
                        }}
                      >
                        保存至当前疗程
                      </Button>
                      {note && activity === 'idle' && (
                        <>
                          {ack}
                          <Button
                            disabled={!verified || disabled}
                            onClick={() =>
                              submit('archive_summary', {
                                name: id,
                                revision: note.revision,
                                confirmed: verified,
                              })
                            }
                          >
                            归档疗程小结
                          </Button>
                        </>
                      )}
                    </Space>
                  )}
                </>
              ) : (
                <Empty description="请选择已有小结查看" />
              )}
            </>
          )}
          {tab === 'close' &&
            (value.can_manage ? (
              <>
                <Form.Item label="结案原因">
                  <Input.TextArea
                    aria-label="结案原因"
                    rows={3}
                    value={reason}
                    onChange={(e) => {
                      setReason(e.target.value);
                      dirty();
                    }}
                  />
                </Form.Item>
                <Space wrap>
                  <Checkbox
                    checked={verified}
                    onChange={(e) => verify(e.target.checked)}
                  >
                    已核对关联医嘱、治疗任务、末评和归档小结
                  </Checkbox>
                  <Popconfirm
                    title="确认结束本次康复疗程？"
                    onConfirm={() =>
                      submit('close', {
                        expected: value.episode.modified,
                        reason,
                        confirmed: verified,
                      })
                    }
                  >
                    <Button disabled={disabled || !reason.trim() || !verified}>
                      确认结案
                    </Button>
                  </Popconfirm>
                </Space>
              </>
            ) : (
              <Alert
                type="info"
                title={
                  value.episode.status === 'Closed'
                    ? '本疗程已结案'
                    : '当前账号无结案权限'
                }
              />
            ))}
          {tab === 'handoff' &&
            (!encounter.startsWith('ip:') ? (
              <Alert
                type="info"
                title="门诊后续安排请填写在疗程小结的“后续安排与随访交接”。正式出院随访计划使用住院出院记录。"
              />
            ) : followError ? (
              <Alert type="warning" title={followError} />
            ) : !follow ? (
              <Spin />
            ) : (
              <>
                {followReceipt && (
                  <Alert title={followReceipt} type="success" />
                )}
                {follow.plans.length ? (
                  follow.plans.map((p) => (
                    <p key={p.name}>
                      {p.title} · {p.name} · {states[p.status] || p.status}
                    </p>
                  ))
                ) : (
                  <>
                    <div className={styles.formColumns}>
                      <Form.Item label="出院随访计划名称">
                        <Input
                          aria-label="出院随访计划名称"
                          value={followForm.title}
                          onChange={(e) => {
                            setFollowForm({
                              ...followForm,
                              title: e.target.value,
                            });
                            dirty();
                          }}
                        />
                      </Form.Item>
                      <Form.Item label="随访模板">
                        <Select
                          aria-label="随访模板"
                          value={followForm.template || undefined}
                          options={follow.options.templates.map((t) => ({
                            value: t.name,
                            label: t.title,
                          }))}
                          onChange={(v) => {
                            setFollowForm({ ...followForm, template: v });
                            dirty();
                          }}
                        />
                      </Form.Item>
                      <Form.Item label="负责随访人员">
                        <Select
                          showSearch={{ optionFilterProp: 'label' }}
                          aria-label="负责随访人员"
                          value={followForm.assignee || undefined}
                          options={follow.options.assignees.map((t) => ({
                            value: JSON.stringify([t.name, t.role]),
                            label: `${t.full_name} · ${t.role}`,
                          }))}
                          onChange={(v) => {
                            setFollowForm({ ...followForm, assignee: v });
                            dirty();
                          }}
                        />
                      </Form.Item>
                      <Form.Item label="开始日期">
                        <Input
                          aria-label="开始日期"
                          type="date"
                          value={followForm.starts_on}
                          onChange={(e) => {
                            setFollowForm({
                              ...followForm,
                              starts_on: e.target.value,
                            });
                            dirty();
                          }}
                        />
                      </Form.Item>
                    </div>
                    <Form.Item label="联系依据">
                      <Input.TextArea
                        aria-label="联系依据"
                        value={followForm.contact_basis}
                        onChange={(e) => {
                          setFollowForm({
                            ...followForm,
                            contact_basis: e.target.value,
                          });
                          dirty();
                        }}
                      />
                    </Form.Item>
                    <Button
                      type="primary"
                      disabled={
                        disabled ||
                        Object.values(followForm).some((v) => !v.trim())
                      }
                      onClick={() => {
                        const { assignee, ...fields } = followForm;
                        const [assigned_to, assigned_role] =
                          JSON.parse(assignee);
                        submit('handoff', {
                          ...fields,
                          assigned_to,
                          assigned_role,
                        });
                      }}
                    >
                      建立出院随访草稿
                    </Button>
                  </>
                )}
              </>
            ))}
        </Form>
      </ClinicalSection>
    </div>
  );
}

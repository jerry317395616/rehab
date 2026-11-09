import {
  type ActionType,
  FooterToolbar,
  ModalForm,
  PageContainer,
  ProCard,
  ProDescriptions,
  ProForm,
  ProFormCheckbox,
  ProFormDatePicker,
  ProFormDateTimePicker,
  ProFormDependency,
  ProFormDigit,
  ProFormList,
  ProFormRadio,
  ProFormSelect,
  ProFormText,
  ProFormTextArea,
  ProLayout,
  ProTable,
} from '@ant-design/pro-components';
import { history, useLocation, useModel } from '@umijs/max';
import {
  Alert,
  App,
  Button,
  Collapse,
  Form,
  Grid,
  Progress,
  Result,
  Segmented,
  Skeleton,
  Space,
  Steps,
  Tabs,
  Tag,
  Typography,
} from 'antd';
import dayjs from 'dayjs';
import { useCallback, useEffect, useRef, useState } from 'react';
import { navigation, navigationHref } from '../components/navigation';
import { useFollowupCommands } from '../followup/commands';
import { api } from '../services/api';
import type { Bootstrap, Row } from '../services/types';
import { assessmentEntry, assessmentProgress } from './assessment-entry.mjs';
import { clearEncrypted, readEncrypted, saveEncrypted } from './offline';

const call = (method: string, args: Row = {}, write = false) =>
  api<Row>(`assessment_workspace_api.${method}`, args, write);
const required = [{ required: true, message: '请填写或选择' }];
const consent = [
  {
    validator: (_: unknown, value: boolean) =>
      value ? Promise.resolve() : Promise.reject(new Error('请由本人核对后明确确认')),
  },
];
const stages: Row = { Initial: '初期评估', Interim: '中期复评', Final: '末期评估' };
const statuses: Row = {
  Assigned: '待评估',
  'In Progress': '评估中',
  Draft: '草稿',
  Returned: '退回草稿',
  'Pending Signature': '待本人签署',
  Completed: '内部数据已归档',
  Cancelled: '已取消',
  内部已归档: '内部数据已归档',
};
const roles: Row = {
  'Rehab Physician': '康复医师',
  'Rehab Therapist': '康复治疗师',
  'Rehab Nurse': '康复护士',
};
const views: Row = {
  pending: '待评任务',
  mine: '我的主评',
  signing: '待签署',
  results: '评估记录',
  cancelled: '已取消任务',
  all: '全部任务',
};
const answerStates: Row = { Unanswered: '未评', Answered: '已评', Unable: '无法评估' };
const operations: Row = {
  identity: '床旁患者身份核对',
  assign: '分派评估任务',
  assignment_preview: '核对分派内容',
  delegate: '题项岗位与责任',
  cancel: '取消未完成评估',
  offline: '本设备加密草稿',
  merge: '核对并发修改',
  history: '历史评估原记录',
};
const fields = (pairs: [string, string][]) => pairs.map(([dataIndex, title]) => ({ dataIndex, title }));

export function NativeAssessment() {
  const { initialState, loading, error } = useModel('@@initialState');
  const boot = initialState as Bootstrap | undefined;
  const { message, modal } = App.useApp();
  const location = useLocation();
  const q = new URLSearchParams(location.search);
  const screens = Grid.useBreakpoint();
  const selected = q.get('task') || '';
  const requestedMode = q.get('mode') === 'bedside' ? 'bedside' : 'desktop';
  const contextKey = JSON.stringify([q.get('p'), q.get('enc'), q.get('ep')]);
  const allowed = boot?.capabilities.clinical_modules?.includes('01');
  const [options, setOptions] = useState<Row>(),
    [filters, setFilters] = useState<Row>(),
    [view, setView] = useState(q.get('view') || 'pending'),
    [page, setPage] = useState(1);
  const [ws, setWs] = useState<Row>(),
    [reading, setReading] = useState(false),
    [problem, setProblem] = useState(''),
    [denied, setDenied] = useState(false);
  const [mode, setMode] = useState(q.get('mode') === 'bedside' ? 'bedside' : 'desktop'),
    [step, setStep] = useState(0),
    [question, setQuestion] = useState(0),
    [tab, setTab] = useState('entry');
  const [review, setReview] = useState<Row>(),
    [past, setPast] = useState<Row>(),
    [pastProblem, setPastProblem] = useState(''),
    [pastScope, setPastScope] = useState('episode'),
    [events, setEvents] = useState<Row>();
  const [operation, setOperation] = useState<Row>(),
    [outcome, setOutcome] = useState<Row>(),
    [dirty, setDirtyState] = useState(false),
    [saveState, setSaveState] = useState('尚未修改');
  const [online, setOnline] = useState(navigator.onLine),
    [work, setWork] = useState(''),
    [identity, setIdentity] = useState<Row>();
  const [assignment, setAssignment] = useState<Row>(),
    [chosen, setChosen] = useState<Row[]>([]),
    [assignmentValues, setAssignmentValues] = useState<Row>({}),
    [staffOptions, setStaffOptions] = useState<Row>({});
  const [phraseKind, setPhraseKind] = useState('Conclusion');
  const [changeVersion, setChangeVersion] = useState(0);
  const [form] = Form.useForm();
  const [operationForm] = Form.useForm();
  const watched = Form.useWatch([], { form, preserve: true }) || {};
  const commands = useFollowupCommands('assessment_workspace_api');
  const table = useRef<ActionType>(undefined);
  const sequence = useRef(0),
    historySequence = useRef(0),
    selectedRef = useRef(selected),
    releaseBlock = useRef<(() => void) | undefined>(undefined),
    base = useRef<Row | undefined>(undefined),
    versions = useRef<Row>({}),
    revision = useRef(0),
    timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const dirtyRef = useRef(false),
    paused = useRef(false),
    busyRef = useRef(false),
    operationRef = useRef<Row | undefined>(undefined),
    wsRef = useRef<Row | undefined>(undefined);
  const locationRef = useRef(location);
  const pastScopeRef = useRef(pastScope);
  locationRef.current = location;
  pastScopeRef.current = pastScope;
  const saveRef = useRef<() => Promise<boolean>>(async () => false);
  busyRef.current = commands.busy || Boolean(commands.pending) || reading;
  operationRef.current = operation;
  wsRef.current = ws;
  selectedRef.current = selected;
  const setDirty = useCallback((value: boolean) => {
    dirtyRef.current = value;
    setDirtyState(value);
  }, []);
  const fail = useCallback(
    (reason: unknown) => message.error(reason instanceof Error ? reason.message : '未完成，请保留输入后重试'),
    [message],
  );
  const needsIdentity =
    requestedMode === 'bedside' ||
    mode === 'bedside' ||
    Boolean(identity) ||
    ws?.task.care_setting === 'Bedside';
  const active = Boolean(
    ws?.workspace_record &&
      ['Draft', 'Returned'].includes(ws.workspace_record.status) &&
      ['Assigned', 'In Progress'].includes(ws.task.status),
  );
  const canEnter = Boolean(ws?.can_conclude || ws?.editable_items?.length);
  const locked = reading || commands.busy || Boolean(commands.pending);
  const editable = active && canEnter && (!needsIdentity || Boolean(identity));
  const content = ws ? assessmentEntry(watched, base.current || ws.content, ws.definition) : undefined;
  const progress = ws && content ? assessmentProgress(content, ws.definition) : undefined;
  const updateVersions = useCallback((value: Row) => {
    versions.current = {
      expected_modified: value.workspace_record?.modified,
      native_modified: value.task.modified,
    };
  }, []);
  const adopt = useCallback(
    (value: Row) => {
      setWs(value);
      wsRef.current = value;
      updateVersions(value);
      base.current = structuredClone(value.content);
      form.resetFields();
      form.setFieldsValue(value.content);
      setDirty(false);
      paused.current = false;
      setReview(undefined);
      setStep(
        value.workspace_record?.status === 'Pending Signature'
          ? 3
          : value.task.status === 'Completed'
            ? 4
            : 0,
      );
    },
    [form, setDirty, updateVersions],
  );
  const refreshHistory = useCallback(async (name = selectedRef.current, scopeKind = pastScopeRef.current) => {
    const id = ++historySequence.current;
    try {
      setPastProblem('');
      const value = await call('history', { name, scope_kind: scopeKind });
      if (name === selectedRef.current && id === historySequence.current) setPast(value);
    } catch (reason) {
      if (name === selectedRef.current && id === historySequence.current) {
        setPast(undefined);
        setPastProblem(reason instanceof Error ? reason.message : '历史记录读取未完成');
      }
    }
  }, []);
  const load = useCallback(
    async (name: string, replace = true) => {
      const id = ++sequence.current;
      setReading(true);
      setProblem('');
      try {
        const value = await call('detail', { name });
        if (id !== sequence.current || name !== selectedRef.current) return;
        if (replace) adopt(value);
        else {
          setWs(value);
          wsRef.current = value;
          updateVersions(value);
        }
        return value;
      } catch (reason) {
        if (id === sequence.current) setProblem(reason instanceof Error ? reason.message : '读取未完成');
        throw reason;
      } finally {
        if (id === sequence.current) setReading(false);
      }
    },
    [adopt, updateVersions],
  );
  useEffect(() => {
    if (!allowed) return;
    let alive = true;
    call('options')
      .then((value) => {
        if (!alive) return;
        setOptions(value);
        const query = new URLSearchParams(locationRef.current.search);
        setFilters({
          company: query.get('company') || (value.companies.length === 1 ? value.companies[0] : ''),
          department: query.get('department') || (value.departments.length === 1 ? value.departments[0] : ''),
          scope: value.default_scope,
          patient: query.get('p') || '',
          encounter: query.get('enc') === 'current' ? '' : query.get('enc') || '',
          patient_episode: query.get('ep') || '',
        });
      })
      .catch((reason) => alive && setProblem(reason.message));
    return () => {
      alive = false;
    };
  }, [allowed]);
  useEffect(() => {
    const [patient, encounter, episode] = JSON.parse(contextKey);
    setFilters((previous) =>
      previous
        ? {
            ...previous,
            patient: patient || '',
            encounter: encounter === 'current' ? '' : encounter || '',
            patient_episode: episode || '',
          }
        : previous,
    );
  }, [contextKey]);
  useEffect(() => {
    clearTimeout(timer.current);
    historySequence.current++;
    setWs(undefined);
    wsRef.current = undefined;
    setReview(undefined);
    setPast(undefined);
    setEvents(undefined);
    setIdentity(undefined);
    setOutcome(undefined);
    setQuestion(0);
    setTab('entry');
    setStep(0);
    setPastScope('episode');
    setDirty(false);
    setOperation(undefined);
    base.current = undefined;
    revision.current = 0;
    paused.current = false;
    if (!selected || !allowed) return;
    let alive = true;
    setMode(requestedMode);
    void load(selected)
      .then((value) => {
        if (!alive || !value) return;
        if (value.task.care_setting === 'Bedside') setMode('bedside');
        void refreshHistory(selected, 'episode');
      })
      .catch(() => {});
    return () => {
      alive = false;
      sequence.current++;
      clearTimeout(timer.current);
    };
  }, [selected, allowed, requestedMode, load, refreshHistory, setDirty]);
  useEffect(() => {
    const authority = () => {
      sequence.current++;
      historySequence.current++;
      clearTimeout(timer.current);
      setWs(undefined);
      wsRef.current = undefined;
      form.resetFields();
      base.current = undefined;
      setPast(undefined);
      setEvents(undefined);
      setOperation(undefined);
      setIdentity(undefined);
      setDenied(true);
    };
    const network = () => setOnline(navigator.onLine);
    const leave = (event: BeforeUnloadEvent) => {
      if (dirtyRef.current) {
        event.preventDefault();
        event.returnValue = '';
      }
    };
    window.addEventListener('rehab-authority-changed', authority);
    window.addEventListener('online', network);
    window.addEventListener('offline', network);
    window.addEventListener('beforeunload', leave);
    return () => {
      clearTimeout(timer.current);
      window.removeEventListener('rehab-authority-changed', authority);
      window.removeEventListener('online', network);
      window.removeEventListener('offline', network);
      window.removeEventListener('beforeunload', leave);
    };
  }, [form]);
  useEffect(() => {
    if (!dirty && !commands.busy && !commands.pending && !operation) return;
    const unblock = history.block(() => message.warning('请先暂存当前草稿、关闭办理表单或核对原请求回执'));
    releaseBlock.current = unblock;
    return () => {
      unblock();
      if (releaseBlock.current === unblock) releaseBlock.current = undefined;
    };
  }, [dirty, commands.busy, commands.pending, operation, message]);
  const go = (path: string) => {
    if (dirtyRef.current || commands.busy || commands.pending || operation) {
      message.warning('请先暂存当前输入并核对操作回执');
      return;
    }
    history.push(path);
  };
  const back = () => {
    const query = new URLSearchParams(location.search);
    query.delete('task');
    query.delete('mode');
    go('/03/01?' + query);
  };
  const changed = () => {
    setDirty(true);
    revision.current++;
    setChangeVersion(revision.current);
    setReview(undefined);
    setSaveState(online ? '有修改，等待自动暂存' : '离线输入尚未同步');
    clearTimeout(timer.current);
  };
  useEffect(() => {
    if (!changeVersion || !dirty || !editable || !online || locked || operation || paused.current) return;
    timer.current = setTimeout(() => {
      if (!busyRef.current && !operationRef.current) void saveRef.current();
    }, 1800);
    return () => clearTimeout(timer.current);
  }, [changeVersion, dirty, editable, online, locked, operation]);
  const entryData = (extra: Row = {}) => ({
    name: selected,
    ...versions.current,
    entry_mode: needsIdentity ? 'bedside' : 'desktop',
    bedside_token: identity?.token,
    identity_confirmed: Boolean(identity),
    ...extra,
  });
  const execute = async (action: string, data: Row, applied?: (value: Row) => Promise<void> | void) => {
    clearTimeout(timer.current);
    setWork(action);
    try {
      return await commands.execute(action, data, async (value) => {
        setOutcome({ ...value, task: selected });
        await applied?.(value);
      });
    } finally {
      setWork('');
    }
  };
  const saveDraft = async () => {
    const current = wsRef.current;
    if (!current || !active || locked) return false;
    if (needsIdentity && !identity) {
      message.warning('请先核对床旁患者身份，当前输入继续保留');
      return false;
    }
    if (!navigator.onLine) {
      open('offline');
      message.warning('当前离线，请加密保存本设备草稿');
      return false;
    }
    const stamp = revision.current;
    const value = assessmentEntry(
      form.getFieldsValue(true),
      base.current || current.content,
      current.definition,
    );
    setSaveState('正在暂存');
    const ok = await execute('assessment_save', entryData({ content: value }), async (result) => {
      versions.current = { expected_modified: result.modified, native_modified: result.native_modified };
      base.current = structuredClone(value);
      paused.current = false;
      if (result.recovered) {
        const latest = await load(selected, false);
        if (latest && !['Draft', 'Returned'].includes(latest.workspace_record?.status)) {
          message.warning('原请求已保存，但当前评估已冻结或关闭；保留本设备未同步输入，不能覆盖原记录');
          paused.current = true;
        }
      }
      if (revision.current === stamp) setDirty(false);
      setSaveState('草稿已在服务器暂存');
    });
    if (!ok) {
      paused.current = true;
      setSaveState('暂存未完成，输入已保留；请查询回执或核对服务器版本');
    }
    return ok;
  };
  saveRef.current = saveDraft;
  const open = (kind: string, target?: Row) => {
    clearTimeout(timer.current);
    operationForm.resetFields();
    setOperation({ kind, target });
  };
  const readTicket = () => {
    const id = sequence.current;
    const name = selectedRef.current;
    return () => id === sequence.current && name === selectedRef.current;
  };
  const verifyIdentity = async (start = false) => {
    const current = readTicket();
    setReading(true);
    try {
      const value = await call('identity', { name: selected });
      if (!current()) return;
      open('identity', { ...value, start });
    } catch (reason) {
      if (current()) fail(reason);
    } finally {
      if (current()) setReading(false);
    }
  };
  const clock = async () => {
    const current = readTicket();
    setReading(true);
    try {
      const value = await call('clock');
      if (!current()) return;
      form.setFieldValue('observed_at', dayjs(value.now));
      changed();
    } catch (reason) {
      if (current()) fail(reason);
    } finally {
      if (current()) setReading(false);
    }
  };
  const preview = async () => {
    if (!ws) return;
    if (dirtyRef.current && !(await saveDraft())) return;
    const current = readTicket();
    const value: Row = assessmentEntry(
      form.getFieldsValue(true),
      base.current || ws?.content,
      ws?.definition,
    );
    setReading(true);
    try {
      const result = await call(
        'preview',
        { action: 'entry', data: { name: selected, content: value } },
        true,
      );
      if (!current()) return;
      setReview(result);
      if (step === 0 && result.score.complete && value.observed_at) setStep(1);
      else if (step === 1 && result.ready) {
        form.setFieldValue('confirmed', false);
        setStep(2);
      } else message.warning('请处理列出的缺项及实际评估时间，草稿不会按零分补齐');
    } catch (reason) {
      if (current()) fail(reason);
    } finally {
      if (current()) setReading(false);
    }
  };
  const compareServer = async () => {
    if (!ws || !base.current) return;
    const current = readTicket();
    setReading(true);
    try {
      const latest = await call('detail', { name: selected });
      if (!current()) return;
      open('merge', {
        server: latest,
        local: assessmentEntry(form.getFieldsValue(true), base.current || ws?.content, ws?.definition),
        base: structuredClone(base.current),
        choices: {},
      });
    } catch (reason) {
      if (current()) fail(reason);
    } finally {
      if (current()) setReading(false);
    }
  };
  const patientOptions = async (params: Row) => {
    try {
      return (await call('patients', { search: params.keyWords || '', selected: params.selected || '' }))
        .people;
    } catch (reason) {
      fail(reason);
      return [];
    }
  };
  const staffRequest = async (params: Row) => {
    try {
      const value = await call('staff', {
        company: params.company,
        task: params.task || '',
        search: params.keyWords || '',
        selected: params.selected || '',
      });
      setStaffOptions((previous) => ({
        ...previous,
        ...Object.fromEntries(value.people.map((person: Row) => [person.value, person.roles])),
      }));
      return value.people;
    } catch (reason) {
      fail(reason);
      return [];
    }
  };
  const showAssignment = () => {
    setAssignment(undefined);
    setAssignmentValues({});
    open('assign');
    const unique = [
      ...new Map(
        chosen.map((row) => [
          `${row.patient}:${row.encounter_key}`,
          { patient: row.patient, encounter: row.encounter_key, episode: filters?.patient_episode || '' },
        ]),
      ).values(),
    ];
    operationForm.setFieldsValue({
      patients: unique.length
        ? unique
        : filters?.patient && filters?.encounter
          ? [{ patient: filters.patient, encounter: filters.encounter, episode: filters.patient_episode }]
          : [{}],
      assignments: [{}],
      stage: 'Initial',
    });
    const initial = {
      ...operationForm.getFieldsValue(true),
      company: filters?.company || (options?.companies?.length === 1 ? options.companies[0] : undefined),
    };
    operationForm.setFieldsValue(initial);
    setAssignmentValues(initial);
  };
  const operationSubmit = async (values: Row) => {
    const kind = operation?.kind,
      target = operation?.target;
    if (kind === 'identity') {
      const next = target;
      setIdentity(next);
      if (ws) {
        setWs({ ...ws, identity: next.identity, episode: next.episode });
        wsRef.current = { ...ws, identity: next.identity, episode: next.episode };
      }
      if (next.start) {
        const ok = await execute(
          'assessment_start',
          entryData({
            episode: next.episode,
            bedside_token: next.token,
            identity_confirmed: values.confirmed,
          }),
          async () => {
            await load(selected);
          },
        );
        if (!ok) return false;
      }
      paused.current = false;
      setOperation(undefined);
      return true;
    }
    if (kind === 'cancel')
      return execute(
        'assessment_cancel',
        { name: selected, ...versions.current, reason: values.reason },
        async () => {
          setOperation(undefined);
          await load(selected);
          table.current?.reload();
        },
      );
    if (kind === 'delegate')
      return execute(
        'assessment_delegate',
        {
          name: selected,
          ...versions.current,
          responsibilities: (values.responsibilities || []).map((row: Row) => ({
            idx: row.idx,
            user: row.user,
            role: row.role,
          })),
        },
        async () => {
          setOperation(undefined);
          await load(selected);
        },
      );
    if (kind === 'assign') {
      const data = {
        company: values.company,
        patients: (values.patients || []).map((row: Row) => ({
          patient: row.patient,
          encounter: row.encounter,
          episode: row.episode || '',
        })),
        stage: values.stage,
        remarks: values.remarks || '',
        due_date: values.due_date?.format?.('YYYY-MM-DD') || values.due_date,
        assignments: (values.assignments || []).map((row: Row) => ({
          template: row.template,
          assignee: row.assignee,
          role: row.role,
          due_date:
            row.due_date?.format?.('YYYY-MM-DD') ||
            row.due_date ||
            values.due_date?.format?.('YYYY-MM-DD') ||
            values.due_date,
        })),
      };
      const result = await call('preview', { action: 'assignment', data }, true);
      setAssignment({ data, preview: result });
      open('assignment_preview');
      return false;
    }
    if (kind === 'assignment_preview')
      return execute(
        'assessment_assign',
        { ...assignment?.data, token: assignment?.preview.token },
        async (value) => {
          setAssignment({ ...assignment, result: value });
          setOperation(undefined);
          setChosen([]);
          table.current?.reload();
        },
      );
    if (kind === 'offline') {
      if (!boot || !ws) return false;
      if (values.intent === 'save') {
        await saveEncrypted(boot.user, selected, values.phrase, {
          task: selected,
          patient: ws.task.patient,
          encounter: ws.encounter_key,
          template_digest: ws.task.template_digest,
          record_modified: versions.current.expected_modified,
          native_modified: versions.current.native_modified,
          base: base.current,
          content: assessmentEntry(form.getFieldsValue(true), base.current || ws.content, ws.definition),
          created_at: new Date().toISOString(),
        });
        operationForm.setFieldValue('phrase', undefined);
        setSaveState('本设备密文已保存，尚未同步服务器');
        message.warning('仅保存本设备密文，未提交、未签署');
        setOperation(undefined);
        return true;
      }
      if (values.intent === 'clear') {
        await clearEncrypted(boot.user, selected);
        operationForm.setFieldValue('phrase', undefined);
        message.info('已清除本设备此任务密文，服务器记录未改变');
        setOperation(undefined);
        return true;
      }
      if (!navigator.onLine) throw new Error('请联网后核对当前来源再解锁草稿');
      const latest = await call('detail', { name: selected });
      const local = await readEncrypted(boot.user, selected, values.phrase);
      operationForm.setFieldValue('phrase', undefined);
      if (
        local.task !== selected ||
        local.patient !== latest.task.patient ||
        local.encounter !== latest.encounter_key ||
        local.template_digest !== latest.task.template_digest
      )
        throw new Error('密文与当前患者、就诊、任务或量表版本不一致，原密文保留');
      if (!['Draft', 'Returned'].includes(latest.workspace_record?.status))
        throw new Error('服务器版本已冻结，不能覆盖；原密文继续保留');
      if (
        local.record_modified !== latest.workspace_record.modified ||
        local.native_modified !== latest.task.modified
      ) {
        open('merge', { server: latest, local: local.content, base: local.base });
        return false;
      }
      adopt(latest);
      form.setFieldsValue(local.content);
      base.current = local.base;
      setDirty(true);
      paused.current = true;
      setSaveState('本设备草稿已解锁，尚待核对并在线暂存');
      setOperation(undefined);
      return true;
    }
    if (kind === 'merge') {
      const server = target.server;
      const ok = await execute(
        'assessment_merge',
        entryData({
          expected_modified: server.workspace_record?.modified,
          native_modified: server.task.modified,
          base_answers: target.base.answers,
          base_content: target.base,
          content: target.local,
          choices: values.choices || {},
        }),
        async () => {
          setOperation(undefined);
          await load(selected);
        },
      );
      return ok;
    }
    return false;
  };
  const pending = commands.pending && (
    <Alert
      showIcon
      type="warning"
      title="结果待确认，当前输入已保留"
      description="请先查询原请求；没有原回执时才可重试同一请求。"
      action={
        <Space>
          <Button disabled={commands.busy} onClick={commands.recover}>
            查询原请求
          </Button>
          <Button disabled={commands.busy || !commands.retryAllowed} onClick={() => void commands.retry()}>
            重试原请求
          </Button>
        </Space>
      }
    />
  );
  const historyRows = (past?.groups || []).flatMap((group: Row) =>
    group.records.map((row: Row) => ({
      ...row,
      rule_version: group.template_digest,
      current_version: group.current,
    })),
  );
  const eventRows = (events?.versions || []).flatMap((row: Row) =>
    row.events.map((event: Row) => ({ ...event, revision: row.revision })),
  );
  const note = outcome && (!selected || outcome.task === selected) && (
    <Alert
      showIcon
      type={outcome.blocked || outcome.status === 'Partial' ? 'warning' : 'success'}
      title={outcome.message || '已读取本次业务结果'}
    />
  );
  if (!boot)
    return error && !loading ? (
      <Result
        status="error"
        title="康复评估加载失败"
        extra={<Button onClick={() => window.location.reload()}>重新加载</Button>}
      />
    ) : (
      <Skeleton active />
    );
  return (
    <ProLayout
      title="康复诊疗平台"
      logo="/assets/rehab/images/rehab.svg"
      layout="mix"
      route={{ routes: navigation(boot) }}
      location={{ pathname: '/03/01' }}
      avatarProps={{ title: boot.full_name }}
      menuItemRender={(item, dom) => (
        <a
          href={navigationHref(item.path || '/')}
          onClick={(event) => {
            event.preventDefault();
            if (dirtyRef.current || locked || operation) {
              message.warning('请先暂存当前输入、关闭表单并核对原请求');
              return;
            }
            const path = navigationHref(item.path || '/');
            if (path.startsWith('/desk/')) window.location.assign(path);
            else go(path.replace(/^\/rehab/, ''));
          }}
        >
          {dom}
        </a>
      )}
    >
      <PageContainer
        title="康复评估"
        breadcrumb={{ items: [{ title: '诊疗与评估' }, { title: '康复评估' }] }}
        extra={
          selected
            ? [
                <Button
                  key="refresh"
                  disabled={locked}
                  onClick={() => {
                    if (dirtyRef.current) {
                      message.warning('请先暂存或核对当前输入，刷新不会覆盖未保存草稿');
                      return;
                    }
                    void load(selected).catch(fail);
                  }}
                >
                  刷新原记录
                </Button>,
                <Button key="back" disabled={locked} onClick={back}>
                  返回任务队列
                </Button>,
              ]
            : []
        }
      >
        {!allowed || denied ? (
          <Result
            status="403"
            title="当前评估授权已变化或未获授权"
            extra={<Button onClick={() => window.location.reload()}>重新核对权限</Button>}
          />
        ) : !options || !filters ? (
          problem ? (
            <Result
              status="error"
              title="评估配置读取未完成"
              subTitle={problem}
              extra={<Button onClick={() => window.location.reload()}>重新读取</Button>}
            />
          ) : (
            <Skeleton active />
          )
        ) : selected ? (
          !ws || ws.task.name !== selected ? (
            problem ? (
              <Result
                status="error"
                title="评估任务读取未完成"
                subTitle={problem}
                extra={<Button onClick={() => void load(selected).catch(fail)}>重新读取任务</Button>}
              />
            ) : (
              <Skeleton active />
            )
          ) : (
            <>
              {pending}
              {note}
              {!online && (
                <Alert
                  showIcon
                  type="warning"
                  title="当前离线，输入尚未同步"
                  description="可保存本设备加密草稿；联网并核对来源后再同步，离线不能提交或签署。"
                />
              )}
              <ProDescriptions
                column={{ xs: 1, sm: 2, md: 3 }}
                dataSource={{
                  ...ws.identity,
                  patient: ws.task.patient,
                  bed: ws.identity.bed || '当前床位未登记或不适用',
                }}
                columns={fields([
                  ['patient_name', '患者'],
                  ['patient', '患者号'],
                  ['bed', '当前床位'],
                ])}
              />
              <Collapse
                defaultActiveKey={screens.md ? ['context'] : []}
                items={[
                  {
                    key: 'context',
                    label: '本次就诊、量表与责任',
                    children: (
                      <ProDescriptions
                        column={{ xs: 1, sm: 2, md: 3 }}
                        dataSource={{
                          visit: ws.encounter_key,
                          episode: ws.episode || '未关联康复疗程',
                          template: ws.task.template_name_snapshot || ws.task.assessment_template,
                          stage: stages[ws.task.stage],
                          assignee: ws.task.assigned_to_name,
                          state: statuses[ws.workspace_record?.status || ws.task.status],
                        }}
                        columns={fields([
                          ['visit', '本次就诊'],
                          ['episode', '康复疗程'],
                          ['assignee', '主评估人'],
                          ['template', '本次量表'],
                          ['stage', '评估阶段'],
                          ['state', '当前状态'],
                        ])}
                      />
                    ),
                  },
                ]}
              />
              <Space wrap>
                <Segmented
                  value={mode}
                  onChange={(value) => setMode(String(value))}
                  options={[
                    { label: '完整量表', value: 'desktop' },
                    { label: '移动床旁', value: 'bedside' },
                  ]}
                />
                {active && canEnter && (
                  <Button disabled={locked} onClick={() => open('offline')}>
                    本设备加密草稿
                  </Button>
                )}
                {active && canEnter && (
                  <Button disabled={locked || !online} onClick={compareServer}>
                    核对服务器版本
                  </Button>
                )}
                {active && ws.can_delegate && (
                  <Button
                    disabled={locked}
                    onClick={() => {
                      if (dirtyRef.current) {
                        message.warning('请先暂存题项再分派职责');
                        return;
                      }
                      open('delegate');
                      operationForm.setFieldsValue({ responsibilities: ws.content.responsibilities || [] });
                    }}
                  >
                    题项岗位与责任
                  </Button>
                )}
                {ws.capabilities?.can_cancel && (
                  <Button
                    danger
                    disabled={locked}
                    onClick={() => {
                      if (dirtyRef.current) {
                        message.warning('请先暂存当前内容再取消任务');
                        return;
                      }
                      open('cancel');
                    }}
                  >
                    取消未完成评估
                  </Button>
                )}
                {needsIdentity && active && canEnter && (
                  <Button disabled={locked || !online} onClick={() => void verifyIdentity()}>
                    重新核对床旁身份
                  </Button>
                )}
              </Space>
              {needsIdentity && active && canEnter && !identity && (
                <Alert
                  showIcon
                  type="warning"
                  title="请先核对当前床旁患者身份"
                  action={
                    <Button disabled={locked || !online} onClick={() => void verifyIdentity()}>
                      核对后继续录入
                    </Button>
                  }
                />
              )}
              {active && !canEnter && (
                <Alert
                  showIcon
                  type="info"
                  title="当前为只读查阅；评估填写由主评估人及已分派题项人员办理。"
                />
              )}
              {identity && <Tag color="green">本人已核对当前床旁身份</Tag>}
              <Tabs
                activeKey={tab}
                onChange={(value) => {
                  setTab(value);
                  if (value === 'history') void refreshHistory();
                  if (value === 'events') {
                    const current = readTicket();
                    void call('events', { name: selected })
                      .then((result) => {
                        if (current()) setEvents(result);
                      })
                      .catch((reason) => {
                        if (current()) fail(reason);
                      });
                  }
                }}
                items={[
                  {
                    key: 'entry',
                    label: '评估实施',
                    children: (
                      <>
                        <Steps
                          size="small"
                          responsive
                          current={screens.md ? step : 0}
                          items={(screens.md
                            ? ['量表题项', '结论与目标', '提交前复核', '本人签署', '记录与归档']
                            : [
                                `${step + 1}/5 ${['量表题项', '结论与目标', '提交前复核', '本人签署', '记录与归档'][step]}`,
                              ]
                          ).map((title) => ({ title }))}
                        />
                        <ProForm
                          name="rehab-assessment-entry"
                          key={selected}
                          form={form}
                          initialValues={ws.content}
                          submitter={false}
                          disabled={
                            (step < 3 && !editable) ||
                            Boolean(commands.pending) ||
                            (commands.busy && work !== 'assessment_save')
                          }
                          onValuesChange={(values) => {
                            if (Object.keys(values).some((key) => !['confirmed', 'phrase'].includes(key)))
                              changed();
                          }}
                        >
                          {step === 0 && (
                            <>
                              <Progress percent={progress?.percent || 0} />
                              <Typography.Paragraph>
                                {progress?.answered || 0} / {progress?.total || 0}{' '}
                                项已登记分值；未评、无法评估、缺分和零分分别保留，正式总分由服务器核验。
                              </Typography.Paragraph>
                              {review?.problems?.length > 0 && (
                                <Alert
                                  showIcon
                                  type="warning"
                                  title="请处理评估缺项"
                                  description={
                                    <Space direction="vertical">
                                      {review?.problems.map((row: Row) => (
                                        <Button
                                          key={`${row.idx || row.field}:${row.message}`}
                                          type="link"
                                          onClick={() => {
                                            if (row.idx) {
                                              setQuestion(row.idx - 1);
                                              form.scrollToField(['answers', row.idx - 1, 'state']);
                                            } else form.scrollToField(row.field);
                                          }}
                                        >
                                          {row.message}
                                        </Button>
                                      ))}
                                    </Space>
                                  }
                                />
                              )}
                              {ws.definition.parameters.map((parameter: Row, index: number) => {
                                if (mode === 'bedside' && question !== index) return null;
                                const enabled = ws.editable_items.includes(parameter.idx);
                                return (
                                  <ProCard
                                    key={parameter.idx}
                                    title={`${parameter.idx}. ${parameter.parameter}`}
                                    variant="outlined"
                                  >
                                    <Typography.Paragraph type="secondary">
                                      {parameter.description}
                                    </Typography.Paragraph>
                                    <ProFormRadio.Group
                                      name={['answers', index, 'state']}
                                      label="本项记录状态"
                                      disabled={!enabled || !editable}
                                      options={Object.entries(answerStates).map(([value, label]) => ({
                                        value,
                                        label,
                                      }))}
                                      fieldProps={{
                                        onChange: (event) => {
                                          if (event.target.value !== 'Answered')
                                            form.setFieldValue(['answers', index, 'score'], null);
                                        },
                                      }}
                                    />
                                    <ProFormDependency name={[['answers', index, 'state']]}>
                                      {(values) =>
                                        values.answers?.[index]?.state === 'Answered' ? (
                                          parameter.allowed_scores?.length ? (
                                            <ProFormSelect
                                              name={['answers', index, 'score']}
                                              label="本次评分"
                                              disabled={!enabled || !editable}
                                              options={parameter.allowed_scores.map((option: Row) => ({
                                                value: option.score,
                                                label: `${option.score} 分 · ${option.label}`,
                                              }))}
                                            />
                                          ) : (
                                            <ProFormDigit
                                              name={['answers', index, 'score']}
                                              label="本次评分"
                                              disabled={!enabled || !editable}
                                              min={parameter.minimum_score}
                                              max={parameter.maximum_score}
                                              fieldProps={{ precision: 0 }}
                                            />
                                          )
                                        ) : values.answers?.[index]?.state === 'Unable' ? (
                                          <ProFormTextArea
                                            name={['answers', index, 'reason']}
                                            label="无法评估的具体原因"
                                            disabled={!enabled || !editable}
                                            fieldProps={{ maxLength: 2000 }}
                                          />
                                        ) : null
                                      }
                                    </ProFormDependency>
                                    {!enabled && (
                                      <Typography.Paragraph type="secondary">
                                        本项由其他指定岗位录入，当前账号只读。
                                      </Typography.Paragraph>
                                    )}
                                    {ws.content.answers[index]?.actor_name && (
                                      <Typography.Text type="secondary">
                                        实际记录人：{ws.content.answers[index].actor_name}
                                      </Typography.Text>
                                    )}
                                    <Collapse
                                      items={[
                                        {
                                          key: 'explain',
                                          label: '查看题目与选项解析',
                                          children: (
                                            <>
                                              <Typography.Paragraph>
                                                {parameter.description}
                                              </Typography.Paragraph>
                                              {parameter.allowed_scores?.length > 0 && (
                                                <ProTable
                                                  search={false}
                                                  options={false}
                                                  pagination={false}
                                                  rowKey="score"
                                                  dataSource={parameter.allowed_scores}
                                                  columns={fields([
                                                    ['score', '分值'],
                                                    ['label', '选项说明'],
                                                  ])}
                                                />
                                              )}
                                            </>
                                          ),
                                        },
                                      ]}
                                    />
                                  </ProCard>
                                );
                              })}
                              {mode === 'bedside' && (
                                <Space>
                                  <Button
                                    disabled={question === 0 || locked}
                                    onClick={() => setQuestion((value) => Math.max(0, value - 1))}
                                  >
                                    上一项
                                  </Button>
                                  <Typography.Text>
                                    {question + 1} / {ws.definition.parameters.length}
                                  </Typography.Text>
                                  <Button
                                    disabled={
                                      question >= ws.definition.parameters.length - 1 || locked || !editable
                                    }
                                    onClick={async () => {
                                      if (await saveDraft()) setQuestion((value) => value + 1);
                                    }}
                                  >
                                    暂存并下一项
                                  </Button>
                                </Space>
                              )}
                              <ProFormTextArea
                                name="notes"
                                label="本次观察记录"
                                disabled={!ws.can_conclude || !editable}
                                fieldProps={{ maxLength: 8000 }}
                              />
                            </>
                          )}
                          {step === 1 && (
                            <>
                              <ProFormTextArea name="problem" label="功能问题" rules={required} />
                              <ProFormTextArea name="conclusion" label="专业结论" rules={required} />
                              <ProFormTextArea name="recommendations" label="后续建议" rules={required} />
                              <Space>
                                <Segmented
                                  value={phraseKind}
                                  onChange={(value) => setPhraseKind(String(value))}
                                  options={[
                                    { label: '结论话术', value: 'Conclusion' },
                                    { label: '建议话术', value: 'Recommendation' },
                                  ]}
                                />
                                <ProFormSelect
                                  name="phrase"
                                  label="选择话术"
                                  options={(ws.phrases || [])
                                    .filter((row: Row) => row.kind === phraseKind)
                                    .map((row: Row) => ({ value: row.name, label: row.title }))}
                                />
                                <Button
                                  onClick={() => {
                                    const phrase = ws.phrases.find(
                                      (row: Row) =>
                                        row.name === form.getFieldValue('phrase') && row.kind === phraseKind,
                                    );
                                    if (!phrase) {
                                      message.warning('请先选择适用话术');
                                      return;
                                    }
                                    const key =
                                      phraseKind === 'Conclusion' ? 'conclusion' : 'recommendations';
                                    form.setFieldValue(
                                      key,
                                      [form.getFieldValue(key), phrase.content].filter(Boolean).join('\n'),
                                    );
                                    changed();
                                    message.info('话术已追加，请由本人核实后保存');
                                  }}
                                >
                                  追加所选话术
                                </Button>
                              </Space>
                              <ProFormSelect
                                name="goal"
                                label="关联本疗程目标"
                                showSearch
                                request={async (params) => {
                                  try {
                                    return (
                                      await call('goals', { name: selected, search: params.keyWords || '' })
                                    ).rows.map((row: Row) => ({ value: row.name, label: row.title }));
                                  } catch (reason) {
                                    fail(reason);
                                    return [];
                                  }
                                }}
                              />
                              <ProFormDatePicker name="review_on" label="下一复评日期" rules={required} />
                              <Alert
                                showIcon
                                type="info"
                                title="专业结论和建议须由实际责任人核实，关联目标不会自动使医嘱或治疗方案生效。"
                              />
                            </>
                          )}
                          {step < 2 && (
                            <>
                              <ProFormDateTimePicker
                                name="observed_at"
                                label="实际评估时间（医院时间）"
                                disabled={!ws.can_conclude || !editable}
                              />
                              <Button
                                disabled={!ws.can_conclude || !editable || locked || !online}
                                onClick={clock}
                              >
                                填写医院当前时间
                              </Button>
                            </>
                          )}
                          {step === 2 && review && (
                            <>
                              <ProDescriptions
                                column={{ xs: 1, sm: 2 }}
                                dataSource={{
                                  ...content,
                                  total: review.score.total,
                                  template: ws.task.template_name_snapshot || ws.task.assessment_template,
                                }}
                                columns={fields([
                                  ['template', '冻结量表'],
                                  ['total', '本次总分'],
                                  ['observed_at', '实际评估时间'],
                                  ['problem', '功能问题'],
                                  ['conclusion', '专业结论'],
                                  ['recommendations', '后续建议'],
                                  ['review_on', '复评日期'],
                                ])}
                              />
                              <ProFormCheckbox name="confirmed" rules={consent}>
                                本人已核对本次题项、实际时间和专业结论，确认提交至待签署
                              </ProFormCheckbox>
                            </>
                          )}
                          {step >= 3 && (
                            <>
                              <ProDescriptions
                                column={{ xs: 1, sm: 2 }}
                                dataSource={{
                                  ...ws.task,
                                  conclusion: ws.content.conclusion,
                                  recommendations: ws.content.recommendations,
                                }}
                                columns={fields([
                                  ['total_score', '内部归档总分'],
                                  ['assessed_at', '实际评估时间'],
                                  ['conclusion', '专业结论'],
                                  ['recommendations', '后续建议'],
                                ])}
                              />
                              <Alert showIcon type="warning" title={ws.signature.notice} />
                              <Space wrap>
                                <Button
                                  disabled={
                                    locked ||
                                    ws.workspace_record?.status !== 'Pending Signature' ||
                                    !ws.content.signers?.includes(boot.user)
                                  }
                                  onClick={() =>
                                    void execute(
                                      'signature_request',
                                      {
                                        name: ws.workspace_record.name,
                                        expected_modified: ws.workspace_record.modified,
                                      },
                                      async () => {
                                        await load(selected);
                                      },
                                    )
                                  }
                                >
                                  本人签署状态核对
                                </Button>
                                <Button onClick={() => go(`/03/02?task=${encodeURIComponent(selected)}`)}>
                                  查看报告与版本
                                </Button>
                                <Button
                                  onClick={() =>
                                    go(
                                      '/03/03?' +
                                        new URLSearchParams({
                                          p: ws.task.patient,
                                          enc: ws.encounter_key,
                                          ep: ws.episode || '',
                                        }),
                                    )
                                  }
                                >
                                  进入目标与方案
                                </Button>
                              </Space>
                            </>
                          )}
                        </ProForm>
                      </>
                    ),
                  },
                  {
                    key: 'history',
                    label: '关联历史评估',
                    children: (
                      <>
                        <Alert
                          showIcon
                          type="info"
                          title={past?.scope_label || '正在按当前患者与量表关联历史记录'}
                          description={past?.notice || pastProblem}
                        />
                        <Space>
                          <Segmented
                            value={pastScope}
                            onChange={(value) => {
                              setPastScope(String(value));
                              void refreshHistory(selected, String(value));
                            }}
                            options={[
                              { label: '本次就诊', value: 'episode' },
                              { label: '本机构授权就诊', value: 'patient' },
                            ]}
                          />
                          <Button disabled={locked || !online} onClick={() => void refreshHistory()}>
                            刷新原始历史
                          </Button>
                        </Space>
                        <ProTable
                          rowKey="name"
                          search={false}
                          options={false}
                          scroll={{ x: 'max-content' }}
                          pagination={{ defaultPageSize: 20, showSizeChanger: false }}
                          dataSource={historyRows}
                          columns={[
                            ...fields([
                              ['name', '原评估编号'],
                              ['template', '评估量表'],
                              ['assessed_at', '实际评估时间'],
                              ['submitted_by_name', '评估人员'],
                              ['total_score', '原始总分'],
                            ]),
                            { title: '阶段', dataIndex: 'stage', valueEnum: stages },
                            {
                              title: '量表版本',
                              render: (_, row) => (
                                <Tag>{row.current_version ? '本任务同版本' : '其他冻结版本'}</Tag>
                              ),
                            },
                            {
                              title: '报告状态',
                              dataIndex: 'validity',
                              valueEnum: { Current: '原记录', Voided: '已作废', Superseded: '已被修订替代' },
                            },
                            {
                              title: '操作',
                              valueType: 'option',
                              fixed: 'right',
                              render: (_, row) => [
                                <Button
                                  key="original"
                                  type="link"
                                  onClick={async () => {
                                    const current = readTicket();
                                    try {
                                      const result = await call('historical', {
                                        anchor: selected,
                                        name: row.name,
                                        scope_kind: pastScope,
                                      });
                                      if (current()) open('history', result.record);
                                    } catch (reason) {
                                      if (current()) fail(reason);
                                    }
                                  }}
                                >
                                  查看原记录
                                </Button>,
                              ],
                            },
                          ]}
                        />
                      </>
                    ),
                  },
                  {
                    key: 'events',
                    label: '操作历史',
                    children: (
                      <ProTable
                        rowKey="name"
                        search={false}
                        options={false}
                        scroll={{ x: 'max-content' }}
                        dataSource={eventRows}
                        columns={fields([
                          ['actor_name', '实际人员'],
                          ['action', '操作'],
                          ['creation', '医院时间'],
                          ['revision', '版本'],
                          ['note', '原始说明'],
                        ])}
                      />
                    ),
                  },
                ]}
              />
              <Typography.Paragraph type="secondary">
                医院时区：{options.timezone}。草稿、内部归档、医院CA签署和收费状态分别记录。
              </Typography.Paragraph>
              <Typography.Paragraph type="secondary">{saveState}</Typography.Paragraph>
              <FooterToolbar extra={screens.md ? <Typography.Text>{saveState}</Typography.Text> : undefined}>
                {active && canEnter && step < 2 && (
                  <Button
                    disabled={locked || !editable}
                    onClick={() => {
                      paused.current = false;
                      void saveDraft();
                    }}
                  >
                    暂存草稿
                  </Button>
                )}
                {active && step === 1 && (
                  <Button disabled={locked} onClick={() => setStep(0)}>
                    返回题项
                  </Button>
                )}
                {active && step < 2 && (
                  <Button type="primary" disabled={locked || !editable || !ws.can_conclude} onClick={preview}>
                    {step === 0 ? '下一步结论' : '复核提交'}
                  </Button>
                )}
                {active && step === 2 && (
                  <>
                    <Button disabled={locked} onClick={() => setStep(1)}>
                      返回修改
                    </Button>
                    <Button
                      type="primary"
                      disabled={locked || !online || !watched.confirmed || !review?.ready}
                      onClick={() =>
                        void execute(
                          'assessment_submit',
                          entryData({
                            content: assessmentEntry(
                              form.getFieldsValue(true),
                              base.current || ws.content,
                              ws.definition,
                            ),
                            token: review?.token,
                          }),
                          async () => {
                            setDirty(false);
                            await load(selected);
                            void refreshHistory();
                          },
                        )
                      }
                    >
                      提交至待签署
                    </Button>
                  </>
                )}
                {!ws.workspace_record && ws.capabilities?.can_edit && (
                  <Button
                    type="primary"
                    disabled={locked || !online}
                    onClick={() =>
                      needsIdentity
                        ? void verifyIdentity(true)
                        : void execute(
                            'assessment_start',
                            { name: selected, episode: ws.episode },
                            async () => {
                              await load(selected);
                            },
                          )
                    }
                  >
                    {needsIdentity ? '核对并开始床旁评估' : '开始本次评估'}
                  </Button>
                )}
                {dirty && (
                  <Button
                    danger
                    disabled={locked}
                    onClick={() =>
                      modal.confirm({
                        title: '放弃本页尚未暂存的修改？',
                        content: '服务器既有记录和本设备密文均会保留。',
                        okText: '放弃本页修改并返回',
                        cancelText: '继续填写',
                        onOk: () => {
                          setDirty(false);
                          releaseBlock.current?.();
                          releaseBlock.current = undefined;
                          const query = new URLSearchParams(location.search);
                          query.delete('task');
                          history.push('/03/01?' + query);
                        },
                      })
                    }
                  >
                    放弃未保存修改
                  </Button>
                )}
              </FooterToolbar>
            </>
          )
        ) : (
          <>
            {pending}
            {note}
            {problem && <Alert showIcon type="error" title="评估查询未完成" description={problem} />}
            {assignment?.result && (
              <ProTable
                rowKey={(row) => `${row.patient}:${row.encounter}`}
                headerTitle="本次分派及复用结果"
                search={false}
                options={false}
                dataSource={assignment.result.results}
                columns={[
                  ...fields([
                    ['patient', '患者号'],
                    ['status', '结果'],
                    ['reason', '失败原因'],
                  ]),
                  {
                    title: '原任务',
                    render: (_, row) => row.tasks?.map((task: Row) => task.name).join('、'),
                  },
                ]}
              />
            )}
            <ProTable<Row>
              form={{ name: 'rehab-assessment-queue' }}
              key={view}
              actionRef={table}
              rowKey="name"
              scroll={{ x: 'max-content' }}
              pagination={{ current: page, pageSize: 20, showSizeChanger: false, onChange: setPage }}
              params={{ view, ...filters }}
              onSubmit={(values) => {
                setPage(1);
                setFilters((previous) => ({ ...previous, ...values }));
              }}
              onReset={() => {
                setPage(1);
                setFilters((previous) => ({ ...previous, search: '', stage: '' }));
              }}
              toolbar={{
                menu: {
                  type: 'tab',
                  activeKey: view,
                  items: Object.entries(views).map(([key, label]) => ({ key, label })),
                  onChange: (key) => {
                    setView(String(key));
                    setPage(1);
                    setChosen([]);
                  },
                },
              }}
              rowSelection={{
                selectedRowKeys: chosen.map((row) => row.name),
                preserveSelectedRowKeys: true,
                onChange: (keys, rows) => {
                  if (keys.length > 20) {
                    message.warning('一次最多选择20项，超过范围请分批办理');
                    return;
                  }
                  setChosen(rows);
                },
              }}
              toolBarRender={() => [
                <Button
                  key="assign"
                  type="primary"
                  disabled={locked || !options.can_assign}
                  onClick={showAssignment}
                >
                  分派评估任务
                </Button>,
              ]}
              request={async (params) => {
                try {
                  setProblem('');
                  const { current = 1, pageSize: _, ...values } = params;
                  const value = await call('queue', { values, page: current });
                  return { data: value.rows, total: value.total, success: true };
                } catch (reason) {
                  setProblem(reason instanceof Error ? reason.message : '查询未完成');
                  return { data: [], total: 0, success: false };
                }
              }}
              columns={[
                {
                  title: '机构',
                  dataIndex: 'company',
                  hideInTable: true,
                  valueType: 'select',
                  initialValue: filters.company,
                  fieldProps: {
                    options: options.companies.map((value: string) => ({ value, label: value })),
                  },
                },
                {
                  title: '科室',
                  dataIndex: 'department',
                  hideInTable: true,
                  valueType: 'select',
                  initialValue: filters.department,
                  fieldProps: {
                    options: options.departments.map((value: string) => ({ value, label: value })),
                  },
                },
                {
                  title: '责任范围',
                  dataIndex: 'scope',
                  hideInTable: true,
                  valueType: 'select',
                  initialValue: filters.scope,
                  valueEnum: { mine: '本人主评', visible: '授权主评及协作', dispatched: '本人分派' },
                },
                {
                  title: '开始日期',
                  dataIndex: 'starts_on',
                  hideInTable: true,
                  valueType: 'date',
                  initialValue: filters.starts_on,
                },
                {
                  title: '结束日期',
                  dataIndex: 'ends_on',
                  hideInTable: true,
                  valueType: 'date',
                  initialValue: filters.ends_on,
                },
                { title: '阶段', dataIndex: 'stage', valueType: 'select', valueEnum: stages },
                {
                  title: '检索',
                  dataIndex: 'search',
                  hideInTable: true,
                  fieldProps: { placeholder: '患者姓名、患者号、任务或量表编号', maxLength: 100 },
                },
                ...fields([
                  ['patient_name', '患者'],
                  ['patient', '患者号'],
                  ['name', '评估任务'],
                  ['assessment_template', '冻结量表'],
                  ['assigned_to_name', '主评估人'],
                  ['due_date', '完成时限'],
                ]).map((column) => ({ ...column, search: false })),
                {
                  title: '状态',
                  dataIndex: 'report_status',
                  search: false,
                  render: (_, row) => <Tag>{statuses[row.report_status] || row.report_status}</Tag>,
                },
                {
                  title: '操作',
                  valueType: 'option',
                  fixed: 'right',
                  render: (_, row) => [
                    <Button
                      key="open"
                      type="link"
                      onClick={() => {
                        const query = new URLSearchParams(location.search);
                        query.set('task', row.name);
                        go('/03/01?' + query);
                      }}
                    >
                      {row.can_fill ? '进入评估' : '查看任务'}
                    </Button>,
                    <Button
                      key="mobile"
                      type="link"
                      disabled={!row.can_fill}
                      onClick={() => {
                        const query = new URLSearchParams(location.search);
                        query.set('task', row.name);
                        query.set('mode', 'bedside');
                        go('/03/01?' + query);
                      }}
                    >
                      床旁填写
                    </Button>,
                  ],
                },
              ]}
            />
            <Typography.Paragraph type="secondary">
              日期按任务完成时限筛选；评估记录视图按实际评估日期筛选。医院时区：{options.timezone}。
            </Typography.Paragraph>
          </>
        )}
        <ModalForm<Row>
          name="rehab-assessment-operation"
          key={`${operation?.kind}:${operation?.target?.name || ''}`}
          title={operations[operation?.kind || '']}
          form={operationForm}
          open={Boolean(operation)}
          width={900}
          modalProps={{ destroyOnHidden: true, maskClosable: false, closable: !locked }}
          disabled={locked}
          initialValues={operation?.kind === 'offline' ? { intent: 'save' } : undefined}
          submitter={operation?.kind === 'history' ? false : undefined}
          onOpenChange={(value) => {
            if (!value && !locked) {
              operationForm.resetFields();
              setOperation(undefined);
            }
          }}
          onValuesChange={(_, all) => {
            if (operation?.kind === 'assign') setAssignmentValues(all);
          }}
          onFinish={async (values) => {
            try {
              return await operationSubmit(values);
            } catch (reason) {
              fail(reason);
              return false;
            }
          }}
        >
          {pending}
          {operation?.kind === 'identity' && (
            <>
              <Alert
                showIcon
                type="info"
                title="本人核对当前床旁患者"
                description={operation.target.message}
              />
              <ProDescriptions
                dataSource={{
                  ...operation.target.identity,
                  visit: ws?.encounter_key,
                  episode: operation.target.episode,
                  bed: operation.target.admission?.bed_name || '未登记或不适用',
                }}
                columns={fields([
                  ['patient_name', '患者姓名'],
                  ['name', '患者号'],
                  ['visit', '本次就诊'],
                  ['episode', '康复疗程'],
                  ['bed', '当前床位'],
                ])}
              />
              <ProFormCheckbox name="confirmed" rules={consent}>
                本人已核对当前患者、就诊及床位，确认本次床旁录入对象
              </ProFormCheckbox>
            </>
          )}
          {operation?.kind === 'cancel' && (
            <>
              <Alert
                showIcon
                type="warning"
                title="只取消未完成的评估，原题项和操作历史保留"
                description="取消不表示退费成功；已归档评估须走报告审核流程。"
              />
              <ProFormTextArea name="reason" label="取消原因" rules={required} />
            </>
          )}
          {operation?.kind === 'assign' && (
            <>
              <Alert
                showIcon
                type="info"
                title="按真实患者、就诊、量表版本和责任人分派，重复待办会明确复用"
              />
              <ProFormSelect
                name="company"
                label="本次分派机构"
                options={options?.companies.map((value: string) => ({ value, label: value }))}
                rules={required}
              />
              <ProFormList
                name="patients"
                label="患者与就诊"
                min={1}
                max={20}
                creatorButtonProps={{ creatorButtonText: '增加患者' }}
              >
                {(_, index) => (
                  <>
                    <ProFormSelect
                      name="patient"
                      label="患者"
                      showSearch
                      rules={required}
                      params={{ selected: assignmentValues.patients?.[index]?.patient || '' }}
                      request={patientOptions}
                      fieldProps={{
                        onChange: () => {
                          operationForm.setFieldValue(['patients', index, 'encounter'], undefined);
                          operationForm.setFieldValue(['patients', index, 'episode'], undefined);
                        },
                      }}
                    />
                    <ProFormDependency name={['patient']}>
                      {(value) => (
                        <ProFormSelect
                          name="encounter"
                          label="本次就诊"
                          rules={required}
                          disabled={!value.patient}
                          params={{ patient: value.patient }}
                          request={async (params) => {
                            if (!params.patient) return [];
                            try {
                              const source = await call('visits', { patient: params.patient });
                              return source.visits
                                .filter(
                                  (row: Row) => row.source_access !== false && row.status !== 'Discharged',
                                )
                                .map((row: Row) => ({
                                  value: row.key,
                                  label: `${row.kind || ''} ${row.name} · ${row.department || ''}`,
                                }));
                            } catch (reason) {
                              fail(reason);
                              return [];
                            }
                          }}
                          fieldProps={{
                            onChange: () =>
                              operationForm.setFieldValue(['patients', index, 'episode'], undefined),
                          }}
                        />
                      )}
                    </ProFormDependency>
                    <ProFormDependency name={['patient', 'encounter']}>
                      {(value) => (
                        <ProFormSelect
                          name="episode"
                          label="康复疗程（可不关联）"
                          disabled={!value.patient || !value.encounter}
                          params={{ patient: value.patient, encounter: value.encounter }}
                          request={async (params) => {
                            if (!params.patient || !params.encounter) return [];
                            try {
                              return (await call('episodes', params)).people;
                            } catch (reason) {
                              fail(reason);
                              return [];
                            }
                          }}
                        />
                      )}
                    </ProFormDependency>
                  </>
                )}
              </ProFormList>
              <ProFormSelect name="stage" label="评估阶段" valueEnum={stages} rules={required} />
              <ProFormDatePicker name="due_date" label="统一完成时限" rules={required} />
              <ProFormList
                name="assignments"
                label="量表与责任"
                min={1}
                max={10}
                creatorButtonProps={{ creatorButtonText: '增加量表责任' }}
              >
                {(_, index) => (
                  <>
                    <ProFormSelect
                      name="template"
                      label="量表"
                      showSearch
                      rules={required}
                      request={async (params) => {
                        try {
                          return (await call('templates', { search: params.keyWords || '' })).people;
                        } catch (reason) {
                          fail(reason);
                          return [];
                        }
                      }}
                    />
                    <ProFormSelect
                      name="assignee"
                      label="实际责任人"
                      showSearch
                      rules={required}
                      params={{ company: assignmentValues.company || '' }}
                      request={async (params) => (params.company ? staffRequest(params) : [])}
                      fieldProps={{
                        filterOption: false,
                        onChange: () =>
                          operationForm.setFieldValue(['assignments', index, 'role'], undefined),
                      }}
                    />
                    <ProFormDependency name={['assignee']}>
                      {(value) => (
                        <ProFormSelect
                          name="role"
                          label="责任岗位"
                          options={(staffOptions[value.assignee] || []).map((role: string) => ({
                            value: role,
                            label: roles[role] || role,
                          }))}
                          rules={required}
                        />
                      )}
                    </ProFormDependency>
                    <ProFormDatePicker name="due_date" label="本量表完成时限（可不填，沿用统一时限）" />
                  </>
                )}
              </ProFormList>
              <ProFormTextArea name="remarks" label="派工说明" />
            </>
          )}
          {operation?.kind === 'assignment_preview' && (
            <>
              <ProTable
                rowKey={(row) => `${row.patient}:${row.encounter}`}
                search={false}
                options={false}
                pagination={false}
                dataSource={assignment?.preview.rows || []}
                columns={[
                  ...fields([
                    ['patient', '患者号'],
                    ['encounter', '本次就诊'],
                    ['new_count', '新建任务'],
                  ]),
                  {
                    title: '已有待办复用',
                    render: (_, row) => row.existing?.map((task: Row) => task.name).join('、') || '无',
                  },
                  { title: '核验', render: (_, row) => (row.valid ? '通过' : row.reason) },
                ]}
              />
              <ProFormCheckbox name="confirmed" rules={consent}>
                本人已核对分派范围、量表与实际责任
              </ProFormCheckbox>
            </>
          )}
          {operation?.kind === 'delegate' && (
            <>
              <Alert showIcon type="info" title="只分派未录题项，不能代录他人题项或改写已录人员" />
              <ProFormList
                name="responsibilities"
                label="题项职责"
                max={500}
                creatorButtonProps={{ creatorButtonText: '添加题项责任' }}
              >
                {(_, index) => (
                  <>
                    <ProFormSelect
                      name="idx"
                      label="题项"
                      rules={required}
                      options={ws?.definition.parameters.map((parameter: Row) => ({
                        value: parameter.idx,
                        label: parameter.parameter,
                      }))}
                    />
                    <ProFormSelect
                      name="user"
                      label="实际责任人"
                      rules={required}
                      showSearch
                      params={{ task: selected }}
                      request={staffRequest}
                      fieldProps={{
                        filterOption: false,
                        onChange: () =>
                          operationForm.setFieldValue(['responsibilities', index, 'role'], undefined),
                      }}
                    />
                    <ProFormDependency name={['user']}>
                      {(value) => (
                        <ProFormSelect
                          name="role"
                          label="责任岗位"
                          options={(staffOptions[value.user] || []).map((role: string) => ({
                            value: role,
                            label: roles[role] || role,
                          }))}
                          rules={required}
                        />
                      )}
                    </ProFormDependency>
                  </>
                )}
              </ProFormList>
            </>
          )}
          {operation?.kind === 'offline' && (
            <>
              <Alert
                showIcon
                type="warning"
                title="设备只保存密文，口令不上传或持久保存"
                description="解锁口令至少10个字符；清除密文不会删除服务器记录。"
              />
              <ProFormRadio.Group
                name="intent"
                label="本次操作"
                options={[
                  { value: 'save', label: '加密保存本设备草稿' },
                  { value: 'restore', label: '联网核对并解锁草稿' },
                  { value: 'clear', label: '清除此任务本设备密文' },
                ]}
                rules={required}
              />
              <ProFormDependency name={['intent']}>
                {(value) =>
                  value.intent !== 'clear' ? (
                    <ProFormText.Password
                      name="phrase"
                      label="本设备解锁口令"
                      fieldProps={{ autoComplete: 'off' }}
                      rules={[{ required: true, min: 10, message: '请提供至少10个字符的独立解锁口令' }]}
                    />
                  ) : (
                    <ProFormCheckbox name="confirmed" rules={consent}>
                      确认仅清除此任务本设备密文
                    </ProFormCheckbox>
                  )
                }
              </ProFormDependency>
            </>
          )}
          {operation?.kind === 'merge' && (
            <>
              <Alert
                showIcon
                type="warning"
                title="服务器与本地内容分别保留，不能覆盖冻结或已签版本"
                description="两边同时修改且不一致的字段，必须明确选择保留来源。"
              />
              {(operation.target.local.answers || []).map((row: Row, index: number) => (
                <ProCard key={row.idx} title={ws?.definition.parameters[index]?.parameter} variant="outlined">
                  <ProDescriptions
                    column={1}
                    dataSource={{
                      server: JSON.stringify(operation.target.server.content.answers[index]),
                      local: JSON.stringify(row),
                    }}
                    columns={fields([
                      ['server', '服务器原值'],
                      ['local', '本设备原值'],
                    ])}
                  />
                  <ProFormSelect
                    name={['choices', String(row.idx)]}
                    label="本项冲突采用来源"
                    options={[
                      { value: 'server', label: '保留服务器' },
                      { value: 'local', label: '保留本设备' },
                    ]}
                  />
                </ProCard>
              ))}
              {['conclusion', 'recommendations', 'problem', 'goal', 'review_on', 'observed_at', 'notes'].map(
                (field) => (
                  <ProCard
                    key={field}
                    title={
                      (
                        {
                          conclusion: '专业结论',
                          recommendations: '后续建议',
                          problem: '功能问题',
                          goal: '关联目标',
                          review_on: '复评日期',
                          observed_at: '实际评估时间',
                          notes: '记录备注',
                        } as Row
                      )[field]
                    }
                    variant="outlined"
                  >
                    <ProDescriptions
                      column={1}
                      dataSource={{
                        server: operation.target.server.content[field] || '空',
                        local: operation.target.local[field] || '空',
                      }}
                      columns={fields([
                        ['server', '服务器'],
                        ['local', '本设备'],
                      ])}
                    />
                    <ProFormSelect
                      name={['choices', field]}
                      label="本字段冲突采用来源"
                      options={[
                        { value: 'server', label: '保留服务器' },
                        { value: 'local', label: '保留本设备' },
                      ]}
                    />
                  </ProCard>
                ),
              )}
            </>
          )}
          {operation?.kind === 'history' && (
            <>
              <ProDescriptions
                dataSource={operation.target}
                columns={fields([
                  ['name', '原评估编号'],
                  ['template', '冻结量表'],
                  ['assessed_at', '实际评估时间'],
                  ['submitted_by_name', '实际评估人员'],
                  ['total_score', '原始总分'],
                  ['conclusion', '原专业结论'],
                  ['recommendations', '原后续建议'],
                ])}
              />
              <ProTable
                rowKey="idx"
                search={false}
                options={false}
                pagination={false}
                dataSource={operation.target.responses}
                columns={fields([
                  ['parameter', '原题项'],
                  ['score', '原分值'],
                  ['selected_label', '原选项说明'],
                ])}
              />
            </>
          )}
        </ModalForm>
      </PageContainer>
    </ProLayout>
  );
}

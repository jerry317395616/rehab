import {
  AppstoreOutlined,
  BellOutlined,
  FilterOutlined,
  LockOutlined,
  MenuFoldOutlined,
  ReloadOutlined,
  SearchOutlined,
  SettingOutlined,
} from '@ant-design/icons';
import { history, useLocation, useModel, useParams } from '@umijs/max';
import {
  Alert,
  App,
  Avatar,
  Button,
  DatePicker,
  Drawer,
  Form,
  Grid,
  Input,
  Menu,
  Modal,
  Result,
  Select,
  Space,
  Spin,
  Tabs,
  Tag,
} from 'antd';
import dayjs from 'dayjs';
import { useCallback, useEffect, useRef, useState } from 'react';
import { navigation, navigationHref, specialtyMenus } from '../components/navigation';
import { CenterContext } from '../documents/DocumentCenterParts';
import { useCommands } from '../patient/shared';
import { api } from '../services/api';
import type { Bootstrap, Row } from '../services/types';
import { actionPlan, fieldKey, label, taskView, views } from '../specialty/contract';
import {
  Badge,
  DataGrid,
  Footer,
  Inputs,
  Panel,
  Playback,
  RecordTimeline,
  Report,
  ScopeNotice,
  Trend,
  Waveform,
} from '../specialty/Parts';
import { additional, choices, optionsFor, sectionRows } from '../specialty/runtime';
import {
  configChoices,
  confirmedPoints,
  downloadResearch,
  fileBytes,
  InlineRequirements,
  NativeTCMFields,
  PointPicker,
  SceneCards,
  TcmEvaluationFields,
  WorkflowDialog,
  type DialogSpec,
} from '../specialty/Editors';
import PointHistory from '../specialty/PointHistory';
import './specialty.css';

const rpc = (method: string, data: Row) => api<Row>(`specialty_v14_api.${method}`, data, true);
const emptyList = { rows: [], total: 0 };
const list = (value: unknown): Row[] => (Array.isArray(value) ? value : []);

export default function SpecialtyCenter() {
  return (
    <App>
      <Workspace />
    </App>
  );
}

function Workspace() {
  const { menu = '01' } = useParams<{ menu: string }>();
  const { initialState } = useModel('@@initialState');
  const boot = initialState as Bootstrap | undefined;
  const location = useLocation();
  const params = new URLSearchParams(location.search);
  const state = params.get('view') || '01';
  const seq = params.get('seq') === '2' ? 2 : 1;
  const page = views[`05-${menu}-${state}:${seq}`];
  const title = specialtyMenus.find((item) => item.code === menu)?.name || '专科与科研';
  const allowed = boot?.capabilities.specialty_modules?.includes(menu);
  const researcher = menu === '06';
  const tableMode = page?.mode === 'list';
  const queryKey = location.search;
  const [options, setOptions] = useState<Row>({});
  const [data, setData] = useState<Row>(emptyList);
  const [details, setDetails] = useState<Row>({});
  const [task, setTask] = useState<Row>({});
  const [linked, setLinked] = useState<Row>({});
  const [sourceSessions, setSourceSessions] = useState<Row[]>([]);
  const [wave, setWave] = useState<Row>();
  const [events, setEvents] = useState<Row[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [reload, refresh] = useState(0);
  const [collapsed, setCollapsed] = useState(false);
  const { lg } = Grid.useBreakpoint();
  const [navigator, setNavigator] = useState(false);
  const [advanced, setAdvanced] = useState(false);
  const [config, setConfig] = useState(false);
  const [activeTab, setTab] = useState('current');
  const [search, setSearch] = useState(params.get('q') || '');
  const [selected, setSelected] = useState(params.get('selected') || '');
  const [dirty, setDirty] = useState(false);
  const [dialog, setDialog] = useState<DialogSpec>();
  const [form] = Form.useForm<Row>();
  const checkedByActor = Form.useWatch('confirmed', form);
  const tcmNode = Form.useWatch('node', form);
  const { modal, message } = App.useApp();
  const commands = useCommands('specialty_v14_api', 'rehab-v14-pending', boot?.user || '');
  const id = params.get('record') || '';
  const taskId = params.get('task') || '';
  const readWave = useCallback(
    (sequence: number) => {
      if (!id) return;
      void rpc('wave', { name: id, sequence })
        .then(setWave)
        .catch((reason) => message.error(reason.message));
    },
    [id, message],
  );
  const record = details.record || {};
  const queued = list(data.rows).find((item) => item.name === selected);
  const selectedRow = tableMode ? queued : record;
  const person = task.scope || record;
  const columns = page?.columns || [];
  const formKey = menu + state;
  const tcmRecordForm = menu === '01' && ['04', '05', '06'].includes(state);
  const tcmOutcome = state === '04' ? '用药与过程' : state === '05' ? '过程与患者反馈' : '局部观察';
  const execution = tcmRecordForm ? task.native?.run?.execution : undefined;
  const tcmSubmitted = task.tcm?.record?.status === 'Submitted';
  const lastRoute = useRef('');

  const patch = (changes: Row, next = state, replace = false) => {
    const target = new URLSearchParams(location.search);
    for (const [key, value] of Object.entries(changes)) {
      if (value === null || value === undefined || value === '') target.delete(key);
      else target.set(key, String(value));
    }
    target.set('view', next);
    const url = `/05/${menu}?${target.toString()}`;
    if (replace) history.replace(url);
    else history.push(url);
  };

  function leave(fn: () => void, clean = false) {
    const busy = commands.getState();
    if (busy.busy || busy.pending) {
      message.warning('请先核对正在办理的原请求。');
      return;
    }
    if (dirty && !clean) {
      modal.confirm({
        title: '本页还有未保存内容',
        content: '确认放弃后离开当前页面。',
        okText: '放弃并离开',
        cancelText: '继续填写',
        onOk: () => {
          setDirty(false);
          fn();
        },
      });
    } else fn();
  }

  useEffect(() => {
    const onUnload = (event: BeforeUnloadEvent) => {
      if (dirty || commands.getState().pending || commands.getState().busy) event.preventDefault();
    };
    window.addEventListener('beforeunload', onUnload);
    return () => window.removeEventListener('beforeunload', onUnload);
  }, [dirty, commands.getState]);

  useEffect(() => {
    if (!allowed || !page || page.mode === 'vrpatient') return;
    let cancelled = false;
    setLoading(true);
    setError('');
    const filters = {
      date: params.get('day') || undefined,
      search: params.get('q') || undefined,
      company: params.get('company') || undefined,
      status: params.get('status') || undefined,
      scope: params.get('scope') || undefined,
      domain: params.get('domain') || undefined,
      category: params.get('category') || undefined,
      project: params.get('project') || id || undefined,
      kind: state === '04' && researcher ? 'Subject' : undefined,
      stage:
        state === '01' && researcher ? params.get('stage') || 'pending' : params.get('stage') || undefined,
    };
    const items = tableMode
      ? rpc('queue', { menu, filters, page: params.get('page') || 1, page_size: params.get('size') || 20 })
      : Promise.resolve(emptyList);
    const actual =
      taskId && !researcher && menu !== '04'
        ? rpc('task_detail', {
            menu,
            task: taskId,
            doctype: params.get('dt') || 'Rehab Treatment Task',
            episode: params.get('ep') || '',
            view: state,
          })
        : Promise.resolve({});
    const selected = id ? rpc('detail', { name: id }) : Promise.resolve({});
    Promise.all([rpc('options', { menu }), items, actual, selected])
      .then(async ([available, rows, context, opened]) => {
        const openedRecord = (opened as Row).record;
        const projectName =
          openedRecord?.project_key ||
          (openedRecord?.kind === 'Project' ? openedRecord.name : params.get('project'));
        const subjectName =
          openedRecord?.subject_key ||
          (openedRecord?.kind === 'Subject' ? openedRecord.name : params.get('subject'));
        const parentName = openedRecord?.parent_key;
        const targets = researcher
          ? [...new Set([projectName, subjectName, parentName].filter(Boolean))]
          : [];
        const [contexts, eligibleSessions] = await Promise.all([
          Promise.all(targets.map((name) => rpc('detail', { name }))),
          researcher && projectName && !id && ['08', '10', '12'].includes(state)
            ? rpc('queue', {
                menu,
                filters: { kind: 'ResearchSession', project: projectName },
                page_size: 100,
              })
            : Promise.resolve(emptyList),
        ]);
        if (cancelled) return;
        setLinked(Object.fromEntries(contexts.map((item) => [item.record.kind, item])));
        setSourceSessions(
          list(eligibleSessions.rows).filter((item) => !subjectName || item.subject_key === subjectName),
        );
        setOptions(available);
        setData(rows);
        setTask(context);
        setDetails(opened);
        setWave(undefined);
        setEvents([]);
        const previous = params.get('selected');
        if (tableMode)
          setSelected(
            list(rows.rows).some((item) => item.name === previous)
              ? previous || ''
              : list(rows.rows)[0]?.name || '',
          );
        const route = [menu, state, taskId, id, params.get('ep') || ''].join(':');
        if (route !== lastRoute.current) {
          lastRoute.current = route;
          form.resetFields();
          const openedContext = context as Row;
          const points = confirmedPoints(openedContext);
          const native = openedContext.tcm;
          const answers = { ...native?.answers };
          const pointFields = list(native?.schema?.fields).filter((field) => field.type === 'Acupoints');
          const [onlyPointField] = pointFields;
          if (!native?.record && onlyPointField && pointFields.length === 1 && points.length)
            answers[onlyPointField.key] = [...new Set(points.map((item) => item.point))];
          form.setFieldsValue({
            ...openedRecord?.content,
            answers,
            ...(tcmRecordForm
              ? {
                  adverse_event: native?.record?.adverse_event,
                  adverse_notes: native?.record?.adverse_notes,
                  actual_start: native?.record?.actual_start,
                  actual_end: native?.record?.actual_end,
                  [tcmOutcome]: native?.record?.outcome,
                }
              : {}),
            point_choices: points.map((item: Row) => JSON.stringify([item.point, item.side])),
          });
          if (state === '09' && openedRecord?.kind === 'TCMEvaluation') {
            const draft = openedRecord.content.evaluation;
            form.setFieldsValue({
              course: draft.evaluation.care_course,
              node: draft.evaluation.node_key,
              conclusion: draft.evaluation.clinical_summary,
              assessment: draft.evaluation.assessment_task,
              adverse_event: draft.evaluation.adverse_event,
              adverse_notes: draft.evaluation.adverse_notes,
              occurred_at: draft.evaluation.observed_at ? dayjs(draft.evaluation.observed_at) : null,
              observations: draft.observations,
            });
          }
          setDirty(false);
          setTab('current');
        }
      })
      .catch((reason: Error) => {
        if (!cancelled) setError(reason.message);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [menu, queryKey, allowed, reload, form, page, state, tableMode, researcher, id, taskId]);

  const sourceRecords = [
    record,
    ...list(task.records),
    ...list(details.children),
    ...Object.values(linked).flatMap((item: Row) => [item.record, ...list(item.children)]),
  ].filter((item) => item?.name);
  const find = (kind: string) => sourceRecords.find((item) => item.kind === kind);
  const project = find('Project') || (queued?.kind === 'Project' ? queued : undefined);
  const subject = find('Subject') || (queued?.kind === 'Subject' ? queued : undefined);
  const session = find('ResearchSession') || find('ClinicalSession') || find('VRSession');
  const hardware = list(options.configuration).find((item) => item.name === session?.content?.device);
  const report = find('ClinicalReport');
  const currentScope = {
    task: taskId || queued?.name,
    doctype: task.doctype || queued?.doctype || params.get('dt'),
    episode: person.episode || params.get('ep') || '',
    patient: person.patient || params.get('p'),
    encounter: person.encounter_key || params.get('enc'),
    project: project?.name || params.get('project'),
    subject: subject?.name || params.get('subject'),
    menu,
  };
  const showView = (next: string, row?: Row) => {
    const item = row || selectedRow;
    const nextTarget: Row = { seq: '', selected: selected || params.get('selected') };
    if (tableMode && item) {
      if (!researcher && menu !== '04')
        Object.assign(nextTarget, { task: item.name, dt: item.doctype, record: '' });
      else
        Object.assign(nextTarget, {
          record: item.name,
          project: item.kind === 'Project' ? item.name : currentScope.project,
          subject: item.kind === 'Subject' ? item.name : currentScope.subject,
        });
    }
    if (researcher) {
      const target = (
        {
          '02': 'Project',
          '03': 'Consent',
          '04': 'Project',
          '05': 'Subject',
          '06': 'ResearchSession',
          '07': 'ResearchSession',
          '08': 'ResearchSession',
          '09': 'ResearchSession',
          '10': 'ResearchSession',
          '11': 'Analysis',
          '12': 'ResearchSession',
          '13': 'Consent',
          '14': 'ResearchSession',
          '15': 'ControlRequest',
          '16': 'ExportRequest',
        } as Row
      )[next];
      const resolved = row?.kind === target ? row : find(target);
      const scopedSubject = row?.kind === 'Subject' ? row.name : currentScope.subject;
      Object.assign(nextTarget, {
        project: row?.kind === 'Project' ? row.name : currentScope.project,
        subject: scopedSubject,
        record: resolved?.name || (next === '03' || next === '05' ? scopedSubject : ''),
      });
    } else if (!tableMode && row?.name) nextTarget.record = row.name;
    if (next === '01') Object.assign(nextTarget, { task: '', record: '', project: '', subject: '', dt: '' });
    patch(nextTarget, next);
  };

  function follow(target: string, item?: Row) {
    if (target.startsWith(`05-${menu}-`)) {
      showView(target.slice(-2), item);
      return;
    }
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries({
      p: currentScope.patient,
      enc: currentScope.encounter,
      ep: currentScope.episode,
    }))
      if (value) query.set(key, value);
    if (target === '04-03' || target === '04-06' || target === '03-01') {
      const native = currentScope.task || details.dimensions?.find((row: Row) => row.task)?.task;
      if (native) query.set(target === '03-01' ? 'task' : 'record', native);
    }
    if (target === '03-02') {
      const source = find('SpecialtyActivity')?.content?.assessment?.name;
      if (source) query.set('task', source);
    }
    if (target === '03-04' && task.order?.name) query.set('record', task.order.name);
    if (target === '10-03') {
      window.location.assign('/desk/rehab-equipment');
      return;
    }
    if (target === '11-01') {
      window.location.assign('/desk/patient-assessment-template');
      return;
    }
    if (target === '11-02') {
      setConfig(true);
      return;
    }
    if (target === '07-02' && report) {
      if (report.status !== 'Ready') {
        message.warning('请先完成本次报告专业复核。');
        return;
      }
      ask(
        '核对并进入签署',
        'signature_prepare',
        report,
        { confirmed: { title: '签署对象确认', type: 'check' } },
        undefined,
        (saved) => history.push(`/07/02?record=${encodeURIComponent(saved.result.document)}`),
      );
      return;
    }
    if (target === '07-02' && menu === '01' && state === '10') {
      message.warning('请先起草中医治疗小结并完成独立复核。');
      return;
    }
    if (target === '07-02' && currentScope.task && currentScope.doctype === 'Rehab Treatment Task') {
      ask(
        '核对原治疗执行',
        'execution_signature_prepare',
        undefined,
        { confirmed: { title: '签署对象确认', type: 'check' } },
        undefined,
        (saved) => history.push(`/07/02?record=${encodeURIComponent(saved.result.document)}`),
      );
      return;
    }
    if (!/^\d{2}-\d{2}$/.test(target)) return;
    history.push(`/${target.replace('-', '/')}?${query}`);
  }

  function ask(
    title: string,
    command: string,
    bound: Row | undefined,
    fields: DialogSpec['fields'],
    translate?: (values: Row) => Row | Promise<Row>,
    onSaved?: (saved: Row) => void,
  ) {
    setDialog({
      title,
      fields,
      submit: async (values) => {
        const payload = translate ? await translate(values) : values;
        const saved = await commands.perform(command, {
          ...currentScope,
          name: bound?.name,
          modified: bound?.modified,
          ...payload,
        });
        if (onSaved) onSaved(saved);
        refresh((n) => n + 1);
      },
    });
  }

  async function invoke(action: { label: string; target: string }) {
    const plan = actionPlan(menu, state, action.label);
    const bound = plan.record ? find(plan.record) : record;
    if (!plan.command && !plan.special) {
      leave(() => follow(action.target));
      return;
    }
    if (plan.special === 'reload') {
      refresh((n) => n + 1);
      return;
    }
    if (plan.special === 'ear') {
      patch({ ear: params.get('ear') ? '' : '1' });
      return;
    }
    if (plan.special === 'terminal') {
      if (!bound?.name) {
        message.warning('请先保存本次场景与设备准备。');
        return;
      }
      try {
        const ticket = await api<Row>(
          'specialty_v14_vr.issue_terminal',
          { name: bound.name, modified: bound.modified },
          true,
        );
        modal.info({
          title: '患者准备指引',
          content: (
            <Button href={ticket.url} target="_blank" rel="noopener noreferrer">
              打开患者指引
            </Button>
          ),
        });
      } catch (reason) {
        message.error((reason as Error).message);
      }
      return;
    }
    if (formKey === '0304' && action.label === '标注片段') {
      ask('原始片段质量标注', 'clinical_quality', session, {
        segment: {
          title: '原始片段',
          type: 'select',
          items: list(details.segments).map((item) => ({
            value: item.external_key,
            label: item.external_key,
          })),
        },
        disposition: {
          title: '专业判断',
          type: 'select',
          items: [
            { label: '纳入分析', value: 'Included' },
            { label: '排除', value: 'Excluded' },
          ],
        },
        reason: { title: '人工标注依据', type: 'textarea' },
        confirmed: { title: '核对片段来源', type: 'check' },
      });
      return;
    }
    try {
      const values = await form.validateFields();
      const base: Row = { ...currentScope, ...values, name: bound?.name, modified: bound?.modified };
      if (plan.command === 'project_save') {
        const members: Row = {};
        for (const entry of list(values.project_members)) {
          if (entry.user && entry.role) (members[entry.user] ||= []).push(entry.role);
        }
        base.values = {
          title: values.title,
          code: values.code,
          purpose: values.purpose,
          protocol: values.protocol,
          starts_on: values.starts_on,
          ends_on: values.ends_on,
          approval_ref: values.approval_ref,
          retention: values.retention,
          members,
        };
        base.name = project?.name;
        base.modified = project?.modified;
        base.proof = values.proof ? await fileBytes(values.proof) : undefined;
      }
      if (plan.command === 'activity_save')
        base.activity = {
          method: values.method,
          result: values.result,
          cue: values.cue,
          assistance: values.assistance,
          next: values.next,
        };
      if (plan.command === 'tcm_save') {
        base.answers = values.answers || task.tcm?.answers || {};
        base.outcome = values[tcmOutcome];
        base.native_modified = task.tcm?.record?.modified;
        base.record_modified = find('TCMRecordLink')?.modified;
        base.finalize = action.label !== '保存草稿';
        if (base.finalize) {
          const approved = await new Promise<boolean>((resolve) =>
            modal.confirm({
              title: '核对本次实际专项记录',
              content: '确认填写内容、处方及原执行任务一致后提交。',
              okText: '确认提交',
              cancelText: '继续填写',
              onOk: () => resolve(true),
              onCancel: () => resolve(false),
            }),
          );
          if (!approved) return;
          base.confirmed = true;
        }
      }
      if (plan.command === 'tcm_preflight') base.record_modified = find('TCMPreflight')?.modified;
      if (plan.command === 'tcm_points') {
        base.record_modified = find('TCMPoints')?.modified;
        base.points = (form.getFieldValue('point_choices') || []).map((choice: string) => {
          const [point, side] = JSON.parse(choice);
          return { point, side };
        });
      }
      if (plan.command === 'tcm_observe') {
        base.record_modified = find('TCMObservation')?.modified;
        base.observation = {
          occurred_at: values.observed_at,
          node: values['观察节点'],
          reaction: values.reaction,
          handling: values['处理记录'],
          assessment: values.assessment,
          pain_state: values.pain_state,
          vital: values.vital,
        };
      }
      if (plan.command === 'tcm_evaluate') {
        const course = list(task.tcm_courses).find((entry) => entry.course.name === values.course);
        const previous = list(task.records).find((entry) => {
          const native = entry.content?.evaluation?.evaluation;
          return native?.care_course === values.course && native?.node_key === values.node;
        });
        base.record_modified = previous?.modified;
        base.evaluation_modified = list(course?.evaluations).find(
          (entry) => entry.node_key === values.node,
        )?.draft?.evaluation?.modified;
        base.occurred_at = values.occurred_at?.format('YYYY-MM-DD HH:mm:ss');
        const pain = values.observations?.pain;
        base.observations = { vitals: values.observations?.vitals || {}, pain: pain?.method ? pain : null };
        base.finalize = action.label !== '暂存';
        if (base.finalize) base.confirmed = true;
      }
      if (plan.command === 'activity_save') base.record_modified = find('SpecialtyActivity')?.modified;
      if (plan.command === 'vr_stop') base.result = 'Interrupted';
      if (plan.command === 'research_analyze') base.quality = find('QualityReview')?.name;
      let saved =
        plan.special === 'capture' && session?.status === 'Prepared'
          ? { name: session.name, status: session.status }
          : await commands.perform(plan.command!, base);
      if (plan.special === 'capture') {
        const full = await rpc('detail', { name: saved.name });
        saved = await commands.perform('capture_start', {
          name: saved.name,
          modified: full.record.modified,
          confirmed: values.confirmed === true,
        });
      }
      if (
        ['capture_stop', 'vr_stop'].includes(plan.command || '') &&
        !['Stopped', 'Interrupted'].includes(saved.status)
      ) {
        refresh((n) => n + 1);
        return;
      }
      setDirty(false);
      if (plan.special === 'capture' && saved.status !== 'Capturing') {
        patch({ record: saved.name }, state);
        message.info('请核对设备适配状态和本次采集回执。');
        return;
      }
      if (plan.command === 'vr_start' && saved.status !== 'Running') {
        refresh((n) => n + 1);
        return;
      }
      if (action.target.startsWith(`05-${menu}-`) && saved.name && !action.target.endsWith('-01')) {
        patch(
          { record: saved.name, project: currentScope.project, subject: currentScope.subject, seq: '' },
          action.target.slice(-2),
        );
      } else if (action.target.startsWith(`05-${menu}-`)) showView(action.target.slice(-2));
      else follow(action.target);
      refresh((n) => n + 1);
    } catch (reason) {
      if (reason instanceof Error) message.error(reason.message);
    }
  }

  if (!boot || !allowed) return <Result status="403" title="当前账号没有此专科入口" />;
  if (!page)
    return (
      <Result
        status="404"
        title="此专科界面不存在"
        extra={<Button onClick={() => showView('01')}>返回任务清单</Button>}
      />
    );
  if (page.mode === 'vrpatient')
    return (
      <Result title="患者准备终端" extra={<Button onClick={() => showView('04')}>返回场景准备</Button>} />
    );
  const formOptions = {
    ...optionsFor(options, task, details),
    adverse_event: [
      { value: 'No', label: '未发生' },
      { value: 'Yes', label: '发生' },
    ],
    观察节点: ['治疗中', '治疗后'].map((name) => ({ value: name, label: name })),
    pain_state: [
      { value: 'Observed', label: '已评估' },
      { value: 'Pending', label: '未评估' },
      { value: 'Unable', label: '无法评估' },
    ],
    vital: list(task.tcm_vitals).map((item) => ({
      value: item.name,
      label: `${item.measured_at} · ${item.name} · 原记录人 ${item.owner}`,
    })),
  };
  const existingFields = new Set(page.fields.map((field) => fieldKey(field.label)));
  const prototypeFields = page.fields
    .filter((field) => formKey !== '0602' || field.label !== '研究期限')
    .map((field) =>
      formKey === '0602' && field.label === '项目负责人'
        ? { ...field, type: 'readonly' }
        : execution && ['actual_start', 'actual_end'].includes(fieldKey(field.label))
          ? { ...field, type: 'readonly' }
          : formKey === '0107' && field.label === '体征引用'
            ? { ...field, type: 'select' }
            : field,
    );
  const fields = [
    ...prototypeFields,
    ...Object.entries(additional[formKey] || {})
      .filter(([key]) => !existingFields.has(key))
      .map(([key, [name, type]]) => ({ label: name, key, type })),
    ...(tcmRecordForm
      ? [
          { label: '是否发生不良事件', key: 'adverse_event', type: 'select' },
          { label: '不良事件经过与处置', key: 'adverse_notes', type: 'textarea' },
        ]
      : []),
  ];
  const reportRows = list(
    record.content?.dimensions ||
      record.content?.statistics ||
      record.content?.rounds ||
      record.content?.output,
  );
  const rounds = list(details.children)
    .filter((item) => item.kind === 'VRRound')
    .map((item) => item.content)
    .sort((first, second) => first.round - second.round);
  const modelRows = tableMode
    ? list(data.rows)
    : [
        ...reportRows,
        ...list(details.dimensions),
        ...list(details.segments),
        ...list(details.children),
        ...(taskId ? list(task.records) : []),
        ...(!tableMode && record.name ? [record] : []),
      ];
  const observation = formKey === '0107' ? find('TCMObservation')?.content?.observation : undefined;
  const grid = observation?.vital
    ? [
        {
          name: observation.vital.name,
          cells: [
            observation.node,
            observation.vital.name,
            observation.vital.measured_at,
            observation.vital.phase,
          ],
        },
      ]
    : sectionRows(page, { rows: modelRows });
  const tcmCourse = record.content?.course || record.content?.evaluation?.evaluation?.care_course;
  const tcmCourses = list(task.tcm_courses).filter((entry) => !tcmCourse || entry.course.name === tcmCourse);
  const tcmComparison =
    formKey === '0110'
      ? (record.content?.nodes || tcmCourses.flatMap((entry) => list(entry.comparison?.points))).map(
          (point: Row) => ({
            name: point.evaluation,
            cells: [
              point.node_label,
              point.assessment?.name || point.evaluation,
              point.assessment?.template_digest || '原节点记录',
              label('Submitted'),
            ],
          }),
        )
      : [];
  const value = { ...record.content, ...record, ...task.configuration?.content };
  const facts = {
    ...value,
    actual_start: execution?.actual_start,
    actual_end: execution?.actual_end,
    当前版本: value.version || value.protocol,
    处方版本: task.order?.digest,
    当前时钟: value.synchronized_at,
    采集会话: session?.name,
    采集状态: label(session?.status),
    最后数据: details.segments?.at(-1)?.capture_time,
    本次就诊: currentScope.encounter,
    项目负责人: project?.responsible || boot.full_name,
  };
  const actions = page.actions.map((action, index) => {
    const plan = actionPlan(menu, state, action.label);
    const requiresConfirmation = [
      'tcm_preflight',
      'cga_assign',
      'cga_intervention',
      'vr_screening',
      'vr_start',
      'vr_adjust',
      'vr_stop',
      'research_prepare',
      'consent_activate',
      'consent_withdraw',
      'control_request',
      'export_request',
      'research_analyze',
      'research_quality',
      'clinical_capture_prepare',
      'clinical_report',
    ].includes(plan.command || '');
    const canConfirm = fields.some((item) => (item.key || fieldKey(item.label)) === 'confirmed');
    const matchingTask =
      !tableMode ||
      researcher ||
      menu === '04' ||
      !action.target.startsWith('05-') ||
      action.target.slice(-2) === taskView(menu, queued || {}) ||
      ['09', '10', '08'].includes(action.target.slice(-2));
    const disabled =
      loading ||
      commands.writing ||
      Boolean(commands.pending) ||
      !matchingTask ||
      (tableMode && queued?.collaboration_only && action.target !== '05-04-08') ||
      (tableMode &&
        !queued &&
        !(researcher && action.target === '05-06-02') &&
        !(menu === '04' && action.target === '05-04-02')) ||
      (tableMode && researcher && state === '01' && action.target === '05-06-05' && !currentScope.subject) ||
      (requiresConfirmation && canConfirm && checkedByActor !== true) ||
      (plan.command === 'tcm_evaluate' && (!tcmNode || !options.roles?.includes('Rehab Physician'))) ||
      (['tcm_save', 'tcm_points'].includes(plan.command || '') && tcmSubmitted) ||
      (formKey === '0110' && action.target === '07-02' && report?.status !== 'Ready') ||
      Boolean(plan.record && !find(plan.record));
    return (
      <Button
        key={action.label}
        type={index === 0 ? 'primary' : 'default'}
        disabled={disabled}
        onClick={() => void invoke(action)}
      >
        {action.label}
      </Button>
    );
  });
  const reportIdentity = [task.patient_name || record.patient_name, person.patient, person.episode]
    .filter(Boolean)
    .join(' · ');
  const notice =
    options.provider === 'Not Configured' && ['02', '03', '05', '06'].includes(menu) && session
      ? '设备适配器未配置。当前页面显示已保存的实际证据和办理状态。'
      : '当前视图按本次选中对象和原始记录版本办理。';
  const confirmField = { title: '本人核对', type: 'check' };
  const moreActions = !tableMode && (
    <Space wrap className="sp-context-actions">
      {task.task && (tcmRecordForm || formKey === '0110') && (
        <PointHistory key={task.task} task={task.task} />
      )}
      {researcher && !session && ['08', '10', '12'].includes(state) && project && (
        <Select
          aria-label="选择原采集会话"
          placeholder="选择原采集会话"
          options={sourceSessions.map((item) => ({
            value: item.name,
            label: `${item.name} · ${label(item.status)}`,
          }))}
          onChange={(name) => leave(() => patch({ record: name }))}
        />
      )}
      {formKey === '0409' &&
        record.kind === 'CGAReassessment' &&
        Object.entries(record.content?.tasks || {}).map(([dimension, name]) => (
          <Button
            key={dimension}
            onClick={() => leave(() => history.push(`/03/01?task=${encodeURIComponent(String(name))}`))}
          >
            {formOptions.dimension.find((item) => item.value === dimension)?.label}原量表
          </Button>
        ))}
      {formKey === '0110' && tcmComparison.length > 0 && options.roles?.includes('Rehab Physician') && (
        <Button
          onClick={() =>
            ask(
              '起草中医治疗小结',
              'tcm_summary',
              undefined,
              {
                course: {
                  title: '原中医疗程',
                  type: 'select',
                  items: tcmCourses
                    .filter((entry) => entry.comparison?.points?.length)
                    .map((entry) => ({ value: entry.course.name, label: entry.course.name })),
                },
                conclusion: { title: '医师小结', type: 'textarea' },
                recommendations: { title: '后续意见', type: 'textarea', required: false },
                confirmed: confirmField,
              },
              undefined,
              (saved) => patch({ record: saved.name }),
            )
          }
        >
          起草小结
        </Button>
      )}
      {formKey === '0504' && !session && (
        <Button
          onClick={() => {
            void form
              .validateFields()
              .then(async (values) => {
                const saved = await commands.perform('vr_prepare', { ...currentScope, ...values });
                setDirty(false);
                patch({ record: saved.name });
              })
              .catch((reason) => message.error(reason.message));
          }}
        >
          保存场景与设备准备
        </Button>
      )}
      {session?.content?.last_request &&
        ['Unknown', 'Accepted'].includes(session.content.last_request.status) && (
          <Button onClick={() => ask('查询本次设备请求', 'device_receipt', session, {})}>查原设备回执</Button>
        )}
      {session?.status === 'Capturing' && options.provider === 'Configured' && (
        <Button
          onClick={() =>
            void commands
              .perform('signal_sync', { name: session.name })
              .then(() => refresh((n) => n + 1))
              .catch(() => {})
          }
        >
          读取设备最新片段
        </Button>
      )}
      {session && session.kind !== 'VRSession' && (
        <Button
          onClick={() =>
            ask(
              '导入原始采集文件',
              'signal_import',
              session,
              { file: { title: '会话绑定的设备数据文件', type: 'file' }, confirmed: confirmField },
              async (values) => ({
                confirmed: values.confirmed,
                report: JSON.parse(await values.file.text()),
              }),
            )
          }
        >
          导入原始文件
        </Button>
      )}
      {formKey === '0506' && session && (
        <Button
          onClick={() =>
            ask('实际训练轮次', 'vr_round', session, {
              round: { title: '实际轮次', type: 'number' },
              result: {
                title: '实际反馈',
                type: 'select',
                items: [
                  { label: '正确', value: 'Correct' },
                  { label: '错误', value: 'Incorrect' },
                  { label: '无法完成', value: 'Unable' },
                ],
              },
              reaction_ms: { title: '反应时间（毫秒）', type: 'number', required: false },
              note: { title: '观察', required: false },
            })
          }
        >
          记录轮次
        </Button>
      )}
      {formKey === '0509' && session?.status === 'Running' && (
        <Button
          onClick={() =>
            ask(
              '训练结束核对',
              'vr_stop',
              session,
              { note: { title: '现场结束事实', type: 'textarea' }, confirmed: confirmField },
              (values) => ({ ...values, result: 'Completed' }),
            )
          }
        >
          核对设备结束回执
        </Button>
      )}
      {formKey === '0406' && record.kind === 'CGA' && (
        <Button
          onClick={() =>
            ask('医师确认综合报告', 'cga_report', record, {
              conclusion: { title: '专业结论', type: 'textarea' },
              recommendations: { title: '干预意见', type: 'textarea' },
              confirmed: confirmField,
            })
          }
        >
          确认报告
        </Button>
      )}
      {formKey === '0408' && record.kind === 'CGA' && !record.collaboration_only && (
        <Button
          onClick={() =>
            ask('发布老年风险标签', 'cga_publish_risk', record, {
              dimension: { title: '风险维度', type: 'select', items: formOptions.dimension },
              risk: {
                title: '临床风险结论',
                type: 'select',
                items: [
                  { label: '需注意', value: 'Precaution' },
                  { label: '存在禁忌', value: 'Contraindicated' },
                  { label: '已复核无本项阻断', value: 'Clear' },
                ],
              },
              note: { title: '风险与处置依据', type: 'textarea' },
              confirmed: confirmField,
            })
          }
        >
          更新风险标签
        </Button>
      )}
      {formKey === '0408' &&
        list(details.children)
          .filter(
            (item) =>
              item.kind === 'CGAIntervention' &&
              item.responsible === boot.user &&
              ['Assigned', 'Received'].includes(item.status),
          )
          .map((item) => (
            <Button
              key={item.name}
              onClick={() =>
                ask(
                  item.title,
                  'cga_feedback',
                  item,
                  {
                    feedback: { title: '实际反馈', type: 'textarea', required: item.status === 'Received' },
                    confirmed: confirmField,
                  },
                  (values) => ({ ...values, decision: item.status === 'Assigned' ? 'receive' : 'complete' }),
                )
              }
            >
              {item.status === 'Assigned' ? '接收' : '反馈'}
              {item.title}
            </Button>
          ))}
      {report?.status === 'Draft' && (
        <Button
          onClick={() =>
            ask('报告专业复核', 'clinical_report_review', report, {
              review: { title: '复核意见', type: 'textarea' },
              confirmed: confirmField,
            })
          }
        >
          专业复核
        </Button>
      )}
      {formKey === '0602' && project && project.status !== 'Suspended' && (
        <Button
          onClick={() => {
            const decision =
              project.status === 'Draft' ? 'submit' : project.status === 'Submitted' ? 'publish' : 'revise';
            ask(
              '项目版本办理',
              'project_transition',
              project,
              { confirmed: confirmField, reason: { title: '办理依据', required: decision !== 'submit' } },
              (values) => ({ ...values, decision }),
            );
          }}
        >
          {project.status === 'Draft'
            ? '提交项目审核'
            : project.status === 'Submitted'
              ? '审核并启用'
              : '建立修订草稿'}
        </Button>
      )}
      {formKey === '0602' && project?.status === 'Published' && project.responsible === boot.user && (
        <Button
          onClick={() =>
            ask(
              '封存科研项目',
              'project_transition',
              project,
              { confirmed: confirmField, reason: { title: '封存依据' } },
              (values) => ({ ...values, decision: 'suspend' }),
            )
          }
        >
          封存项目
        </Button>
      )}
      {formKey === '0603' && subject && (
        <Button
          onClick={() =>
            ask(
              '留存科研同意原证据',
              'consent_save',
              undefined,
              {
                code: { title: '同意书版本编号' },
                proof_type: {
                  title: '证据类型',
                  type: 'select',
                  items: [
                    { label: '签署文件', value: 'Signed' },
                    { label: '已核验电子同意', value: 'VerifiedElectronic' },
                  ],
                },
                expires_at: { title: '有效期限', type: 'date' },
                proof: { title: '原签署文件', type: 'file' },
                uses: {
                  title: '用途',
                  type: 'multiple',
                  items: [
                    { label: '采集', value: 'capture' },
                    { label: '分析', value: 'analysis' },
                    { label: '导出', value: 'export' },
                    { label: '联动控制', value: 'control' },
                  ],
                },
              },
              async (values) => ({ ...values, proof: await fileBytes(values.proof) }),
              (saved) => patch({ record: saved.name }),
            )
          }
        >
          登记同意证据
        </Button>
      )}
      {['ControlRequest', 'ExportRequest'].includes(record.kind) &&
        ['PendingReview', 'PendingTechnical'].includes(record.status) && (
          <Button
            onClick={() =>
              ask(
                '独立审批及核验',
                'research_review',
                record,
                { reason: { title: '审核依据' }, confirmed: confirmField },
                (values) => ({ ...values, stage: record.status === 'PendingReview' ? 'approve' : 'verify' }),
              )
            }
          >
            办理审批
          </Button>
        )}
      {record.kind === 'ControlRequest' && record.status === 'Approved' && (
        <Button
          onClick={() => ask('确认本次获准联动', 'research_control', record, { confirmed: confirmField })}
        >
          现场确认联动
        </Button>
      )}
      {record.kind === 'ExportRequest' && record.status === 'Approved' && (
        <Button
          onClick={() => void downloadResearch(record.name).catch((reason) => message.error(reason.message))}
        >
          下载本次批准范围
        </Button>
      )}
      {formKey === '0603' && subject && options.roles?.includes('Rehab Research Custodian') && (
        <Button
          onClick={() =>
            ask('登记独立身份映射', 'subject_identity_bind', subject, {
              patient: { title: '原患者编号' },
              encounter: { title: '本次就诊编号' },
              reason: { title: '独立核验依据' },
              confirmed: confirmField,
            })
          }
        >
          独立身份映射
        </Button>
      )}
    </Space>
  );

  const sidebarCollapsed = collapsed || lg === false;
  const routes = navigation(boot);
  const currentPath = `/05/${menu}`;
  function navigate(path: string) {
    leave(() => {
      setNavigator(false);
      if (path.startsWith('/desk/')) window.location.assign(path);
      else history.push(path);
    });
  }

  return (
    <div
      className={`specialty-v14 ${sidebarCollapsed ? 'sp-collapsed' : ''}`}
      data-testid="specialty-workspace"
    >
      <header className="sp-header">
        <button type="button" className="sp-logo" onClick={() => leave(() => setNavigator(true))}>
          <span>✚</span>康复诊疗平台
        </button>
        <Button
          type="text"
          aria-label="收起或展开菜单"
          icon={<MenuFoldOutlined />}
          onClick={() => setCollapsed(!collapsed)}
        />
        <Select
          variant="borderless"
          placeholder="当前授权机构"
          options={choices(options.companies)}
          value={params.get('company') || undefined}
          onChange={(company) => leave(() => patch({ company, page: 1 }))}
          allowClear
          className="sp-organization"
        />
        <div className="sp-header-spacer" />
        <Input
          className="sp-header-search"
          prefix={<SearchOutlined />}
          placeholder={researcher ? '项目 / 研究编码' : '患者 / 任务'}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          onPressEnter={() => leave(() => patch({ q: search, page: 1 }, '01'))}
        />
        <Tag>{boot.environment}</Tag>
        <Button
          type="text"
          aria-label="应用通知"
          icon={<BellOutlined />}
          onClick={() => setNavigator(true)}
        />
        <Avatar size={30}>{boot.full_name?.slice(0, 1)}</Avatar>
        <span className="sp-actor">{boot.full_name}</span>
      </header>
      <aside className="sp-sidebar" aria-label="功能导航">
        <button type="button" onClick={() => leave(() => setNavigator(true))}>
          <AppstoreOutlined />
          <span>应用导航</span>
        </button>
        <div className="sp-sidebar-menu">
          <Menu
            theme="dark"
            mode="inline"
            inlineCollapsed={sidebarCollapsed}
            defaultOpenKeys={['/05']}
            selectedKeys={[currentPath]}
            items={routes.map((group) => ({
              key: group.path,
              label: group.name,
              icon: group.icon,
              children: group.routes.map((item) => ({
                key: item.path,
                icon: item.icon,
                label: (
                  <a
                    href={navigationHref(item.path)}
                    aria-current={item.path === currentPath ? 'page' : undefined}
                  >
                    {item.name}
                  </a>
                ),
              })),
            }))}
            onClick={({ key, domEvent }) => {
              domEvent.preventDefault();
              navigate(key);
            }}
          />
        </div>
        <div className="sp-online">
          ● <span>院内服务已连接</span>
        </div>
      </aside>
      <main className="sp-main">
        <div className="sp-title">
          <div>
            专科与科研 / {title} / {page.title}
          </div>
          <div>
            <h1>{page.title}</h1>
            <span>{options.date || boot.date} · 业务日期</span>
          </div>
        </div>
        {!tableMode && researcher && project && (
          <div className="sp-identity sp-research">
            <b>{project.content?.code || project.title}</b>
            <Tag color="blue">研究编码</Tag>
            <div>
              <small>受试者</small>
              <strong>{label(subject?.content?.code)}</strong>
            </div>
            <div>
              <small>会话</small>
              <strong>{label(session?.name)}</strong>
            </div>
            <div>
              <small>方案 / 同意</small>
              <strong>
                {label(project.content?.protocol)}　{label(find('Consent')?.title)}
              </strong>
            </div>
            <span className="sp-grow" />
            <small>
              <LockOutlined /> 独立身份映射
            </small>
          </div>
        )}
        {!tableMode && !researcher && person.patient && (
          <div className="sp-identity">
            <Avatar shape="square" size={40}>
              {(task.patient_name || record.patient_name)?.slice(0, 1)}
            </Avatar>
            <div>
              <strong className="sp-person">{task.patient_name || record.patient_name}</strong>　
              {person.patient}
              <small>
                {person.encounter_key}　{person.episode}
              </small>
            </div>
            <div>
              <small>业务对象编号</small>
              <strong>{taskId || record.name}</strong>
            </div>
            <div>
              <small>当前版本</small>
              <strong>{label(value.version || value.protocol || value.bundle_version)}</strong>
            </div>
            <span className="sp-grow" />
            <Badge value={record.status || task.native?.task?.status} />
            <Button
              type="link"
              onClick={() =>
                leave(() =>
                  history.push(
                    `/02/02?p=${encodeURIComponent(person.patient)}&enc=${encodeURIComponent(person.encounter_key || '')}`,
                  ),
                )
              }
            >
              患者档案 ›
            </Button>
          </div>
        )}
        {!tableMode && !researcher && task.native?.episodes?.length > 1 && (
          <div className="sp-device-strip">
            <label>本次康复疗程</label>
            <Select
              value={currentScope.episode || undefined}
              placeholder="选择明确关联的疗程"
              options={choices(task.native.episodes)}
              onChange={(ep) => leave(() => patch({ ep }))}
            />
          </div>
        )}
        {!tableMode && hardware && !['drawer', 'vrconfig'].includes(page.mode) && (
          <div className="sp-device-strip">
            <AppstoreOutlined />
            <strong>{hardware.title}</strong>
            <span>{hardware.content.resource}</span>
            <span>{hardware.content.model}</span>
            <span>{hardware.content.serial}</span>
            <span className="sp-grow" />
            <small>
              {hardware.content.version}　<Badge value={options.provider} />
            </small>
          </div>
        )}
        <section className="sp-body" aria-label={page.title}>
          {error && (
            <Alert
              type="error"
              showIcon
              message={error}
              action={<Button onClick={() => refresh((n) => n + 1)}>重试</Button>}
            />
          )}
          {commands.pending && (
            <Alert
              type="warning"
              showIcon
              message="有待核对的原请求"
              action={<Button onClick={() => void commands.recover()}>查询回执</Button>}
            />
          )}
          <Spin spinning={loading}>
            {tableMode ? (
              <>
                {page.tabs.length > 0 && (
                  <Tabs
                    items={page.tabs.map((tab, i) => ({ key: String(i), label: tab }))}
                    activeKey={params.get('tab') || (researcher && state === '01' ? '1' : '0')}
                    onChange={(key) => {
                      const category =
                        menu === '01' && key !== '0'
                          ? options.categories?.find((item: Row) =>
                              item.label.includes(page.tabs[Number(key)] || ''),
                            )?.name
                          : '';
                      const domains: Row = {
                        '02': ['', 'PT', 'Hand', 'OT'],
                        '03': ['', 'Speech', 'TonguePressure', 'Swallowing'],
                      };
                      const stages: Row = {
                        '04': ['', 'PendingAssessment', 'In Progress', 'PendingReview', 'Scheduled'],
                        '06': ['active', 'pending', 'archived'],
                      };
                      patch(
                        {
                          tab: key,
                          category,
                          domain: domains[menu]?.[Number(key)] || '',
                          stage: stages[menu]?.[Number(key)] || '',
                          status: '',
                          page: 1,
                        },
                        state,
                      );
                    }}
                  />
                )}
                <div className="sp-filter">
                  <Input
                    prefix={<SearchOutlined />}
                    placeholder={researcher ? '项目名称 / 研究编码' : '患者姓名 / 患者号 / 任务编号'}
                    value={search}
                    onChange={(event) => setSearch(event.target.value)}
                    onPressEnter={() => patch({ q: search, page: 1 })}
                  />
                  <Select
                    placeholder="全部任务状态"
                    allowClear
                    options={[
                      ...new Set<string>(
                        list(data.rows)
                          .map((item) => item.status)
                          .filter(Boolean),
                      ),
                    ].map((status) => ({ label: label(status), value: status }))}
                    value={params.get('status') || undefined}
                    onChange={(status) => patch({ status, page: 1 })}
                  />
                  {(!researcher || state === '01') && (
                    <DatePicker
                      value={
                        params.get('day')
                          ? dayjs(params.get('day'))
                          : options.date
                            ? dayjs(options.date)
                            : null
                      }
                      onChange={(day) => patch({ day: day?.format('YYYY-MM-DD'), page: 1 })}
                    />
                  )}
                  <Button type="primary" onClick={() => patch({ q: search, page: 1 })}>
                    查 询
                  </Button>
                  <Button
                    onClick={() => {
                      setSearch('');
                      patch({
                        q: '',
                        day: '',
                        status: '',
                        category: '',
                        domain: '',
                        stage: '',
                        tab: '',
                        page: 1,
                      });
                    }}
                  >
                    重 置
                  </Button>
                  <Button aria-label="更多条件" icon={<FilterOutlined />} onClick={() => setAdvanced(true)}>
                    更多条件
                  </Button>
                </div>
                <Panel
                  title={page.panel}
                  extra={
                    <Space>
                      <Button
                        type="text"
                        aria-label="刷新"
                        icon={<ReloadOutlined />}
                        onClick={() => refresh((n) => n + 1)}
                      />
                      {researcher && state === '01' && options.roles?.includes('Rehab Researcher') && (
                        <Button
                          type="link"
                          onClick={() => patch({ record: '', project: '', subject: '', seq: '' }, '02')}
                        >
                          新建项目
                        </Button>
                      )}
                      {researcher && state === '04' && project && (
                        <Button
                          onClick={() =>
                            ask('登记编码受试者', 'subject_enroll', undefined, {
                              code: { title: '受试者编码' },
                              confirmed: confirmField,
                            })
                          }
                        >
                          登记受试者
                        </Button>
                      )}
                      <Button
                        type="text"
                        aria-label="专科设置"
                        icon={<SettingOutlined />}
                        onClick={() => setConfig(true)}
                      />
                    </Space>
                  }
                >
                  <DataGrid
                    columns={columns}
                    rows={grid}
                    selected={selected}
                    select={setSelected}
                    open={(row) => showView(taskView(menu, row), row)}
                    pagination={{
                      current: Number(params.get('page') || 1),
                      pageSize: Number(params.get('size') || 20),
                      total: data.total,
                      showSizeChanger: true,
                      pageSizeOptions: [20, 50, 100],
                      showTotal: (total: number) => `共 ${total} 条`,
                      onChange: (page: number, size: number) => patch({ page, size }),
                    }}
                  />
                  <div className="sp-caption">{notice}</div>
                </Panel>
              </>
            ) : (
              <Form form={form} layout="vertical" onValuesChange={() => setDirty(true)}>
                {!['wave', 'monitor'].includes(page.mode) && <ScopeNotice text={notice} />}
                {moreActions}
                {seq === 1 && views[`05-${menu}-${state}:2`] && (
                  <Button className="sp-more" onClick={() => leave(() => patch({ seq: 2 }))}>
                    核对详情
                  </Button>
                )}
                {seq === 2 && (
                  <Button className="sp-more" onClick={() => leave(() => patch({ seq: '' }))}>
                    返回主界面
                  </Button>
                )}
                {page.mode === 'drawer' ? (
                  <>
                    <Tabs
                      activeKey={activeTab}
                      onChange={(key) => {
                        setTab(key);
                        if (key === 'events' && id)
                          void rpc('history', { name: id }).then((rows) => setEvents(list(rows)));
                      }}
                      items={[
                        { key: 'current', label: '当前业务' },
                        { key: 'events', label: '办理记录' },
                      ]}
                    />
                    <Panel title={page.panel}>
                      {activeTab === 'events' ? (
                        <RecordTimeline events={events} />
                      ) : (
                        <DataGrid columns={columns} rows={grid} />
                      )}
                    </Panel>
                    <Drawer
                      open
                      title={page.title}
                      size={820}
                      classNames={{ root: 'specialty-overlay' }}
                      styles={{ mask: { background: 'rgba(18,35,54,.20)' } }}
                      onClose={() => leave(() => history.back())}
                      footer={<Space>{actions}</Space>}
                    >
                      <div className="sp-drawer-identity">
                        {label(person.patient || project?.content?.code)}　{label(taskId || record.name)}
                      </div>
                      <Inputs
                        fields={fields}
                        values={facts}
                        options={formOptions}
                        disabled={commands.writing}
                      />
                      <h3>{page.panel}</h3>
                      <DataGrid columns={columns} rows={grid} />
                    </Drawer>
                  </>
                ) : page.mode === 'report' ? (
                  <div className="sp-report-grid">
                    <Report title={record.title || page.title} identity={reportIdentity}>
                      <DataGrid columns={columns} rows={formKey === '0110' ? tcmComparison : grid} />
                      {value.conclusion && <p>{value.conclusion}</p>}
                      {value.recommendations && <p>{value.recommendations}</p>}
                    </Report>
                    <div className="sp-form-group">
                      <Panel title="报告来源与关联核对">
                        <Inputs fields={fields} values={facts} options={formOptions} />
                      </Panel>
                      {details.comparisons?.length > 0 && (
                        <Panel title="历史报告与可比性">
                          <DataGrid
                            columns={['报告', '方法', '比较状态']}
                            rows={details.comparisons.map((item: Row) => ({
                              ...item,
                              cells: [item.title, item.method, item.status],
                            }))}
                          />
                        </Panel>
                      )}
                    </div>
                  </div>
                ) : ['wave', 'monitor', 'dashboard'].includes(page.mode) ? (
                  <>
                    {page.mode === 'monitor' && (
                      <div className="sp-monitor-strip">
                        <Badge value={session?.content?.link || session?.status} />
                        <span>
                          设备数据采集　<b>只读监测</b>
                        </span>
                        <span className="sp-grow" />
                        <small>{session?.name}</small>
                      </div>
                    )}
                    <div className="sp-chart-grid">
                      {page.mode === 'monitor' ? (
                        <Trend
                          rows={list(details.segments)}
                          title="已接收片段计数"
                          labelFor={(part) => String(part.capture_time || '').slice(11, 19)}
                          valueFor={(_, index) => index + 1}
                          caption="累计计数来源于收到的原始片段。治疗完成状态由原执行单独核对。"
                        />
                      ) : page.mode === 'dashboard' ? (
                        <Trend
                          rows={rounds}
                          title={menu === '05' ? '每轮实际反应时间' : '专业干预实际进度'}
                          labelFor={(round) => String(round.round || '')}
                          valueFor={(round) => round.reaction_ms}
                          caption="保留实际轮次、反馈与原始记录。"
                        />
                      ) : (
                        <Waveform
                          part={wave}
                          title={menu === '06' ? '多通道原始信号' : '舌压原始波形'}
                          history={state === '08'}
                        />
                      )}
                      <Panel title="会话关联与数据校验">
                        <Inputs fields={fields} values={facts} options={formOptions} />
                      </Panel>
                    </div>
                    {researcher && state === '08' && (
                      <Playback parts={list(details.segments)} onFrame={readWave} />
                    )}
                    {page.mode === 'wave' &&
                      !(researcher && state === '08') &&
                      details.segments?.length > 0 && (
                        <div className="sp-playback">
                          <Select
                            placeholder="定位原始片段"
                            options={details.segments.map((part: Row) => ({
                              value: part.sequence,
                              label: part.external_key,
                            }))}
                            onChange={readWave}
                          />
                        </div>
                      )}
                    <Panel title={page.panel}>
                      <DataGrid columns={columns} rows={grid} />
                    </Panel>
                    {['wave', 'monitor'].includes(page.mode) && <div className="sp-caption">{notice}</div>}
                  </>
                ) : page.mode === 'points' ? (
                  <PointPicker
                    task={task}
                    ear={params.get('ear') === '1'}
                    form={form}
                    onChange={() => setDirty(true)}
                  />
                ) : (
                  <>
                    {page.mode === 'vrconfig' && <SceneCards options={options} form={form} />}
                    <div className="sp-form-grid">
                      <Panel title={page.mode === 'points' ? '字典分类' : '本次填写'}>
                        {formKey === '0402' && (
                          <div className="sp-cga-scope">
                            <CenterContext
                              value={{
                                patient: currentScope.patient || '',
                                encounter: currentScope.encounter || '',
                                episode: currentScope.episode || '',
                              }}
                              onChange={(context) =>
                                leave(() =>
                                  patch({
                                    p: context.patient,
                                    enc: context.encounter,
                                    ep: context.episode,
                                    record: '',
                                  }),
                                )
                              }
                            />
                          </div>
                        )}
                        {formKey === '0109' ? (
                          <TcmEvaluationFields task={task} form={form} />
                        ) : (
                          <Inputs
                            fields={fields}
                            values={facts}
                            options={formOptions}
                            disabled={commands.writing || (tcmRecordForm && tcmSubmitted)}
                          />
                        )}
                        {tcmRecordForm && (
                          <NativeTCMFields task={task} form={form} onChange={() => setDirty(true)} />
                        )}
                        <InlineRequirements state={formKey} options={options} form={form} project={project} />
                      </Panel>
                      <Panel title={page.panel}>
                        {page.mode === 'timeline' ? (
                          <RecordTimeline events={modelRows} />
                        ) : (
                          <DataGrid columns={columns} rows={grid} />
                        )}
                      </Panel>
                    </div>
                  </>
                )}
              </Form>
            )}
          </Spin>
        </section>
        {page.mode !== 'drawer' && <Footer>{actions}</Footer>}
      </main>
      <Drawer open={navigator} title="应用导航" onClose={() => setNavigator(false)}>
        {routes.map((group) => (
          <div key={group.path} className="sp-nav-group">
            <h3>{group.name}</h3>
            {group.routes.map((item) => (
              <Button key={item.path} type="link" icon={item.icon} onClick={() => navigate(item.path)}>
                {item.name}
              </Button>
            ))}
          </div>
        ))}
      </Drawer>
      <Drawer
        open={advanced}
        title="更多条件"
        onClose={() => setAdvanced(false)}
        footer={
          <Button type="primary" onClick={() => setAdvanced(false)}>
            应用筛选
          </Button>
        }
      >
        <Form layout="vertical">
          <Form.Item label="机构">
            <Select
              options={choices(options.companies)}
              allowClear
              value={params.get('company') || undefined}
              onChange={(company) => patch({ company, page: 1 })}
            />
          </Form.Item>
          <Form.Item label="任务范围">
            <Select
              value={params.get('scope') || 'visible'}
              options={[
                { label: '全部授权任务', value: 'visible' },
                { label: '本人任务', value: 'mine' },
              ]}
              onChange={(scope) => patch({ scope, page: 1 })}
            />
          </Form.Item>
        </Form>
      </Drawer>
      <Drawer open={config} title="专科与设备配置" onClose={() => setConfig(false)}>
        <Space direction="vertical" style={{ width: '100%' }}>
          {options.can_configure && configChoices(menu).length > 0 && (
            <Button
              type="primary"
              onClick={() =>
                ask(
                  '建立专科配置草稿',
                  'config_save',
                  undefined,
                  {
                    kind: { title: '配置类别', type: 'select', items: configChoices(menu) },
                    company: { title: '机构', type: 'select', items: choices(options.companies) },
                    title: { title: '配置名称' },
                    structured: { title: '已审核来源与适用配置（JSON）', type: 'textarea' },
                  },
                  (values) => ({ ...values, values: JSON.parse(values.structured) }),
                )
              }
            >
              新建配置
            </Button>
          )}
          {list(options.drafts).map((row) => (
            <Panel title={row.title} key={row.name}>
              <Badge value={row.status} />
              <Button
                onClick={() =>
                  ask('审核发布配置', 'config_review', row, {
                    reason: { title: '独立审核依据' },
                    confirmed: confirmField,
                  })
                }
              >
                审核发布
              </Button>
            </Panel>
          ))}
          {list(options.configuration).map((row) => (
            <Panel title={row.title} key={row.name}>
              <Badge value={row.status} />
              {label(row.content?.version)}
            </Panel>
          ))}
          {options.provider && (
            <div>
              设备适配器　
              <Badge value={options.provider} />
            </div>
          )}
        </Space>
      </Drawer>
      <WorkflowDialog spec={dialog} close={() => setDialog(undefined)} />
    </div>
  );
}

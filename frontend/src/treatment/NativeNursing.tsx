import {
  type ActionType,
  ModalForm,
  PageContainer,
  type ProColumns,
  ProDescriptions,
  ProFormCheckbox,
  ProFormDateTimePicker,
  ProFormDigit,
  type ProFormInstance,
  ProFormRadio,
  ProFormSelect,
  ProFormText,
  ProFormTextArea,
  ProLayout,
  ProTable,
} from '@ant-design/pro-components';
import { history, useLocation, useModel } from '@umijs/max';
import { Alert, App, Button, Drawer, QRCode, Result, Skeleton, Space, Tabs, Tag, Typography } from 'antd';
import { useCallback, useEffect, useRef, useState } from 'react';
import { navigation, navigationHref } from '../components/navigation';
import { useFollowupCommands } from '../followup/commands';
import { api } from '../services/api';
import type { Bootstrap, Row } from '../services/types';

const call = (method: string, data: Row = {}) => api<Row>('nursing_workspace_api.' + method, data);
const views: Row = {
  treatments: '本科治疗安排',
  all: '护理责任任务',
  verify: '待核对',
  mismatch: '核对异常',
  execution: '待护理执行',
  checked: '仅核对完成',
  draft: '执行草稿',
  completed: '已归档护理',
  observations: '护理观察',
  handovers: '风险交接',
  workload: '独立工作量',
  closed: '已关闭任务',
};
const treatmentStates: Row = {
  Scheduled: '待治疗',
  Accepted: '已接单',
  Completed: '治疗已完成',
  'Not Completed': '治疗未完成',
  Cancelled: '治疗已取消',
  Unavailable: '治疗来源不可读',
};
const orderStates: Row = {
  Draft: '草稿',
  'Pending Review': '待临床审核',
  'Awaiting Signature': '待签章',
  Authorized: '已授权',
  Held: '已暂停',
  Stopped: '已停止',
  Completed: '已完成',
  Cancelled: '已取消',
};
const names: Row = {
  Assigned: '待核对',
  Mismatch: '核对不符',
  Verified: '核对一致',
  Completed: '已完成',
  Draft: '草稿',
  Submitted: '已归档',
  Cancelled: '已取消',
  'Not Completed': '未完成',
  Pending: '待本人接收',
  Accepted: '已接收',
  Reviewed: '已专业处理',
  Rechecked: '已复看',
  Prepared: '文件已生成',
};
const phases: Row = { Before: '执行前', During: '执行中', After: '执行后' };
const vitalLabels: Row = {
  temperature: '体温（℃）',
  pulse: '脉搏（次/分）',
  respiration: '呼吸（次/分）',
  systolic: '收缩压（mmHg）',
  diastolic: '舒张压（mmHg）',
  spo2: '血氧饱和度（%）',
};
const required = [{ required: true, message: '请填写或选择' }];
const consent = [
  {
    validator: (_: unknown, value: boolean) =>
      value ? Promise.resolve() : Promise.reject(new Error('请核对并确认')),
  },
];
const fields = (pairs: [string, string][]) => pairs.map(([dataIndex, title]) => ({ dataIndex, title }));
const badge = (value: string) => <Tag>{names[value] || value || '—'}</Tag>;

export function NativeNursing() {
  const { initialState, loading, error } = useModel('@@initialState'),
    boot = initialState as Bootstrap | undefined;
  const location = useLocation(),
    query = new URLSearchParams(location.search),
    { message } = App.useApp();
  const [options, setOptions] = useState<Row>(),
    [scope, setScope] = useState<Row>(),
    [view, setView] = useState((query.get('view') || '') in views ? query.get('view') || 'all' : 'all');
  const [detail, setDetail] = useState<Row>(),
    [detailTab, setDetailTab] = useState('check'),
    [care, setCare] = useState<Row>(),
    [operation, setOperation] = useState<Row>(),
    [output, setOutput] = useState<Row>(),
    [schedule, setSchedule] = useState<Row>(),
    [sheetDraft, setSheetDraft] = useState<Row>(),
    [sheetPreview, setSheetPreview] = useState<Row>();
  const [reading, setReading] = useState(false),
    [problem, setProblem] = useState(''),
    [denied, setDenied] = useState(false),
    [source, setSource] = useState<Row>(),
    [barcode, setBarcode] = useState<Row>();
  const action = useRef<ActionType>(undefined),
    form = useRef<ProFormInstance>(undefined),
    sequence = useRef(0),
    workload = useRef<Row | undefined>(undefined);
  const commands = useFollowupCommands('nursing_workspace_api');
  useEffect(() => {
    if (!commands.busy && !commands.pending && !operation) return;
    return history.block(() => {
      message.warning(
        commands.busy || commands.pending ? '请先核对当前操作的原始回执' : '请先完成或关闭当前办理表单',
      );
    });
  }, [commands.busy, commands.pending, operation, message]);
  const allowed = boot?.capabilities.treatment_modules?.includes('05'),
    locked = reading || commands.busy || Boolean(commands.pending);
  const fail = useCallback(
    (err: unknown) => message.error(err instanceof Error ? err.message : '读取未完成，请重试'),
    [message],
  );
  const load = useCallback(
    async (name: string) => {
      const id = ++sequence.current;
      setReading(true);
      try {
        const value = await call('detail', { name });
        if (id === sequence.current) {
          setDetail(value);
          setSchedule(undefined);
          setCare(undefined);
        }
      } catch (e) {
        fail(e);
      } finally {
        if (id === sequence.current) setReading(false);
      }
    },
    [fail],
  );
  const loadTherapy = useCallback(
    async (name: string) => {
      const id = ++sequence.current;
      setReading(true);
      try {
        const value = await call('therapy', { name });
        if (id === sequence.current) {
          setSchedule(value);
          setDetail(undefined);
          setCare(undefined);
        }
      } catch (e) {
        fail(e);
      } finally {
        if (id === sequence.current) setReading(false);
      }
    },
    [fail],
  );
  useEffect(() => {
    if (!allowed) return;
    let active = true;
    call('options')
      .then((value) => {
        if (!active) return;
        setOptions(value);
        const q = new URLSearchParams(location.search);
        const selectedView = q.get('view') || (value.can_view_treatments ? 'treatments' : 'all');
        if (!q.get('view')) setView(selectedView);
        setScope({
          company: q.get('company') || (value.companies.length === 1 ? value.companies[0] : ''),
          department: q.get('department') || (value.departments.length === 1 ? value.departments[0] : ''),
          starts_on: q.get('date') || value.now.slice(0, 10),
          ends_on: q.get('date') || value.now.slice(0, 10),
          scope: selectedView === 'treatments' ? 'visible' : value.default_scope,
          ...(q.get('p')
            ? { patient: q.get('p'), encounter: q.get('enc') || '', patient_episode: q.get('ep') || '' }
            : {}),
        });
        const nursingTarget = q.get('task') || q.get('record');
        if (nursingTarget) void load(nursingTarget);
        if (q.get('treatment')) void loadTherapy(q.get('treatment') || '');
      })
      .catch((e) => active && setProblem(e.message));
    const revoke = () => {
      sequence.current++;
      setDetail(undefined);
      setSchedule(undefined);
      setSheetDraft(undefined);
      setSheetPreview(undefined);
      setCare(undefined);
      setOperation(undefined);
      workload.current = undefined;
      setDenied(true);
    };
    window.addEventListener('rehab-authority-changed', revoke);
    return () => {
      active = false;
      sequence.current++;
      window.removeEventListener('rehab-authority-changed', revoke);
    };
  }, [allowed, location.search, load, loadTherapy]);
  const reload = () => {
    workload.current = undefined;
    action.current?.reload();
  };
  const refresh = async () => {
    reload();
    if (detail) await load(detail.nursing.name);
    else if (schedule) await loadTherapy(schedule.task.name);
  };
  const open = (kind: string, target?: Row) => {
    setOperation({ kind, target });
    setSource(undefined);
    if (kind === 'sheet') {
      setSheetDraft(undefined);
      setSheetPreview(undefined);
    }
    form.current?.resetFields();
  };
  const clock = async (field: string) => {
    try {
      const value = await call('clock');
      form.current?.setFieldsValue({ [field]: value.now.slice(0, 19) });
    } catch (e) {
      fail(e);
    }
  };
  const execute = async (actionName: string, data: Row, keep = false) =>
    commands.execute(actionName, data, async (value) => {
      if (value.download_url)
        setOutput({ ...value, treatment_task: data.treatment_task, nursing_task: data.task });
      if (actionName === 'nursing_sheet_void' && output?.name === data.name) setOutput(undefined);
      if (value.task?.name && ['nursing_assign', 'nursing_replace'].includes(actionName))
        await load(value.task.name);
      else if (detail) await load(detail.nursing.name);
      else if (schedule) await loadTherapy(schedule.task.name);
      reload();
      if (keep && detail) {
        const next = await call('record', {
          task: detail.nursing.name,
          name: value.record?.name || data.name,
        });
        setCare(next);
        form.current?.setFieldsValue({ ...next.record, answers: next.answers });
      } else setOperation(undefined);
    });
  const editCare = async (name?: string) => {
    if (!detail) return;
    setReading(true);
    try {
      const value = await call('record', { task: detail.nursing.name, name });
      setCare(value);
      setOperation({ kind: 'care' });
    } catch (e) {
      fail(e);
    } finally {
      setReading(false);
    }
  };
  const navigate = async (path: string) => {
    if (!detail) return;
    setReading(true);
    try {
      const latest = await call('detail', { name: detail.nursing.name });
      const q = new URLSearchParams({
        p: latest.nursing.patient,
        enc: latest.encounter_key,
        ep: latest.episode || '',
      });
      if (path !== '/02/02') q.set('task', latest.task.name);
      history.push(path + '?' + q);
    } catch (e) {
      fail(e);
    } finally {
      setReading(false);
    }
  };
  const pending = commands.pending && (
    <Alert
      type="warning"
      showIcon
      title="本次办理结果待确认"
      description={
        <Space wrap>
          <Typography.Text copyable>{commands.pending.request_id}</Typography.Text>
          <Button disabled={commands.busy} onClick={commands.recover}>
            查询原请求
          </Button>
          {commands.retryAllowed && (
            <Button disabled={commands.busy} onClick={commands.retry}>
              重试原请求
            </Button>
          )}
        </Space>
      }
    />
  );
  const nursing = detail?.nursing || {},
    parent = detail?.task || {},
    own = detail?.can_observe,
    cap = detail?.capabilities || {};
  const headers: ProColumns<Row>[] = [
    { title: '患者', dataIndex: 'patient_name', search: false },
    { title: '护理任务 / 记录', dataIndex: 'name', search: false },
    {
      title: '项目 / 事项',
      key: 'project',
      search: false,
      render: (_, row) => row.therapy_type || row.title || row.label,
    },
    {
      title: '责任人员',
      key: 'actor',
      search: false,
      render: (_, row) =>
        row.assigned_name || row.author_name || row.responsible_name || row.actor_name || '—',
    },
    {
      title: '时间',
      key: 'time',
      search: false,
      render: (_, row) => row.due_at || row.content?.observed_at || row.occurred_at || row.creation,
    },
    { title: '状态', dataIndex: 'status', search: false, render: (_, row) => badge(row.status) },
    {
      title: '操作',
      valueType: 'option',
      fixed: 'right',
      render: (_, row) => [
        <Button
          key="detail"
          type="link"
          disabled={locked}
          onClick={() => void load(row.nursing_task || row.content?.task || row.source_name || row.name)}
        >
          核对与办理
        </Button>,
      ],
    },
  ];
  const therapyColumns: ProColumns<Row>[] = [
    ...fields([
      ['patient_name', '患者'],
      ['patient', '患者号'],
      ['therapy_type', '治疗项目'],
      ['starts_at', '开始时间'],
      ['ends_at', '结束时间'],
      ['assigned_name', '治疗师'],
    ]).map((c) => ({ ...c, search: false })),
    {
      title: '治疗状态',
      dataIndex: 'status',
      search: false,
      render: (_, row) => <Tag>{treatmentStates[row.status] || row.status}</Tag>,
    },
    {
      title: '操作',
      valueType: 'option',
      fixed: 'right',
      render: (_, row) => [
        <Button key="detail" type="link" disabled={locked} onClick={() => void loadTherapy(row.name)}>
          安排与治疗单
        </Button>,
      ],
    },
  ];
  const observationColumns: ProColumns<Row>[] = [
    { title: '记录号', dataIndex: 'name' },
    { title: '阶段', key: 'phase', render: (_, row) => phases[row.content?.phase] || '未填写' },
    { title: '实际观察时间', key: 'at', render: (_, row) => row.content?.observed_at || '未填写' },
    { title: '录入时间', dataIndex: 'creation' },
    { title: '责任护士', dataIndex: 'author_name' },
    { title: '状态', dataIndex: 'status', render: (_, row) => badge(row.status) },
    { title: '观察事实', key: 'facts', render: (_, row) => row.content?.facts || '—' },
    {
      title: '操作',
      valueType: 'option',
      render: (_, row) => [
        <Button key="view" type="link" onClick={() => open('observation_view', row)}>
          查看
        </Button>,
        ...(row.status === 'Draft' && own
          ? [
              <Button key="edit" type="link" disabled={locked} onClick={() => open('observation', row)}>
                继续草稿
              </Button>,
              <Button
                key="delete"
                type="link"
                disabled={locked}
                onClick={() => open('observation_delete', row)}
              >
                删除草稿
              </Button>,
            ]
          : []),
        ...(row.status === 'Completed' && own
          ? [
              <Button key="handover" type="link" disabled={locked} onClick={() => open('handover', row)}>
                关联风险交接
              </Button>,
            ]
          : []),
      ],
    },
  ];
  const handoverColumns: ProColumns<Row>[] = [
    { title: '交接号', dataIndex: 'name' },
    { title: '交接护士', dataIndex: 'author_name' },
    { title: '接收医师', dataIndex: 'responsible_name' },
    { title: '事实', key: 'facts', render: (_, row) => row.content?.facts },
    { title: '状态', dataIndex: 'status', render: (_, row) => badge(row.status) },
    {
      title: '操作',
      valueType: 'option',
      render: (_, row) => [
        <Button key="view" type="link" onClick={() => open('handover_view', row)}>
          查看轨迹
        </Button>,
        ...(row.can_accept
          ? [
              <Button key="accept" type="link" disabled={locked} onClick={() => open('accept', row)}>
                本人接收
              </Button>,
            ]
          : []),
        ...(row.can_review
          ? [
              <Button key="review" type="link" disabled={locked} onClick={() => open('review', row)}>
                专业处理
              </Button>,
            ]
          : []),
        ...(row.can_recheck
          ? [
              <Button key="recheck" type="link" disabled={locked} onClick={() => open('recheck', row)}>
                护理复看
              </Button>,
            ]
          : []),
      ],
    },
  ];
  const careColumns: ProColumns<Row>[] = [
    ...fields([
      ['name', '护理执行记录'],
      ['recorded_by_name', '实际护理人'],
      ['actual_start', '实际开始'],
      ['actual_end', '实际结束'],
    ]),
    { title: '状态', dataIndex: 'status', render: (_, row) => badge(row.status) },
    {
      title: '操作',
      valueType: 'option',
      render: (_, row) => [
        <Button key="record" type="link" disabled={locked} onClick={() => void editCare(row.name)}>
          查看 / 填写
        </Button>,
        ...(row.status === 'Draft' && (own || options?.can_cancel_record)
          ? [
              <Button key="delete" type="link" disabled={locked} onClick={() => open('record_cancel', row)}>
                删除执行草稿
              </Button>,
            ]
          : []),
      ],
    },
  ];
  const titles: Row = {
    check: '护理医嘱逐项核对',
    observation: '护理观察填写',
    observation_view: '护理观察原记录',
    observation_delete: '删除未提交观察草稿',
    handover: '护理风险交接',
    handover_view: '风险交接与处理轨迹',
    accept: '本人接收风险交接',
    review: '本人专业处理',
    recheck: '原护士复看',
    print: '护理条码预览与输出',
    close: '关闭护理任务',
    replace: '调整护理责任人',
    assign: '新增护理派工',
    record_cancel: '删除未提交执行草稿',
    care: '护理执行记录',
    resolve: '扫描或输入护理条码',
    sheet_void: '作废本次治疗单',
    sheet: '治疗单输出设置',
    sheet_preview: '治疗单预览与确认',
  };
  const submit = async (values: Row) => {
    const kind = operation?.kind,
      target = operation?.target;
    if (kind === 'sheet') {
      try {
        setReading(true);
        const body = { ...values, treatment_task: schedule?.task.name };
        const result = await api<Row>('nursing_workspace_api.sheet_preview', { data: body }, true);
        setSheetDraft(body);
        setSheetPreview(result);
        setOperation({ kind: 'sheet_preview' });
        return false;
      } finally {
        setReading(false);
      }
    }
    if (kind === 'sheet_preview') {
      if (!sheetDraft || !sheetPreview) return false;
      if (sheetDraft.treatment_task !== schedule?.task.name) {
        message.warning('当前患者或治疗安排已变化，请重新打开治疗单预览。');
        return false;
      }
      return execute('nursing_sheet_print', {
        ...sheetDraft,
        token: sheetPreview.token,
        confirmed: values.confirmed,
      });
    }
    if (kind === 'sheet_void')
      return execute('nursing_sheet_void', {
        name: target.name,
        expected_modified: target.modified,
        reason: values.reason,
      });
    if (kind === 'check')
      return execute('nursing_check', {
        nursing_task: nursing.name,
        expected_modified: nursing.modified,
        ...values,
      });
    if (kind === 'observation')
      return execute(values.intent === 'Draft' ? 'nursing_observation_save' : 'nursing_observation_submit', {
        task: nursing.name,
        name: target?.name || '',
        expected_modified: target?.modified || '',
        ...values,
      });
    if (kind === 'observation_delete')
      return execute('nursing_observation_delete', {
        name: target.name,
        expected_modified: target.modified,
        reason: values.reason,
      });
    if (kind === 'handover') return execute('nursing_handover', { task: nursing.name, ...values });
    if (['accept', 'review', 'recheck'].includes(kind))
      return execute('nursing_handover_' + kind, {
        name: target.name,
        task: nursing.name,
        expected_modified: target.modified,
        ...values,
      });
    if (kind === 'close')
      return execute('nursing_close', { task: nursing.name, expected_modified: nursing.modified, ...values });
    if (kind === 'replace' || kind === 'assign') {
      const p = kind === 'replace' ? parent : source?.parent;
      return execute('nursing_' + kind, {
        treatment_task: p?.name,
        parent_modified: p?.modified,
        nursing_task: nursing.name,
        expected_modified: nursing.modified,
        ...values,
      });
    }
    if (kind === 'record_cancel')
      return execute('nursing_record_cancel', {
        task: nursing.name,
        name: target.name,
        expected_modified: target.modified,
        reason: values.reason,
      });
    if (kind === 'care') {
      if (!care?.record?.name) return false;
      return execute(
        values.intent === 'Draft' ? 'nursing_record_save' : 'nursing_record_submit',
        { task: nursing.name, name: care.record.name, expected_modified: care.record.modified, ...values },
        values.intent === 'Draft',
      );
    }
    if (kind === 'print') {
      const body = { task: nursing.name, ...values };
      const preview = await api<Row>(
        'treatment_v9_api.preview',
        { menu: '05', action: 'nursing_print', data: body },
        true,
      );
      return execute('nursing_print', { ...body, token: preview.token });
    }
    if (kind === 'resolve') {
      const value = await call('resolve', { code: values.code });
      setBarcode(value);
      if (value.current) {
        if (value.source_kind === 'treatment') {
          setSchedule(value.detail);
          setDetail(undefined);
        } else {
          setDetail(value.detail);
          setSchedule(undefined);
        }
        setOperation(undefined);
      }
      return false;
    }
    return false;
  };
  const initial =
    operation?.kind === 'observation'
      ? { intent: 'Draft', phase: 'Before', ...operation.target?.content }
      : operation?.kind === 'handover'
        ? { observation: operation.target?.name }
        : operation?.kind === 'care'
          ? { ...care?.record, answers: care?.answers, intent: 'Draft' }
          : operation?.kind === 'sheet'
            ? { copies: 1, ...sheetDraft }
            : operation?.kind === 'sheet_preview'
              ? { confirmed: false }
              : operation?.kind === 'print'
                ? { copies: 1, mask: 'code_only' }
                : operation?.kind === 'replace'
                  ? { requires_execution: Number(nursing.requires_execution) }
                  : {};
  const outputNotice = output && (
    <Alert
      showIcon
      type="success"
      title={output.barcode?.startsWith('RHB-SHEET:') ? '本次患者治疗单已生成' : '本次护理核对单已生成'}
      description={
        <Space wrap>
          <Typography.Text copyable={{ text: output.barcode || 'RHB-NURSE:' + output.name }}>
            {output.barcode?.startsWith('RHB-SHEET:') ? '治疗单二维码编码' : 'RHB-NURSE:' + output.name}
          </Typography.Text>
          <Button type="link" href={output.download_url}>
            下载受控打印文件
          </Button>
          {output.barcode?.startsWith('RHB-SHEET:') && (
            <Button
              type="link"
              href={output.download_url + '&display=inline'}
              target="_blank"
              rel="noopener noreferrer"
            >
              打开治疗单打印预览
            </Button>
          )}
        </Space>
      }
    />
  );
  if (!boot)
    return error && !loading ? (
      <Result
        status="error"
        title="护理工作站加载失败"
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
      location={{ pathname: '/04/05' }}
      avatarProps={{ title: boot.full_name }}
      menuItemRender={(item, dom) => (
        <a
          href={navigationHref(item.path || '/')}
          onClick={(event) => {
            event.preventDefault();
            if (locked) {
              message.warning('请先核对当前操作回执');
              return;
            }
            const path = navigationHref(item.path || '/');
            if (path.startsWith('/desk/')) window.location.assign(path);
            else history.push(path.replace(/^\/rehab/, ''));
          }}
        >
          {dom}
        </a>
      )}
    >
      <PageContainer
        title="护理工作站"
        breadcrumb={{ items: [{ title: '治疗管理' }, { title: '护理工作站' }] }}
      >
        {!allowed || denied ? (
          <Result
            status="403"
            title="当前护理授权已变化或没有访问权限"
            extra={<Button onClick={() => window.location.reload()}>重新核对权限</Button>}
          />
        ) : !options || !scope ? (
          problem ? (
            <Result
              status="error"
              title="护理查询配置读取失败"
              subTitle={problem}
              extra={<Button onClick={() => window.location.reload()}>重新读取</Button>}
            />
          ) : (
            <Skeleton active />
          )
        ) : (
          <>
            {pending}
            {problem && <Alert showIcon type="error" title="护理查询未完成" description={problem} />}
            {barcode && !barcode.current && (
              <Alert
                type="warning"
                showIcon
                title="历史条码不可直接作为当前核对依据"
                description={barcode.message}
                action={
                  <Button
                    onClick={() => {
                      if (barcode.source_kind === 'treatment') {
                        setSchedule(barcode.detail);
                        setDetail(undefined);
                      } else {
                        setDetail(barcode.detail);
                        setSchedule(undefined);
                      }
                      setBarcode(undefined);
                      setOperation(undefined);
                    }}
                  >
                    查看原任务最新版本
                  </Button>
                }
              />
            )}
            {!schedule && !detail && outputNotice}
            <ProTable<Row>
              key={view}
              actionRef={action}
              rowKey="name"
              scroll={{ x: 'max-content' }}
              pagination={{ defaultPageSize: 20, showSizeChanger: false }}
              params={{ view, ...scope }}
              onSubmit={(values) => {
                workload.current = undefined;
                setScope((previous) => ({ ...previous, ...values }));
              }}
              onReset={() => {
                workload.current = undefined;
                setScope((previous) => ({
                  ...previous,
                  search: '',
                  status: '',
                  treatment_status: '',
                }));
              }}
              toolbar={{
                menu: {
                  type: 'tab',
                  activeKey: view,
                  items: Object.entries(views).map(([key, label]) => ({
                    key,
                    label,
                    disabled: key === 'treatments' && !options.can_view_treatments,
                  })),
                  onChange: (key) => {
                    if (!locked) {
                      setView(String(key));
                      setScope((previous) => ({
                        ...previous,
                        scope: key === 'treatments' ? 'visible' : previous?.scope,
                        status: '',
                        treatment_status: '',
                      }));
                      workload.current = undefined;
                    }
                  },
                },
              }}
              toolBarRender={() => [
                <Button
                  key="resolve"
                  disabled={locked}
                  onClick={() => {
                    setBarcode(undefined);
                    open('resolve');
                  }}
                >
                  扫码 / 输入条码
                </Button>,
                <Button key="assign" disabled={locked || !options.can_assign} onClick={() => open('assign')}>
                  新增派工
                </Button>,
              ]}
              options={{
                reload: () => {
                  workload.current = undefined;
                  action.current?.reload();
                },
              }}
              request={async (params) => {
                if (denied) return { data: [], success: false, total: 0 };
                try {
                  setProblem('');
                  const { current = 1, pageSize: _, ...values } = params;
                  const args = { ...values, view };
                  const key = JSON.stringify(args);
                  const result =
                    view === 'workload' && workload.current?.key === key
                      ? workload.current.value
                      : await call('queue', { values: args, page: current });
                  if (view === 'workload') {
                    workload.current = { key, value: result };
                    return {
                      data: result.rows.slice((current - 1) * 20, current * 20),
                      total: result.rows.length,
                      success: true,
                    };
                  }
                  return { data: result.rows, total: result.total, success: true };
                } catch (e) {
                  const text = e instanceof Error ? e.message : '查询未完成';
                  setProblem(text);
                  return { data: [], total: 0, success: false };
                }
              }}
              columns={[
                {
                  title: '机构',
                  dataIndex: 'company',
                  hideInTable: true,
                  valueType: 'select',
                  initialValue: scope.company,
                  fieldProps: {
                    options: options.companies.map((value: string) => ({ label: value, value })),
                  },
                },
                {
                  title: '科室',
                  dataIndex: 'department',
                  hideInTable: true,
                  valueType: 'select',
                  initialValue: scope.department,
                  fieldProps: {
                    options: options.departments.map((value: string) => ({ label: value, value })),
                  },
                },
                {
                  title: '开始日期',
                  dataIndex: 'starts_on',
                  hideInTable: true,
                  valueType: 'date',
                  initialValue: scope.starts_on,
                },
                {
                  title: '结束日期',
                  dataIndex: 'ends_on',
                  hideInTable: true,
                  valueType: 'date',
                  initialValue: scope.ends_on,
                },
                {
                  title: '责任范围',
                  dataIndex: 'scope',
                  hideInTable: true,
                  valueType: 'select',
                  initialValue: scope.scope,
                  valueEnum: { mine: '本人责任', visible: '授权可见范围' },
                },
                {
                  title: '检索',
                  dataIndex: 'search',
                  hideInTable: true,
                  fieldProps: { placeholder: '姓名、患者号、任务或记录编号', maxLength: 100 },
                },
                ...(['observations', 'handovers'].includes(view)
                  ? [
                      {
                        title: '业务状态',
                        dataIndex: 'status',
                        hideInTable: true,
                        valueType: 'select' as const,
                        valueEnum:
                          view === 'observations'
                            ? { Draft: '草稿', Completed: '已提交', Cancelled: '已删除草稿' }
                            : {
                                Pending: '待接收',
                                Accepted: '已接收',
                                Reviewed: '已专业处理',
                                Rechecked: '已复看',
                              },
                      },
                    ]
                  : []),
                ...(!['observations', 'handovers', 'workload'].includes(view)
                  ? [
                      {
                        title: '治疗任务状态',
                        dataIndex: 'treatment_status',
                        hideInTable: true,
                        valueType: 'select' as const,
                        valueEnum:
                          view === 'treatments'
                            ? Object.fromEntries(
                                Object.entries(treatmentStates).filter(([key]) => key !== 'Unavailable'),
                              )
                            : treatmentStates,
                      },
                    ]
                  : []),
                ...(view === 'workload'
                  ? [
                      ...fields([
                        ['label', '业务类别'],
                        ['actor_name', '实际责任人'],
                        ['name', '唯一来源编号'],
                        ['occurred_at', '实际业务时间'],
                      ]),
                    ]
                  : view === 'treatments'
                    ? therapyColumns
                    : [
                        ...headers,
                        ...(!['observations', 'handovers'].includes(view)
                          ? [
                              { title: '治疗开始', dataIndex: 'treatment_starts_at', search: false },
                              { title: '治疗结束', dataIndex: 'treatment_ends_at', search: false },
                              {
                                title: '治疗任务状态',
                                key: 'treatment_task_status',
                                search: false,
                                render: (_: unknown, row: Row) => (
                                  <Tag>{treatmentStates[row.treatment_task_status] || '来源不可读'}</Tag>
                                ),
                              },
                            ]
                          : []),
                      ]),
              ]}
            />
            <Typography.Paragraph type="secondary">
              医院时区：{options.timezone}
              。护理核对、观察、实际护理执行和治疗师执行分别计量；HIS未接通时不显示对照成功。
            </Typography.Paragraph>
          </>
        )}
        <Drawer
          open={Boolean(schedule)}
          title="本科患者治疗安排"
          width={1050}
          onClose={() => !locked && setSchedule(undefined)}
          extra={
            <Button disabled={locked} onClick={() => schedule && void loadTherapy(schedule.task.name)}>
              刷新治疗安排
            </Button>
          }
        >
          {schedule && (
            <>
              {output?.treatment_task === schedule.task.name && outputNotice}
              <ProDescriptions
                dataSource={{
                  ...schedule.task,
                  patient_name: schedule.patient_name,
                  encounter: schedule.encounter,
                  episode: schedule.episode,
                  frequency: schedule.frequency,
                  bed: schedule.admission?.bed_name || schedule.admission?.message || '门诊，不适用',
                }}
                columns={fields([
                  ['patient_name', '患者'],
                  ['patient', '患者号'],
                  ['encounter', '本次就诊'],
                  ['episode', '康复疗程'],
                  ['bed', '当前床位'],
                  ['therapy_type', '治疗项目'],
                  ['frequency', '医嘱频次'],
                  ['starts_at', '治疗开始'],
                  ['ends_at', '治疗结束'],
                  ['assigned_name', '治疗师'],
                ])}
              />
              <Tag>{treatmentStates[schedule.task.status] || schedule.task.status}</Tag>
              {schedule.admission?.procedure_in_progress && (
                <Alert showIcon type="warning" title={schedule.admission.message} />
              )}
              <Space wrap>
                <Button type="primary" disabled={locked || !schedule.can_print} onClick={() => open('sheet')}>
                  治疗单预览与打印
                </Button>
                <Button
                  disabled={locked}
                  onClick={() =>
                    history.push(
                      '/02/02?' +
                        new URLSearchParams({
                          p: schedule.task.patient,
                          enc: schedule.encounter,
                          ep: schedule.episode || '',
                        }),
                    )
                  }
                >
                  查看康复档案
                </Button>
              </Space>
              <ProTable<Row>
                headerTitle="本人治疗单输出历史"
                rowKey="name"
                search={false}
                options={false}
                scroll={{ x: 1150 }}
                dataSource={schedule.outputs || []}
                columns={[
                  { title: '输出号', dataIndex: 'name', width: 140 },
                  { title: '生成时间', dataIndex: 'created_at', valueType: 'dateTime', width: 170 },
                  { title: '份数', dataIndex: 'copies', width: 60 },
                  { title: '用途', dataIndex: 'purpose', ellipsis: true, width: 140 },
                  { title: '重打原因', dataIndex: 'reason', ellipsis: true, width: 140 },
                  {
                    title: '状态',
                    dataIndex: 'status',
                    width: 80,
                    render: (_, row) => <Tag>{row.status === 'Cancelled' ? '已作废' : '已生成'}</Tag>,
                  },
                  { title: '作废原因', dataIndex: 'void_reason', ellipsis: true, width: 140 },
                  {
                    title: '操作',
                    valueType: 'option',
                    fixed: 'right',
                    width: 280,
                    render: (_, row) => [
                      <Button
                        key="preview"
                        type="link"
                        href={row.download_url + '&display=inline'}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        {row.status === 'Cancelled' ? '查看作废原件' : '预览原文件'}
                      </Button>,
                      <Button key="download" type="link" href={row.download_url}>
                        {' '}
                        {row.status === 'Cancelled' ? '下载作废原件' : '下载原文件'}
                      </Button>,
                      ...(row.status === 'Prepared'
                        ? [
                            <Button
                              key="void"
                              type="link"
                              danger
                              disabled={locked}
                              onClick={() => open('sheet_void', row)}
                            >
                              作废
                            </Button>,
                          ]
                        : []),
                    ],
                  },
                ]}
              />
              <Typography.Paragraph type="secondary">
                治疗安排和护理责任分别保留；以下仅显示本人当前获授权读取的护理责任记录。
              </Typography.Paragraph>
              <ProTable<Row>
                rowKey="name"
                search={false}
                options={false}
                dataSource={schedule.nursing || []}
                columns={[
                  ...fields([
                    ['name', '护理任务'],
                    ['assigned_name', '责任护士'],
                  ]),
                  { title: '护理状态', key: 'status', render: (_, row) => badge(row.status) },
                  {
                    title: '操作',
                    valueType: 'option',
                    render: (_, row) => [
                      <Button key="nursing" type="link" disabled={locked} onClick={() => void load(row.name)}>
                        查看护理职责
                      </Button>,
                    ],
                  },
                ]}
              />
            </>
          )}
        </Drawer>
        <Drawer
          open={Boolean(detail)}
          title="护理责任与患者业务"
          width={1120}
          onClose={() => !locked && setDetail(undefined)}
          extra={
            <Button disabled={locked} onClick={() => void refresh()}>
              刷新原记录
            </Button>
          }
        >
          {detail && (
            <>
              {output?.nursing_task === detail.nursing.name && outputNotice}
              <ProDescriptions
                dataSource={{
                  ...nursing,
                  encounter: detail.encounter_key,
                  episode: detail.episode,
                  order: detail.order?.name,
                }}
                columns={[
                  ...fields([
                    ['patient_name', '患者'],
                    ['patient', '患者号'],
                    ['name', '护理任务'],
                    ['encounter', '就诊标识'],
                    ['episode', '康复疗程'],
                    ['assigned_name', '责任护士'],
                    ['therapy_type', '项目'],
                    ['due_at', '计划护理时间'],
                    ['order', '康复医嘱'],
                  ]),
                  { title: '状态', key: 'status', render: () => badge(nursing.status) },
                ]}
              />
              <Alert
                showIcon
                type="info"
                title="核对与护理执行分别记录，不自动完成治疗或计费"
                description="当前仅核对康复系统内的已授权医嘱；HIS与医院CA状态以实际接入结果为准。"
              />
              <Space wrap>
                <Button disabled={locked} onClick={() => void navigate('/02/02')}>
                  康复档案
                </Button>
                <Button disabled={locked} onClick={() => void navigate('/04/03')}>
                  查看治疗状态
                </Button>
                <Button type="primary" disabled={locked || !cap.can_verify} onClick={() => open('check')}>
                  医嘱核对
                </Button>
                <Button disabled={locked || !own} onClick={() => open('observation')}>
                  新增观察
                </Button>
                <Button disabled={locked || !own} onClick={() => open('handover')}>
                  风险交接
                </Button>
                <Button disabled={locked} onClick={() => open('print')}>
                  护理条码输出
                </Button>
                <Button
                  disabled={locked || !cap.can_cancel || !detail.can_assign}
                  onClick={() => open('replace')}
                >
                  调整责任人
                </Button>
                <Button
                  disabled={locked || (!cap.can_cancel && !cap.can_not_complete)}
                  onClick={() => open('close')}
                >
                  关闭护理任务
                </Button>
              </Space>
              <Tabs
                activeKey={detailTab}
                onChange={setDetailTab}
                items={[
                  {
                    key: 'check',
                    label: '医嘱与核对',
                    children: (
                      <ProDescriptions
                        dataSource={{
                          ...nursing,
                          order_status: detail.order?.status,
                          clinical_notes: detail.task?.clinical_notes_snapshot,
                        }}
                        columns={[
                          ...(['identity_checked', 'project_checked', 'frequency_checked'] as const).map(
                            (dataIndex, index) => ({
                              dataIndex,
                              title: ['患者与就诊身份', '项目与医嘱版本', '频次及有效范围'][index],
                              render: () =>
                                nursing.checked_at
                                  ? nursing[dataIndex]
                                    ? '已核对一致'
                                    : '不一致 / 尚未核实'
                                  : '尚未核对',
                            }),
                          ),
                          ...fields([
                            ['checked_by_name', '实际核对人'],
                            ['checked_at', '实际核对时间'],
                            ['check_note', '核对说明'],
                            ['order_status', '医嘱状态'],
                            ['close_reason', '关闭原因'],
                          ]),
                        ]}
                      />
                    ),
                  },
                  {
                    key: 'observations',
                    label: '护理观察',
                    children: (
                      <ProTable<Row>
                        rowKey="name"
                        search={false}
                        options={false}
                        scroll={{ x: 'max-content' }}
                        dataSource={detail.observations || []}
                        columns={observationColumns}
                      />
                    ),
                  },
                  {
                    key: 'care',
                    label: '护理执行',
                    children: (
                      <>
                        <Button
                          disabled={locked || !own}
                          onClick={async () => {
                            try {
                              const value = await call('record', { task: nursing.name });
                              setCare(value);
                              if (value.record) setOperation({ kind: 'care' });
                              else if (value.capabilities.can_create)
                                await commands.execute(
                                  'nursing_record_create',
                                  { task: nursing.name },
                                  async (result) => {
                                    await refresh();
                                    setCare(result);
                                    setOperation({ kind: 'care' });
                                  },
                                );
                              else message.warning(value.gate.reason);
                            } catch (e) {
                              fail(e);
                            }
                          }}
                        >
                          创建 / 继续执行记录
                        </Button>
                        <ProTable<Row>
                          rowKey="name"
                          search={false}
                          options={false}
                          dataSource={detail.records || []}
                          columns={careColumns}
                        />
                        <Typography.Paragraph type="secondary">
                          已归档记录保留原表单、填写人及起止时间；删除仅针对未提交草稿并保留历史。
                        </Typography.Paragraph>
                      </>
                    ),
                  },
                  {
                    key: 'handovers',
                    label: '风险交接',
                    children: (
                      <ProTable<Row>
                        rowKey="name"
                        search={false}
                        options={false}
                        scroll={{ x: 'max-content' }}
                        dataSource={detail.handovers || []}
                        columns={handoverColumns}
                      />
                    ),
                  },
                  {
                    key: 'assessments',
                    label: '协同评估',
                    children: (
                      <ProTable<Row>
                        rowKey="name"
                        search={false}
                        options={false}
                        dataSource={detail.assessments || []}
                        columns={[
                          ...fields([
                            ['name', '评估任务'],
                            ['template_name_snapshot', '量表'],
                            ['assigned_to_name', '责任人'],
                          ]),
                          {
                            title: '操作',
                            valueType: 'option',
                            render: (_, row) => [
                              <Button
                                key="assess"
                                type="link"
                                disabled={locked}
                                onClick={() =>
                                  history.push(
                                    '/03/01?' +
                                      new URLSearchParams({
                                        task: row.name,
                                        p: nursing.patient,
                                        enc: detail.encounter_key,
                                        ep: detail.episode || '',
                                      }),
                                  )
                                }
                              >
                                填写授权题项
                              </Button>,
                            ],
                          },
                        ]}
                      />
                    ),
                  },
                  {
                    key: 'events',
                    label: '操作历史',
                    children: (
                      <ProTable<Row>
                        rowKey="name"
                        search={false}
                        options={false}
                        dataSource={detail.events || []}
                        columns={fields([
                          ['event_time', '时间'],
                          ['actor_name', '实际操作人'],
                          ['action', '事件'],
                          ['reason', '说明'],
                        ])}
                      />
                    ),
                  },
                ]}
              />
            </>
          )}
        </Drawer>
        <ModalForm<Row>
          key={JSON.stringify([operation?.kind, operation?.target?.name, care?.record?.name])}
          title={titles[operation?.kind || '']}
          formRef={form}
          open={Boolean(operation)}
          initialValues={initial}
          disabled={locked || (operation?.kind === 'care' && !care?.capabilities?.can_edit)}
          width={900}
          modalProps={{ destroyOnHidden: true, maskClosable: false, closable: !locked }}
          onOpenChange={(value) => {
            if (!value && !locked) setOperation(undefined);
          }}
          onFinish={async (values) => {
            try {
              return await submit(values);
            } catch (e) {
              fail(e);
              return false;
            }
          }}
          submitter={
            ['observation_view', 'handover_view'].includes(operation?.kind || '') ||
            (operation?.kind === 'care' && !care?.capabilities?.can_edit)
              ? false
              : ['sheet', 'sheet_preview'].includes(operation?.kind || '')
                ? {
                    searchConfig: {
                      submitText: operation?.kind === 'sheet' ? '预览治疗单' : '确认生成治疗单',
                    },
                  }
                : undefined
          }
        >
          {pending}
          {operation?.kind === 'check' && (
            <>
              <Alert type="warning" title="逐项核对，不默认选择一致；未接通HIS不代表HIS核对成功。" />
              {[
                ['identity_checked', '患者与本次就诊身份'],
                ['project_checked', '项目与医嘱版本'],
                ['frequency_checked', '频次与有效范围'],
              ].map(([name, label]) => (
                <ProFormRadio.Group
                  key={name}
                  name={name}
                  label={label}
                  options={[
                    { label: '一致', value: 1 },
                    { label: '不一致 / 尚未核实', value: 0 },
                  ]}
                  rules={required}
                />
              ))}
              <ProFormTextArea name="note" label="核对依据与不一致说明" />
            </>
          )}
          {operation?.kind === 'observation' && (
            <>
              <ProFormSelect
                name="intent"
                label="保存方式"
                options={[
                  { value: 'Draft', label: '暂存草稿' },
                  { value: 'Completed', label: '提交正式观察' },
                ]}
                rules={required}
              />
              <ProFormDateTimePicker name="observed_at" label="实际观察时间（医院时间）" />
              <Button onClick={() => void clock('observed_at')}>填写医院当前时间</Button>
              <ProFormSelect
                name="phase"
                label="观察阶段"
                options={Object.entries(phases).map(([value, label]) => ({ value, label }))}
              />
              <ProFormTextArea name="facts" label="实际观察事实与主诉" />
              {Object.entries(vitalLabels).map(([name, label]) => (
                <ProFormDigit key={name} name={['vitals', name]} label={label} min={0} />
              ))}
              <ProFormTextArea name="late_reason" label="补录原因与原始依据" />
              <Typography.Paragraph type="secondary">
                未测量的体征留空，不自动补零；非即时或关闭后补录须说明原事实。
              </Typography.Paragraph>
            </>
          )}
          {['observation_view', 'handover_view'].includes(operation?.kind || '') && (
            <>
              <ProDescriptions
                dataSource={{ ...operation?.target, ...operation?.target?.content }}
                columns={fields([
                  ['name', '记录号'],
                  ['status', '状态'],
                  ['author_name', '记录人'],
                  ['responsible_name', '接收人'],
                  ['observed_at', '实际观察时间'],
                  ['occurred_at', '事实发生时间'],
                  ['creation', '录入时间'],
                  ['facts', '事实'],
                  ['handling', '已采取处理'],
                  ['late_reason', '补录原因'],
                  ['delete_reason', '草稿删除原因'],
                ])}
              />
              {operation?.kind === 'observation_view' && (
                <ProDescriptions
                  dataSource={operation?.target?.content?.vitals || {}}
                  columns={fields(Object.entries(vitalLabels))}
                />
              )}
              <ProTable<Row>
                rowKey={(_, index) => String(index)}
                search={false}
                options={false}
                dataSource={operation?.target?.events || operation?.target?.content?.events || []}
                columns={fields([
                  ['event_time', '实际操作时间'],
                  ['actor_name', '实际操作人'],
                  ['action', '动作'],
                  ['note', '处理事实'],
                ])}
              />
            </>
          )}
          {operation?.kind === 'handover' && (
            <>
              <ProFormSelect
                name="observation"
                label="已提交观察依据"
                options={(detail?.observations || [])
                  .filter((r: Row) => r.status === 'Completed')
                  .map((r: Row) => ({ value: r.name, label: r.content.observed_at + ' · ' + r.name }))}
              />
              <ProFormDateTimePicker name="occurred_at" label="事实发生时间（医院时间）" rules={required} />
              <Button onClick={() => void clock('occurred_at')}>填写医院当前时间</Button>
              <ProFormTextArea name="facts" label="具体异常事实与来源" rules={required} />
              <ProFormTextArea name="handling" label="已采取处理与待交接事项" rules={required} />
              <ProFormSelect
                name="recipient"
                label="实际接收医师"
                rules={required}
                request={async () => {
                  try {
                    return (await call('directory', { task: nursing.name, kind: 'recipient' })).people;
                  } catch (e) {
                    fail(e);
                    return [];
                  }
                }}
              />
            </>
          )}
          {['accept', 'review', 'recheck'].includes(operation?.kind || '') && (
            <>
              <ProDescriptions
                dataSource={operation?.target?.content || {}}
                columns={fields([
                  ['facts', '原异常事实'],
                  ['handling', '原交接事项'],
                ])}
              />
              <ProFormTextArea name="note" label="本人实际处理事实与结果" rules={required} />
              <ProFormCheckbox name="acknowledged" rules={consent}>
                本人已核对原始来源并确认此次实际办理
              </ProFormCheckbox>
            </>
          )}
          {['observation_delete', 'record_cancel'].includes(operation?.kind || '') && (
            <>
              <Alert showIcon type="warning" title="仅删除未提交草稿，原操作历史继续保留。" />
              <ProFormTextArea name="reason" label="删除原因" rules={required} />
            </>
          )}
          {operation?.kind === 'close' && (
            <>
              <ProFormSelect
                name="mode"
                label="关闭方式"
                options={[
                  ...(cap.can_cancel ? [{ value: 'cancel', label: '取消护理任务' }] : []),
                  ...(cap.can_not_complete ? [{ value: 'not_completed', label: '登记护理未完成' }] : []),
                ]}
                rules={required}
              />
              <ProFormTextArea name="reason" label="具体原因与后续安排" rules={required} />
              <Alert title="关闭本次护理不自动关闭治疗、疗程或费用。" type="info" />
            </>
          )}
          {['assign', 'replace'].includes(operation?.kind || '') && (
            <>
              {operation?.kind === 'assign' && (
                <>
                  <ProFormSelect
                    name="treatment_task"
                    label="待派工治疗预约"
                    rules={required}
                    showSearch
                    debounceTime={400}
                    request={async (params) => {
                      try {
                        return (
                          await call('appointments', {
                            company: scope?.company,
                            department: scope?.department,
                            search: params.keyWords || '',
                          })
                        ).people;
                      } catch (e) {
                        fail(e);
                        return [];
                      }
                    }}
                    fieldProps={{
                      filterOption: false,
                      onChange: async (value) => {
                        try {
                          const result = await call('appointment', { name: value });
                          setSource(result);
                          form.current?.setFieldsValue({ assigned_to: undefined });
                        } catch (e) {
                          fail(e);
                          setSource(undefined);
                        }
                      },
                    }}
                  />
                  <ProDescriptions
                    dataSource={source?.parent || {}}
                    columns={fields([
                      ['patient_name', '患者'],
                      ['name', '原预约'],
                      ['starts_at', '开始'],
                      ['ends_at', '结束'],
                    ])}
                  />
                </>
              )}
              <ProFormSelect
                name="assigned_to"
                label="护理责任人"
                rules={required}
                options={
                  operation?.kind === 'assign'
                    ? (source?.nurses || []).map((r: Row) => ({ value: r.name, label: r.full_name }))
                    : undefined
                }
                request={
                  operation?.kind === 'replace'
                    ? async () => {
                        try {
                          return (await call('directory', { task: nursing.name, kind: 'nurse' })).people;
                        } catch (e) {
                          fail(e);
                          return [];
                        }
                      }
                    : undefined
                }
              />
              <ProFormRadio.Group
                name="requires_execution"
                label="是否要求实际护理执行记录"
                rules={required}
                options={[
                  { value: 1, label: '需要' },
                  { value: 0, label: '仅医嘱核对' },
                ]}
              />
              {operation?.kind === 'replace' && (
                <ProFormTextArea name="reason" label="调整原因" rules={required} />
              )}
            </>
          )}
          {operation?.kind === 'care' && (
            <>
              <Alert
                type={care?.gate?.ready ? 'info' : 'warning'}
                title={care?.gate?.reason || '请核对原护理来源'}
              />
              <ProDescriptions
                dataSource={care?.record || {}}
                columns={fields([
                  ['name', '记录号'],
                  ['status', '状态'],
                  ['signature_status', '签章状态'],
                ])}
              />
              <ProFormSelect
                name="intent"
                label="保存方式"
                options={[
                  { value: 'Draft', label: '保存执行草稿' },
                  { value: 'Completed', label: '提交归档护理记录' },
                ]}
                rules={required}
              />
              <ProFormDateTimePicker name="actual_start" label="实际开始（医院时间）" />
              <Button
                disabled={locked || !care?.capabilities?.can_edit}
                onClick={() => void clock('actual_start')}
              >
                登记当前开始时间
              </Button>
              <ProFormDateTimePicker name="actual_end" label="实际结束（医院时间）" />
              <Button
                disabled={locked || !care?.capabilities?.can_edit}
                onClick={() => void clock('actual_end')}
              >
                登记当前结束时间
              </Button>
              {(care?.schema?.fields || []).map((f: Row) => {
                const props = {
                  name: ['answers', f.key],
                  label: f.label,
                  ...(f.required ? { rules: required } : {}),
                };
                return f.type === 'Number' ? (
                  <ProFormDigit
                    key={f.key}
                    {...props}
                    min={f.minimum === undefined ? undefined : Number(f.minimum)}
                    max={f.maximum === undefined ? undefined : Number(f.maximum)}
                  />
                ) : f.type === 'Choice' ? (
                  <ProFormSelect
                    key={f.key}
                    {...props}
                    options={(f.options || []).map((v: string) => ({ label: v, value: v }))}
                  />
                ) : f.type === 'Check' ? (
                  <ProFormRadio.Group
                    key={f.key}
                    {...props}
                    options={[
                      { label: '是', value: 1 },
                      { label: '否', value: 0 },
                    ]}
                  />
                ) : f.type === 'Text' ? (
                  <ProFormTextArea key={f.key} {...props} />
                ) : (
                  <ProFormSelect
                    key={f.key}
                    {...props}
                    mode="multiple"
                    showSearch
                    debounceTime={400}
                    request={async (params) => {
                      try {
                        const value = await api<Row>('care_catalog.search_dictionary', {
                          company: nursing.company,
                          search: params.keyWords || '',
                        });
                        return value.entries.map((r: Row) => ({
                          value: r.name,
                          label: r.entry_name + ' · ' + r.standard_code,
                        }));
                      } catch (e) {
                        fail(e);
                        return [];
                      }
                    }}
                  />
                );
              })}
              <ProFormTextArea name="outcome" label="本次实际护理结果" />
              <ProFormSelect
                name="adverse_event"
                label="是否发生不良事件"
                options={[
                  { value: 'No', label: '否' },
                  { value: 'Yes', label: '是' },
                ]}
              />
              <ProFormTextArea name="adverse_notes" label="不良事件经过与处置" />
            </>
          )}
          {operation?.kind === 'print' && (
            <>
              <ProFormDigit name="copies" label="份数" min={1} max={10} rules={required} />
              <ProFormSelect
                name="mask"
                label="身份展示范围"
                options={[
                  { value: 'code_only', label: '仅患者号' },
                  { value: 'full', label: '姓名与患者号' },
                ]}
                rules={required}
              />
              <ProFormTextArea name="purpose" label="输出用途" rules={required} />
              <ProFormTextArea name="reprint_reason" label="重打原因（既有输出时必填）" />
              <ProFormCheckbox name="confirmed" rules={consent}>
                已核对患者、医嘱版本与展示范围；打印不代表核对或执行完成
              </ProFormCheckbox>
            </>
          )}
          {operation?.kind === 'sheet' && (
            <>
              <Alert
                showIcon
                type="info"
                title="完整治疗单包含患者姓名、住院号、床号、治疗项目及频次"
                description="预览和生成时核验原始资料；住院患者没有可核对的有效床位时，请先按医院床位流程处理。"
              />
              <ProFormDigit name="copies" label="治疗单份数" min={1} max={10} rules={required} />
              <ProFormTextArea name="purpose" label="治疗单用途" rules={required} />
              <ProFormTextArea name="reprint_reason" label="治疗单重打原因（已有输出时必填）" />
            </>
          )}
          {operation?.kind === 'sheet_void' && (
            <>
              <Alert
                showIcon
                type="warning"
                title="作废本次输出，原文件与操作历史继续保留"
                description="作废后的二维码不能作为当前核验依据；原治疗安排、执行、签名和费用不因作废输出而改变。"
              />
              <ProFormTextArea name="reason" label="治疗单作废原因" rules={required} />
            </>
          )}
          {operation?.kind === 'sheet_preview' && (
            <>
              <Alert
                showIcon
                type="info"
                title="请核对以下实际治疗单内容"
                description={sheetPreview?.message}
              />
              <ProDescriptions
                dataSource={{
                  ...sheetPreview?.sheet,
                  copies: sheetDraft?.copies,
                  purpose: sheetDraft?.purpose,
                  reprint_reason: sheetDraft?.reprint_reason,
                  order: sheetPreview?.order,
                  order_state: orderStates[sheetPreview?.order_status] || sheetPreview?.order_status,
                  task_state: treatmentStates[sheetPreview?.task_status] || sheetPreview?.task_status,
                }}
                columns={fields([
                  ['patient_name', '患者姓名'],
                  ['patient', '患者号'],
                  ['inpatient_record', '住院号'],
                  ['bed_name', '床号'],
                  ['therapy_type', '治疗项目'],
                  ['frequency', '医嘱频次'],
                  ['starts_at', '治疗开始'],
                  ['ends_at', '治疗结束'],
                  ['order', '原医嘱'],
                  ['order_state', '医嘱状态'],
                  ['task_state', '治疗状态'],
                  ['copies', '份数'],
                  ['purpose', '输出用途'],
                  ['reprint_reason', '重打原因'],
                ])}
              />
              {sheetPreview?.preview_code && <QRCode value={sheetPreview.preview_code} type="svg" />}
              <Typography.Paragraph type="secondary">
                当前为预览编码；确认后生成绑定原始输出的正式二维码。使用支持二维码的扫描设备录入，原一维护理条码仍可使用。
              </Typography.Paragraph>
              <Space>
                <Button disabled={locked} onClick={() => setOperation({ kind: 'sheet' })}>
                  返回修改输出设置
                </Button>
                <Button
                  disabled={locked}
                  onClick={async () => {
                    try {
                      setReading(true);
                      setSheetPreview(
                        await api<Row>('nursing_workspace_api.sheet_preview', { data: sheetDraft }, true),
                      );
                      form.current?.setFieldsValue({ confirmed: false });
                    } catch (e) {
                      fail(e);
                    } finally {
                      setReading(false);
                    }
                  }}
                >
                  刷新治疗单预览
                </Button>
              </Space>
              <ProFormCheckbox name="confirmed" rules={consent}>
                本人已核对患者、住院、床位、项目、频次和输出用途，确认生成治疗单
              </ProFormCheckbox>
            </>
          )}
          {operation?.kind === 'resolve' && (
            <>
              <ProFormText
                name="code"
                label="护理任务号或护理条码"
                fieldProps={{ placeholder: '输入护理任务、RHB-NURSE: 或 RHB-SHEET: 编码', maxLength: 4096 }}
                rules={required}
              />
              {barcode && !barcode.current && <Alert showIcon type="warning" title={barcode.message} />}
            </>
          )}
        </ModalForm>
      </PageContainer>
    </ProLayout>
  );
}

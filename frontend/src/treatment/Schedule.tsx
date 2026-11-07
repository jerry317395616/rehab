import {
  type ActionType,
  ModalForm,
  type ProColumns,
  ProFormTextArea,
  ProTable,
} from '@ant-design/pro-components';
import { useLocation } from '@umijs/max';
import {
  Alert,
  App,
  Button as AntButton,
  Card,
  Checkbox,
  Descriptions,
  Drawer,
  Flex,
  Form,
  Input,
  InputNumber,
  Radio,
  Select,
  Space,
  Tabs,
  Tag,
  Timeline,
  Typography,
} from 'antd';
import dayjs from 'dayjs';
import { useEffect, useRef, useState } from 'react';
import { Button, ClinicalDate, PaginationBar, required } from '../clinical/shared';
import { ClinicalDrawer, CompactTable, Loading, text, useClinical, useRemote } from '../patient/shared';
import { api } from '../services/api';
import type { Row } from '../services/types';
import { DispatchQueue } from './DispatchQueue';
import {
  type Context,
  EmptyPanel,
  Feedback,
  IdentityStrip,
  preview,
  rowsOf,
  StateTag,
  T,
} from './workbenchA';
import './schedule.css';

const views = [
  ['therapist', '治疗师'],
  ['patient', '患者'],
  ['group', '治疗组'],
  ['resource', '场地设备'],
  ['outpatient', '门诊当日'],
  ['events', '出院与停嘱事件'],
  ['hr', '缺勤待改派'],
  ['dispatch', '待分派'],
];
const options = (rows: any, key = 'name', label = 'full_name') =>
  (rows || []).map((r: Row) => ({
    value: r[key] || r.value,
    label: r[label] || r.label || r.resource_name || r.title || r.name,
  }));
const conflictKinds: Record<string, string> = {
  Staff: '人员冲突',
  Room: '场地冲突',
  Equipment: '设备冲突',
  Frequency: '频次冲突',
  Patient: '患者时段冲突',
  Combination: '组合约束',
  Unresolved: '待核对',
};
const suggestionStates: Record<string, string> = { Ready: '待处理', Completed: '已确认', Rejected: '已驳回' };
const deferredStates: Record<string, string> = {
  NoCandidates: '没有可用时段',
  Conflict: '约束冲突',
  Unresolved: '试算未定',
};
const conflictColumns: ProColumns<Row>[] = [
  { title: '医嘱', dataIndex: 'rehab_order' },
  { title: '类别', render: (_, row) => <Tag color="warning">{conflictKinds[row.kind] || '待核对'}</Tag> },
  { title: '冲突对象', dataIndex: 'object_label' },
  { title: '关联医嘱', dataIndex: 'other_order' },
  { title: '原因', dataIndex: 'reason' },
];
const suggestionColumns: ProColumns<Row>[] = [
  { title: '患者', dataIndex: 'patient_name' },
  { title: '医嘱', dataIndex: 'rehab_order' },
  { title: '开始', dataIndex: 'starts_at' },
  { title: '结束', dataIndex: 'ends_at' },
  { title: '治疗师', dataIndex: 'assigned_to_label' },
  { title: '治疗组', dataIndex: 'team_label' },
  { title: '场地', dataIndex: 'room_label' },
  { title: '设备', dataIndex: 'equipment_label' },
];
const conflictKey = (row: Row) =>
  [row.rehab_order, row.kind, row.object_name, row.other_order, row.reason].join('|');
export function Schedule(ctx: Context) {
  const c = useClinical();
  const { message } = App.useApp();
  const location = useLocation();
  const query = new URLSearchParams(location.search);
  const selected = query.get('record') || '';
  const [date, setDate] = useState(query.get('date') || ctx.options?.date || dayjs().format('YYYY-MM-DD'));
  const initialView = views.find(([key]) => key === query.get('view'))?.[0];
  const institutionScope = query.get('scope') === 'visible';
  const [view, setView] = useState(initialView || 'therapist');
  const [dispatchOrder, setDispatchOrder] = useState<Row>();
  const [resourceKind, setResourceKind] = useState('room');
  const [scope, setScope] = useState('visible');
  const [company, setCompany] = useState(query.get('company') || ctx.options?.context?.company || '');
  const preferenceLoaded = useRef(false);
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [waitingPage, setWaitingPage] = useState(1);
  const [pane, setPane] = useState('');
  const [selectedRows, setSelectedRows] = useState<Row[]>([]);
  const [check, setCheck] = useState<Row>();
  const [receipt, setReceipt] = useState<Row>();
  const [slots, setSlots] = useState<Row[]>([]);
  const [candidate, setCandidate] = useState<Row>();
  const [smartRequests, setSmartRequests] = useState<Row[]>([]);
  const [draftRows, setDraftRows] = useState<Row[]>([]);
  const [suggestionsOpen, setSuggestionsOpen] = useState(false);
  const [review, setReview] = useState<Row>();
  const [reviewLoading, setReviewLoading] = useState('');
  const [decision, setDecision] = useState<'confirm' | 'reject'>();
  const suggestionsTable = useRef<ActionType>(null);
  const [form] = Form.useForm();
  const orderName = Form.useWatch('rehab_order', form);
  const smartRule = Form.useWatch('smart_rule', form);
  const filters = {
    date,
    view,
    patient: ctx.patient,
    encounter_key: ctx.encounter === 'current' ? '' : ctx.encounter,
    episode: ctx.episode,
    scope,
    company,
    resource_kind: resourceKind,
    search,
  };
  const list = useRemote(
    () =>
      T('queue', {
        menu: '01',
        filters: { ...filters, view: view === 'dispatch' ? 'therapist' : view },
        page,
      }),
    [date, view, ctx.patient, ctx.encounter, ctx.episode, search, page, scope, company, resourceKind],
  );
  const waiting = useRemote(
    () => T('queue', { menu: '01', filters: { ...filters, view: 'orders' }, page: waitingPage }),
    [date, ctx.patient, ctx.encounter, ctx.episode, search, company, waitingPage],
  );
  useEffect(() => {
    if (preferenceLoaded.current || !list.data) return;
    preferenceLoaded.current = true;
    if (list.data.preferences?.content) {
      if (!initialView) setView(list.data.preferences.content.view);
      if (!institutionScope) setScope(list.data.preferences.content.scope);
    }
  }, [list.data, initialView, institutionScope]);
  const detail = useRemote(
    () => (selected ? T('detail', { menu: '01', name: selected }) : Promise.resolve(undefined)),
    [selected],
  );
  const planning = useRemote(
    () =>
      orderName ? preview('01', 'schedule_options', { rehab_order: orderName }) : Promise.resolve(undefined),
    [orderName],
  );
  const profiles = useRemote(
    () =>
      pane === 'smart' && orderName
        ? api<{ name: string; rule_title: string; revision: number; modified: string }[]>(
            'optimization_profile_api.applicable',
            { rehab_order: orderName },
          )
        : Promise.resolve([]),
    [pane, orderName],
  );
  const equipmentRequired = planning.data?.prescription?.equipment === 'Required';
  const openSuggestion = async (name: string) => {
    setReviewLoading(name);
    try {
      setReview(await preview('01', 'schedule_suggestion_detail', { name }));
      setPane('');
      c.setDirty(false);
    } catch (error) {
      message.error((error as Error).message);
    } finally {
      setReviewLoading('');
    }
  };
  const rows = rowsOf(list.data);
  const orders = waiting.data?.orders || rowsOf(waiting.data);
  const task = detail.data?.task;
  const show = (row: Row) => {
    const q = new URLSearchParams(location.search);
    q.set('record', row.name);
    c.go(`/04/01?${q}`);
  };
  const open = (mode: string, row?: Row) => {
    setPane(mode);
    if (mode === 'adjust' && row) setSelectedRows([row]);
    setCheck(undefined);
    setReceipt(undefined);
    setSlots([]);
    setDraftRows([]);
    setCandidate(undefined);
    setSmartRequests([]);
    form.resetFields();
    if (mode === 'preferences')
      form.setFieldsValue(
        list.data?.preferences?.content || {
          view: 'therapist',
          start_hour: 8,
          end_hour: 18,
          slot_minutes: 30,
          scope: 'visible',
        },
      );
    else
      form.setFieldsValue({
        ...row,
        repeat_count: 1,
        repeat_days: 1,
        starts_at: row?.starts_at || `${date} 09:00:00`,
        ends_at: row?.ends_at || `${date} 09:30:00`,
      });
  };
  const compose = async () => {
    const v = await form.validateFields();
    const count = v.repeat_count || 1;
    const result = [];
    for (let i = 0; i < count; i++)
      result.push({
        rehab_order: v.rehab_order,
        expected_order_modified: planning.data?.order?.modified,
        risk_digest: planning.data?.risk_digest,
        assigned_to: v.assigned_to,
        starts_at: dayjs(v.starts_at)
          .add(i * (v.repeat_days || 1), 'day')
          .format('YYYY-MM-DD HH:mm:ss'),
        ends_at: dayjs(v.ends_at)
          .add(i * (v.repeat_days || 1), 'day')
          .format('YYYY-MM-DD HH:mm:ss'),
        room: v.room,
        equipment: v.equipment || null,
        therapy_team: v.therapy_team || null,
        native_appointment: v.native_appointment || null,
      });
    return result;
  };
  const validateRows = async () => {
    const value = await compose();
    const result = await preview('01', 'schedule_candidates', { rows: value });
    if (result.diagnostics?.length) message.warning('排程存在冲突，请核对具体对象和原因。');
    setDraftRows(result.rows.filter((r: Row) => r.ok).map((r: Row) => r.row));
    setCheck(result);
  };
  const smartRequest = (v: Row) => ({
    rehab_order: v.rehab_order,
    count: v.repeat_count || 1,
    gap_days: (v.repeat_days || 1) - 1,
    duration: v.duration,
    priority: v.priority || 1,
    therapist: v.assigned_to || null,
    assignment_mode: v.therapy_team ? 'Team' : 'Individual',
    team: v.therapy_team || null,
    rooms: v.room ? [v.room] : [],
    equipment: v.equipment ? [v.equipment] : [],
    need_equipment: !!v.equipment || !!v.need_equipment || equipmentRequired,
    risk_digest: planning.data?.risk_digest,
    risk_acknowledged: 1,
  });
  const save = async () => {
    const v = await form.validateFields();
    const value = await c.perform(
      pane === 'preferences'
        ? 'schedule_preferences'
        : pane === 'adjust'
          ? 'schedule_adjust'
          : pane === 'smart'
            ? 'schedule_apply'
            : 'schedule_save',
      pane === 'preferences'
        ? {
            ...v,
            company:
              company ||
              ctx.options?.context?.company ||
              ctx.options?.companies?.[0]?.value ||
              ctx.options?.companies?.[0]?.name,
          }
        : pane === 'smart'
          ? {
              name: candidate?.name,
              expected_modified: candidate?.modified,
              risk_acknowledged: 1,
              reason: v.reason || '',
            }
          : pane === 'adjust'
            ? {
                rows: draftRows,
                reason: v.reason,
                acknowledged: 1,
                targets_confirmed: 1,
                risk_acknowledged: 1,
              }
            : {
                rows: draftRows,
                risk_acknowledged: v.risk_acknowledged ? 1 : 0,
                soft_reason: v.soft_reason || '',
                reason: v.reason || '',
              },
    );
    setReceipt(value);
    if (pane === 'preferences') {
      setView(v.view);
      setScope(v.scope);
    }
    c.setDirty(false);
    list.reload();
    waiting.reload();
  };
  const rowColumns = [
    { title: '任务', dataIndex: 'name' },
    { title: '患者', dataIndex: 'patient_name' },
    { title: '项目', dataIndex: 'therapy_type' },
    {
      title: '时段',
      render: (_: any, r: Row) => `${r.starts_at || '待安排'} — ${r.ends_at?.slice(11, 16) || ''}`,
    },
    { title: '责任人', dataIndex: 'assigned_to_name' },
    {
      title: '状态',
      render: (_: any, r: Row) => (
        <Space wrap>
          <StateTag value={r.status} />
          {r.hr_replan && <Tag color="warning">人员缺勤待改派</Tag>}
        </Space>
      ),
    },
    {
      title: '操作',
      render: (_: any, r: Row) => (
        <Button type="link" onClick={() => show(r)}>
          查看安排
        </Button>
      ),
    },
  ];
  const groupKey =
    view === 'patient'
      ? 'patient'
      : view === 'group'
        ? 'therapy_team'
        : view === 'resource'
          ? resourceKind
          : 'assigned_to';
  const groups = [...new Set(rows.map((r) => r[groupKey] || '未登记'))];
  const pref = list.data?.preferences?.content || {};
  const hours = Array.from(
    {
      length: Math.max(
        1,
        Math.ceil((((pref.end_hour ?? 18) - (pref.start_hour ?? 8)) * 60) / (pref.slot_minutes || 30)),
      ),
    },
    (_, i) => (pref.start_hour ?? 8) + (i * (pref.slot_minutes || 30)) / 60,
  );
  const tabs = (
    <Tabs
      activeKey={view}
      onChange={(value) => {
        setView(value);
        setPage(1);
        setDispatchOrder(undefined);
      }}
      items={views.map(([key, label]) => ({ key: key || '', label }))}
    />
  );
  if (view === 'dispatch')
    return (
      <div className="v9-main" data-testid="treatment-schedule">
        {tabs}
        <DispatchQueue
          company={company}
          patient={ctx.patient}
          originTeam={query.get('team') || undefined}
          initialOrder={dispatchOrder}
          closeOrder={() => {
            setDispatchOrder(undefined);
            waiting.reload();
          }}
        />
      </div>
    );
  return (
    <div className="v9-main" data-testid="treatment-schedule">
      <div className="v9-toolbar">
        <Select
          placeholder="机构范围"
          allowClear
          value={company || undefined}
          onChange={(v) => setCompany(v || '')}
          options={ctx.options?.companies}
          style={{ minWidth: 150 }}
        />
        <Button onClick={() => setDate(dayjs(date).subtract(1, 'day').format('YYYY-MM-DD'))}>上一日</Button>
        <Button onClick={() => setDate(ctx.options?.date || dayjs().format('YYYY-MM-DD'))}>今天</Button>
        <ClinicalDate value={date} onChange={setDate} />
        <Button onClick={() => setDate(dayjs(date).add(1, 'day').format('YYYY-MM-DD'))}>下一日</Button>
        <Input.Search
          placeholder="患者 / 项目 / 任务"
          allowClear
          onSearch={setSearch}
          style={{ width: 240 }}
        />
        <Button onClick={() => open('preferences')}>个人显示设置</Button>
        {list.data?.display_defaults?.window_days && (
          <Typography.Text type="secondary">
            机构默认参考窗口 {list.data.display_defaults.window_days} 天，当前按日查看；可自由选择日期
          </Typography.Text>
        )}
      </div>
      {tabs}
      {view === 'resource' && (
        <Radio.Group
          value={resourceKind}
          onChange={(e) => setResourceKind(e.target.value)}
          options={[
            { value: 'room', label: '治疗场地' },
            { value: 'equipment', label: '治疗设备' },
          ]}
          style={{ marginBottom: 16 }}
        />
      )}
      {['resource', 'group'].includes(view) && (
        <Card title={view === 'resource' ? '资源能力、占用与停用时段' : '治疗组负荷与团队派工'}>
          <CompactTable
            rows={list.data?.board?.rows || []}
            rowKey="key"
            columns={[
              { title: '人员 / 资源', dataIndex: 'label' },
              { title: '已排分钟', dataIndex: 'occupied_minutes' },
              { title: '班次分钟', dataIndex: 'shift_minutes' },
              { title: '有效安排数', render: (_: any, r: Row) => r.tasks?.length || 0 },
              {
                title: '不可用时段',
                render: (_: any, r: Row) =>
                  (r.unavailable || [])
                    .map(
                      (x: Row) =>
                        `${Math.floor(x.start_minute / 60)}:${String(x.start_minute % 60).padStart(2, '0')}–${Math.floor(x.end_minute / 60)}:${String(x.end_minute % 60).padStart(2, '0')} ${x.label}`,
                    )
                    .join('；') || (r.disabled ? '已停用' : '按实际预约校验'),
              },
            ]}
          />
          <Space>
            <Button onClick={() => open('smart')}>按项目设置团队派工</Button>
            <Button onClick={() => c.go('/12/01')}>查看人员资质</Button>
          </Space>
        </Card>
      )}
      {view === 'outpatient' && (
        <Alert
          showIcon
          message={`当日门诊接诊 ${list.data?.reception?.total ?? '待统计'} 人 · 治疗预约 ${list.data?.total ?? 0} 项`}
          description="统计按门诊就诊与有效预约计算，患者入院床位不作为门诊计数条件。"
        />
      )}
      <Loading busy={list.busy} error={list.error}>
        <div className="v9-layout">
          <Card title="待排医嘱" size="small" className="v9-pending">
            <Loading busy={waiting.busy} error={waiting.error}>
              {!orders.length && <EmptyPanel label="暂无可安排医嘱" />}
              {orders.map((r: Row) => (
                <Card key={r.name} size="small">
                  <Typography.Text strong>
                    {r.patient_name} · {r.therapy_type}
                  </Typography.Text>
                  <p>{r.name}</p>
                  <p>{r.execution?.label || r.execution?.reason || text(r.status)}</p>
                  <Space wrap>
                    <Button
                      size="small"
                      disabled={!list.data?.can_plan || !!r.dispatch_status}
                      onClick={() => open('manual', { rehab_order: r.name })}
                    >
                      安排治疗
                    </Button>
                    {r.dispatch_status || list.data?.can_plan ? (
                      <Button
                        size="small"
                        onClick={() => {
                          setDispatchOrder(r.dispatch_status ? undefined : r);
                          setView('dispatch');
                        }}
                      >
                        {r.dispatch_status ? '查看待分派' : '加入待分派'}
                      </Button>
                    ) : null}
                  </Space>
                </Card>
              ))}
              <PaginationBar data={waiting.data} page={waitingPage} onChange={setWaitingPage} />
            </Loading>
          </Card>
          <Card
            title={`${views.find((v) => v[0] === view)?.[1]}安排`}
            size="small"
            extra={<Button onClick={() => list.reload()}>刷新</Button>}
          >
            {['outpatient', 'events', 'hr'].includes(view) ? (
              <CompactTable
                rows={rows}
                columns={rowColumns}
                rowSelection={{
                  selectedRowKeys: selectedRows.map((r) => r.name),
                  onChange: (_: any, r: Row[]) => setSelectedRows(r),
                }}
              />
            ) : !rows.length ? (
              <EmptyPanel />
            ) : (
              <div className="v9-calendar">
                <div
                  className="v9-calendar-grid"
                  style={{
                    gridTemplateColumns: `70px repeat(${Math.max(1, groups.length)},minmax(180px,1fr))`,
                  }}
                >
                  <div className="v9-calendar-head">时间</div>
                  {groups.map((g) => (
                    <div className="v9-calendar-head" key={g}>
                      {rows.find((r) => r[groupKey] === g)?.[
                        groupKey === 'assigned_to'
                          ? 'assigned_to_name'
                          : groupKey === 'patient'
                            ? 'patient_name'
                            : groupKey === 'room'
                              ? 'room_label'
                              : groupKey === 'equipment'
                                ? 'equipment_label'
                                : 'team_label'
                      ] || '资源名称待核对'}
                    </div>
                  ))}
                  {hours.map((hour) => (
                    <div key={hour} style={{ display: 'contents' }}>
                      <div className="v9-slot v9-slot-time">
                        {String(Math.floor(hour)).padStart(2, '0')}:
                        {String(Math.round((hour % 1) * 60)).padStart(2, '0')}
                      </div>
                      {groups.map((g) => (
                        <fieldset
                          className="v9-slot"
                          aria-label={`${hour}点排程时段`}
                          key={g}
                          onDragOver={(e) => e.preventDefault()}
                          onDrop={(e) => {
                            e.preventDefault();
                            const source = rows.find((r) => r.name === e.dataTransfer.getData('text/plain'));
                            if (!source || (source[groupKey] || '未登记') !== g) return;
                            open('adjust', source);
                            setSelectedRows([source]);
                            const duration = dayjs(source.ends_at).diff(dayjs(source.starts_at), 'minute');
                            const start = dayjs(date)
                              .hour(Math.floor(hour))
                              .minute(Math.round((hour % 1) * 60));
                            form.setFieldsValue({
                              starts_at: start.format('YYYY-MM-DD HH:mm:ss'),
                              ends_at: start.add(duration, 'minute').format('YYYY-MM-DD HH:mm:ss'),
                              reason: '',
                            });
                          }}
                        >
                          {rows
                            .filter(
                              (r) =>
                                (r[groupKey] || '未登记') === g &&
                                dayjs(r.starts_at).hour() * 60 + dayjs(r.starts_at).minute() >=
                                  Math.round(hour * 60) &&
                                dayjs(r.starts_at).hour() * 60 + dayjs(r.starts_at).minute() <
                                  Math.round(hour * 60) + (pref.slot_minutes || 30),
                            )
                            .map((r) => (
                              <button
                                type="button"
                                key={r.name}
                                className="v9-task"
                                draggable
                                onDragStart={(e) => e.dataTransfer.setData('text/plain', r.name)}
                                onClick={() => show(r)}
                              >
                                {r.patient_name} · {r.therapy_type}
                                <small>
                                  {r.starts_at.slice(11, 16)}–{r.ends_at.slice(11, 16)} · {r.room_label || ''}
                                </small>
                                <StateTag value={r.status} />
                                {r.hr_replan && <Tag color="warning">人员缺勤待改派</Tag>}
                              </button>
                            ))}
                        </fieldset>
                      ))}
                    </div>
                  ))}
                </div>
              </div>
            )}
            <PaginationBar data={list.data} page={page} onChange={setPage} />
            <Alert
              type="info"
              showIcon
              message={
                list.data?.scope_note ||
                '日历显示已保存安排；拖动仅形成调整草案，确认时重新核验患者、资质及资源。'
              }
            />
          </Card>
        </div>
      </Loading>
      <div className="v9-footer">
        <Button disabled={!list.data?.can_plan} onClick={() => open('smart')}>
          智能排程
        </Button>
        <AntButton disabled={!list.data?.can_plan} onClick={() => setSuggestionsOpen(true)}>
          调整建议记录
        </AntButton>
        <Button disabled={!list.data?.can_plan} type="primary" onClick={() => open('manual')}>
          手工排程
        </Button>
        <Button
          disabled={!list.data?.can_plan}
          onClick={() => {
            open('adjust');
          }}
        >
          批量改约与停机影响
        </Button>
        <Button onClick={() => c.go(`/04/02?${location.search.slice(1)}`)}>签到候诊</Button>
      </div>
      {task && (
        <Card
          title="当前安排与患者时间轴"
          extra={
            <Button
              disabled={!detail.data?.capabilities?.can_reschedule}
              onClick={() => open('adjust', task)}
            >
              调整本次安排
            </Button>
          }
        >
          <IdentityStrip data={detail.data} />
          <Descriptions
            items={[
              { key: 'task', label: '任务', children: task.name },
              { key: 'order', label: '医嘱', children: task.rehab_order },
              {
                key: 'therapist',
                label: '责任治疗师',
                children: detail.data?.responsible_name || task.assigned_to_name,
              },
              { key: 'risk', label: '执行条件', children: task.execution?.reason || task.execution?.label },
            ]}
          />
          <Timeline
            items={(detail.data?.events || []).map((r: Row, i: number) => ({
              key: i,
              children: `${r.event_time} · ${r.action} · ${r.reason || ''}`,
            }))}
          />
          <Typography.Title level={5}>患者当天临床预约与检查占用</Typography.Title>
          <Alert
            showIcon
            message={
              detail.data?.patient_timeline?.note || '仅显示当前可读取的预约来源；保存时仍核验全部实际占用。'
            }
          />
          <CompactTable
            rows={detail.data?.patient_timeline?.rows || []}
            columns={[
              { title: '时间', render: (_: any, r: Row) => `${r.starts_at} — ${r.ends_at}` },
              { title: '来源', render: (_: any, r: Row) => `${r.label} · ${r.name}` },
              { title: '状态', render: (_: any, r: Row) => <StateTag value={r.status} /> },
            ]}
          />
          <Typography.Title level={5}>医嘱风险依据</Typography.Title>
          <CompactTable
            rows={detail.data?.risk_sources?.orders || []}
            columns={[
              { title: '来源医嘱', dataIndex: 'name' },
              {
                title: '风险记录',
                render: (_: any, r: Row) => (r.risk ? text(r.risk) : '原医嘱未记录风险结论，请核对'),
              },
              { title: '来源更新时间', dataIndex: 'updated_at' },
            ]}
          />
          <Space>
            <Button
              onClick={() =>
                c.go(
                  `/02/02?p=${encodeURIComponent(task.patient)}&enc=${encodeURIComponent(detail.data?.visit?.key || ctx.encounter)}`,
                )
              }
            >
              查看患者风险
            </Button>
            <Button
              onClick={() =>
                c.go(
                  `/02/03?p=${encodeURIComponent(task.patient)}&enc=${encodeURIComponent(detail.data?.visit?.key || ctx.encounter)}&ep=${encodeURIComponent(detail.data?.episode || ctx.episode)}`,
                )
              }
            >
              指定范围暂停与恢复
            </Button>
            <Button onClick={() => c.go(`/04/04?task=${encodeURIComponent(task.name)}`)}>
              处理未执行任务
            </Button>
            <Button onClick={() => c.go(`/04/06?task=${encodeURIComponent(task.name)}`)}>
              历史安排与执行
            </Button>
          </Space>
        </Card>
      )}
      <ClinicalDrawer
        open={!!pane}
        onClose={() => setPane('')}
        title={
          {
            manual: '新建预约与周期安排',
            smart: '智能排程参数与候选',
            adjust: '批量改约与停机影响预览',
            preferences: '个人日历显示设置',
          }[pane] || ''
        }
      >
        <Form
          form={form}
          layout="vertical"
          className="v9-clinical-form"
          onValuesChange={(changes) => {
            c.setDirty(true);
            if (pane === 'smart' && 'rehab_order' in changes) {
              form.setFieldValue('smart_rule', undefined);
              form.setFieldValue('risk_acknowledged', false);
            }
            if (pane === 'smart' && ('reason' in changes || 'soft_reason' in changes)) return;
            setCheck(undefined);
            setReceipt(undefined);
            if (pane === 'smart') {
              setCandidate(undefined);
              setDraftRows([]);
            }
          }}
        >
          {pane === 'preferences' ? (
            <>
              <Form.Item name="view" label="默认视角">
                <Select options={views.map(([value, label]) => ({ value, label }))} />
              </Form.Item>
              <Form.Item name="start_hour" label="开始小时">
                <InputNumber min={0} max={23} />
              </Form.Item>
              <Form.Item name="end_hour" label="结束小时">
                <InputNumber min={1} max={24} />
              </Form.Item>
              <Form.Item name="slot_minutes" label="显示精度">
                <Select options={[15, 30, 60].map((value) => ({ value, label: `${value} 分钟` }))} />
              </Form.Item>
              <Form.Item name="scope" label="责任范围">
                <Select
                  options={[
                    { value: 'visible', label: '授权范围' },
                    { value: 'mine', label: '本人' },
                  ]}
                />
              </Form.Item>
              <Button
                onClick={() =>
                  form.setFieldsValue({
                    view: 'therapist',
                    start_hour: 8,
                    end_hour: 18,
                    slot_minutes: 30,
                    scope: 'visible',
                  })
                }
              >
                恢复默认
              </Button>
            </>
          ) : (
            <>
              {pane === 'adjust' && (
                <CompactTable
                  rows={rows}
                  columns={rowColumns.slice(0, 5)}
                  rowSelection={{
                    selectedRowKeys: selectedRows.map((r) => r.name),
                    onChange: (_: any, r: Row[]) => setSelectedRows(r),
                  }}
                />
              )}
              <div className="v9-two-columns">
                <div>
                  <Form.Item name="rehab_order" label="有效医嘱" rules={pane === 'adjust' ? [] : required}>
                    <Select
                      showSearch
                      optionFilterProp="label"
                      options={orders.map((r: Row) => ({
                        value: r.name,
                        label: `${r.patient_name} · ${r.therapy_type} · ${r.name}`,
                      }))}
                    />
                  </Form.Item>
                  <Form.Item
                    name="starts_at"
                    label={pane === 'smart' ? (smartRule ? '试算起始日期' : '可安排窗口开始') : '开始时间'}
                    rules={required}
                  >
                    <ClinicalDate time />
                  </Form.Item>
                  <Form.Item
                    name="ends_at"
                    label={pane === 'smart' ? (smartRule ? '试算截止日期' : '可安排窗口结束') : '结束时间'}
                    rules={required}
                  >
                    <ClinicalDate time />
                  </Form.Item>
                  <Form.Item
                    name="assigned_to"
                    label="责任治疗师"
                    rules={['adjust', 'smart'].includes(pane) ? [] : required}
                  >
                    <Select
                      showSearch
                      optionFilterProp="label"
                      options={options(planning.data?.therapists, 'name', 'full_name')}
                    />
                  </Form.Item>
                  <Form.Item
                    name="room"
                    label="治疗场地"
                    rules={['adjust', 'smart'].includes(pane) ? [] : required}
                  >
                    <Select
                      options={options(
                        planning.data?.resources?.filter((r: Row) => r.resource_type === 'Room'),
                      )}
                    />
                  </Form.Item>
                  <Form.Item name="equipment" label="设备">
                    <Select
                      allowClear
                      options={options(
                        planning.data?.resources?.filter((r: Row) => r.resource_type === 'Equipment'),
                      )}
                    />
                  </Form.Item>
                  {pane === 'smart' && (
                    <Form.Item name="need_equipment" valuePropName="checked" hidden={equipmentRequired}>
                      <Checkbox>本次需要设备，可由系统选择</Checkbox>
                    </Form.Item>
                  )}
                  {pane === 'smart' && equipmentRequired && <Tag>医嘱要求使用设备</Tag>}
                  <Form.Item name="therapy_team" label="治疗组">
                    <Select allowClear options={options(planning.data?.teams, 'name', 'team_name')} />
                  </Form.Item>
                  {['manual', 'smart'].includes(pane) && (
                    <>
                      <Form.Item name="repeat_count" label="周期安排次数">
                        <InputNumber min={1} max={30} />
                      </Form.Item>
                      <Form.Item name="repeat_days" label="间隔天数">
                        <InputNumber min={1} max={30} />
                      </Form.Item>
                    </>
                  )}
                  {pane === 'smart' && (
                    <>
                      <Form.Item name="duration" label="每次治疗时长（分钟）" rules={required}>
                        <InputNumber min={5} max={720} />
                      </Form.Item>
                      <Form.Item
                        name="priority"
                        label="排程优先级"
                        extra="1 为普通，10 为最高。同优先级按加入批次的顺序处理。"
                        initialValue={1}
                      >
                        <InputNumber min={1} max={10} precision={0} />
                      </Form.Item>
                    </>
                  )}
                </div>
                <div>
                  <Alert
                    showIcon
                    message="逐条核验患者时间、医嘱、临床间隔、人员资质、场地和设备容量。强冲突不能以备注解除。"
                  />
                  <Loading busy={planning.busy} error={planning.error}>
                    <Descriptions
                      column={1}
                      items={[
                        {
                          key: 'risk',
                          label: '医嘱执行条件',
                          children:
                            planning.data?.execution?.reason ||
                            planning.data?.execution?.label ||
                            '请选择医嘱查看',
                        },
                        { key: 'capacity', label: '剩余次数', children: text(planning.data?.capacity) },
                        { key: 'rule', label: '治疗规则', children: text(planning.data?.prescription) },
                      ]}
                    />
                  </Loading>
                  <Form.Item name="soft_reason" label="负荷偏好调整理由">
                    <Input.TextArea
                      rows={3}
                      placeholder="记录排程偏好及例外说明；不放宽资质、患者或资源硬约束"
                    />
                  </Form.Item>
                  <Form.Item name="reason" label="调整 / 安排说明" rules={pane === 'adjust' ? required : []}>
                    <Input.TextArea rows={3} />
                  </Form.Item>
                  <Form.Item
                    name="risk_acknowledged"
                    valuePropName="checked"
                    rules={[
                      {
                        validator: (_, v) =>
                          v ? Promise.resolve() : Promise.reject(new Error('请确认已核对风险和资源')),
                      },
                    ]}
                  >
                    <Checkbox>已核对本次患者、项目、风险和执行资源</Checkbox>
                  </Form.Item>
                </div>
              </div>
              {pane === 'smart' && (
                <>
                  <Button
                    onClick={async () => {
                      const v = await form.validateFields();
                      const item = smartRequest(v);
                      setSmartRequests([
                        ...smartRequests.filter((r) => r.rehab_order !== v.rehab_order),
                        {
                          ...item,
                          patient_name: planning.data?.order?.patient_name,
                          therapy_type: planning.data?.order?.therapy_type,
                        },
                      ]);
                      setCheck(undefined);
                      c.setDirty(true);
                    }}
                  >
                    将此医嘱加入本批
                  </Button>
                  <CompactTable
                    rows={smartRequests}
                    rowKey="rehab_order"
                    columns={[
                      { title: '患者', dataIndex: 'patient_name' },
                      { title: '项目', dataIndex: 'therapy_type' },
                      { title: '次数', dataIndex: 'count' },
                      { title: '时长', dataIndex: 'duration' },
                      { title: '优先级', dataIndex: 'priority' },
                      {
                        title: '操作',
                        render: (_: any, r: Row) => (
                          <Button
                            onClick={() => {
                              setSmartRequests(smartRequests.filter((x) => x.rehab_order !== r.rehab_order));
                              setCheck(undefined);
                            }}
                          >
                            移除
                          </Button>
                        ),
                      },
                    ]}
                  />
                  <Form.Item
                    name="smart_rule"
                    label="已启用的科室规则"
                    extra={
                      smartRule
                        ? '按所选版本的每日时段、星期、资源范围及派工方式试算。'
                        : '可选。留空使用本次填写的时段和排程偏好。'
                    }
                    validateStatus={profiles.error ? 'error' : undefined}
                    help={profiles.error}
                  >
                    <Select
                      allowClear
                      disabled={!orderName || profiles.busy}
                      loading={profiles.busy}
                      showSearch={{ optionFilterProp: 'label' }}
                      options={(profiles.data || []).map((row) => ({
                        value: row.name,
                        label: `${row.rule_title} · V${row.revision}`,
                      }))}
                    />
                  </Form.Item>
                  <Form.Item name="mode" label="排程偏好" initialValue="Balanced" hidden={!!smartRule}>
                    <Select
                      options={[
                        { value: 'Balanced', label: '负荷均衡' },
                        { value: 'Earliest', label: '尽早安排' },
                      ]}
                    />
                  </Form.Item>
                </>
              )}
              <Button
                onClick={async () => {
                  if (pane === 'adjust') {
                    const v = await form.validateFields();
                    const changes = selectedRows.map((r) => ({
                      name: r.name,
                      expected_modified: r.modified,
                      episode: ctx.episode || r.episode,
                      starts_at: v.starts_at,
                      ends_at: v.ends_at,
                      room: v.room || r.room,
                      equipment: v.equipment || r.equipment,
                      therapy_team: v.therapy_team || r.therapy_team,
                    }));
                    const result = await preview('01', 'schedule_adjust', { rows: changes });
                    setDraftRows(
                      result.rows
                        .filter((r: Row) => r.ok)
                        .map((r: Row) => ({ ...r.row, preview_token: r.result?.preview_token })),
                    );
                    setCheck(result);
                  } else if (pane === 'smart') {
                    const v = await form.validateFields();
                    const profile = profiles.data?.find((row) => row.name === v.smart_rule);
                    if (v.smart_rule && !profile) throw new Error('所选科室规则已变化，请刷新后重新选择。');
                    const found = await c.perform('schedule_generate', {
                      requests: smartRequests.length
                        ? smartRequests.map(({ patient_name, therapy_type, ...r }) => r)
                        : [smartRequest(v)],
                      policy: {
                        starts_on: v.starts_at.slice(0, 10),
                        ends_on: v.ends_at.slice(0, 10),
                        daily_start: profile ? '00:00' : v.starts_at.slice(11, 16),
                        daily_end: profile ? '23:59' : v.ends_at.slice(11, 16),
                        weekdays: [0, 1, 2, 3, 4, 5, 6],
                        mode: v.mode || 'Balanced',
                        grid: 15,
                        seconds: 10,
                      },
                      rule_name: profile?.name,
                      rule_version: profile?.modified,
                    });
                    setCandidate(found);
                    setCheck(found);
                    setDraftRows(found.assignments || []);
                  } else await validateRows();
                }}
              >
                生成逐次核验预览
              </Button>
              <Button
                onClick={async () => {
                  const v = await form.validateFields();
                  const found = await preview('01', 'schedule_suggest', {
                    ...v,
                    duration: v.duration || dayjs(v.ends_at).diff(dayjs(v.starts_at), 'minute'),
                    ends_at: dayjs(v.starts_at).hour(20).format('YYYY-MM-DD HH:mm:ss'),
                  });
                  setSlots(found.slots || []);
                }}
              >
                查看替代时段
              </Button>
              {!!slots.length && (
                <Card title="可用替代时段">
                  {slots.map((s: Row) => (
                    <Button
                      key={s.starts_at}
                      onClick={() => {
                        form.setFieldsValue(s);
                        setCheck(undefined);
                        c.setDirty(true);
                      }}
                    >
                      {s.starts_at} — {s.ends_at.slice(11, 16)}
                    </Button>
                  ))}
                </Card>
              )}
              <Feedback value={check} />
              {!!check?.suggestion?.assignments?.length && (
                <Alert
                  type="warning"
                  showIcon
                  title="整批无法同时安排，已生成按优先级保留的建议"
                  description={`${check.suggestion.assignments.length} 项建议预约，${check.suggestion.deferred.length} 张医嘱暂缓。`}
                  action={
                    <AntButton
                      loading={reviewLoading === check.name}
                      onClick={() => openSuggestion(check.name)}
                    >
                      查看调整建议
                    </AntButton>
                  }
                />
              )}
              {check?.rule && (
                <Alert
                  type="info"
                  showIcon
                  title={`${check.rule.rule_title} · V${check.rule.revision}`}
                  description={`每日试算时段 ${check.policy.daily_start} 至 ${check.policy.daily_end}`}
                />
              )}
              {!!check?.diagnostics?.length && (
                <ProTable<Row>
                  headerTitle="排程冲突"
                  dataSource={check.diagnostics}
                  rowKey={conflictKey}
                  columns={conflictColumns}
                  search={false}
                  options={false}
                  scroll={{ x: 'max-content' }}
                />
              )}
              <CompactTable
                rows={draftRows}
                rowKey={(_: Row, i: number) => i}
                columns={[
                  { title: '医嘱 / 任务', render: (_: any, r: Row) => r.rehab_order || r.name },
                  { title: '开始', dataIndex: 'starts_at' },
                  { title: '结束', dataIndex: 'ends_at' },
                  { title: '治疗师', render: (_: any, row: Row) => row.assigned_to_label || '—' },
                  { title: '场地', render: (_: any, row: Row) => row.room_label || row.room },
                  {
                    title: '设备',
                    render: (_: any, row: Row) => row.equipment_label || row.equipment || '—',
                  },
                ]}
              />
            </>
          )}
          <Feedback value={receipt} />
          <div className="v9-footer">
            <Button onClick={() => setPane('')}>返回</Button>
            <Button
              type="primary"
              disabled={
                c.writing ||
                !!c.pending ||
                !!receipt ||
                (pane !== 'preferences' && (!check || !draftRows.length))
              }
              onClick={save}
            >
              {pane === 'preferences' ? '保存个人偏好' : '确认可安排项'}
            </Button>
          </div>
        </Form>
      </ClinicalDrawer>
      <Drawer
        title="调整建议记录"
        size={900}
        open={suggestionsOpen}
        onClose={() => setSuggestionsOpen(false)}
      >
        {suggestionsOpen && (
          <ProTable<Row>
            rowKey="name"
            actionRef={suggestionsTable}
            search={false}
            request={async ({ current, pageSize }) => {
              try {
                const result = await preview('01', 'schedule_suggestions', {
                  page: current,
                  page_size: pageSize,
                });
                return { data: result.rows, total: result.total, success: true };
              } catch (error) {
                message.error((error as Error).message);
                return { data: [], total: 0, success: false };
              }
            }}
            columns={[
              { title: '建议编号', dataIndex: 'name' },
              { title: '机构', dataIndex: 'company' },
              { title: '生成时间', dataIndex: 'creation', valueType: 'dateTime' },
              { title: '状态', render: (_, row) => <Tag>{suggestionStates[row.status] || row.status}</Tag> },
              {
                title: '操作',
                valueType: 'option',
                render: (_, row) => (
                  <AntButton
                    type="link"
                    loading={reviewLoading === row.name}
                    onClick={() => openSuggestion(row.name)}
                  >
                    查看建议
                  </AntButton>
                ),
              },
            ]}
          />
        )}
      </Drawer>
      <Drawer
        title="智能排程调整建议"
        size={1100}
        open={!!review}
        onClose={() => setReview(undefined)}
        extra={review && <Tag>{suggestionStates[review.status] || review.status}</Tag>}
        footer={
          review?.status === 'Ready' && (
            <Space>
              <AntButton danger disabled={c.writing || !!c.pending} onClick={() => setDecision('reject')}>
                驳回建议
              </AntButton>
              <AntButton
                type="primary"
                disabled={c.writing || !!c.pending}
                onClick={() => setDecision('confirm')}
              >
                确认并保存预约
              </AntButton>
            </Space>
          )
        }
      >
        {review && (
          <Flex vertical gap="middle">
            <Alert
              type={review.status === 'Ready' ? 'warning' : 'info'}
              showIcon
              title={review.message || `建议编号 ${review.name}`}
              description={
                review.run?.close_reason ||
                (review.status === 'Ready'
                  ? '确认后仅保存建议中的预约，暂缓医嘱继续留在待排列表。'
                  : review.tasks?.length
                    ? `已保存任务 ${review.tasks.join('、')}`
                    : '已保留处理结果。')
              }
            />
            <ProTable<Row>
              headerTitle="建议预约"
              columns={suggestionColumns}
              dataSource={review.suggestion.assignments}
              rowKey="job"
              search={false}
              options={false}
              scroll={{ x: 'max-content' }}
            />
            <ProTable<Row>
              headerTitle="暂缓医嘱"
              dataSource={review.suggestion.deferred}
              rowKey="rehab_order"
              columns={[
                { title: '医嘱', dataIndex: 'rehab_order' },
                { title: '优先级', dataIndex: 'priority' },
                { title: '状态', render: (_, row) => <Tag>{deferredStates[row.status] || row.status}</Tag> },
              ]}
              search={false}
              options={false}
            />
            {!!review.diagnostics?.length && (
              <ProTable<Row>
                headerTitle="排程冲突"
                columns={conflictColumns}
                dataSource={review.diagnostics}
                rowKey={conflictKey}
                search={false}
                options={false}
                scroll={{ x: 'max-content' }}
              />
            )}
          </Flex>
        )}
      </Drawer>
      {decision && review && (
        <ModalForm<{ reason?: string; acknowledged?: boolean }>
          open
          title={decision === 'confirm' ? '确认调整建议' : '驳回调整建议'}
          modalProps={{ onCancel: () => setDecision(undefined) }}
          submitter={{ searchConfig: { submitText: decision === 'confirm' ? '确认保存' : '确认驳回' } }}
          onFinish={async (values) => {
            try {
              const result = await c.perform(`schedule_suggestion_${decision}`, {
                name: review.name,
                expected_modified: review.modified,
                reason: values.reason,
                risk_acknowledged: values.acknowledged ? 1 : 0,
              });
              setReview(result);
              setDecision(undefined);
              suggestionsTable.current?.reload();
              list.reload();
              waiting.reload();
              return true;
            } catch {
              return false;
            }
          }}
        >
          {decision === 'confirm' && (
            <Form.Item
              name="acknowledged"
              valuePropName="checked"
              rules={[
                {
                  validator: (_, value) =>
                    value ? Promise.resolve() : Promise.reject(new Error('请核对建议预约和暂缓医嘱')),
                },
              ]}
            >
              <Checkbox>已核对建议预约和暂缓医嘱</Checkbox>
            </Form.Item>
          )}
          <ProFormTextArea
            name="reason"
            label="处理原因"
            rules={decision === 'reject' ? required : []}
            fieldProps={{ maxLength: 2000 }}
          />
        </ModalForm>
      )}
    </div>
  );
}

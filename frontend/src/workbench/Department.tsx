import { Alert, App, Button, Empty, Input, Progress, Select, Space, Tabs, Tag } from 'antd';
import { useEffect, useRef, useState } from 'react';
import type { Row } from '../services/types';
import {
  Cards,
  clock,
  Facts,
  Frame,
  Grid,
  Load,
  opt,
  Panel,
  patient,
  State,
  searchMatch,
  shortDate,
  useNav,
  useRead,
  useWrite,
  V,
  val,
  visit,
  WriteFeedback,
} from './shared';

const MENU = '科室工作台';
const views: Record<string, [string, string]> = {
  overview: ['01-02-01', '科室当日运行概览'],
  patients: ['01-02-02', '在治患者分布明细'],
  tasks: ['01-02-03', '当日评估与治疗明细'],
  resources: ['01-02-04', '资源负荷与异常下钻'],
  staff: ['01-02-05', '人员工作量排行'],
  basis: ['01-02-05', '工作量归属与统计口径'],
  trend: ['01-02-06', '七日业务趋势与口径'],
};
const ratio = (a: number, b: number) => (a == null || !b ? 0 : Math.min(100, Math.round((a / b) * 100)));
const dateOnly = (s: string) => s.slice(5, 10);

function Trend({ data, field, title }: { data: Row[]; field: 'treatment' | 'assessment'; title: string }) {
  const valid = data.filter((r) => r[field] !== null);
  const max = Math.max(1, ...valid.map((r) => Number(r[field])));
  const point = (i: number) => ({ x: 60 + i * 85, y: 145 - 115 * (Number(data[i]?.[field]) / max) });
  return (
    <Panel title={title} extra={<small>次 / 项</small>}>
      {!valid.length ? (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="该指标来源不可用" />
      ) : (
        <>
          <svg
            className="v15-chart"
            viewBox="0 0 620 183"
            role="img"
            aria-label={
              title +
              '；' +
              valid.map((r) => r.date + ' ' + r[field] + (r.partial ? ' 当日未结束' : '')).join('，')
            }
          >
            {[30, 68, 107, 145].map((y) => (
              <line key={y} x1="45" x2="590" y1={y} y2={y} stroke="#e7edf4" />
            ))}
            {data.map((r, i) =>
              r[field] === null ? null : (
                <g key={r.date}>
                  {i > 0 && data[i - 1]?.[field] !== null && (
                    <line
                      x1={point(i - 1).x}
                      y1={point(i - 1).y}
                      x2={point(i).x}
                      y2={point(i).y}
                      stroke="#377ac1"
                      strokeWidth="2"
                      strokeDasharray={r.partial ? '5 4' : undefined}
                    />
                  )}
                  <circle
                    cx={point(i).x}
                    cy={point(i).y}
                    r="4"
                    fill={r.partial ? 'white' : '#d5eaff'}
                    stroke="#1668dc"
                  />
                  <text x={point(i).x} y={point(i).y - 8} textAnchor="middle" fill="#38516b" fontSize="11">
                    {r[field]}
                  </text>
                </g>
              ),
            )}
            {data.map((r, i) => (
              <text key={r.date} x={point(i).x} y="168" textAnchor="middle" fill="#526575" fontSize="11">
                {dateOnly(r.date)}
                {r.partial ? '*' : ''}
              </text>
            ))}
          </svg>
          <small>* 当日数据仅截至当前统计时点，不与完整历史日计算同比。</small>
        </>
      )}
    </Panel>
  );
}

function ResourceTimeline({ rows, open }: { rows: Row[]; open: (r: Row) => void }) {
  if (!rows.length) return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无排程" />;
  const minutes = (value: string) => Number(value.slice(11, 13)) * 60 + Number(value.slice(14, 16));
  const start = Math.min(8, Math.floor(Math.min(...rows.map((r) => minutes(r.at))) / 60));
  const end = Math.max(13, Math.min(24, Math.ceil(Math.max(...rows.map((r) => minutes(r.due))) / 60)));
  const hours = Array.from({ length: Math.max(end - start + 1, 2) }, (_, i) => start + i);
  const span = Math.max(60, (end - start) * 60);
  const staff = Array.from(new Map(rows.map((r) => [r.actor || '', r.actor_name || '待分配'])).entries());
  return (
    <div className="v15-resource-scroll">
      <div className="v15-resource-timeline" style={{ minWidth: Math.max(hours.length * 90, 650) }}>
        <div className="v15-resource-row">
          <span>责任人</span>
          <div className="v15-resource-hours">
            {hours.map((h) => (
              <span key={h} style={{ left: (((h - start) * 60) / span) * 100 + '%' }}>
                {String(h).padStart(2, '0')}:00
              </span>
            ))}
          </div>
        </div>
        {staff.map(([actor, label]) => (
          <div key={actor} className="v15-resource-row">
            <strong>{label}</strong>
            <div
              className="v15-resource-lane"
              style={{ backgroundSize: 100 / (hours.length - 1) + '% 100%' }}
            >
              {rows
                .filter((r) => (r.actor || '') === actor)
                .map((r) => {
                  const left = ((minutes(r.at) - start * 60) / span) * 100;
                  const width = ((minutes(r.due) - minutes(r.at)) / span) * 100;
                  return (
                    <button
                      key={r.name}
                      className={r.issue ? 'is-impact' : ''}
                      style={{ left: left + '%', width: Math.max(width, 4) + '%' }}
                      title={
                        clock(r.at) +
                        '–' +
                        clock(r.due) +
                        ' ' +
                        r.label +
                        ' ' +
                        r.location +
                        (r.issue ? ' 待改约' : '')
                      }
                      onClick={() => open(r)}
                    >
                      <b>{r.label}</b>
                      <small>
                        {clock(r.at)}–{clock(r.due)} {r.issue ? '待改约' : ''}
                      </small>
                    </button>
                  );
                })}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function Department({ user, options }: { user: string; options: Row }) {
  const nav = useNav('02');
  const { message } = App.useApp();
  const now = options.now.slice(0, 10);
  const company = nav.q.get('company') || (options.companies?.length === 1 ? options.companies[0] : '') || '';
  const dept =
    nav.q.get('department') || (options.departments?.length === 1 ? options.departments[0] : '') || '';
  const day = nav.q.get('day') || now;
  const at = nav.q.get('cutoff') || '';
  const snapshot = nav.q.get('snapshot') || '';
  const canQuery = !!(company && dept);
  const force = useRef(false);
  const data = useRead(
    () => {
      const fresh = force.current;
      force.current = false;
      return V('department', {
        company,
        department: dept,
        day,
        cutoff: fresh ? '' : at,
        snapshot: fresh ? '' : snapshot,
      });
    },
    [company, dept, day],
    canQuery,
  );
  const s = data.data;
  const t = s?.totals || {};
  const [report, setReport] = useState<Row>();
  const view = views[nav.q.get('view') || ''] ? nav.q.get('view')! : 'overview';
  const [id, title] = views[view]!;
  const search = nav.q.get('search') || '';
  const [keyword, setKeyword] = useState(search);
  const item = nav.q.get('item') || '';
  const person = nav.q.get('person') || '';
  const tab = nav.q.get('tab') || 'all';
  useEffect(() => setKeyword(search), [search]);
  useEffect(() => {
    if (s?.cutoff && (s.cutoff !== at || s.snapshot !== snapshot))
      nav.set({ cutoff: s.cutoff, snapshot: s.snapshot }, true);
  }, [s?.cutoff]);
  useEffect(() => setReport(undefined), [company, dept, day, s?.cutoff]);
  const refresh = () => {
    // A new read is explicitly anchored to the current server clock.
    force.current = true;
    nav.set({ cutoff: '', snapshot: '' }, true);
    data.reload();
  };
  const writer = useWrite(user, refresh);
  const done = (r: Row) => {
    setReport(r);
    message.success('报表已生成，请下载。');
  };
  const move = (v: string, extra: Row = {}) => nav.set({ view: v, tab: '', item: '', ...extra });
  const back = <Button onClick={() => move('overview', { person: '', search: '' })}>返回概览</Button>;
  const rows: Row[] = [...(s?.assessments || []), ...(s?.treatments || [])];
  const persons = Array.from(
    new Map(
      rows.filter((r) => r.actor).map((r) => [r.actor, { value: r.actor, label: r.actor_name }]),
    ).values(),
  );
  const taskRows = rows.filter(
    (r) =>
      searchMatch(r, search) &&
      (!person || r.actor === person) &&
      (tab === 'all' ||
        (tab === 'overdue'
          ? r.overdue
          : tab === 'open'
            ? !['Completed', 'Cancelled'].includes(r.status)
            : r.kind === tab)),
  );
  const patientRows: Row[] = (s?.patients || []).filter(
    (r: Row) => searchMatch(r, search) && (tab === 'all' || r.care === tab),
  );
  const optionsRows: Row[] =
    view === 'patients'
      ? patientRows
      : view === 'resources'
        ? s?.issues || []
        : view === 'staff' || view === 'basis'
          ? s?.workload || []
          : taskRows;
  const selected = optionsRows.find((r) => r.name === item) || optionsRows[0];
  const rowSelect = (r: Row) => nav.set({ item: r.name }, true);
  const detail = !!s?.can_detail;
  const pathData = {
    company,
    department: dept,
    start: day,
    end: day,
    cutoff: s?.cutoff,
    snapshot: s?.snapshot,
  };
  const openSchedule = (r: Row) =>
    nav.go('/04/01', {
      ...pathData,
      p: r.patient,
      enc: r.encounter,
      ep: r.episode,
      record: r.name,
      date: day,
    });
  const openOrder = (r: Row) =>
    nav.go('/10/02', {
      ...pathData,
      device: r.issue?.device,
      record: r.issue?.work_order,
      view: 'maintenance',
    });
  const openTask = (r: Row) => (r.issue ? openSchedule(r) : nav.target(r));
  const top = (
    <div className="v15-toolbar">
      {['tasks', 'patients'].includes(view) && (
        <Input.Search
          allowClear
          aria-label="筛选明细"
          placeholder="患者姓名 / 患者号 / 业务编号"
          value={keyword}
          onChange={(e) => setKeyword(e.target.value)}
          onSearch={(v) => nav.set({ search: v, item: '' })}
        />
      )}
      <Select
        aria-label="院区"
        value={company || undefined}
        options={opt(options.companies)}
        placeholder="请选择院区"
        onChange={(v) => nav.set({ company: v, cutoff: '', snapshot: '', item: '', person: '' })}
      />
      <Select
        aria-label="科室"
        value={dept || undefined}
        options={opt(options.departments)}
        placeholder="请选择科室"
        onChange={(v) => nav.set({ department: v, cutoff: '', snapshot: '', item: '', person: '' })}
      />
      <Input
        aria-label="统计日期"
        type="date"
        max={now}
        value={day}
        onChange={(e) =>
          e.target.value && nav.set({ day: e.target.value, cutoff: '', snapshot: '', item: '', person: '' })
        }
      />
      {view === 'tasks' && (
        <Select
          allowClear
          aria-label="责任人"
          value={person || undefined}
          placeholder="全部责任人"
          options={persons}
          onChange={(v) => nav.set({ person: v, item: '' })}
        />
      )}
      <Button onClick={refresh}>刷新</Button>
      {s?.cutoff && (
        <small>
          数据截至 {shortDate(s.cutoff)}　刷新于 {s.refreshed.slice(11, 19)}　{options.timezone}
        </small>
      )}
    </div>
  );
  const tabs = (items: [string, string][]) => (
    <Tabs
      activeKey={tab}
      onChange={(v) => nav.set({ tab: v, item: '' })}
      items={items.map(([key, label]) => ({ key, label }))}
    />
  );
  return (
    <Frame
      id={id}
      menu={MENU}
      title={title}
      at={s?.cutoff || day}
      scope={[company, dept].filter(Boolean).join(' / ')}
      actions={
        view === 'overview' ? (
          <>
            <Button type="primary" disabled={!detail} onClick={() => move('patients')}>
              在治患者明细
            </Button>
            <Button disabled={!detail} onClick={() => move('tasks')}>
              当日任务明细
            </Button>
            <Button disabled={!detail} onClick={() => move('resources')}>
              资源负荷
            </Button>
            <Button disabled={!detail} onClick={() => move('staff')}>
              人员工作量
            </Button>
            <Button disabled={!s} onClick={() => move('trend')}>
              业务趋势
            </Button>
          </>
        ) : view === 'patients' ? (
          <>
            <Button
              type="primary"
              disabled={!selected}
              onClick={() => selected && nav.target(selected, '/02/02')}
            >
              打开档案
            </Button>
            {back}
          </>
        ) : view === 'tasks' ? (
          <>
            <Button
              type="primary"
              disabled={selected?.kind !== 'assessment'}
              onClick={() => selected && openTask(selected)}
            >
              进入评估
            </Button>
            <Button
              disabled={selected?.kind !== 'treatment' || !!selected?.issue}
              onClick={() => selected && openTask(selected)}
            >
              进入治疗
            </Button>
            {selected?.issue && <Button onClick={() => openSchedule(selected)}>处理排程</Button>}
            {back}
          </>
        ) : view === 'resources' ? (
          <>
            <Button type="primary" disabled={!selected} onClick={() => selected && openSchedule(selected)}>
              处理受影响排程
            </Button>
            <Button disabled={!selected?.issue?.work_order} onClick={() => selected && openOrder(selected)}>
              查看设备工单
            </Button>
            {back}
          </>
        ) : ['staff', 'basis'].includes(view) ? (
          <>
            <Button
              type="primary"
              disabled={!selected}
              onClick={() => selected && move('tasks', { person: selected.name })}
            >
              查看人员任务
            </Button>
            <Button
              disabled={!selected}
              onClick={() =>
                selected && nav.go('/09/02', { ...pathData, person: selected.name, view: 'personal' })
              }
            >
              绩效核对
            </Button>
            {back}
          </>
        ) : (
          <>
            <Button
              type="primary"
              onClick={() => nav.go('/09/01', { ...pathData, start: s?.trend?.[0]?.date || day })}
            >
              历史运营
            </Button>
            {back}
          </>
        )
      }
    >
      {top}
      <WriteFeedback writer={writer} recover={done} />
      {!canQuery ? (
        <Panel>
          <Empty description="请先选择授权院区和科室" />
        </Panel>
      ) : (
        <Load {...data} retry={refresh}>
          {s && (
            <>
              {!!Object.keys(s.unavailable).length && (
                <Alert
                  type="warning"
                  showIcon
                  title="部分数据暂不可用"
                  description={Object.entries(s.unavailable)
                    .map(([k, v]) => k + '：' + String(v))
                    .join('；')}
                />
              )}
              {!detail && (
                <Alert type="info" showIcon title="当前岗位仅可查看汇总，患者、人员与原任务明细不开放。" />
              )}
              {view === 'overview' && (
                <>
                  <Cards
                    items={[
                      {
                        title: '当前在治患者',
                        value: t.patients,
                        note: `住院 ${val(t.inpatient)} · 门诊 ${val(t.outpatient)}`,
                        onClick: detail ? () => move('patients') : undefined,
                      },
                      {
                        title: '当日评估',
                        value: t.assessments,
                        note: `计划内已完成 ${val(t.assessment_due_finished)}`,
                        onClick: detail ? () => move('tasks', { tab: 'assessment' }) : undefined,
                      },
                      {
                        title: '当日治疗',
                        value: t.treatments,
                        note: `有效结束执行 ${val(t.treatment_finished)}`,
                        onClick: detail ? () => move('tasks', { tab: 'treatment' }) : undefined,
                      },
                      {
                        title: '停机影响',
                        value: t.impacted,
                        note: '未开始、待改约',
                        onClick: detail ? () => move('resources') : undefined,
                      },
                    ]}
                  />
                  <div className="v15-split">
                    <Panel title="当日需关注">
                      <Grid
                        rows={[
                          {
                            name: 'unfinished',
                            label: '未完成评估',
                            count:
                              t.assessments == null || t.assessment_due_finished == null
                                ? null
                                : Math.max(0, t.assessments - t.assessment_due_finished),
                            view: 'tasks',
                            tab: 'assessment',
                          },
                          {
                            name: 'overdue',
                            label: '逾期评估',
                            count: t.overdue,
                            view: 'tasks',
                            tab: 'overdue',
                          },
                          { name: 'devices', label: '设备停机影响', count: t.impacted, view: 'resources' },
                          { name: 'handoff', label: '已接收交接', count: t.handoff, view: 'staff' },
                        ]}
                        columns={[
                          ['事项', 'label'],
                          ['数量', 'count'],
                          [
                            '操作',
                            'open',
                            (r) => (
                              <Button
                                type="link"
                                disabled={!detail}
                                onClick={() => move(r.view, { tab: r.tab })}
                              >
                                查看明细
                              </Button>
                            ),
                          ],
                        ]}
                      />
                      <small>逾期评估包含在未完成事项中；不同异常不直接相加。</small>
                    </Panel>
                    <div className="v15-stack">
                      <Trend title="近 7 日治疗完成次数" data={s.trend} field="treatment" />
                      <Panel title="运行与完成度">
                        <div>
                          评估完成　{val(t.assessment_due_finished)} / {val(t.assessments)}
                        </div>
                        <Progress
                          percent={ratio(t.assessment_due_finished, t.assessments)}
                          showInfo={t.assessments != null && t.assessment_due_finished != null}
                        />
                        <div>
                          预约内有效执行　{val(t.treatment_slots_finished)} / {val(t.treatments)}
                        </div>
                        <Progress
                          percent={ratio(t.treatment_slots_finished, t.treatments)}
                          showInfo={t.treatments != null && t.treatment_slots_finished != null}
                        />
                      </Panel>
                    </div>
                  </div>
                </>
              )}
              {detail && view === 'patients' && (
                <>
                  <Panel>
                    <div className="v15-distribution">
                      <div
                        className="v15-donut"
                        style={{
                          background: `conic-gradient(#1668dc 0 ${ratio(t.inpatient, t.patients)}%, #71bdd4 0)`,
                        }}
                      >
                        <span>{val(t.patients)}</span>
                      </div>
                      <div>
                        <b>当前在治患者构成</b>
                        <div>
                          住院 {val(t.inpatient)} 人　门诊 {val(t.outpatient)} 人
                        </div>
                      </div>
                      <div>
                        按患者唯一标识去重
                        <br />
                        已出院历史患者不计入
                      </div>
                    </div>
                  </Panel>
                  {tabs([
                    ['all', '全部患者'],
                    ['Inpatient', '住院'],
                    ['Outpatient', '门诊'],
                  ])}
                  <Panel title="在治患者明细">
                    <Grid
                      rows={patientRows}
                      chosen={selected?.name}
                      choose={rowSelect}
                      columns={[
                        ['患者 / 患者号', 'patient', patient],
                        ['就诊 / 疗程', 'encounter', visit],
                        ['位置', 'location'],
                        ['责任人', 'actor_name'],
                        ['今日安排', 'label'],
                        [
                          '操作',
                          'open',
                          (r) => (
                            <Button type="link" onClick={() => nav.target(r, '/02/02')}>
                              打开档案
                            </Button>
                          ),
                        ],
                      ]}
                    />
                  </Panel>
                </>
              )}
              {detail && view === 'tasks' && (
                <>
                  {tabs([
                    ['all', '全部任务'],
                    ['assessment', '评估'],
                    ['treatment', '治疗'],
                    ['open', '未完成'],
                    ['overdue', '逾期评估'],
                  ])}
                  <Cards
                    items={[
                      { title: '评估完成', value: t.assessment_finished },
                      { title: '有效治疗执行', value: t.treatment_finished },
                      { title: '统计时点', value: clock(s.cutoff) },
                    ]}
                  />
                  <Panel title="当日评估与治疗任务">
                    <Grid
                      rows={taskRows}
                      chosen={selected?.name}
                      choose={rowSelect}
                      columns={[
                        ['安排', 'at', (r) => (r.at.length > 10 ? clock(r.at) : r.at)],
                        ['原业务编号', 'name'],
                        ['患者', 'patient', patient],
                        ['项目', 'label'],
                        ['责任人', 'actor_name'],
                        [
                          '状态',
                          'status',
                          (r) =>
                            r.issue ? (
                              <Tag color="gold">待改约</Tag>
                            ) : (
                              <State value={r.status} overdue={r.overdue} />
                            ),
                        ],
                        [
                          '操作',
                          'open',
                          (r) => (
                            <Button type="link" onClick={() => openTask(r)}>
                              {r.issue ? '处理排程' : r.kind === 'assessment' ? '进入评估' : '进入治疗'}
                            </Button>
                          ),
                        ],
                      ]}
                    />
                  </Panel>
                </>
              )}
              {detail && view === 'resources' && (
                <>
                  <Alert
                    type={s.issues?.length ? 'warning' : 'info'}
                    showIcon
                    title={
                      s.issues?.length
                        ? '设备停机后不新增预约，未开始任务须核验替代人员、设备和场地。'
                        : '当前时间范围暂无已识别的停机预约。'
                    }
                  />
                  <Panel
                    title="人员与资源排程"
                    extra={
                      <Space>
                        <Tag color="blue">已安排</Tag>
                        <Tag color="gold">待改约</Tag>
                      </Space>
                    }
                  >
                    <ResourceTimeline rows={s.treatments || []} open={openSchedule} />
                  </Panel>
                  <div className="v15-split">
                    <Panel title="停机影响预约">
                      <Grid
                        rows={s.issues}
                        chosen={selected?.name}
                        choose={rowSelect}
                        columns={[
                          ['时间段', 'at', (r) => clock(r.at) + '–' + clock(r.due)],
                          ['原任务', 'name'],
                          ['患者', 'patient', patient],
                          ['责任人', 'actor_name'],
                          [
                            '处理',
                            'open',
                            (r) => (
                              <Button type="link" onClick={() => openSchedule(r)}>
                                处理排程
                              </Button>
                            ),
                          ],
                        ]}
                      />
                    </Panel>
                    <Panel title="停机与影响范围">
                      {selected && (
                        <Facts
                          values={[
                            ['停机设备', selected.issue.label],
                            ['关联工单', selected.issue.work_order || '无可定位工单'],
                            ['停用记录', selected.issue.hold],
                            ['所选预约', selected.name],
                            ['停机影响', t.impacted + ' 项未开始预约'],
                          ]}
                        />
                      )}
                    </Panel>
                  </div>
                </>
              )}
              {detail && view === 'staff' && (
                <>
                  <div className="v15-split">
                    <Panel title="已完成治疗次数">
                      <div className="v15-bars">
                        {(s.workload || []).slice(0, 10).map((r: Row) => (
                          <button key={r.name} onClick={() => rowSelect(r)}>
                            <span>{r.treatment}</span>
                            <i
                              style={{
                                height:
                                  Math.max(
                                    3,
                                    (100 * r.treatment) / Math.max(s.workload[0]?.treatment || 0, 1),
                                  ) + 'px',
                              }}
                            />
                            <small>{r.label}</small>
                          </button>
                        ))}
                      </div>
                      {!s.workload?.length && (
                        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无工作量" />
                      )}
                    </Panel>
                    <Panel
                      title="统计范围与所选对象"
                      extra={
                        <Button type="link" onClick={() => move('basis', { item: selected?.name })}>
                          统计口径
                        </Button>
                      }
                    >
                      <Facts
                        values={[
                          ['所选人员', selected?.label],
                          ['完成治疗', selected?.treatment],
                          ['完成评估', selected?.assessment],
                          ['已接收交接', selected?.handoff],
                          ['统计截止', shortDate(s.cutoff)],
                        ]}
                      />
                    </Panel>
                  </div>
                  <Panel title="人员当日工作量">
                    <Grid
                      rows={s.workload}
                      chosen={selected?.name}
                      choose={rowSelect}
                      columns={[
                        ['人员', 'label'],
                        ['已完成治疗', 'treatment'],
                        ['已完成评估', 'assessment'],
                        ['已接收交接', 'handoff'],
                        ['统计时点', 'at', () => clock(s.cutoff)],
                        [
                          '操作',
                          'open',
                          (r) => (
                            <Button type="link" onClick={() => move('tasks', { person: r.name })}>
                              查看任务
                            </Button>
                          ),
                        ],
                      ]}
                    />
                  </Panel>
                </>
              )}
              {detail && view === 'basis' && (
                <>
                  <Alert
                    type="info"
                    showIcon
                    title="本页用于科室调度，交接独立统计；绩效金额由授权岗位另行核对。"
                  />
                  <div className="v15-split">
                    <Panel title="统计口径核对">
                      <Grid
                        rows={[
                          {
                            name: 'a',
                            label: '治疗次数',
                            basis: '按唯一有效结束流水',
                            exclude: '取消、未开始及重复记录',
                            source: '原治疗执行',
                          },
                          {
                            name: 'b',
                            label: '评估数量',
                            basis: '按原评估提交',
                            exclude: '草稿或撤销',
                            source: '康复评估',
                          },
                          {
                            name: 'c',
                            label: '交接',
                            basis: '按接收确认单独计数',
                            exclude: '未接收、不计治疗次数',
                            source: '原交接',
                          },
                        ]}
                        columns={[
                          ['项目', 'label'],
                          ['统计口径', 'basis'],
                          ['排除或说明', 'exclude'],
                          ['来源', 'source'],
                        ]}
                      />
                    </Panel>
                    <Panel title="本次范围与核对">
                      <Facts
                        values={[
                          ['当前人员', selected?.label],
                          ['截止时点', shortDate(s.cutoff)],
                          ['治疗', selected?.treatment],
                          ['评估', selected?.assessment],
                          ['交接', selected?.handoff],
                        ]}
                      />
                    </Panel>
                  </div>
                </>
              )}
              {view === 'trend' && (
                <>
                  <div className="v15-split v15-equal">
                    <Trend data={s.trend} field="treatment" title="近 7 日治疗完成次数" />
                    <Trend data={s.trend} field="assessment" title="近 7 日评估完成数量" />
                  </div>
                  <Panel title="七日统计口径">
                    <Facts
                      values={[
                        ['时间范围', s.trend[0].date + ' 至 ' + s.day],
                        ['统计截止', shortDate(s.cutoff)],
                        ['当日状态', s.partial ? '未结束，虚线与 * 标注' : '完整日'],
                        ['治疗完成', '有效结束流水去重，费用冲正不改写临床事实'],
                        ['评估完成', '原评估业务提交'],
                        ['历史对比', '未完结当日不与完整历史日直接比较'],
                      ]}
                    />
                  </Panel>
                </>
              )}
              {s.can_export && (
                <Space wrap>
                  <Button
                    loading={writer.busy}
                    disabled={!!writer.pending}
                    onClick={() =>
                      writer.perform(
                        'report',
                        { company, department: dept, day, cutoff: s.cutoff, snapshot: s.snapshot },
                        done,
                      )
                    }
                  >
                    生成汇总报表
                  </Button>
                  {report && (
                    <Button
                      href={
                        '/api/method/rehab.workbench_v15_api.download?name=' + encodeURIComponent(report.name)
                      }
                    >
                      下载已生成报表
                    </Button>
                  )}
                </Space>
              )}
            </>
          )}
        </Load>
      )}
    </Frame>
  );
}

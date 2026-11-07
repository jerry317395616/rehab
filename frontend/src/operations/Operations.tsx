import { Alert, Button, Card, Empty, Progress, Select, Space, Tabs, Typography } from 'antd';
import { useEffect, useState } from 'react';
import {
  Cards,
  choice,
  confirmed,
  eventColumns,
  Facts,
  field,
  Footer,
  Grid,
  Head,
  Loading,
  loadCompleteQueue,
  RecordList,
  reviewFields,
  SheetForm,
  stateColumn,
  Status,
  useRemote,
  V13,
} from './shared';
import type { Context, Row, Sheet } from './shared';

const span = (ctx: Context) => ({ start: ctx.start, end: ctx.end });
const spanFields = [field('start', '开始日期', 'date'), field('end', '结束日期', 'date')];
const reason = field('reason', '办理依据', 'note');
const reviewer = field('reviewer', '指定独立审核人');
const toRows = (values: Record<string, number> = {}) =>
  Object.entries(values).map(([name, count]) => ({ name, count }));
const executions = [
  ['原执行', 'name'],
  ['原任务', 'task'],
  ['患者', 'patient'],
  ['就诊', 'encounter'],
  ['疗程', 'episode'],
  ['项目', 'project'],
  ['实际执行人', 'actor'],
  ['完成时间', 'end'],
] as [string, string][];
const equipmentColumns: [string, string][] = [
  ['设备', 'name'],
  ['实际使用（次）', 'completed'],
  ['实际使用（分钟）', 'actual_minutes'],
  ['计划服务（分钟）', 'service_minutes'],
  ['停机（分钟）', 'down_minutes'],
  ['可用（分钟）', 'available_minutes'],
  ['利用率', 'utilization'],
  ['容量依据', 'capacity_source'],
];

function Breakdown({ title, values }: { title: string; values?: Record<string, number> }) {
  const rows = Object.entries(values || {});
  const max = Math.max(1, ...rows.map(([, value]) => value));
  return (
    <Card title={title} size="small">
      {rows.length ? (
        rows.map(([label, value]) => (
          <div className="v13-bar" key={label}>
            <span>{label}</span>
            <Progress percent={(100 * value) / max} format={() => `${value} 次`} strokeColor="#2979c9" />
          </div>
        ))
      ) : (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="本时段暂无统计明细" />
      )}
    </Card>
  );
}

function Trend({ values = {} }: { values?: Record<string, number> }) {
  const days = Object.entries(values);
  const max = Math.max(1, ...days.map(([, count]) => count));
  const points = days.map(([date, count], index) => ({
    date,
    count,
    x: 44 + (index * 520) / Math.max(1, days.length - 1),
    y: 132 - (100 * count) / max,
  }));
  return (
    <Card title="近 7 日完成治疗" size="small">
      <svg className="v13-trend" viewBox="0 0 610 170" role="img" aria-label="近七日有效治疗次数">
        <path d="M36 28V132H580 M36 80H580" fill="none" stroke="#e2eaf4" />
        <polyline
          points={points.map((p) => `${p.x},${p.y}`).join(' ')}
          stroke="#2878c6"
          fill="none"
          strokeWidth="2"
        />
        {points.map((p) => (
          <g key={p.date}>
            <title>
              {p.date} · {p.count} 次
            </title>
            <circle cx={p.x} cy={p.y} r="3" fill="#2878c6" />
            <text x={p.x} y={p.y - 8} textAnchor="middle" fill="#34536d" fontSize="11">
              {p.count}
            </text>
            <text x={p.x} y="151" textAnchor="middle" fill="#5a7184" fontSize="11">
              {p.date.slice(5)}
            </text>
          </g>
        ))}
      </svg>
    </Card>
  );
}

export function Analytics({ ctx }: { ctx: Context }) {
  const [view, setView] = useState('real');
  const [selected, select] = useState<Row>();
  const [active, setActive] = useState<Row>();
  const [sheet, setSheet] = useState<Sheet>();
  const [screen, setScreen] = useState(0);
  const overview = useRemote(
    () => V13('preview', { ...ctx.scope, action: 'overview', data: span(ctx) }, true),
    [ctx.company, ctx.department, ctx.start, ctx.end, ctx.refresh],
  );
  const records = useRemote(
    () => loadCompleteQueue({ ...ctx.scope, search: ctx.search }),
    [ctx.company, ctx.department, ctx.search, ctx.refresh],
  );
  const details = useRemote(
    () =>
      overview.data?.source_digest && view === 'drill'
        ? V13<Row[]>(
            'preview',
            {
              ...ctx.scope,
              action: 'drill',
              data: { ...span(ctx), source_digest: overview.data.source_digest },
            },
            true,
          )
        : Promise.resolve([]),
    [view, overview.data?.source_digest, ctx.refresh],
  );
  const efficiency = useRemote(
    () =>
      view === 'device'
        ? V13('preview', { ...ctx.scope, action: 'efficiency', data: span(ctx) }, true)
        : Promise.resolve(undefined),
    [view, ctx.company, ctx.department, ctx.start, ctx.end, ctx.refresh],
  );
  const frozen = useRemote(
    () => (active ? V13('detail', { section: ctx.section, name: active.name }) : Promise.resolve(undefined)),
    [active?.name, ctx.refresh],
  );
  const metrics =
    view === 'snapshot' || view === 'finance' ? frozen.data?.content?.metrics : overview.data?.metrics;
  const snapshot = frozen.data?.content;
  const finance = snapshot?.finance;
  const currentFinance = overview.data?.finance;
  const currency =
    currentFinance?.available && currentFinance.totals?.length === 1 ? currentFinance.totals[0] : undefined;
  const pane = (name: string, item?: Row) => {
    setView(name);
    select(undefined);
    if (item) setActive(item);
  };
  const interval = Math.max(10, Number(snapshot?.seconds) || 30);
  useEffect(() => {
    if (view !== 'screen') return;
    const timer = window.setInterval(() => setScreen((x) => (x + 1) % 3), interval * 1000);
    return () => clearInterval(timer);
  }, [view, interval]);
  const titles: Record<string, string> = {
    real: '科室实时运营总览',
    drill: '患者与治疗指标明细',
    device: '设备运行与使用效益',
    snapshot: '昨日经营日结快照',
    finance: '收入与冲正明细钻取',
    definitions: '运营指标定义与计算依据',
    screen: '科室主任大屏与轮播配置',
  };
  const createSnapshot = (prior?: Row) => {
    const yesterday = new Date(ctx.now.slice(0, 10) + 'T00:00:00Z');
    yesterday.setUTCDate(yesterday.getUTCDate() - 1);
    const day = yesterday.toISOString().slice(0, 10);
    setSheet({
      title: prior ? '日结快照版本与补回执处理' : '生成经营日结快照',
      action: 'freeze',
      fields: [...spanFields, field('reconciliation', '已独立复核对账报告编号'), ...(prior ? [reason] : [])],
      initial: { start: prior?.content?.start || day, end: prior?.content?.end || day },
      map: (v) => ({ ...v, original: prior?.name }),
      done: (r) => pane('snapshot', r),
    });
  };
  return (
    <>
      <Head title={titles[view]} detail={`${ctx.start} 至 ${ctx.end}`} />
      {(view === 'real' || view === 'screen') && (
        <Loading busy={overview.busy} error={overview.error} retry={overview.reload}>
          {view === 'real' && overview.data?.metrics?.executions === 0 && (
            <Alert
              type="info"
              showIcon
              title="当前期间尚无已核对的实际治疗执行"
              description="预约和待签章医嘱不计入已完成工作量。可在治疗排程查看计划任务，或切换主任大屏查看已保存的运营视图。"
            />
          )}
          {view === 'screen' && (
            <Alert
              type="info"
              title={`主任轮播 · ${['实时运营', '治疗趋势', '设备使用'][screen]} · 每 ${interval} 秒`}
            />
          )}
          {view === 'real' || screen === 0 ? (
            <Cards
              items={[
                { label: '当前患者', value: metrics?.patients, unit: '人' },
                { label: '完成治疗', value: metrics?.executions, unit: '次' },
                { label: '已入账净额', value: currency?.net, unit: currency?.currency },
              ]}
            />
          ) : null}
          <div className="v13-two">
            {view === 'screen' && screen === 2 ? (
              <Breakdown title="设备实际使用次数" values={metrics?.devices} />
            ) : (
              <Trend values={overview.data?.trend} />
            )}
            <Breakdown title="完成治疗分布" values={metrics?.settings} />
          </div>
          <div className="v13-two">
            <Grid
              title="业务分布"
              rows={toRows(metrics?.settings)}
              columns={[
                ['业务类型', 'name'],
                ['有效执行（次）', 'count'],
              ]}
            />
            <Facts
              title="实时指标来源与授权范围"
              items={[
                ['业务截止', overview.data?.cutoff],
                ['刷新时间', overview.data?.refreshed_at],
                ['执行集合', overview.data?.source_count],
                ['指标范围', ctx.department || '当前授权科室'],
                ['实际就诊（人次）', metrics?.encounters],
                [
                  '收入来源',
                  currentFinance?.reason || (currency ? '原 HIS 回执' : '待核验或按多币种分别查看'),
                ],
              ]}
            />
          </div>
        </Loading>
      )}
      {view === 'drill' && (
        <Loading busy={details.busy} error={details.error} retry={details.reload}>
          <Cards
            items={[
              { label: '指标集合', value: overview.data?.source_count, unit: '次' },
              { label: '明细范围', value: details.data?.length, unit: '条' },
            ]}
          />
          <Grid
            title="构成原指标的授权明细"
            rows={details.data}
            columns={executions}
            selected={selected?.name}
            onSelect={select}
          />
        </Loading>
      )}
      {view === 'device' && (
        <Loading busy={efficiency.busy} error={efficiency.error} retry={efficiency.reload}>
          <Breakdown title="本期设备实际使用次数" values={overview.data?.metrics?.devices} />
          <Grid
            title="设备运行明细"
            rows={efficiency.data?.rows}
            columns={equipmentColumns}
            selected={selected?.name}
            onSelect={select}
          />
          <Typography.Text type="secondary">{efficiency.data?.basis}</Typography.Text>
        </Loading>
      )}
      {view === 'snapshot' && (
        <>
          <RecordList
            ctx={ctx}
            records={{ rows: records.data?.rows?.filter((r: Row) => r.kind === 'Snapshot') }}
            title="已封存日结及复核版本"
            selected={active?.name}
            onSelect={setActive}
          />
          <Loading busy={frozen.busy} error={frozen.error} retry={frozen.reload}>
            {snapshot && (
              <div className="v13-two">
                <Grid
                  title="快照收支构成"
                  rows={finance?.totals}
                  columns={[
                    ['币种', 'currency'],
                    ['确认入账', 'posted'],
                    ['确认冲正', 'reversed'],
                    ['净额', 'net'],
                  ]}
                />
                <Facts
                  title="快照版本与补回执"
                  items={[
                    ['原快照', snapshot.original],
                    ['统计截止', snapshot.cutoff],
                    ['口径', snapshot.definition],
                    ['复核依据', snapshot.reason],
                  ]}
                />
              </div>
            )}
          </Loading>
        </>
      )}
      {view === 'finance' && (
        <>
          <Grid
            title="原快照费用与冲正"
            rows={finance?.lines}
            columns={[
              ['费用流水', 'name'],
              ['类别', 'type'],
              ['原执行', 'execution'],
              ['金额', 'amount'],
              ['币种', 'currency'],
              ['HIS回执', 'receipt'],
            ]}
            selected={selected?.name}
            onSelect={select}
          />
          {!finance && <Alert title="请先选择原日结快照" type="info" />}
        </>
      )}
      {view === 'definitions' && (
        <div className="v13-two">
          <Grid
            title="指标单位与计算依据"
            rows={overview.data?.definitions}
            columns={[
              ['指标', 'metric'],
              ['单位', 'unit'],
              ['原始来源', 'source'],
              ['计算依据', 'rule'],
            ]}
          />
          <div>
            <RecordList
              ctx={ctx}
              records={{ rows: records.data?.rows?.filter((r: Row) => r.kind === 'MetricPolicy') }}
              title="指标口径发布与版本追溯"
              selected={active?.name}
              onSelect={setActive}
            />
            {frozen.data?.kind === 'MetricPolicy' && (
              <Grid title="口径操作留痕" rows={frozen.data?.events} columns={eventColumns} />
            )}
          </div>
        </div>
      )}
      {view === 'screen' && (
        <RecordList
          ctx={ctx}
          records={{ rows: records.data?.rows?.filter((r: Row) => r.kind === 'Screen') }}
          title="轮播配置"
          selected={active?.name}
          onSelect={setActive}
        />
      )}
      <Footer>
        {view === 'real' && (
          <>
            <Button type="primary" onClick={() => pane('drill')} disabled={!overview.data}>
              患者明细
            </Button>
            <Button onClick={() => pane('device')}>设备效益</Button>
            <Button onClick={() => pane('snapshot')}>切换日结快照</Button>
            <Button onClick={() => pane('screen')}>主任大屏</Button>
          </>
        )}
        {view === 'drill' && (
          <>
            <Button
              disabled={!selected}
              onClick={() =>
                ctx.navigate('/02/02', {
                  p: selected?.patient,
                  enc: selected?.encounter,
                  ep: selected?.episode,
                })
              }
            >
              查看患者档案
            </Button>
            <Button
              disabled={!selected}
              onClick={() =>
                ctx.navigate('/04/06', {
                  record: selected?.name,
                  p: selected?.patient,
                  enc: selected?.encounter,
                  ep: selected?.episode,
                })
              }
            >
              查看执行证据
            </Button>
          </>
        )}
        {view === 'device' && (
          <>
            <Button disabled={!selected} onClick={() => ctx.navigate('/10/01', { device: selected?.name })}>
              查看设备使用记录
            </Button>
            <Button disabled={!selected} onClick={() => ctx.navigate('/10/02', { device: selected?.name })}>
              查看停机记录
            </Button>
            <Button onClick={() => ctx.navigate('/09/03', { category: 'equipment' })}>设备利用率报表</Button>
          </>
        )}
        {view === 'snapshot' && (
          <>
            <Button type="primary" disabled={!finance} onClick={() => pane('finance')}>
              收入明细
            </Button>
            <Button onClick={() => pane('definitions')}>查看指标定义</Button>
            <Button disabled={!ctx.canWrite} onClick={() => createSnapshot()}>
              生成日结
            </Button>
            <Button disabled={!ctx.canWrite || !frozen.data} onClick={() => createSnapshot(frozen.data)}>
              核验后生成复核版
            </Button>
          </>
        )}
        {view === 'finance' && (
          <>
            <Button
              disabled={!selected}
              onClick={() =>
                ctx.navigate(selected?.type === 'Refund' ? '/08/02' : '/08/01', { record: selected?.name })
              }
            >
              查看原费用或冲正
            </Button>
            <Button onClick={() => pane('snapshot')}>返回日结快照</Button>
          </>
        )}
        {view === 'definitions' && (
          <>
            <Button onClick={() => ctx.navigate('/09/03')}>查看引用报表</Button>
            <Button
              disabled={!ctx.canWrite}
              onClick={() =>
                setSheet({
                  title: '提交指标口径审核',
                  action: 'metric_policy',
                  fields: [field('title', '口径版本名称'), reason, reviewer],
                })
              }
            >
              新建口径版本
            </Button>
            <Button
              disabled={frozen.data?.status !== 'Pending Review' || frozen.data?.reviewer !== ctx.user}
              onClick={() =>
                setSheet({
                  title: '指标口径发布审核',
                  action: 'review_metric',
                  fields: reviewFields,
                  map: (v) => ({ ...v, name: frozen.data?.name, modified: frozen.data?.modified }),
                })
              }
            >
              审核发布
            </Button>
          </>
        )}
        {view === 'screen' && (
          <Button
            disabled={!ctx.canWrite}
            onClick={() =>
              setSheet({
                title: '主任大屏展示与轮播设置',
                action: 'screen',
                initial: { seconds: 30 },
                fields: [field('title', '配置名称'), field('seconds', '轮播间隔（秒）', 'number'), reason],
              })
            }
          >
            保存轮播设置
          </Button>
        )}
        {view !== 'real' && <Button onClick={() => pane('real')}>返回运营总览</Button>}
      </Footer>
      {sheet && <SheetForm ctx={ctx} sheet={sheet} onClose={() => setSheet(undefined)} />}
    </>
  );
}

const output = (record: Row): Sheet => ({
  title: '报表导出与打印确认',
  action: 'output',
  fields: [
    choice('mode', '输出格式', [
      ['csv', 'CSV'],
      ['pdf', 'PDF'],
      ['print', '打印'],
    ]),
    field('include_detail', '申请同时输出已授权的患者明细', 'check', true),
    field('reason', '输出用途', 'note'),
    confirmed('已核对报表版本和授权列'),
  ],
  map: (v) => ({ ...v, name: record.name, modified: record.modified }),
  done: (r) => {
    if (r.url) window.location.assign(r.url);
  },
});

export function Workload({ ctx, initialPerson = '' }: { ctx: Context; initialPerson?: string }) {
  const [view, setView] = useState(initialPerson ? 'personal' : 'summary');
  const [selected, select] = useState<Row>();
  const [active, setActive] = useState<Row>();
  const [sheet, setSheet] = useState<Sheet>();
  const q = useRemote(
    () =>
      V13('preview', { ...ctx.scope, action: 'workload', data: { ...span(ctx), search: ctx.search } }, true),
    [ctx.company, ctx.department, ctx.start, ctx.end, ctx.search, ctx.refresh],
  );
  const at = useRemote(
    () =>
      view === 'attendance'
        ? V13('preview', { ...ctx.scope, action: 'attendance', data: span(ctx) }, true)
        : Promise.resolve(undefined),
    [view, ctx.company, ctx.department, ctx.start, ctx.end, ctx.refresh],
  );
  const records = useRemote(
    () => V13('queue', { ...ctx.scope, search: ctx.search }),
    [ctx.company, ctx.department, ctx.search, ctx.refresh],
  );
  const detail = useRemote(
    () => (active ? V13('detail', { section: ctx.section, name: active.name }) : Promise.resolve(undefined)),
    [active?.name, ctx.refresh],
  );
  const titles: Record<string, string> = {
    summary: '岗位工作量汇总',
    projects: '按项目和周期比较工作量',
    personal: '个人工作量与共同治疗归属',
    attendance: '考勤日月查询与业务对照',
    review: '绩效调整审批与前后对照',
    seal: '周期核对完成与封存',
  };
  const pane = (v: string) => {
    setView(v);
    select(undefined);
  };
  const record = detail.data;
  const list = (kind: string) => records.data?.rows?.filter((r: Row) => r.kind === kind);
  const [person, setPerson] = useState(initialPerson);
  return (
    <>
      <Head title={titles[view]} detail={q.data?.rule} />
      <Loading busy={q.busy} error={q.error} retry={q.reload}>
        {view === 'summary' && (
          <>
            <Cards
              items={[
                { label: '统计周期', value: ctx.start + ' 至 ' + ctx.end },
                { label: '参与人员', value: q.data?.summaries?.length, unit: '人' },
                { label: '有效执行', value: q.data?.metrics?.executions, unit: '次' },
              ]}
            />
            <Grid
              title="岗位工作量"
              rows={q.data?.summaries}
              selected={selected?.name}
              onSelect={select}
              columns={[
                ['人员', 'staff'],
                ['绩效归属量（次）', 'performance'],
                ['评估完成（份）', 'assessments'],
                ['护理完成（条）', 'nursing'],
              ]}
            />
          </>
        )}
        {view === 'projects' && (
          <div className="v13-two">
            <Breakdown title="按项目完成量" values={q.data?.metrics?.projects} />
            <Breakdown title="按日有效执行" values={q.data?.metrics?.days} />
          </div>
        )}
        {view === 'personal' && (
          <Grid
            title="个人及共同治疗记录"
            rows={q.data?.runs?.filter((r: Row) => !person || r.actor === person || r.allocations?.[person])}
            columns={[
              ...executions,
              [
                '当前绩效归属',
                'allocations',
                (r) =>
                  Object.entries(r.allocations || {})
                    .map(([u, v]) => `${u} ${v}%`)
                    .join('、'),
              ],
            ]}
            selected={selected?.name}
            onSelect={select}
          />
        )}
        {view === 'attendance' && (
          <Loading busy={at.busy} error={at.error} retry={at.reload}>
            {!at.data?.available && <Alert type="info" title={at.data?.reason || '正在核对权威考勤来源'} />}
            <Grid
              title="权威考勤与有效治疗对照"
              rows={at.data?.rows}
              columns={[
                ['日期', 'attendance_date'],
                ['人员', 'staff'],
                ['班次', 'shift'],
                stateColumn,
                ['有效执行（次）', 'executions'],
              ]}
              selected={selected?.name}
              onSelect={select}
            />
            <RecordList
              ctx={ctx}
              records={{ rows: list('AttendanceIssue') }}
              title="考勤差异核对记录"
              selected={active?.name}
              onSelect={setActive}
            />
            {record?.kind === 'AttendanceIssue' && (
              <Facts
                title="权威考勤核对"
                items={[
                  ['原考勤', record.source_name],
                  ['差异说明', record.content?.difference],
                  ['原状态', record.content?.original_status],
                  ['复核', record.content?.review?.reason],
                ]}
              />
            )}
          </Loading>
        )}
      </Loading>
      {(view === 'review' || view === 'seal') && (
        <div className="v13-two">
          <RecordList
            ctx={ctx}
            records={{ rows: list(view === 'review' ? 'Allocation' : 'PeriodClose') }}
            title={view === 'review' ? '归属申请' : '封存版本'}
            selected={active?.name}
            onSelect={setActive}
          />
          {record && (
            <Facts
              title="本次核对及原始依据"
              items={[
                ['原执行', record.source_name],
                ['规则', record.content?.policy || record.content?.rule],
                ['原比例', JSON.stringify(record.content?.before || {})],
                ['申请比例', JSON.stringify(record.content?.after || {})],
                ['实际执行人', record.content?.clinical_actor],
                ['申请依据', record.content?.reason],
                ['处理状态', <Status value={record.status} />],
              ]}
            />
          )}
        </div>
      )}
      <Footer>
        {view === 'summary' && (
          <>
            <Button type="primary" onClick={() => pane('projects')}>
              项目与周期分析
            </Button>
            <Button
              onClick={() => {
                setPerson(selected?.staff || '');
                pane('personal');
              }}
            >
              查看个人明细
            </Button>
            <Button onClick={() => pane('attendance')}>考勤对照</Button>
            <Button onClick={() => pane('review')}>绩效调整审批</Button>
            <Button onClick={() => pane('seal')}>周期核对与封存</Button>
          </>
        )}
        {view === 'personal' && (
          <Button
            type="primary"
            disabled={!selected || !ctx.canWrite}
            onClick={() =>
              setSheet({
                title: '绩效归属调整申请',
                action: 'allocation',
                initial: {
                  allocations: Object.entries(selected?.allocations || {}).map(([user, percent]) => ({
                    user,
                    percent,
                  })),
                },
                fields: [
                  {
                    name: 'allocations',
                    label: '归属人员及比例',
                    kind: 'list',
                    fields: [field('user', '人员账号'), field('percent', '比例（%）', 'number')],
                  },
                  field('supplement_of', '已封存周期的原版本编号', 'text', true),
                  reason,
                  reviewer,
                  confirmed(),
                ],
                map: (v) => ({ ...v, execution: selected?.name }),
                done: (r) => {
                  pane('review');
                  setActive(r);
                },
              })
            }
          >
            提交归属异议
          </Button>
        )}
        {view === 'review' && (
          <Button
            type="primary"
            disabled={record?.status !== 'Pending Review' || record?.reviewer !== ctx.user}
            onClick={() =>
              setSheet({
                title: '绩效调整审批与前后对照',
                action: 'review_allocation',
                fields: reviewFields,
                map: (v) => ({ ...v, name: record?.name, modified: record?.modified }),
              })
            }
          >
            办理审批
          </Button>
        )}
        {view === 'attendance' && (
          <>
            <Button
              type="primary"
              disabled={!selected || !ctx.canWrite}
              onClick={() =>
                setSheet({
                  title: '记录考勤差异',
                  action: 'attendance_issue',
                  fields: [reason, reviewer, confirmed()],
                  map: (v) => ({ ...v, attendance: selected?.name }),
                  done: setActive,
                })
              }
            >
              记录考勤差异
            </Button>
            <Button
              disabled={
                record?.kind !== 'AttendanceIssue' ||
                record?.status !== 'Pending Review' ||
                record?.reviewer !== ctx.user
              }
              onClick={() =>
                setSheet({
                  title: '复核权威考勤差异',
                  action: 'review_attendance',
                  fields: reviewFields,
                  map: (v) => ({ ...v, name: record?.name, modified: record?.modified }),
                })
              }
            >
              复核差异
            </Button>
          </>
        )}
        {view === 'seal' && (
          <>
            <Button
              type="primary"
              disabled={!ctx.canWrite}
              onClick={() =>
                setSheet({
                  title: '核对期间及封存条件',
                  action: 'seal',
                  initial: span(ctx),
                  fields: [
                    ...spanFields,
                    field('deadline', '异议截止日期', 'date'),
                    field('original', '补充封存的原版本编号', 'text', true),
                    { ...reason, optional: true },
                    confirmed('本周期已完成异议核对'),
                  ],
                  done: setActive,
                })
              }
            >
              确认封存
            </Button>
            <Button
              disabled={record?.kind !== 'PeriodClose'}
              onClick={() => record && setSheet(output(record))}
            >
              导出核对报告
            </Button>
          </>
        )}
        {view !== 'summary' && <Button onClick={() => pane('summary')}>返回工作量</Button>}
      </Footer>
      {sheet && <SheetForm ctx={ctx} sheet={sheet} onClose={() => setSheet(undefined)} />}
    </>
  );
}

const categories: [string, string][] = [
  ['patient', '患者与疗程报表'],
  ['equipment', '设备利用率报表'],
  ['finance', '费用日报'],
  ['performance', '工作量报表'],
];
export function Reports({ ctx, initialCategory }: { ctx: Context; initialCategory?: string }) {
  const [view, setView] = useState('directory');
  const [selected, select] = useState<Row>();
  const [row, selectRow] = useState<Row>();
  const [sheet, setSheet] = useState<Sheet>();
  const [category, setCategory] = useState(initialCategory || 'patient');
  const [page, setPage] = useState(1);
  const queue = useRemote(
    () => V13('queue', { ...ctx.scope, search: ctx.search, page }),
    [ctx.company, ctx.department, ctx.search, page, ctx.refresh],
  );
  const detail = useRemote(
    () =>
      selected ? V13('detail', { section: ctx.section, name: selected.name }) : Promise.resolve(undefined),
    [selected?.name, ctx.refresh],
  );
  const record = detail.data,
    content = record?.content;
  useEffect(() => {
    if (record?.status !== 'Queued') return;
    const timer = window.setTimeout(ctx.reload, 1800);
    return () => clearTimeout(timer);
  }, [record?.status, ctx.refresh, ctx.reload]);
  const create = (prior?: Row) =>
    setSheet({
      title: prior ? '来源补齐复核与原参数重试' : '报表参数与字段选择',
      action: 'report',
      fields: prior
        ? [confirmed('已补齐来源，沿用原参数重试')]
        : [
            choice('category', '报表目录', categories),
            ...spanFields,
            choice('group', '分组维度', [
              ['day', '日期'],
              ['department', '科室'],
              ['project', '项目'],
              ['device', '设备'],
            ]),
            {
              name: 'columns',
              label: '授权输出列',
              kind: 'multi',
              choices: [
                ['patients', '独立患者'],
                ['encounters', '实际就诊'],
                ['executions', '有效治疗'],
              ],
            },
            field('snapshot', '已封存来源快照编号', 'text', true),
            field('reconciliation', '费用报表原对账报告', 'text', true),
            confirmed('已核对报表范围及授权字段'),
          ],
      initial: { ...span(ctx), category, group: 'day', columns: ['patients', 'encounters', 'executions'] },
      map: (v) => (prior ? { ...prior.content.parameters, original: prior.name } : v),
      done: (r) => {
        select(r);
        setView('detail');
      },
    });
  return (
    <>
      <Head
        title={
          view === 'directory'
            ? '报表目录与最近任务'
            : record?.status === 'Queued'
              ? '报表生成进度与取消'
              : record?.status === 'Failed'
                ? '报表来源缺失与重试'
                : '报表预览与指标钻取'
        }
      />
      {view === 'directory' ? (
        <>
          <Card title="报表目录" size="small">
            <Select
              value={category}
              onChange={setCategory}
              options={categories.map(([value, label]) => ({ value, label }))}
              style={{ width: 230 }}
            />
          </Card>
          <Loading busy={queue.busy} error={queue.error} retry={queue.reload}>
            <RecordList
              ctx={ctx}
              records={{ rows: queue.data?.rows?.filter((r: Row) => r.kind === 'Report') }}
              title="最近生成任务"
              selected={selected?.name}
              onSelect={select}
            />
            <Space>
              <Button disabled={page === 1} onClick={() => setPage(page - 1)}>
                上一页
              </Button>
              <Button disabled={!queue.data?.has_more} onClick={() => setPage(page + 1)}>
                下一页
              </Button>
            </Space>
          </Loading>
        </>
      ) : (
        <Loading busy={detail.busy} error={detail.error} retry={detail.reload}>
          {record && (
            <>
              <Facts
                title="生成记录与冻结参数"
                items={[
                  ['任务号', record.name],
                  ['报表', record.title],
                  ['处理状态', <Status value={record.status} />],
                  ['统计区间', content?.parameters?.start + ' 至 ' + content?.parameters?.end],
                  ['来源快照', content?.parameters?.snapshot],
                  ['处理时间', record.modified],
                  ['来源口径', content?.definition || content?.rule],
                ]}
              />
              {record.status === 'Queued' && <Progress percent={100} status="active" showInfo={false} />}
              {record.status === 'Failed' && <Alert type="error" showIcon title={content?.reason} />}
              {record.status === 'Complete' && (
                <>
                  <Cards
                    items={[
                      { label: '独立患者', value: content?.metrics?.patients, unit: '人' },
                      { label: '实际就诊', value: content?.metrics?.encounters, unit: '人次' },
                      { label: '有效治疗', value: content?.metrics?.executions, unit: '次' },
                    ]}
                  />
                  <Breakdown
                    title="已冻结的指标分组"
                    values={
                      content?.metrics?.[
                        { day: 'days', project: 'projects', device: 'devices', department: 'departments' }[
                          content.parameters.group as string
                        ] || 'days'
                      ]
                    }
                  />
                  {content?.equipment && (
                    <Grid
                      title="原快照设备可用及利用率"
                      rows={content.equipment}
                      columns={equipmentColumns}
                    />
                  )}
                  <Grid
                    title="已授权的快照构成"
                    rows={content?.rows}
                    columns={executions}
                    selected={row?.name}
                    onSelect={selectRow}
                  />
                </>
              )}
              <Grid title="生成与输出留痕" rows={record.events} columns={eventColumns} />
            </>
          )}
        </Loading>
      )}
      <Footer>
        {view === 'directory' && (
          <>
            <Button type="primary" disabled={!ctx.canWrite} onClick={() => create()}>
              新建报表
            </Button>
            <Button disabled={!selected} onClick={() => setView('detail')}>
              查看选中报告
            </Button>
          </>
        )}
        {view === 'detail' && (
          <>
            {record?.status === 'Queued' && (
              <Button
                danger
                onClick={() =>
                  setSheet({
                    title: '取消生成任务',
                    action: 'cancel',
                    fields: [confirmed('确认取消原报表任务')],
                    map: (v) => ({ ...v, name: record.name, modified: record.modified }),
                  })
                }
              >
                取消生成
              </Button>
            )}
            {record?.status === 'Failed' && (
              <>
                <Button onClick={() => ctx.navigate('/08/02')}>查看费用差异</Button>
                <Button onClick={() => ctx.navigate('/12/05')}>查看源接口</Button>
                <Button type="primary" disabled={!ctx.canWrite} onClick={() => create(record)}>
                  补齐后原参数重试
                </Button>
              </>
            )}
            {record?.status === 'Complete' && (
              <>
                <Button
                  disabled={!row?.episode}
                  onClick={() =>
                    ctx.navigate('/02/03', { p: row?.patient, enc: row?.encounter, ep: row?.episode })
                  }
                >
                  钻取疗程明细
                </Button>
                <Button type="primary" disabled={!ctx.canWrite} onClick={() => setSheet(output(record))}>
                  导出与打印
                </Button>
              </>
            )}
            <Button onClick={() => setView('directory')}>返回目录</Button>
          </>
        )}
      </Footer>
      {sheet && <SheetForm ctx={ctx} sheet={sheet} onClose={() => setSheet(undefined)} />}
    </>
  );
}

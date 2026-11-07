import { Alert, Button, Select, Space, Tabs } from 'antd';
import { useState } from 'react';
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

const approval = field('reviewer', '指定独立审核人');
const note = field('reason', '本次办理依据', 'note');
const evidence = field('evidence', '原始依据', 'note');
const deviceFields = [
  field('code', '资产编码'),
  field('title', '设备名称'),
  field('vendor', '厂家'),
  field('model', '型号'),
  field('serial', '设备序列号'),
  field('identifier', '设备标识'),
  field('firmware', '固件版本'),
  field('asset', '已提交原生资产编号'),
  field('area', '安装区域编号'),
  evidence,
  confirmed(),
];
const titles: Record<string, string> = {
  ledger: '设备资产与状态列表',
  profile: '设备档案与生命周期',
  usage: '设备使用与患者会话记录',
  maintenance: '设备运维与工单队列',
  repair: '维修过程与更换记录',
  impacts: '停机受影响预约与批量改派',
  inspection: '巡检结果已提交',
  connection: '设备接入与会话总览',
  protocol: '协议字段映射与单位验证',
  collection: '设备会话采集监测',
  packet: '设备训练报告与临床关联核对',
  isolation: '补传结果与异常数据隔离',
  control: '设备控制能力授权与验证',
  verification: '接入验证与版本生效记录',
  offline: '离线缓存与补传队列',
};

export function Equipment({
  ctx,
  initialDevice,
  initialView,
  initialRecord = '',
}: {
  ctx: Context;
  initialDevice: string;
  initialView: string;
  initialRecord?: string;
}) {
  const main = ctx.section === '10/01' ? 'ledger' : ctx.section === '10/02' ? 'maintenance' : 'connection';
  const [view, setView] = useState(titles[initialView] ? initialView : main);
  const [device, setDevice] = useState(initialDevice);
  const [selected, select] = useState<Row | undefined>(
    initialRecord ? { name: initialRecord, kind: 'WorkOrder' } : undefined,
  );
  const [receipt, setReceipt] = useState<Row>();
  const [sheet, setSheet] = useState<Sheet>();
  const [page, setPage] = useState(1);
  const [tab, setTab] = useState('all');
  const [version, setVersion] = useState('');
  const devices = useRemote(
    () => V13('preview', { ...ctx.scope, action: 'devices', data: { search: ctx.search, page } }, true),
    [ctx.section, ctx.company, ctx.department, ctx.search, page, ctx.refresh],
  );
  const records = useRemote(
    () =>
      main === 'ledger'
        ? Promise.resolve(undefined)
        : loadCompleteQueue({ ...ctx.scope, device, search: ctx.search }),
    [main, ctx.company, ctx.department, device, ctx.search, page, ctx.refresh],
  );
  const detail = useRemote(
    () =>
      device
        ? V13('detail', { section: ctx.section, source: 'device', name: device })
        : Promise.resolve(undefined),
    [ctx.section, device, ctx.refresh],
  );
  const original = useRemote(
    () =>
      selected?.kind
        ? V13('detail', { section: ctx.section, name: selected.name })
        : Promise.resolve(undefined),
    [selected?.name, ctx.refresh],
  );
  const usage = useRemote(
    () =>
      device && view === 'usage'
        ? V13(
            'preview',
            {
              ...ctx.scope,
              action: 'usage',
              data: { device, starts_at: ctx.start + ' 00:00:00', ends_at: ctx.end + ' 23:59:59' },
            },
            true,
          )
        : Promise.resolve(undefined),
    [view, device, ctx.start, ctx.end, ctx.refresh],
  );
  const impact = useRemote(
    () =>
      selected && view === 'impacts'
        ? V13('preview', { ...ctx.scope, action: 'handover', data: { name: selected.name } }, true)
        : Promise.resolve(undefined),
    [view, selected?.name, ctx.refresh],
  );
  const current = original.data,
    body = current?.content;
  const resource = detail.data?.resource;
  const switchDevice = (value: string) => {
    setDevice(value);
    select(undefined);
    setView(main);
  };
  const open = (value: Sheet) => setSheet(value);
  const register = (result: Row, v: string) => {
    select(result);
    if (result.source_name) setDevice(result.source_name);
    setView(v);
  };
  const onDevice = (row: Row) => switchDevice(row.name);
  const onRecord = (row: Row) => {
    select(row);
    if (row.source_name) setDevice(row.source_name);
  };
  const onDetail = (row: Row) => {
    select(row);
    if (row.source_name) setDevice(row.source_name);
    setView(
      (
        {
          WorkOrder: 'repair',
          Protocol: 'protocol',
          Collection: 'collection',
          Packet: row.status === 'Isolated' ? 'isolation' : 'packet',
          Isolation: 'isolation',
          OfflineBatch: row.status === 'Queued' ? 'offline' : 'isolation',
          Control: 'control',
          Verification: 'verification',
        } as Record<string, string>
      )[row.kind] || 'profile',
    );
  };
  const status = (r: Row) => <Status value={r.asset_state} />;
  const choose = records.data?.rows?.filter(
    (r: Row) =>
      tab === 'all' ||
      (tab === 'collect' && r.kind === 'Collection') ||
      (tab === 'packets' && ['OfflineBatch', 'Packet', 'Isolation'].includes(r.kind)) ||
      (tab === 'protocols' && ['Protocol', 'Control', 'Verification'].includes(r.kind)),
  );
  const taskTable = (rows: Row[] | undefined) => (
    <Grid
      title="未开始预约与原任务范围"
      rows={rows}
      columns={[['原任务', 'name'], ['预约开始', 'starts_at'], ['预约结束', 'ends_at'], stateColumn]}
    />
  );
  const formWork = (planned: boolean) =>
    open({
      title: planned ? '设备停用影响确认' : '故障报修与停机判断',
      action: 'work_order',
      initial: { planned, stop: planned, priority: planned ? 'Routine' : 'Safety' },
      fields: [
        field('starts_at', '实际或计划开始时间', 'time', !planned),
        ...(planned
          ? [field('ends_at', '计划结束时间', 'time')]
          : [field('stop', '已评估需立即停止新安排', 'check', true)]),
        choice('priority', '严重度', [
          ['Routine', '常规'],
          ['Urgent', '紧急'],
          ['Safety', '安全'],
        ]),
        field('assignee', '运维责任人'),
        note,
        confirmed('已核对设备身份、停用影响及现场安全'),
      ],
      map: (v) => ({ ...v, device, planned }),
      validate: (v) =>
        planned || v.stop
          ? V13('preview', { ...ctx.scope, action: 'impacts', data: v }, true)
          : Promise.resolve({ complete: true, rows: [] }),
      done: (r) => ctx.navigate('/10/02', { device: r.source_name, view: 'maintenance' }),
    });
  const checkPlan = (plan: Row) => {
    let checklist: Row[] = [];
    try {
      checklist = JSON.parse(plan.schema_json || '[]');
    } catch {
      return;
    }
    if (!checklist.length) return;
    open({
      title: '现场巡检录入与异常转单',
      action: 'inspection',
      initial: { performed_at: ctx.now.slice(0, 16).replace(' ', 'T') },
      fields: [
        field('performed_at', '实际巡检时间', 'time'),
        ...checklist.flatMap((item) => [
          choice(item.key, item.label, [
            ['Pass', '合格'],
            ['Fail', '不合格'],
            ['NA', '不适用'],
          ]),
          field(item.key + '_note', item.label + ' 说明', 'note', true),
        ]),
        field('notes', '现场备注', 'note', true),
        confirmed('已核对原版本清单和实际结果'),
      ],
      map: (v) => ({
        plan: plan.name,
        performed_at: v.performed_at,
        notes: v.notes,
        confirmed: v.confirmed,
        answers: Object.fromEntries(
          checklist.map((item) => [item.key, { result: v[item.key], note: v[item.key + '_note'] || '' }]),
        ),
      }),
      done: (r) => {
        setReceipt(r.inspection);
        setView('inspection');
      },
    });
  };
  const docForm = (
    title: string,
    action: string,
    fields: Sheet['fields'],
    initial?: Row,
    done?: Sheet['done'],
  ) =>
    open({
      title,
      action,
      fields,
      initial,
      map: (v) => ({ ...v, name: current?.name, modified: current?.modified }),
      done,
    });
  return (
    <>
      <Head title={titles[view]} detail={resource?.resource_name || ctx.now} />
      {main !== 'ledger' && (
        <div className="v13-filter">
          <Select
            value={device || undefined}
            allowClear
            aria-label="原设备"
            placeholder="按原设备筛选"
            showSearch
            optionFilterProp="label"
            style={{ minWidth: 250 }}
            options={(devices.data?.rows || []).map((r: Row) => ({
              value: r.name,
              label: r.resource_name + ' · ' + (r.code || r.name),
            }))}
            onChange={(v) => switchDevice(v || '')}
          />
        </div>
      )}
      {view === 'ledger' && (
        <Loading busy={devices.busy} error={devices.error} retry={devices.reload}>
          <Tabs
            activeKey={tab}
            onChange={setTab}
            items={['all', '在用', '停用', '待启用', '已报废'].map((v) => ({
              key: v,
              label: v === 'all' ? '全部资产' : v,
            }))}
          />
          <Grid
            title="设备资产与状态"
            rows={devices.data?.rows?.filter((r: Row) => tab === 'all' || r.asset_state === tab)}
            columns={[
              ['资产编码', 'code'],
              ['设备名称', 'resource_name'],
              ['安装位置', 'area'],
              ['资产状态', 'asset_state', status],
              ['连接状态', 'online'],
              ['业务可用性', 'schedule_state', (r) => <Status value={r.schedule_state} />],
              ['责任科室', 'department'],
            ]}
            onSelect={onDevice}
            selected={device}
          />
          <Space>
            <Button disabled={page === 1} onClick={() => setPage(page - 1)}>
              上一页
            </Button>
            <Button disabled={!devices.data?.has_more} onClick={() => setPage(page + 1)}>
              下一页
            </Button>
          </Space>
        </Loading>
      )}
      {view === 'profile' && (
        <Loading
          busy={detail.busy || original.busy}
          error={detail.error || original.error}
          retry={detail.reload}
        >
          <div className="v13-two">
            <Facts
              title="资产资料与责任归属"
              items={[
                ['原设备', device],
                ['设备名称', resource?.resource_name],
                ['治疗设备类型', resource?.equipment_category],
                ['责任科室', resource?.department],
                ['位置', resource?.area_display],
                ['原生资产', detail.data?.asset?.name],
                ['原生资产状态', detail.data?.asset?.status],
                ['排程状态', <Status value={detail.data?.availability?.available ? '可安排' : '不可安排'} />],
                ['阻断依据', detail.data?.availability?.reasons?.join('；')],
              ]}
            />
            <RecordList
              ctx={ctx}
              records={{ rows: detail.data?.lifecycle }}
              title="入库、启用与报废记录"
              selected={selected?.name}
              onSelect={select}
            />
          </div>
          {current && (
            <Facts
              title={current.kind === 'Intake' ? '新设备入库成功待启用' : '设备报废审批与历史保留'}
              items={[
                ['本次记录', current.name],
                ['状态', <Status value={current.status} />],
                ['厂家', body?.vendor],
                ['设备标识', body?.identifier],
                ['型号／固件', [body?.model, body?.firmware].filter(Boolean).join(' / ')],
                ['序列号', body?.serial],
                ['依据', body?.evidence],
                ['审批', body?.review],
              ]}
            />
          )}
          <Grid title="生命周期与历史留痕" rows={detail.data?.events?.rows} columns={eventColumns} />
        </Loading>
      )}
      {view === 'usage' && (
        <Loading busy={usage.busy} error={usage.error} retry={usage.reload}>
          <Cards
            items={[
              { label: '实际使用', value: usage.data?.actual?.count, unit: '次' },
              { label: '实际使用时长', value: usage.data?.actual?.minutes, unit: '分钟' },
            ]}
          />
          <Grid
            title="预约占用与实际使用分别核对"
            rows={usage.data?.reservations}
            columns={[stateColumn, ['预约数', 'count'], ['时段交集（分钟）', 'minutes']]}
          />
          <Facts
            title="设备实际使用统计"
            items={[
              ['统计起点', usage.data?.starts_at],
              ['统计终点', usage.data?.ends_at],
              ['统计依据', usage.data?.basis],
              ['设备成本', usage.data?.financial?.message],
            ]}
          />
          <Alert type="info" title="患者会话和报告须沿原任务授权，在设备接入中查看。" />
        </Loading>
      )}
      {view === 'maintenance' && (
        <>
          <Cards
            items={[
              { label: '待巡检设备', value: devices.data?.counts?.today, unit: '台' },
              { label: '存在停机', value: devices.data?.counts?.holds, unit: '台' },
              { label: '待复核', value: devices.data?.counts?.review, unit: '台' },
            ]}
          />
          <Loading busy={records.busy} error={records.error} retry={records.reload}>
            <RecordList
              ctx={ctx}
              records={records.data || {}}
              title="运维待办与业务影响"
              selected={selected?.name}
              onSelect={onRecord}
            />
          </Loading>
          {device && (
            <Grid
              title="当前设备巡检计划"
              rows={detail.data?.plans}
              columns={[
                ['计划', 'plan_title'],
                ['责任人', 'assigned_to'],
                ['下次到期', 'next_due'],
                stateColumn,
                [
                  '办理',
                  'can_inspect',
                  (r) => (
                    <Button
                      size="small"
                      disabled={!r.can_inspect}
                      onClick={(e) => {
                        e.stopPropagation();
                        checkPlan(r);
                      }}
                    >
                      现场巡检
                    </Button>
                  ),
                ],
              ]}
            />
          )}
        </>
      )}
      {view === 'repair' && (
        <Loading busy={original.busy} error={original.error} retry={original.reload}>
          <div className="v13-two">
            <Facts
              title="维修证据与业务状态核对"
              items={[
                ['原工单', current?.name],
                ['设备', resource?.resource_name],
                ['维修状态', <Status value={current?.status} />],
                ['故障', body?.reason],
                ['责任人', body?.assignee],
                ['原停用', body?.hold],
                ['恢复验证', body?.verification],
                ['回写时间', body?.released_at],
              ]}
            />
            <Grid
              title="维修过程与更换记录"
              rows={body?.repairs}
              columns={[
                ['时间', 'at'],
                ['人员', 'actor'],
                ['更换件', 'part'],
                ['维修说明', 'note'],
                ['原生维修凭据', 'evidence'],
              ]}
            />
          </div>
          <Grid title="工单操作历史" rows={current?.events} columns={eventColumns} />
        </Loading>
      )}
      {view === 'impacts' && (
        <Loading busy={impact.busy} error={impact.error} retry={impact.reload}>
          {!impact.data?.readable && <Alert type="info" title="原预约明细须具备治疗任务读取授权。" />}
          {taskTable(impact.data?.rows)}
        </Loading>
      )}
      {view === 'inspection' && (
        <Facts
          title="巡检任务过程与检查范围追溯"
          items={[
            ['原巡检', receipt?.name],
            ['计划', receipt?.inspection_plan],
            ['实际时间', receipt?.performed_at],
            ['提交人', receipt?.performed_by],
            ['结果', <Status value={receipt?.result} />],
            ['检查结果', receipt?.answers_json],
          ]}
        />
      )}
      {view === 'connection' && (
        <>
          {!ctx.devicePacketsReady && <Alert type="info" showIcon title="设备原厂数据适配待接入" />}
          <Tabs
            activeKey={tab}
            onChange={setTab}
            items={[
              { key: 'all', label: '接入设备与记录' },
              { key: 'protocols', label: '协议与能力' },
              { key: 'collect', label: '采集会话' },
              { key: 'packets', label: '离线与补传' },
            ]}
          />
          <Loading busy={records.busy} error={records.error} retry={records.reload}>
            <RecordList
              ctx={ctx}
              records={{ rows: choose }}
              title="已接入设备、采集及验证记录"
              selected={selected?.name}
              onSelect={onRecord}
            />
          </Loading>
        </>
      )}
      {['protocol', 'collection', 'packet', 'isolation', 'offline', 'control', 'verification'].includes(
        view,
      ) && (
        <Loading busy={original.busy} error={original.error} retry={original.reload}>
          <div className="v13-two">
            <Facts
              title="原设备与业务身份"
              items={[
                ['原对象', current?.name],
                ['设备', device],
                ['状态', <Status value={current?.status} />],
                ['厂家', body?.vendor],
                ['型号', body?.model],
                ['固件', body?.firmware],
                ['协议版本', body?.version || body?.protocol_version],
                ['原会话', body?.collection],
                ['原批次条数', body?.count],
                ['患者', body?.patient],
                ['原任务', body?.task],
                ['实际临床执行', body?.execution],
                ['采集时间', body?.raw?.captured_at],
                ['接收时间', body?.received_at],
                ['范围与依据', body?.documentation || body?.reason || body?.request_scope],
              ]}
            />
            {body?.mapping ? (
              <Grid
                title="协议字段、单位和处理规则"
                rows={Object.entries(body.mapping).map(([name, v]) => ({ name, ...(v as Row) }))}
                columns={[
                  ['源字段', 'name'],
                  ['目标字段', 'target'],
                  ['源单位', 'unit'],
                  ['目标单位', 'output_unit'],
                ]}
              />
            ) : (
              <Facts
                title="来源核对与处理结果"
                items={[
                  ['转换结果', body?.normalized ? JSON.stringify(body.normalized) : undefined],
                  ['验证回执', body?.verification_receipt],
                  ['通过依据', body?.review_note],
                  ['隔离原因', body?.reason],
                  ['原标识', body?.raw?.id],
                ]}
              />
            )}
          </div>
          {body?.results && (
            <Grid
              title="原批次逐条补传结果"
              rows={body.results}
              columns={[
                ['位置', 'index'],
                ['保留记录', 'name'],
                stateColumn,
                ['去重', 'reused', (row) => (row.reused ? '复用原记录' : '本次登记')],
              ]}
              onSelect={(row) =>
                onDetail({
                  ...row,
                  kind: row.status === 'Isolated' ? 'Isolation' : 'Packet',
                  source_name: device,
                })
              }
            />
          )}
          <Grid title="原记录处理轨迹" rows={current?.events} columns={eventColumns} />
        </Loading>
      )}
      <Footer>
        {view === 'ledger' && (
          <>
            <Button
              type="primary"
              disabled={!ctx.canWrite}
              onClick={() =>
                open({
                  title: '设备入库登记',
                  action: 'intake',
                  fields: deviceFields,
                  done: (r) => register(r, 'profile'),
                })
              }
            >
              设备入库
            </Button>
            {ctx.canCreateEquipmentCategory && (
              <Button
                onClick={() =>
                  open({
                    title: '新增治疗设备类型',
                    action: 'create_equipment_category',
                    fields: [field('label', '设备类型名称')],
                  })
                }
              >
                新增设备类型
              </Button>
            )}
            <Button disabled={!device} onClick={() => setView('profile')}>
              设备档案
            </Button>
            <Button disabled={!device} onClick={() => ctx.navigate('/10/02', { device })}>
              运维工单
            </Button>
          </>
        )}
        {view === 'profile' && (
          <>
            <Button type="primary" onClick={() => setView('usage')}>
              使用记录
            </Button>
            {ctx.section === '10/01' && ctx.canWrite && detail.data?.can_manage && (
              <Button
                disabled={!resource?.modified}
                onClick={() =>
                  open({
                    title: '维护治疗设备类型',
                    action: 'equipment_category',
                    initial: { equipment_category: resource?.configured_category || '__asset__' },
                    fields: [
                      choice('equipment_category', '治疗设备类型', [
                        ['__asset__', '使用关联原生资产的类别'],
                        ...(ctx.equipmentCategories || []),
                      ]),
                    ],
                    map: ({ equipment_category }) => ({
                      device,
                      expected_modified: resource?.modified,
                      equipment_category: equipment_category === '__asset__' ? null : equipment_category,
                    }),
                  })
                }
              >
                维护设备类型
              </Button>
            )}
            <Button disabled={!device} onClick={() => ctx.navigate('/10/03', { device })}>
              接入与权限
            </Button>
            <Button
              disabled={!device || !ctx.canWrite}
              onClick={() => ctx.navigate('/10/02', { device, view: 'maintenance' })}
            >
              申请停用
            </Button>
            <Button
              disabled={!device || !ctx.canWrite}
              onClick={() =>
                open({
                  title: '设备报废审批与历史保留',
                  action: 'retire',
                  fields: [note, evidence, approval, confirmed()],
                  map: (v) => ({ ...v, device }),
                  done: (r) => register(r, 'profile'),
                })
              }
            >
              报废申请
            </Button>
            {current?.status === 'Awaiting Activation' && (
              <Button
                disabled={!ctx.canWrite}
                onClick={() =>
                  docForm('设备验收启用', 'activate', [
                    field('inspection', '合格巡检编号'),
                    confirmed('已核对当前设备的实际启用条件'),
                  ])
                }
              >
                验收启用
              </Button>
            )}
            {current?.kind === 'Retirement' && current.status === 'Pending Review' && (
              <Button
                disabled={current.reviewer !== ctx.user}
                onClick={() => docForm('独立报废审核', 'review_retirement', reviewFields)}
              >
                办理报废审核
              </Button>
            )}
          </>
        )}
        {view === 'usage' && (
          <Button type="primary" onClick={() => ctx.navigate('/10/03', { device })}>
            查看设备报告
          </Button>
        )}
        {view === 'maintenance' && (
          <>
            <Button type="primary" disabled={!device || !ctx.canWrite} onClick={() => formWork(false)}>
              新建报修
            </Button>
            <Button disabled={!device || !ctx.canWrite} onClick={() => formWork(true)}>
              计划停用
            </Button>
            <Button
              disabled={!device || !ctx.canWrite}
              onClick={() =>
                open({
                  title: '巡检计划与检查项目',
                  action: 'plan',
                  fields: [
                    field('title', '计划名称'),
                    field('first_due', '首次应检日期', 'date'),
                    field('interval_days', '间隔（天）', 'number'),
                    field('assignee', '巡检责任人'),
                    field('reference', '厂家及院方规程', 'note'),
                    {
                      name: 'checklist',
                      label: '检查项目',
                      kind: 'list',
                      fields: [field('label', '检查项目及阈值')],
                    },
                  ],
                  map: (v) => ({ ...v, device }),
                })
              }
            >
              制定巡检计划
            </Button>
            <Button disabled={!selected} onClick={() => selected && onDetail(selected)}>
              查看维修记录
            </Button>
          </>
        )}
        {view === 'repair' && (
          <>
            <Button disabled={!body?.hold} onClick={() => setView('impacts')}>
              受影响预约
            </Button>
            {['Open', 'Repairing', 'Returned'].includes(current?.status) && (
              <Button
                type="primary"
                disabled={!ctx.canWrite}
                onClick={() =>
                  docForm('登记维修与更换记录', 'repair', [
                    note,
                    field('part', '更换件', 'text', true),
                    field('completed', '实际维修已完成', 'check', true),
                    field('repair', '原生已提交维修编号', 'text', true),
                    { ...approval, optional: true },
                    confirmed(),
                  ])
                }
              >
                登记维修
              </Button>
            )}
            {current?.status === 'Awaiting Verification' && (
              <Button
                type="primary"
                disabled={current?.reviewer !== ctx.user}
                onClick={() =>
                  docForm('恢复使用验证与解除停机', 'verify_repair', [
                    ...reviewFields,
                    field('evidence', '独立测试及验证依据', 'note', true),
                    field('protection', '本体保护验证通过', 'check', true),
                    field('test_session', '独立测试会话通过', 'check', true),
                    field('handover', '预约交接已核验', 'check', true),
                  ])
                }
              >
                恢复使用验证
              </Button>
            )}
          </>
        )}
        {view === 'impacts' && (
          <>
            <Button
              type="primary"
              disabled={!current || !ctx.canWrite || !impact.data?.rows?.length}
              onClick={() =>
                open({
                  title: '批量改派与逐项冲突校验',
                  action: 'reschedule',
                  fields: [
                    {
                      name: 'rows',
                      label: '原受影响预约',
                      kind: 'list',
                      fields: [
                        choice(
                          'name',
                          '原预约',
                          impact.data?.rows?.map((r: Row) => [r.name, r.name + ' · ' + r.starts_at]),
                        ),
                        field('episode', '原疗程'),
                        field('equipment', '替代设备'),
                        field('starts_at', '替代开始', 'time'),
                        field('ends_at', '替代结束', 'time'),
                      ],
                    },
                    note,
                    field('notice_text', '预约交接通知说明', 'note', true),
                    confirmed('已核对患者、原任务及通知对象'),
                  ],
                  map: (v) => ({ ...v, name: current?.name, modified: current?.modified }),
                  validate: (v) => V13('preview', { ...ctx.scope, action: 'reschedule', data: v }, true),
                  checkedData: (v, result) => ({
                    ...v,
                    rows: result.rows.map((x: Row) => ({ ...x.row, preview_token: x.result?.preview_token })),
                  }),
                  done: (r) => {
                    register(r, 'repair');
                    setReceipt(r);
                  },
                })
              }
            >
              进入批量改约
            </Button>
            <Button onClick={() => ctx.navigate('/04/01', { device, work: selected?.name })}>
              查看原排程
            </Button>
          </>
        )}
        {view === 'connection' && (
          <>
            <Button
              type="primary"
              disabled={!device || !ctx.canWrite}
              onClick={() =>
                open({
                  title: '接入协议与能力登记',
                  action: 'protocol',
                  fields: [
                    field('version', '协议版本'),
                    field('documentation', '厂家接口与验证资料', 'note'),
                    {
                      name: 'mapping',
                      label: '协议字段映射',
                      kind: 'list',
                      fields: [
                        field('source', '原始字段'),
                        choice('target', '目标字段', [
                          ['duration', '采集时长'],
                          ['repetitions', '完成次数'],
                        ]),
                        choice('unit', '源单位', [
                          ['s', '秒'],
                          ['min', '分钟'],
                          ['次', '次'],
                        ]),
                      ],
                    },
                  ],
                  map: (v) => ({ ...v, device }),
                  done: (r) => register(r, 'protocol'),
                })
              }
            >
              协议管理
            </Button>
            <Button
              disabled={!device || !ctx.canWrite || !ctx.deviceIdentityReady}
              onClick={() =>
                open({
                  title: '设备与患者治疗任务绑定',
                  action: 'bind',
                  fields: [
                    field('protocol', '已发布采集协议编号'),
                    field('task', '原治疗任务'),
                    field('episode', '原疗程'),
                    field('identity_receipt', '设备侧原身份回执'),
                    confirmed('已逐项核对绑定来源，仅建立只读采集会话'),
                  ],
                  map: (v) => ({ ...v, device }),
                  done: (r) => register(r, r.kind === 'Isolation' ? 'isolation' : 'collection'),
                })
              }
            >
              绑定治疗任务
            </Button>
            <Button disabled={!selected} onClick={() => selected && onDetail(selected)}>
              查看原记录
            </Button>
          </>
        )}
        {view === 'protocol' && (
          <>
            <Button
              type="primary"
              disabled={!current || !ctx.canWrite}
              onClick={() =>
                docForm(
                  '样本验证与异常接收策略',
                  'verify',
                  [
                    field('firmware', '实际固件'),
                    field('version', '实际协议版本'),
                    evidence,
                    {
                      name: 'measurements',
                      label: '源样本',
                      kind: 'list',
                      fields: [field('source', '原字段'), field('value', '原数值'), field('unit', '原单位')],
                    },
                  ],
                  { firmware: body?.firmware, version: body?.version },
                  (r) => {
                    setVersion(r.name);
                    register(r, 'verification');
                  },
                )
              }
            >
              运行样本验证
            </Button>
            {['Draft', 'Returned'].includes(current?.status) && (
              <Button
                onClick={() =>
                  docForm(
                    '提交待审核协议',
                    'submit_protocol',
                    [field('verification', '验证记录编号'), approval],
                    { verification: version },
                  )
                }
              >
                提交独立审核
              </Button>
            )}
            {current?.status === 'Pending Review' && (
              <Button
                disabled={current?.reviewer !== ctx.user}
                onClick={() => docForm('接入验证与版本生效记录', 'publish', reviewFields)}
              >
                审核生效
              </Button>
            )}
            {current?.status === 'Published' && (
              <Button
                onClick={() =>
                  open({
                    title: '设备控制能力授权与验证',
                    action: 'control',
                    fields: [
                      field('capability', '申请能力'),
                      field('vendor_support', '厂商明确支持依据', 'note'),
                      field('safety_basis', '本体保护及急停验证', 'note'),
                      field('request_scope', '操作范围', 'note'),
                      approval,
                      confirmed(),
                    ],
                    map: (v) => ({ ...v, device, protocol: current.name }),
                    done: (r) => register(r, 'control'),
                  })
                }
              >
                申请控制能力
              </Button>
            )}
          </>
        )}
        {view === 'collection' && current?.status === 'Collecting' && (
          <Button
            type="primary"
            disabled={current.author !== ctx.user}
            onClick={() => docForm('结束数据接收前核对', 'end', [confirmed('确认只结束本会话数据接收')])}
          >
            结束接收
          </Button>
        )}
        {view === 'packet' && (
          <>
            {current?.status === 'Received' && (
              <Button
                type="primary"
                onClick={() =>
                  docForm('报告来源与临床状态核对', 'link', [
                    field('execution', '唯一原执行编号'),
                    confirmed('已核对原设备报告、患者与执行关系'),
                  ])
                }
              >
                关联原临床执行
              </Button>
            )}
            <Button
              disabled={!current || current.status === 'Isolated'}
              onClick={() => docForm('身份差异处置与隔离留痕', 'isolate', [note, confirmed()])}
            >
              隔离当前报告
            </Button>
          </>
        )}
        {view === 'control' && (
          <Button
            disabled={current?.status !== 'Pending Review' || current?.reviewer !== ctx.user}
            onClick={() => docForm('独立控制验证审核', 'review_control', reviewFields)}
          >
            办理控制审核
          </Button>
        )}
        {view === 'offline' && (
          <Button
            type="primary"
            disabled={!ctx.canWrite || current?.status !== 'Queued'}
            onClick={() =>
              docForm(
                '确认原缓存逐项补传',
                'replay_offline',
                [confirmed('已核对原设备、会话及缓存版本')],
                undefined,
                (r) => register(r, 'isolation'),
              )
            }
          >
            确认补传
          </Button>
        )}
        {view === 'isolation' && current?.status === 'Isolated' && (
          <Button
            disabled={!ctx.canWrite}
            onClick={() =>
              docForm('身份差异处置与隔离留痕', 'review_isolation', [
                note,
                confirmed('保留原数据，另行重新核对身份'),
              ])
            }
          >
            登记来源核查
          </Button>
        )}
        {view !== main && <Button onClick={() => setView(main)}>返回列表</Button>}
      </Footer>
      {sheet && <SheetForm ctx={ctx} sheet={sheet} onClose={() => setSheet(undefined)} />}
    </>
  );
}

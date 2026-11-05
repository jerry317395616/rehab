import { useLocation } from '@umijs/max';
import {
  Alert,
  Card,
  Descriptions,
  Empty,
  Pagination,
  Select,
  Space,
  Tabs,
  Timeline,
  Typography,
} from 'antd';
import { useState } from 'react';
import type { Row } from '../services/types';
import { IdentityDrawer } from './actions';
import { PatientHeader } from './PatientContext';
import {
  SafeButton as Button,
  CompactTable,
  call,
  Loading,
  legacy,
  PatientPicker,
  patientURL,
  Status,
  stamp,
  text,
  useClinical,
  useRemote,
} from './shared';

const tabs = [
  { key: 'overview', label: '概览' },
  { key: 'risks', label: '诊断与风险' },
  { key: 'reports', label: '评估报告' },
  { key: 'orders', label: '医嘱与执行' },
  { key: 'documents', label: '文书签名' },
  { key: 'aftercare', label: '院后服务' },
  { key: 'notes', label: '沟通与康复小结' },
  { key: 'timeline', label: '业务时间线' },
  { key: 'profile', label: '基本信息' },
];
const taskRoutes: Row = {
  assessments: 'rehab-assessments',
  orders: 'rehab-patients',
  treatments: 'rehab-treatment-workstation',
  nursing: 'rehab-nursing',
};
export function ChoosePatient({ title }: { title: string }) {
  const c = useClinical();
  const [patient, setPatient] = useState('');
  const visits = useRemote(
    () => (patient ? call('visits', { patient }) : Promise.resolve(undefined)),
    [patient],
  );
  const [encounter, setEncounter] = useState('current');
  return (
    <Card title={title}>
      <Typography.Paragraph type="secondary">请选择当前岗位获授权的患者与明确就诊。</Typography.Paragraph>
      <div className="patient-form-grid">
        <PatientPicker
          value={patient}
          onChange={(value) => {
            setPatient(value);
            setEncounter('current');
          }}
        />
        <Select
          placeholder="选择就诊"
          aria-label="选择就诊"
          value={encounter === 'current' ? undefined : encounter}
          options={visits.data?.visits?.map((v: Row) => ({
            value: v.key,
            label: `${v.name} · ${v.department || ''} · ${stamp(v.starts_at)}`,
          }))}
          onChange={setEncounter}
        />
      </div>
      <Button
        className="patient-section-gap"
        type="primary"
        disabled={!patient || encounter === 'current'}
        onClick={() => c.go(patientURL(title.includes('疗程') ? '03' : '02', patient, encounter))}
      >
        进入{title}
      </Button>
    </Card>
  );
}
export function Panorama({
  patient,
  encounter,
  episode,
}: {
  patient: string;
  encounter: string;
  episode: string;
}) {
  const c = useClinical();
  const location = useLocation();
  const [tab, setTab] = useState(new URLSearchParams(location.search).get('tab') || 'overview');
  const [page, setPage] = useState(1);
  const [anchor, setAnchor] = useState('');
  const [identity, setIdentity] = useState(false);
  const workspace = useRemote(
    () =>
      patient
        ? call('archive', {
            patient,
            encounter,
            episode: episode || undefined,
            tab: tab === 'profile' ? 'overview' : tab,
            page,
          })
        : Promise.resolve(undefined),
    [patient, encounter, episode, tab, page],
  );
  const history = useRemote(
    () =>
      anchor
        ? call('assessment_history', { name: anchor, episode: episode || undefined })
        : Promise.resolve(undefined),
    [anchor, episode],
  );
  if (!patient) return <ChoosePatient title="全景档案" />;
  const w = workspace.data;
  if (w?.context_required)
    return (
      <>
        <PatientHeader workspace={w} menu="02" />
        <Alert
          showIcon
          type="warning"
          title="本次接诊关联尚未核实，请先切换到明确的门诊或住院就诊。"
          description="当前仅显示患者基本资料；医嘱、评估、执行和费用不会跨就诊合并展示。"
        />
        <Card title="患者基本资料" className="patient-section-gap">
          <Descriptions
            column={2}
            items={(w.profile?.groups || []).flatMap((g: Row) =>
              (g.fields || []).map((f: Row) => ({
                key: f.fieldname,
                label: f.label,
                children: text(f.value),
              })),
            )}
          />
        </Card>
      </>
    );

  const goTask = (row: Row) =>
    c.go(
      legacy(
        row.kind === 'treatments'
          ? `rehab-treatment-workstation/${encodeURIComponent(row.name)}`
          : taskRoutes[row.kind] || 'rehab-home',
        {
          task: row.name,
          name: row.name,
          patient,
          encounter: w?.encounter_key,
          episode,
        },
      ),
    );
  const more = (data: Row | undefined) => (
    <Pagination
      simple
      current={page}
      total={(page + (data?.has_more ? 1 : 0)) * 20}
      pageSize={20}
      onChange={setPage}
      hideOnSinglePage
    />
  );
  const sourceNote = (data: Row | undefined) =>
    data?.accessible === false ? (
      <Alert showIcon type="warning" title="当前岗位不能读取该来源，空列表不能视为没有业务。" />
    ) : null;
  const reports = w?.reports?.rows || [];
  return (
    <Loading busy={workspace.busy} error={workspace.error} retry={workspace.reload}>
      {w && (
        <div data-testid="patient-panorama">
          <PatientHeader workspace={w} menu="02" />
          <IdentityDrawer
            open={identity}
            patient={patient}
            encounter={w.encounter_key || encounter}
            onClose={() => setIdentity(false)}
          />
          <Button className="patient-section-gap" onClick={() => setIdentity(true)}>
            患者主索引与旧标识
          </Button>
          {w.historical && (
            <Alert
              className="patient-section-gap"
              showIcon
              title="正在查阅已出院历史就诊。原始档案持续保留；补记与修订须进入原文书流程。"
            />
          )}
          <Tabs
            activeKey={tab}
            items={tabs}
            onChange={(key) => {
              setTab(key);
              setPage(1);
              setAnchor('');
            }}
          />
          {tab === 'overview' && (
            <>
              <div className="patient-stats-grid">
                <Card>
                  <span>最近归档评估</span>
                  <strong>{w.latest_assessment ? '已归档' : '待完成 / 待关联'}</strong>
                  <small>{w.latest_assessment?.name || '当前授权来源未取得完整报告'}</small>
                </Card>
                <Card>
                  <span>目标与方案</span>
                  <strong>{w.plans?.rows?.length ? text(w.plans.rows[0].status) : '待登记 / 待关联'}</strong>
                  <small>沿用原方案版本与审核流程</small>
                </Card>
                <Card>
                  <span>待审核医嘱</span>
                  <strong>{w.metrics.review ?? '待核对'}</strong>
                  <small>临床确认与CA签章分别核对</small>
                </Card>
                <Card>
                  <span>今日安排</span>
                  <strong>{w.metrics.therapy ?? '待核对'}</strong>
                  <small>已完成 {w.metrics.therapy_completed ?? '待核对'} 项</small>
                </Card>
              </div>
              <div className="patient-panorama-grid">
                <Card
                  title="本次诊疗概况"
                  extra={
                    <Button type="link" onClick={() => setTab('risks')}>
                      查看来源
                    </Button>
                  }
                >
                  <Descriptions
                    column={1}
                    items={[
                      {
                        key: 'visit',
                        label: '就诊来源',
                        children: w.encounter?.kind === 'Inpatient Record' ? '住院记录' : '门诊接诊记录',
                      },
                      { key: 'department', label: '来源科室', children: w.encounter?.department || '待核实' },
                      {
                        key: 'doctor',
                        label: '负责医师',
                        children:
                          w.episode?.responsible_physician_name || w.encounter?.practitioner_name || '未登记',
                      },
                      {
                        key: 'period',
                        label: '本次疗程',
                        children: w.episode
                          ? `${w.episode.starts_on || stamp(w.episode.opened_at)} 至 ${w.episode.ends_on || '待确定'}`
                          : '尚未限定疗程',
                      },
                      {
                        key: 'scope',
                        label: '查阅范围',
                        children: episode ? '当前明确关联疗程' : '本次就诊授权资料',
                      },
                    ]}
                  />
                  <Alert
                    className="patient-section-gap"
                    type="warning"
                    showIcon
                    title={`过敏信息：${w.allergy.text}`}
                  />
                  <Typography.Paragraph className="patient-section-gap" type="secondary">
                    诊断、风险及评估结论分别来自原始记录；未取得来源不能视为无风险。
                  </Typography.Paragraph>
                </Card>
                <Card
                  title="今日安排"
                  extra={
                    <Button
                      type="link"
                      onClick={() =>
                        c.go(legacy('rehab-schedule', { patient, encounter_key: w.encounter_key }))
                      }
                    >
                      全部任务
                    </Button>
                  }
                >
                  {w.todo.filter((t: Row) => ['treatments', 'assessments'].includes(t.kind)).length ? (
                    <Timeline
                      items={w.todo
                        .filter((t: Row) => ['treatments', 'assessments'].includes(t.kind))
                        .map((t: Row) => ({
                          content: (
                            <div>
                              <Typography.Text strong>{t.title}</Typography.Text>
                              <div className="patient-subtext">
                                {stamp(t.at)} · {t.assigned_to_name || '未登记责任人'}
                              </div>
                              <Space>
                                <Status value={t.status} />
                                <Button size="small" type="link" onClick={() => goTask(t)}>
                                  {t.action_label}
                                </Button>
                              </Space>
                              {t.execution_state && (
                                <Typography.Paragraph type="secondary">
                                  {t.execution_state}
                                </Typography.Paragraph>
                              )}
                            </div>
                          ),
                        }))}
                    />
                  ) : (
                    <Empty description="当前范围没有可见的今日安排" />
                  )}
                </Card>
                <Card title="待处理事项">
                  {w.todo
                    .filter((t: Row) => !['treatments'].includes(t.kind))
                    .map((t: Row) => (
                      <div className="patient-todo-row" key={`${t.kind}:${t.name}`}>
                        <div>
                          <Typography.Text>{t.title}</Typography.Text>
                          <div className="patient-subtext">{t.assigned_to_name || '实际责任人待核对'}</div>
                        </div>
                        <Button type="link" onClick={() => goTask(t)}>
                          {t.action_label}
                        </Button>
                      </div>
                    ))}
                  {!w.todo.length && <Empty description="当前范围暂无可见待办" />}
                  <Typography.Paragraph type="secondary" className="patient-section-gap">
                    汇总日期 {w.date} · {w.timezone}
                  </Typography.Paragraph>
                </Card>
              </div>
            </>
          )}
          {tab === 'risks' && (
            <>
              <Alert type="info" showIcon title={w.risk?.notice} />
              <Card title="本次就诊诊断" className="patient-section-gap">
                {w.risk?.diagnosis?.available ? (
                  <CompactTable
                    rows={w.risk.diagnosis.rows.map((r: Row, i: number) => ({ ...r, key: i }))}
                    rowKey="key"
                    columns={[
                      { title: '诊断', dataIndex: 'diagnosis' },
                      { title: '来源', render: () => w.risk.diagnosis.source },
                      { title: '原始就诊', render: () => w.risk.diagnosis.name },
                    ]}
                  />
                ) : (
                  <Alert type="warning" title={w.risk?.diagnosis?.reason || '当前来源不可完整读取'} />
                )}
              </Card>
              <Card title="医嘱中登记的风险与核对来源" className="patient-section-gap">
                {sourceNote({ accessible: w.risk?.orders_available })}
                <CompactTable
                  rows={w.risk?.orders}
                  columns={[
                    {
                      title: '医嘱 / 项目',
                      render: (_: any, r: Row) => (
                        <>
                          {r.name}
                          <div>{r.therapy_type}</div>
                        </>
                      ),
                    },
                    {
                      title: '记录状态',
                      render: (_: any, r: Row) =>
                        r.state === 'recorded' ? '已登记，需按本次执行核对' : '待核实',
                    },
                    { title: '原始风险记录', render: (_: any, r: Row) => text(r.risk) },
                    { title: '专业审核时间', render: (_: any, r: Row) => stamp(r.reviewed_at) },
                  ]}
                />
                {more(w.risk)}
              </Card>
            </>
          )}
          {tab === 'reports' && (
            <>
              <Alert
                type="info"
                showIcon
                title="仅比较完整、已归档、同量表同版本且明确关联就诊的评估；归档与CA验签分别显示。"
              />
              <Card title="评估报告与功能变化" className="patient-section-gap">
                {sourceNote(w.reports)}
                <CompactTable
                  rows={reports}
                  columns={[
                    { title: '阶段', render: (_: any, r: Row) => text(r.stage) },
                    { title: '评估日期', render: (_: any, r: Row) => stamp(r.submitted_at || r.due_date) },
                    { title: '报告号', dataIndex: 'name' },
                    {
                      title: '量表',
                      render: (_: any, r: Row) => r.template_name_snapshot || r.assessment_template,
                    },
                    { title: '总分', dataIndex: 'total_score' },
                    {
                      title: '归档',
                      render: (_: any, r: Row) =>
                        r.docstatus === 1 && r.status === 'Completed' ? '已归档' : text(r.status),
                    },
                    {
                      title: '操作',
                      render: (_: any, r: Row) => (
                        <Space>
                          <Button
                            type="link"
                            disabled={r.status !== 'Completed' || r.docstatus !== 1}
                            onClick={() => setAnchor(r.name)}
                          >
                            同版本比较
                          </Button>
                          <Button
                            type="link"
                            onClick={() => c.go(legacy('rehab-assessments', { task: r.name }))}
                          >
                            原评估
                          </Button>
                        </Space>
                      ),
                    },
                  ]}
                />
                {more(w.reports)}
              </Card>
              {anchor && (
                <Card title="同量表同版本对比" className="patient-section-gap">
                  <Loading busy={history.busy} error={history.error}>
                    {history.data?.groups.map((group: Row) => (
                      <div key={group.template_digest}>
                        <Typography.Paragraph type="secondary">
                          量表版本 {group.template_digest.slice(0, 12)} · {history.data?.scope_label}
                        </Typography.Paragraph>
                        <AssessmentTrend rows={group.records} />
                        <CompactTable
                          rows={group.records}
                          columns={[
                            { title: '阶段', render: (_: any, r: Row) => text(r.stage) },
                            { title: '实际评估时间', render: (_: any, r: Row) => stamp(r.assessed_at) },
                            { title: '归档报告', dataIndex: 'name' },
                            { title: '分数', dataIndex: 'total_score' },
                          ]}
                        />
                      </div>
                    ))}
                  </Loading>
                </Card>
              )}
            </>
          )}
          {tab === 'orders' && (
            <>
              <Alert
                type="info"
                showIcon
                title="医嘱确认、实际执行、签章和费用分别展示；本地发票提交不等于HIS入账回执。"
              />
              <Card title="医嘱与执行关联" className="patient-section-gap">
                {sourceNote(w.orders)}
                <CompactTable
                  rows={w.orders?.rows}
                  columns={[
                    {
                      title: '医嘱 / 项目',
                      render: (_: any, r: Row) => (
                        <>
                          {r.name}
                          <div>{r.therapy_type}</div>
                        </>
                      ),
                    },
                    { title: '临床确认', render: (_: any, r: Row) => <Status value={r.status} /> },
                    {
                      title: 'CA验签',
                      render: (_: any, r: Row) => (r.signature_verified ? '已验证' : '尚未验证'),
                    },
                    {
                      title: '实际任务',
                      render: (_: any, r: Row) => (
                        <>
                          {w.treatments?.rows
                            ?.filter((t: Row) => t.rehab_order === r.name)
                            .map((t: Row) => (
                              <div key={t.name}>
                                {t.name} <Status value={t.status} />
                              </div>
                            )) || '当前范围无可见任务'}
                        </>
                      ),
                    },
                    {
                      title: '操作',
                      render: (_: any, r: Row) => (
                        <Button
                          type="link"
                          onClick={() => c.go(`/desk/rehab-order/${encodeURIComponent(r.name)}`)}
                        >
                          医嘱详情
                        </Button>
                      ),
                    },
                  ]}
                />
                {more(w.orders)}
              </Card>
              <Card title="明确关联费用" className="patient-section-gap">
                {sourceNote(w.financial)}
                <CompactTable
                  rows={w.financial?.rows}
                  columns={[
                    { title: '本地发票', dataIndex: 'invoice' },
                    { title: '原医嘱', dataIndex: 'rehab_order' },
                    { title: '项目', dataIndex: 'item_code' },
                    { title: '数量 / 单位', render: (_: any, r: Row) => `${r.qty} ${r.uom}` },
                    { title: '金额', render: (_: any, r: Row) => `${r.net_amount} ${r.currency}` },
                    {
                      title: '本地状态',
                      render: (_: any, r: Row) =>
                        r.docstatus === 1 ? '已提交' : r.docstatus === 2 ? '已取消' : '草稿',
                    },
                    { title: 'HIS入账', render: () => '待原系统回执核实' },
                  ]}
                />
              </Card>
            </>
          )}
          {tab === 'documents' && (
            <>
              <Alert type="info" showIcon title="文书版本、实际签署、CA验证及外部归档回执分别核对。" />
              <Card title="知情同意与签署记录" className="patient-section-gap">
                {sourceNote(w.signatures)}
                <CompactTable
                  rows={w.signatures?.rows}
                  columns={[
                    { title: '文书号', dataIndex: 'name' },
                    { title: '文书类型', dataIndex: 'title' },
                    { title: '文书状态', render: (_: any, r: Row) => text(r.status) },
                    {
                      title: '实际签署人',
                      render: (_: any, r: Row) =>
                        r.captures?.map((p: Row) => p.actor_name).join('、') || '待签',
                    },
                    {
                      title: 'CA验证',
                      render: (_: any, r: Row) => (r.signature_verified ? '已验证' : '未验证'),
                    },
                    { title: '外部归档', render: () => '以原系统归档回执为准' },
                  ]}
                />
              </Card>
              <Card title="医嘱签章来源" className="patient-section-gap">
                {sourceNote(w.order_signatures)}
                <CompactTable
                  rows={w.order_signatures?.rows}
                  columns={[
                    { title: '医嘱号', dataIndex: 'name' },
                    { title: '项目', dataIndex: 'therapy_type' },
                    { title: '签章时间', render: (_: any, r: Row) => stamp(r.signed_at) },
                    {
                      title: '验签结果',
                      render: (_: any, r: Row) => (r.signature_verified ? '已验证' : '待核验'),
                    },
                    { title: '供应商回执', dataIndex: 'signature_reference' },
                  ]}
                />
                {more(w.order_signatures)}
              </Card>
            </>
          )}
          {tab === 'aftercare' && (
            <div className="patient-two-columns">
              <Card title="院后随访与家庭训练历史">
                <CompactTable
                  rows={[
                    ...(w.followups?.rows || []).map((r: Row) => ({ ...r, kind: '随访' })),
                    ...(w.home?.rows || []).map((r: Row) => ({ ...r, kind: '家庭训练' })),
                  ]}
                  columns={[
                    {
                      title: '记录',
                      render: (_: any, r: Row) => (
                        <>
                          {r.title}
                          <div className="patient-subtext">{r.name}</div>
                        </>
                      ),
                    },
                    { title: '类型', dataIndex: 'kind' },
                    { title: '状态', render: (_: any, r: Row) => <Status value={r.status} /> },
                    {
                      title: '操作',
                      render: (_: any, r: Row) => (
                        <Button
                          type="link"
                          onClick={() =>
                            c.go(
                              legacy(
                                r.kind === '随访'
                                  ? `rehab-followups/plan/${encodeURIComponent(r.name)}`
                                  : `rehab-patients/${encodeURIComponent(patient)}`,
                                {
                                  rehab_list_patient: patient,
                                  rehab_list_encounter: w.encounter_key,
                                  rehab_patient_tab: 'documents',
                                  plan: r.name,
                                  patient,
                                },
                              ),
                            )
                          }
                        >
                          查看原记录
                        </Button>
                      ),
                    },
                  ]}
                />
              </Card>
              <Card title="查阅范围">
                <Typography.Paragraph>来源就诊：{w.encounter?.name || '患者授权范围'}</Typography.Paragraph>
                <Typography.Paragraph>
                  历史授权失效不会删除已形成的服务事实，新增联系仍需核验当前授权。
                </Typography.Paragraph>
              </Card>
            </div>
          )}
          {tab === 'notes' && (
            <Card title="沟通、阶段记录与康复小结">
              <Alert showIcon title="已归档文书保留原版本；补记和修订通过原文书流程办理。" />
              <CompactTable
                rows={w.notes?.rows}
                columns={[
                  { title: '文书 / 沟通', render: (_: any, r: Row) => r.payload?.title || r.name },
                  {
                    title: '类型',
                    render: (_: any, r: Row) => (r.kind === 'Summary' ? '康复小结' : '临床沟通'),
                  },
                  { title: '状态', render: (_: any, r: Row) => <Status value={r.status} /> },
                  { title: '实际记录人', dataIndex: 'author_name' },
                  { title: '版本', dataIndex: 'revision' },
                  {
                    title: '登记 / 归档时间',
                    render: (_: any, r: Row) => stamp(r.completed_at || r.modified),
                  },
                ]}
              />
              {more(w.notes)}
              <Button
                onClick={() =>
                  c.go(
                    legacy(`rehab-patients/${encodeURIComponent(patient)}`, {
                      rehab_list_patient: patient,
                      rehab_list_encounter: w.encounter_key,
                      rehab_list_episode: episode,
                      rehab_patient_tab: 'cases',
                    }),
                  )
                }
              >
                查阅与办理原文书
              </Button>
            </Card>
          )}
          {tab === 'timeline' && (
            <Card title="当前就诊与疗程业务时间线">
              <Timeline
                items={w.timeline?.rows.map((r: Row) => ({
                  content: (
                    <>
                      <Typography.Text strong>{r.title || r.name}</Typography.Text>
                      <div>
                        {stamp(r.at || r.modified)} · {text(r.status)}
                      </div>
                      <div className="patient-subtext">{r.name}</div>
                    </>
                  ),
                }))}
              />
              {more(w.timeline)}
            </Card>
          )}
          {tab === 'profile' && (
            <Card title="患者基本信息">
              {w.profile?.groups?.map((group: Row) => (
                <section key={group.title}>
                  <Typography.Title level={5}>{group.title}</Typography.Title>
                  <Descriptions
                    bordered
                    column={2}
                    items={(group.fields || group.items || []).map((f: Row) => ({
                      key: f.fieldname || f.label,
                      label: f.label,
                      children: text(f.value),
                    }))}
                  />
                </section>
              ))}
            </Card>
          )}
        </div>
      )}
    </Loading>
  );
}
export function AssessmentTrend({ rows }: { rows: Row[] }) {
  const valid = rows.filter((r) => r.assessed_at && Number.isFinite(Number(r.total_score)));
  if (valid.length < 2)
    return (
      <Typography.Paragraph type="secondary">同版本完整报告不足两次，暂不绘制趋势。</Typography.Paragraph>
    );
  const values = valid.map((r) => Number(r.total_score));
  const low = Math.min(...values) - 1;
  const high = Math.max(...values) + 1;
  const points = valid.map(
    (r, i) =>
      `${45 + (i * 510) / (valid.length - 1)},${145 - ((Number(r.total_score) - low) / (high - low)) * 110}`,
  );
  return (
    <svg viewBox="0 0 600 200" role="img" aria-label="同量表同版本评估分数趋势" className="assessment-trend">
      <line x1="40" y1="150" x2="565" y2="150" stroke="#dce5ee" />
      <polyline points={points.join(' ')} fill="none" stroke="#1668dc" strokeWidth="2" />
      {valid.map((r, i) => {
        const [x = 0, y = 0] = (points[i] || '0,0').split(',').map(Number);
        return (
          <g key={r.name}>
            <circle cx={x} cy={y} r="4" fill="#1668dc" />
            <text x={x} y={y - 12} textAnchor="middle" fontSize="12">
              {r.total_score}
            </text>
            <text x={x} y="178" textAnchor="middle" fontSize="10" fill="#6f8397">
              {r.assessed_at.slice(0, 10)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

import { Alert, App, Button, Card, Input, Select, Space, Tabs } from 'antd';
import { useEffect, useState } from 'react';
import { api, newRequestID } from '../services/api';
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
  RecordList,
  reviewFields,
  SheetForm,
  stateColumn,
  Status,
  useRemote,
  V13,
} from './shared';
import type { Context, Row, Sheet } from './shared';

const reason = field('reason', '本次办理说明', 'note');
const reviewer = field('reviewer', '指定独立审核人');
const rights = choice('rights_basis', '权属', [
  ['Original', '原创'],
  ['Permission', '经授权使用'],
]);
const noPatient = field('no_patient_information', '已核对内容及素材不含可识别患者信息', 'check');
const kinds: [string, string][] = [
  ['Survey', '筹备调研'],
  ['Conference', '学术会议'],
  ['LiveService', '直播服务'],
  ['Content', '宣传内容'],
  ['Video', '课程采集'],
  ['Review', '年度复盘'],
];
const withSeconds = (value: string) => value.replace('T', ' ') + (value.length === 16 ? ':00' : '');

export function Discipline({ ctx }: { ctx: Context }) {
  const [view, setView] = useState('project');
  const [project, selectProject] = useState<Row>();
  const [work, selectWork] = useState<Row>();
  const [revision, selectRevision] = useState<Row>();
  const [course, selectCourse] = useState<Row>();
  const [acceptance, setAcceptance] = useState<Row>();
  const [sheet, setSheet] = useState<Sheet>();
  const [page, setPage] = useState(1);
  useEffect(() => setPage(1), [ctx.search, ctx.company, ctx.department]);
  const q = useRemote(
    () => V13('queue', { ...ctx.scope, page, search: ctx.search }),
    [ctx.company, ctx.department, page, ctx.search, ctx.refresh],
  );
  const p = useRemote(
    () =>
      project
        ? V13('detail', { section: ctx.section, name: project.name, source: 'project' })
        : Promise.resolve(undefined),
    [project?.name, ctx.refresh],
  );
  const w = useRemote(
    () =>
      work
        ? V13('detail', { section: ctx.section, name: work.name, source: 'work' })
        : Promise.resolve(undefined),
    [work?.name, ctx.refresh],
  );
  const r = useRemote(
    () =>
      revision
        ? V13('detail', { section: ctx.section, name: revision.name, source: 'revision' })
        : Promise.resolve(undefined),
    [revision?.name, ctx.refresh],
  );
  const live = useRemote(
    () =>
      project && view === 'courses'
        ? V13('detail', { section: ctx.section, name: project.name, source: 'courses' })
        : Promise.resolve(undefined),
    [project?.name, view, ctx.refresh],
  );
  const courseDetail = useRemote(
    () =>
      course && view === 'courses'
        ? V13('detail', { section: ctx.section, name: course.name, source: 'course' })
        : Promise.resolve(undefined),
    [course?.name, view, ctx.refresh],
  );
  const act = useRemote(
    () =>
      acceptance
        ? V13('detail', { section: ctx.section, name: acceptance.name })
        : Promise.resolve(undefined),
    [acceptance?.name, ctx.refresh],
  );
  const assets = useRemote(
    () =>
      work && view === 'evidence'
        ? api<Row>('discipline_media.get_assets', { work_name: work.name })
        : Promise.resolve(undefined),
    [work?.name, view, ctx.refresh],
  );
  const titles: Record<string, string> = {
    project: '学科服务计划与成果总览',
    team: '学科团队与筹备调研',
    work: '学术会议计划与支持清单',
    evidence: '服务成果交付与验收证据',
    courses: '课程采集与直播观看范围',
    review: '宣传内容与直播发布审核',
    acceptance: '运营服务验收与年度复盘',
  };
  const projectForm = (edit: boolean) =>
    setSheet({
      title: edit ? '学科团队与筹备调研' : '学科服务计划登记',
      action: edit ? 'edit_project' : 'project',
      initial: edit
        ? p.data?.content
        : { starts_on: ctx.start, ends_on: ctx.end, team: [{ user: ctx.user, role: 'Coordinator' }] },
      fields: [
        field('title', '服务计划名称'),
        field('starts_on', '履约开始日期', 'date'),
        field('ends_on', '履约结束日期', 'date'),
        field('objective', '合同范围、阶段与实际服务目标', 'note'),
        field('native_project', '原 ERPNext 项目', 'text', true),
        {
          name: 'team',
          label: '团队人员',
          kind: 'list',
          fields: [
            field('user', '用户账号'),
            choice('role', '项目职责', [
              ['Coordinator', '统筹'],
              ['Editor', '执行'],
              ['Reviewer', '审核'],
              ['Viewer', '查阅'],
            ]),
            field('responsibility', '职责说明', 'text', true),
          ],
        },
      ],
      map: (v) => ({
        name: edit ? project?.name : undefined,
        modified: p.data?.project?.modified,
        content: {
          ...v,
          native_project: v.native_project || '',
          team: (v.team || []).map((x: Row) => ({ ...x, responsibility: x.responsibility || '' })),
        },
      }),
      done: (v) => selectProject(v.project),
    });
  const newWork = (kind: string) =>
    setSheet({
      title: kind === 'Conference' ? '学术会议计划与支持清单' : '团队与调研资料准备',
      action: 'work',
      initial: { kind, due_on: p.data?.project?.ends_on },
      fields: [
        field('title', '事项名称'),
        choice('kind', '成果类型', kinds),
        field('assigned_to', '项目执行人'),
        field('due_on', '完成期限', 'date'),
        field('brief', '筹备、支持、授权及交付清单', 'note'),
        field('native_task', '原 ERPNext 任务', 'text', true),
      ],
      map: (v) => ({ name: project?.name, content: { ...v, native_task: v.native_task || '' } }),
      done: (v) => {
        selectWork(v.work);
        setView(kind === 'Conference' ? 'work' : 'team');
      },
    });
  const revisionForm = () =>
    setSheet({
      title: '服务成果交付与验收证据',
      action: 'revision',
      fields: [
        field('summary', '成果摘要'),
        field('body', '实际完成、交付和授权说明', 'note'),
        field('performed_on', '实际完成日期', 'date', true),
        field('participant_count', '实际参与人数', 'number'),
        rights,
        field('rights_note', '素材权属依据', 'note'),
        noPatient,
        {
          name: 'assets',
          label: '已上传素材',
          kind: 'list',
          fields: [
            choice(
              'asset',
              '原素材',
              (assets.data?.rows || []).map((x: Row) => [x.name, x.title]),
            ),
          ],
        },
      ],
      initial: { participant_count: 0 },
      map: (v) => ({
        name: work?.name,
        content: {
          ...v,
          performed_on: v.performed_on || '',
          assets: (v.assets || []).map((x: Row) => x.asset),
          references: [],
        },
      }),
      done: (v) => {
        selectRevision(v.revision);
        setView('review');
      },
    });
  const courseForm = () =>
    setSheet({
      title: '课程采集与直播观看范围',
      action: 'course',
      fields: [
        field('title', '课程名称'),
        field('presenter', '主讲人'),
        field('summary', '介绍及实际采集计划', 'note'),
        field('starts_at', '计划开课', 'time'),
        field('ends_at', '计划结束', 'time'),
        field('review_due_on', '授权复核期限', 'date'),
        choice('audience', '观看范围', [
          ['Whitelist', '院方白名单'],
          ['Public', '公开'],
        ]),
        rights,
        field('rights_note', '权属依据', 'note'),
        noPatient,
      ],
      map: (v) => ({
        content: {
          ...v,
          project: project?.name,
          work: work?.kind === 'LiveService' ? work.name : '',
          starts_at: withSeconds(v.starts_at),
          ends_at: withSeconds(v.ends_at),
        },
      }),
      done: (v) => selectCourse(v.course),
    });
  const courseAction = (decision: string, title: string, assign = false) =>
    setSheet({
      title,
      action: 'course_transition',
      fields: [reason, ...(assign ? [reviewer] : []), confirmed()],
      map: (v) => ({ ...v, decision, name: course?.name, modified: courseDetail.data?.course?.modified }),
      done: (v) => selectCourse(v.course),
    });
  const accepted = act.data;
  const courseRow = courseDetail.data;
  const before = p.data?.board?.counts;
  return (
    <>
      <Head title={titles[view]} detail={p.data?.project?.title} />
      <Tabs
        activeKey={view}
        onChange={setView}
        items={Object.entries(titles).map(([key, label]) => ({
          key,
          label,
          disabled: key !== 'project' && !project,
        }))}
      />
      {view === 'project' && (
        <>
          <Loading busy={q.busy} error={q.error} retry={q.reload}>
            <RecordList
              ctx={ctx}
              records={q.data || {}}
              title="服务合同范围与履约阶段"
              selected={project?.name}
              onSelect={(row) => {
                selectProject(row);
                selectWork(undefined);
                selectCourse(undefined);
                selectRevision(undefined);
                setAcceptance(undefined);
              }}
            />
            <Space>
              <Button disabled={page <= 1} onClick={() => setPage(page - 1)}>
                上一页
              </Button>
              <Button disabled={!q.data?.has_more} onClick={() => setPage(page + 1)}>
                下一页
              </Button>
            </Space>
          </Loading>
          {project && (
            <Loading busy={p.busy} error={p.error} retry={p.reload}>
              <Cards
                items={[
                  { label: '在办事项', value: before?.open, unit: '项' },
                  { label: '待审核', value: before?.in_review, unit: '项' },
                  { label: '有实际审核证据', value: before?.approved_current, unit: '项' },
                ]}
              />
              <Facts
                title="合同范围与实际履约"
                items={[
                  ['计划名称', p.data?.project?.title],
                  ['项目阶段', <Status value={p.data?.project?.status} />],
                  ['履约期间', p.data?.project?.starts_on + ' 至 ' + p.data?.project?.ends_on],
                  ['合同范围', p.data?.content?.objective],
                  ['原 ERPNext 项目', p.data?.content?.native_project],
                ]}
              />
            </Loading>
          )}
        </>
      )}
      {(view === 'team' || view === 'work' || view === 'evidence') && (
        <>
          <div className="v13-two">
            <Grid
              title="团队与授权职责"
              rows={p.data?.content?.team}
              columns={[
                ['人员', 'user'],
                ['项目职责', 'role'],
                ['分工', 'responsibility'],
              ]}
            />
            <Grid
              title="项目任务及交付清单"
              rows={p.data?.board?.rows}
              columns={[
                ['任务', 'title'],
                ['类型', 'kind'],
                ['责任人', 'assigned_to'],
                ['期限', 'due_on'],
                stateColumn,
              ]}
              selected={work?.name}
              onSelect={(row) => {
                selectWork(row);
                selectRevision(undefined);
              }}
            />
          </div>
          {work && (
            <Facts
              title="实际任务与成果准备"
              items={[
                ['原任务', work.name],
                ['办理内容', w.data?.content?.brief],
                ['最新版本', w.data?.work?.latest_revision],
                ['已审核版本', w.data?.work?.approved_revision],
              ]}
            />
          )}
          {view === 'evidence' && work && (
            <>
              <Grid
                title="已授权的私有素材"
                rows={assets.data?.rows}
                columns={[
                  ['素材', 'title', (row) => <a href={row.url}>{row.title}</a>],
                  ['编号', 'name'],
                  ['媒体类型', 'media_kind'],
                  ['权属说明', 'rights_note'],
                ]}
              />
              {assets.data?.can_upload && <UploadEvidence work={work.name} reload={ctx.reload} />}
              <Grid
                title="成果版本记录"
                rows={w.data?.revisions?.rows}
                columns={[['成果版本', 'name'], ['版本', 'version'], stateColumn, ['审核人', 'reviewed_by']]}
                selected={revision?.name}
                onSelect={(row) => {
                  selectRevision(row);
                  setView('review');
                }}
              />
            </>
          )}
        </>
      )}
      {view === 'review' && (
        <>
          <Grid
            title="成果版本与发布审核"
            rows={w.data?.revisions?.rows}
            columns={[
              ['原成果', 'name'],
              ['版本', 'version'],
              stateColumn,
              ['提交人', 'created_by'],
              ['审核人', 'reviewer'],
            ]}
            selected={revision?.name}
            onSelect={selectRevision}
          />
          {r.data && (
            <Facts
              title="发布范围与授权边界"
              items={[
                ['原成果', r.data?.revision?.name],
                ['素材权属', r.data?.content?.rights_note],
                ['实际日期', r.data?.content?.performed_on],
                ['参加人数', r.data?.content?.participant_count],
                ['复核依据有效', r.data?.source_current ? '已核验' : '待重新核验'],
                ['审核记录', r.data?.revision?.review_note],
              ]}
            />
          )}
        </>
      )}
      {view === 'courses' && (
        <>
          <Grid
            title="计划课程与实际直播"
            rows={live.data?.rows}
            columns={[
              ['课程', 'title'],
              ['观看范围', 'audience'],
              ['计划开始', 'starts_at'],
              ['已接收片段', 'segment_count'],
              stateColumn,
            ]}
            selected={course?.name}
            onSelect={selectCourse}
          />
          {courseRow && (
            <Facts
              title="原课程及实际发布证据"
              items={[
                ['课程编号', courseRow.course.name],
                ['实际开始', courseRow.course.started_at],
                ['实际结束', courseRow.course.ended_at],
                ['观看范围', courseRow.content.audience === 'Public' ? '公开' : '白名单'],
                ['发布依据', courseRow.course.review_note],
                ['授权到期', courseRow.content.review_due_on],
                ['回放审核', courseRow.course.replay_reviewed_at],
              ]}
            />
          )}
        </>
      )}
      {view === 'acceptance' && (
        <>
          <RecordList
            ctx={ctx}
            records={{ rows: p.data?.acceptance }}
            title="验收结论与年度复盘"
            onSelect={setAcceptance}
            selected={acceptance?.name}
          />
          {accepted && (
            <>
              <Grid
                title="实际完成与交付证据链"
                rows={accepted.content?.deliverables}
                columns={[
                  ['原成果', 'title'],
                  ['类型', 'kind'],
                  ['审核版本', 'revision'],
                  ['实际完成', 'performed_on'],
                ]}
              />
              <Facts
                title="验收结论与调研补交任务"
                items={[
                  ['验收依据', accepted.content?.reason],
                  ['结论', accepted.content?.conclusion],
                  ['补交任务', accepted.content?.followup],
                  ['状态', <Status value={accepted.status} />],
                ]}
              />
            </>
          )}
          <Grid title="项目履约操作留痕" rows={p.data?.history?.rows} columns={eventColumns} />
        </>
      )}
      <Footer>
        {view === 'project' && (
          <>
            <Button type="primary" disabled={!q.data?.can_create} onClick={() => projectForm(false)}>
              登记服务计划
            </Button>
            <Button disabled={!project} onClick={() => setView('team')}>
              团队与调研
            </Button>
            <Button disabled={!p.data?.board?.can_create} onClick={() => newWork('Conference')}>
              创建学术会议
            </Button>
            <Button disabled={!project} onClick={() => setView('courses')}>
              课程与直播
            </Button>
            {p.data?.project?.status === 'Draft' && (
              <Button
                disabled={!p.data?.can_manage}
                onClick={() =>
                  setSheet({
                    title: '确认服务计划启用',
                    action: 'activate_project',
                    fields: [reason, confirmed()],
                    map: (v) => ({ ...v, name: project?.name, modified: p.data?.project.modified }),
                  })
                }
              >
                启用服务计划
              </Button>
            )}
          </>
        )}
        {(view === 'team' || view === 'work') && (
          <>
            <Button disabled={!p.data?.can_manage} onClick={() => projectForm(true)}>
              调整团队与合同范围
            </Button>
            <Button
              type="primary"
              disabled={!p.data?.board?.can_create}
              onClick={() => newWork(view === 'team' ? 'Survey' : 'Conference')}
            >
              新增本次计划
            </Button>
            <Button disabled={!work} onClick={() => setView('evidence')}>
              查看素材与实际交付
            </Button>
          </>
        )}
        {view === 'evidence' && (
          <Button type="primary" disabled={!w.data?.can_edit} onClick={revisionForm}>
            保存成果版本
          </Button>
        )}
        {view === 'review' && (
          <>
            <Button
              disabled={!r.data?.can_submit}
              onClick={() =>
                setSheet({
                  title: '提交发布审核',
                  action: 'review_revision',
                  fields: [reviewer, confirmed()],
                  map: (v) => ({
                    ...v,
                    name: revision?.name,
                    modified: r.data?.revision?.modified,
                    decision: 'submit',
                  }),
                })
              }
            >
              提交独立审核
            </Button>
            <Button
              disabled={!r.data?.can_review}
              type="primary"
              onClick={() =>
                setSheet({
                  title: '核对发布范围与审核结论',
                  action: 'review_revision',
                  fields: reviewFields,
                  map: (v) => ({
                    ...v,
                    name: revision?.name,
                    modified: r.data?.revision?.modified,
                    decision: v.decision.toLowerCase(),
                  }),
                })
              }
            >
              办理审核
            </Button>
            <Button disabled={r.data?.revision?.status !== 'Approved'} onClick={() => setView('acceptance')}>
              进入成果验收
            </Button>
          </>
        )}
        {view === 'courses' && (
          <>
            <Button type="primary" disabled={!p.data?.board?.can_create} onClick={courseForm}>
              登记课程
            </Button>
            {courseRow?.can_submit && (
              <Button onClick={() => courseAction('submit', '提交直播发布审核', true)}>提交发布审核</Button>
            )}
            {courseRow?.can_review && courseRow.course.status === 'In Review' && (
              <Button
                onClick={() =>
                  setSheet({
                    title: '直播发布与观看范围审核',
                    action: 'course_transition',
                    fields: reviewFields,
                    map: (v) => ({
                      ...v,
                      name: course?.name,
                      modified: courseRow.course.modified,
                      decision: v.decision.toLowerCase(),
                    }),
                  })
                }
              >
                办理发布审核
              </Button>
            )}
            {courseRow?.can_start && (
              <Button onClick={() => courseAction('start', '核对原授权并开启直播')}>开启直播</Button>
            )}
            {courseRow?.can_finish && (
              <Button onClick={() => courseAction('finish', '核对实际采集后结束直播')}>结束直播</Button>
            )}
            {courseRow?.can_publish_replay && (
              <Button onClick={() => courseAction('publish_replay', '独立回放发布审核')}>发布回放</Button>
            )}
            {courseRow?.can_manage && courseRow.content.audience === 'Whitelist' && (
              <Button
                onClick={() =>
                  setSheet({
                    title: '授权指定观看人员',
                    action: 'grant_viewer',
                    fields: [
                      field('user', '院方账号'),
                      field('valid_until', '授权截止', 'time'),
                      reason,
                      confirmed(),
                    ],
                    map: (v) => ({ ...v, name: course?.name, valid_until: withSeconds(v.valid_until) }),
                  })
                }
              >
                维护白名单
              </Button>
            )}
          </>
        )}
        {view === 'acceptance' && (
          <>
            <Button
              type="primary"
              disabled={!p.data?.can_manage}
              onClick={() =>
                setSheet({
                  title: '提交实际成果验收',
                  action: 'acceptance',
                  fields: [
                    {
                      name: 'revisions',
                      kind: 'list',
                      label: '已审核成果版本',
                      fields: [field('name', '原版本编号')],
                    },
                    reason,
                    reviewer,
                    confirmed(),
                  ],
                  initial: { revisions: revision ? [{ name: revision.name }] : [] },
                  map: (v) => ({
                    ...v,
                    project: project?.name,
                    revisions: (v.revisions || []).map((x: Row) => x.name),
                  }),
                  done: setAcceptance,
                })
              }
            >
              提交验收
            </Button>
            {accepted?.status === 'Pending Review' && (
              <Button
                disabled={accepted.reviewer !== ctx.user}
                onClick={() =>
                  setSheet({
                    title: '运营服务验收与年度复盘',
                    action: 'review_acceptance',
                    fields: [
                      ...reviewFields,
                      field('assignee', '补交任务责任人', 'text', true),
                      field('due_on', '补交期限', 'date', true),
                    ],
                    map: (v) => ({ ...v, name: accepted.name, modified: accepted.modified }),
                  })
                }
              >
                保存验收结论
              </Button>
            )}
          </>
        )}
      </Footer>
      {sheet && <SheetForm ctx={ctx} sheet={sheet} onClose={() => setSheet(undefined)} />}
    </>
  );
}

function UploadEvidence({ work, reload }: { work: string; reload: () => void }) {
  const [file, setFile] = useState<File>();
  const [rights, setRights] = useState('');
  const [basis, setBasis] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const { message } = App.useApp();
  const upload = async () => {
    if (!file || !rights || !basis.trim() || !confirmed) return;
    setBusy(true);
    try {
      const payload = new FormData();
      for (const [key, value] of Object.entries({
        work_name: work,
        rights_basis: rights,
        rights_note: basis,
        no_patient_information: 'true',
        request_id: newRequestID(),
        file,
      }))
        payload.set(key, value);
      const token = document.querySelector<HTMLMetaElement>('meta[name="frappe-csrf-token"]')?.content || '';
      const response = await fetch('/api/method/rehab.discipline_media.upload', {
        method: 'POST',
        body: payload,
        headers: { 'X-Frappe-CSRF-Token': token },
      });
      if (!response.ok) throw new Error('素材未通过授权、类型或内容校验，请核对后重试。');
      setFile(undefined);
      setConfirmed(false);
      reload();
      message.success('私有素材已登记');
    } catch (e) {
      message.error(e instanceof Error ? e.message : '上传未完成');
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card title="上传实际成果或会议材料" size="small">
      <Space wrap>
        <Input type="file" aria-label="选择证据文件" onChange={(e) => setFile(e.target.files?.[0])} />
        <Select
          aria-label="素材权属"
          value={rights || undefined}
          placeholder="选择素材权属"
          onChange={setRights}
          options={[
            { value: 'Original', label: '原创' },
            { value: 'Permission', label: '经授权' },
          ]}
        />
        <Input
          aria-label="权属依据"
          placeholder="权属依据"
          value={basis}
          onChange={(e) => setBasis(e.target.value)}
        />
        <label>
          <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />{' '}
          已完成患者信息核验
        </label>
        <Button
          type="primary"
          loading={busy}
          disabled={!file || !rights || !basis.trim() || !confirmed}
          onClick={upload}
        >
          上传私有证据
        </Button>
      </Space>
    </Card>
  );
}

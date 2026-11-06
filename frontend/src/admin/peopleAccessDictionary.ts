import type { AdminAction, AdminColumn, AdminField, AdminPanel, AdminScreen, AdminView } from './types';

// V11 12-01..03: 28 business states and all 43 documented views. The field
// definitions describe forms; every displayed record comes from scoped APIs.
const c = (key: string, title: string, status = false): AdminColumn => ({ key, title, status });
const f = (
  key: string,
  label: string,
  type: Exclude<AdminField, string>['type'] = 'text',
  required = false,
  options?: string[],
): AdminField => ({ key, label, type, required, options });
const nav = (
  label: string,
  to: string,
  primary = false,
  defaults?: Record<string, unknown>,
): AdminAction => ({ label, action: 'navigate', to, primary, defaults });
const cmd = (label: string, action: AdminAction['action'], to?: string, primary = false): AdminAction => ({
  label,
  action,
  to,
  primary,
  ...([
    'approve',
    'return',
    'activate',
    'revoke',
    'download',
    'assign',
    'start',
    'feedback',
    'verify',
  ].includes(action)
    ? { requires: 'record' as const }
    : {}),
});
const form = (title: string, fields: AdminField[], note?: string): AdminPanel => ({
  title,
  type: 'form',
  fields,
  note,
});
const facts = (title: string, fields: AdminField[], dataset = 'context'): AdminPanel => ({
  title,
  type: 'facts',
  fields,
  dataset,
});
const table = (title: string, dataset: string, columns: AdminColumn[], note?: string): AdminPanel => ({
  title,
  type: 'table',
  dataset,
  columns,
  note,
});
const v = (key: string, title: string, main: AdminPanel, side?: AdminPanel): AdminView => ({
  key,
  title,
  main,
  side,
});
const timeline = (title: string): AdminPanel => ({ title, type: 'timeline', dataset: 'events' });
const sourceColumns = [c('object', '对象'), c('source', '来源'), c('handling', '本次处理')];
const checkColumns = [c('item', '核验项'), c('source', '来源'), c('status', '结果', true)];
const outcomeColumns = [c('item', '核对项'), c('scope', '适用范围'), c('result', '结果', true)];
const approvalSteps = ['载入对象', '审核意见', '处理回执'];
const reviewChoices = (accept: string) => [
  { value: 'approve', label: accept },
  { value: 'return', label: '退回修改' },
];
const reviewNote = '同意与退回互斥。切换结论须重新填写本次意见；历史证据和其他审核人的已提交意见持续保留。';
const reviewFields = (label = '审核意见'): AdminField[] => [
  f('review_decision', '审核结论', 'select', true),
  f('review_comment', label, 'textarea', true),
];

export const screensA: AdminScreen[] = [
  {
    id: '12-01-01',
    title: '组织与人员',
    kind: 'organization',
    layout: 'list',
    source: 'staff',
    mode: 'native',
    tree: 'organization',
    filterLabels: ['人员', '账号状态', '岗位'],
    views: [
      v(
        'staff',
        '人员清单',
        table('人员清单', 'rows', [
          c('name', '人员号'),
          c('practitioner_name', '姓名'),
          c('position', '岗位'),
          c('team_name', '治疗组'),
          c('account_enabled', '账号', true),
          c('qualification_status', '资质', true),
        ]),
      ),
    ],
    actions: [
      nav('维护组织与治疗组', '12-01-02', true),
      nav('新增人员账号', '12-01-03'),
      nav('人员资质', '12-01-05'),
      nav('调岗或停用账号', '12-01-07'),
    ],
    note: '外部权威组织名称与编码保留来源。组织维护权限与患者调阅、临床签署和收费权限分别授权。',
  },
  {
    id: '12-01-02',
    title: '院区科室与治疗组维护',
    kind: 'organization',
    layout: 'form',
    defaults: { target_doctype: 'Rehab Therapy Team' },
    views: [
      v(
        'group',
        '业务分组',
        form('业务分组', [
          f('company', '院区', 'select', true),
          f('department', '上级组织', 'select', true),
          f('label', '组名称', 'text', true),
          f('code', '本地组编码', 'text', true),
          f('valid_from', '启用日期', 'datetime', true),
          f('responsible', '组负责人', 'select', true),
        ]),
        table('组织来源与维护范围', 'sources', sourceColumns),
      ),
      v(
        'members',
        '成员与生效范围',
        form('成员与生效范围', ['members']),
        facts('当前对象', [
          f('company', '院区'),
          f('department', '上级组织'),
          'label',
          f('code', '本地组编码'),
          f('valid_from', '启用日期'),
          f('responsible', '组负责人'),
        ]),
      ),
    ],
    actions: [cmd('保存业务分组', 'apply_master', '12-01-01', true), nav('配置患者范围', '12-02-04')],
    note: '本地组编码与原生组织名称分别保留；原生科室名称作为来源标识，不原地更名。成员须为有效人员，移动前核对在途任务，历史归属持续保留。',
  },
  {
    id: '12-01-03',
    title: '人员入职与账号登记',
    kind: 'onboarding',
    layout: 'form',
    views: [
      v(
        'registration',
        '入职登记',
        form('入职登记', [
          f('employee_number', '人员号', 'text', true),
          f('employee', '关联已有员工档案（可选）', 'select'),
          f('full_name', '姓名', 'text', true),
          f('department', '所属科室', 'select', true),
          f('position', '岗位', 'text', true),
          f('email', '统一账号', 'text', true),
          f('valid_from', '生效日期', 'datetime', true),
          'source_system',
          'evidence_reference',
        ]),
        table('身份绑定核验', 'identity_checks', checkColumns),
      ),
    ],
    actions: [cmd('确认统一身份绑定', 'apply_master', '12-01-04', true), nav('登记岗位资质', '12-01-05')],
    note: '一个在用统一账号只绑定一名人员。人员号独立保留；可关联有权读取的有效员工档案。未关联时人事来源为待关联，不表示已完成人事同步。登记不自动授予临床签署或费用修改权。',
  },
  {
    id: '12-01-04',
    title: '统一身份绑定冲突与纠正',
    kind: 'identity',
    layout: 'detail',
    views: [
      v(
        'conflict',
        '绑定信息对照',
        table('绑定信息对照', 'identity_conflicts', [
          c('field', '字段'),
          c('existing', '已有绑定'),
          c('requested', '本次申请'),
        ]),
        facts('核实绑定来源', ['user', 'staff', 'source_system', 'evidence_reference', 'reason']),
      ),
      v(
        'correction',
        '身份纠正材料',
        form('身份纠正材料', ['staff', 'user', 'external_id', 'evidence_reference', 'reason']),
        table('核实记录', 'identity_corrections', [
          c('step', '核实步骤'),
          c('evidence', '所需依据'),
          c('status', '处理', true),
        ]),
      ),
    ],
    actions: [
      nav('返回核实账号', '12-01-03', true),
      nav('查看身份接口', '12-05-08'),
      cmd('保存身份核实材料', 'save'),
      cmd('确认已核实身份绑定', 'apply_master', '12-01-08'),
    ],
    note: '纠正须有来源证据并保留旧映射；不得覆盖历史签署身份或接管已有账号。',
  },
  {
    id: '12-01-05',
    title: '人员资质与可执行项目',
    kind: 'qualification',
    layout: 'detail',
    source: 'shifts',
    views: [
      v(
        'projects',
        '项目执行范围',
        table('项目执行范围', 'qualifications', [
          c('therapy_type', '项目'),
          c('scope', '资质要求'),
          c('status', '当前处理', true),
        ]),
        facts('资格档案', [
          f('name', '档案号'),
          'staff',
          'department',
          'valid_from',
          'valid_to',
          f('status', '核验状态'),
        ]),
      ),
      v(
        'renewal',
        '续期核验材料',
        form('续期核验材料', [
          'staff',
          'therapy_type',
          'valid_from',
          'valid_to',
          'evidence_reference',
          'scope',
        ]),
        table('核验材料与影响', 'qualification_evidence', [
          c('item', '材料'),
          c('reference', '检查重点'),
          c('status', '状态', true),
        ]),
      ),
    ],
    actions: [nav('查看受影响任务', '12-01-06', true), cmd('提交续期核验', 'submit', '12-01-08')],
    note: '资质有效期须覆盖实际执行时间。上传材料不等于已通过专业核验。',
  },
  {
    id: '12-01-06',
    title: '资质过期对排程影响',
    kind: 'qualification',
    layout: 'detail',
    views: [
      v(
        'impact',
        '排程影响清单',
        table('排程影响清单', 'impact', [
          c('name', '任务号'),
          c('starts_at', '日期'),
          c('status', '处理状态', true),
        ]),
        facts('待处理任务', ['staff', f('valid_to', '失效时间'), 'scope']),
      ),
    ],
    actions: [nav('进入任务改派', '/rehab/04/01', true), nav('回到资质核验', '12-01-05')],
    note: '资质失效不删除已完成记录；未来安排须重新匹配合格人员。',
  },
  {
    id: '12-01-07',
    title: '调岗或停用账号影响确认',
    kind: 'staff_change',
    layout: 'form',
    steps: ['载入对象', '停用前核对', '处理回执'],
    views: [
      v(
        'precheck',
        '停用前核对',
        table('交接影响', 'staff_change_impact', [
          c('item', '事项'),
          c('before', '停用前'),
          c('after', '生效后'),
        ]),
        form('停用前核对', [
          'staff',
          'change_type',
          'valid_from',
          f('target_department', '调岗目标科室', 'select', true),
          'responsible',
          'scope',
          'reason',
        ]),
      ),
      v(
        'handoff',
        '接收与生效安排',
        table('接收与生效安排', 'staff_change_handoff', [
          c('object', '交接对象'),
          c('route', '接收路径'),
          c('result', '处理结果', true),
        ]),
        facts('当前对象', [
          'staff',
          'change_type',
          'valid_from',
          f('target_department', '调岗目标科室'),
          'responsible',
          'scope',
        ]),
      ),
    ],
    actions: [
      cmd('确认并生成交接', 'staff_change_prepare', '12-01-08', true),
      { label: '取消', action: 'cancel', to: '12-01-01' },
    ],
    note: '保留原医嘱和签名责任人；按生效时间处理账号与在途交接，调岗不自动继承全部患者范围。',
  },
  {
    id: '12-01-08',
    title: '人员变更与资格审核历史',
    kind: 'history',
    layout: 'timeline',
    mode: 'events',
    views: [
      v(
        'history',
        '变更记录',
        timeline('变更记录'),
        facts('生效记录', ['staff', 'department', 'valid_from', 'valid_to', 'status', 'scope']),
      ),
    ],
    actions: [
      nav('查看交接任务', '/rehab/04/04', true),
      nav('查看权限审计', '12-06-02'),
      nav('返回人员清单', '12-01-01'),
    ],
    note: '计划生效、实际生效和资格审核分别留痕。续期核验后仍须复核受影响的排程。',
  },
  {
    id: '12-01-09',
    title: '医院账号登录与认证异常',
    kind: 'authentication',
    layout: 'login',
    views: [
      v(
        'login',
        '医院账号登录',
        facts('医院账号登录', [f('account', '本人账号'), f('error_code', '本人登录错误')], 'authentication'),
      ),
      v(
        'help',
        '核实指引',
        table('核实指引', 'authentication_help', [c('item', '核实项'), c('description', '本人可见信息')]),
      ),
      v(
        'reauth',
        '重新认证',
        table('重新认证', 'authentication_recheck', [c('item', '核实项'), c('description', '重新登录前')]),
      ),
    ],
    actions: [
      nav('重新登录', '/login?redirect-to=%2Frehab%2F12%2F01', true),
      nav('查看核实指引', '12-01-09'),
    ],
    note: '保留医院 Frappe 登录。仅展示本人认证结果和公开核实指引，不输出凭据或业务数据。',
  },
  {
    id: '12-02-01',
    title: '角色与权限',
    kind: 'role_profile',
    layout: 'list',
    source: 'roles',
    mode: 'native',
    filterLabels: ['角色名称', '角色类别', '生效状态'],
    listTabs: [
      { key: 'roles', title: '岗位角色', dataset: 'role_profiles', mode: 'records', kinds: ['role_profile'] },
      { key: 'native_roles', title: '已发布原生角色', dataset: 'rows', source: 'roles', mode: 'native' },
      { key: 'temporary', title: '临时授权', dataset: 'rows', mode: 'records', kinds: ['temporary_access'] },
      { key: 'cover', title: '代班授权', dataset: 'rows', mode: 'records', kinds: ['cover_access'] },
      {
        key: 'grants',
        title: '授权记录',
        dataset: 'rows',
        mode: 'records',
        kinds: ['temporary_access', 'cover_access', 'export_permission'],
      },
    ],
    views: [
      v(
        'roles',
        '岗位角色',
        table('角色清单', 'rows', [
          c('name', '角色'),
          c('responsibility', '职责'),
          c('scope', '数据范围'),
          c('revision', '版本'),
          c('status', '状态', true),
        ]),
      ),
    ],
    actions: [
      nav('创建或复制角色', '12-02-02', true),
      nav('功能与操作权限', '12-02-03'),
      nav('数据范围', '12-02-04'),
      nav('临时授权', '12-02-06'),
    ],
    note: '功能、数据和输出权限分别配置。可授予范围由服务端核验，系统管理角色不自动获得临床签署或收费变更权。',
  },
  {
    id: '12-02-02',
    title: '角色基本信息与职责',
    kind: 'role_profile',
    layout: 'form',
    views: [
      v(
        'role',
        '角色定义',
        form('角色定义', [
          f('role_name', '角色名称', 'text', true),
          f('role_code', '角色编码', 'text', true),
          f('copy_from', '复制来源', 'select'),
          f('department', '所属科室', 'select'),
          f('responsibility', '岗位职责', 'textarea', true),
          f('valid_from', '计划生效日', 'datetime', true),
        ]),
        table('复制来源核对', 'role_copy_sources', [
          c('dimension', '配置项'),
          c('source', '来源'),
          c('status', '审核状态', true),
        ]),
      ),
    ],
    actions: [
      cmd('配置功能权限', 'save', '12-02-03', true),
      { label: '取消', action: 'cancel', to: '12-02-01' },
    ],
    note: '复制结果为待审核草稿，须填写新的角色名称和唯一角色编码。未发布草稿不可分配给业务账号。',
  },
  {
    id: '12-02-03',
    title: '菜单与操作权限矩阵',
    kind: 'role_profile',
    layout: 'form',
    views: [
      v(
        'matrix',
        '功能权限矩阵',
        { title: '功能权限矩阵', type: 'matrix', dataset: 'matrix', fields: ['matrix'] },
        facts('菜单与操作', ['role_name', 'role_code', 'status', 'scope']),
      ),
    ],
    actions: [cmd('配置数据范围', 'save', '12-02-04', true), cmd('返回角色信息', 'save', '12-02-02')],
    note: '菜单可见不自动授予新增、执行、审核或签署。敏感动作须分别核验授权依据。',
  },
  {
    id: '12-02-04',
    title: '患者科室范围与敏感字段',
    kind: 'role_profile',
    layout: 'form',
    views: [
      v(
        'scope',
        '患者与字段',
        form('患者与字段', [
          f('company', '院区', 'select'),
          f('department', '科室', 'select'),
          f('team', '治疗组', 'text'),
          f('scope_mode', '数据范围模式', 'select', true, ['existing_native']),
          f('scope', '患者集合与业务说明', 'textarea', true),
          f('cross_department', '跨科室说明', 'textarea'),
          f('sensitive_fields', '敏感字段', 'textarea'),
          'grant_scope',
        ]),
        table('字段可见性', 'field_scope', [
          c('field', '字段'),
          c('scope', '可见范围'),
          c('display', '展示'),
        ]),
      ),
    ],
    actions: [cmd('配置导出打印', 'save', '12-02-05', true), cmd('查看授权影响', 'save', '12-02-10')],
    note: '数据范围沿用已生效的原生权限与康复逐次业务守卫，患者集合文字仅是业务说明。自定义跨科室、字段脱敏及打印范围尚不能由此角色配置生效；须通过临时或代班授权限定实际范围。',
  },
  {
    id: '12-02-05',
    title: '导出与打印独立授权',
    kind: 'role_profile',
    layout: 'form',
    views: [
      v(
        'output',
        '输出权限',
        { title: '输出权限', type: 'matrix', dataset: 'output_matrix', fields: ['matrix'] },
        form('导出与打印', [
          f('role_name', '岗位角色', 'text', true),
          f('purpose', '用途', 'textarea', true),
          f('output_scope', '字段范围', 'textarea'),
          f('print_scope', '打印限制', 'textarea'),
        ]),
      ),
    ],
    actions: [cmd('提交权限审核', 'submit', '12-02-10', true), cmd('返回数据范围', 'save', '12-02-04')],
    note: '查看、导出和打印分别授予；输出必须受患者、科室、字段和文书授权共同限制。',
  },
  {
    id: '12-02-06',
    title: '临时跨科室授权申请',
    kind: 'temporary_access',
    layout: 'form',
    views: [
      v(
        'request',
        '申请临时授权',
        form('申请临时授权', [
          'staff',
          'purpose',
          'scope',
          'grant_scope',
          'valid_from',
          'valid_to',
          'sensitive_fields',
          'output_scope',
        ]),
        table('申请范围', 'grant_scope', [
          c('dimension', '维度'),
          c('requested', '申请内容'),
          c('boundary', '边界'),
        ]),
      ),
    ],
    actions: [
      cmd('提交临时授权审核', 'submit', '12-02-08', true),
      { label: '取消申请', action: 'cancel', to: '12-02-01' },
    ],
    note: '仅申请明确对象、动作和时段。开始时间早于结束时间，不得无限期授权。',
  },
  {
    id: '12-02-07',
    title: '代班授权与责任任务范围',
    kind: 'cover_access',
    layout: 'form',
    views: [
      v(
        'scope',
        '代班范围',
        form('代班范围', [
          'staff',
          f('responsible', '原责任人', 'select', true),
          'valid_from',
          'valid_to',
          'scope',
          'purpose',
          'grant_scope',
        ]),
        table('指定任务', 'tasks', [c('task', '任务号'), c('responsible', '原责任人'), c('scope', '范围')]),
      ),
      v(
        'tasks',
        '责任任务明细',
        form('责任任务明细', ['tasks']),
        facts('当前对象', ['staff', 'responsible', 'valid_from', 'valid_to', 'scope']),
      ),
    ],
    actions: [cmd('提交代班审核', 'submit', '12-02-11', true), nav('查看交接业务', '/rehab/04/04')],
    note: '代班授权不替代业务交接。须以本人身份接收、操作和签署。',
  },
  {
    id: '12-02-08',
    title: '临时协作授权影响与审批',
    kind: 'temporary_access',
    layout: 'review',
    steps: approvalSteps,
    reviewChoices: reviewChoices('同意限定范围授权'),
    views: [
      v(
        'review',
        '审核意见',
        table('授权影响', 'grant_impact', [
          c('dimension', '维度'),
          c('before', '授权前'),
          c('after', '本次授权后'),
        ]),
        form('审核意见', [f('scope', '申请对象'), f('valid_to', '截止时间'), ...reviewFields('审核说明')]),
      ),
      v(
        'boundary',
        '结论与授权边界',
        table('结论与授权边界', 'grant_boundary', [
          c('item', '审核项'),
          c('review', '当前选择'),
          c('scope', '生效点'),
        ]),
        facts('当前对象', ['scope', 'valid_to', 'review_decision', 'review_comment']),
      ),
    ],
    actions: [cmd('确认授权', 'approve', '12-02-09', true), cmd('退回修改', 'return', '12-02-01')],
    note: reviewNote,
  },
  {
    id: '12-02-09',
    title: '授权记录到期与撤销',
    kind: 'temporary_access',
    layout: 'detail',
    mode: 'records',
    kinds: ['temporary_access', 'cover_access', 'export_permission'],
    views: [
      v(
        'grants',
        '授权记录',
        table('授权记录', 'grant_records', [
          c('name', '授权号'),
          c('scope', '范围'),
          c('status', '状态', true),
        ]),
        facts('授权详情', [
          'purpose',
          'scope',
          'valid_from',
          'valid_to',
          f('revoked_at', '实际撤销时间'),
          f('expired_at', '实际到期时间'),
        ]),
      ),
    ],
    actions: [
      { ...cmd('确认撤销所选授权', 'revoke', '12-02-01', true), danger: true },
      nav('查看授权审计', '12-06-02'),
    ],
    note: '只撤销选中授权，保留该人员其他合法权限。到期与主动撤销分别记录。',
  },
  {
    id: '12-02-10',
    title: '岗位角色权限发布审核',
    kind: 'role_profile',
    layout: 'review',
    steps: ['载入对象', '发布审核', '处理回执'],
    reviewChoices: reviewChoices('同意限定范围发布角色'),
    views: [
      v(
        'review',
        '发布审核',
        table('发布范围核对', 'role_impact', [
          c('dimension', '维度'),
          c('change', '本次发布'),
          c('assignment', '分配方式'),
        ]),
        form('发布审核', ['role_name', 'valid_from', ...reviewFields()]),
      ),
      v(
        'assignment',
        '发布与人员分配',
        table('发布与人员分配', 'role_assignment', [
          c('item', '审核块'),
          c('conclusion', '当前结论'),
          c('next', '后续处理'),
        ]),
        facts('当前对象', ['role_name', 'valid_from', 'review_decision', 'review_comment']),
      ),
    ],
    actions: [cmd('发布角色配置', 'approve', '12-02-01', true), cmd('退回角色修改', 'return', '12-02-02')],
    note: reviewNote,
  },
  {
    id: '12-02-11',
    title: '代班授权审批与责任确认',
    kind: 'cover_access',
    layout: 'review',
    steps: ['载入对象', '责任确认', '处理回执'],
    reviewChoices: reviewChoices('同意指定任务代班'),
    views: [
      v(
        'review',
        '责任确认',
        table('代班责任', 'cover_responsibility', [
          c('item', '事项'),
          c('actor', '操作身份'),
          c('requirement', '记录要求'),
        ]),
        form('责任确认', ['scope', 'valid_from', 'valid_to', ...reviewFields()]),
      ),
      v(
        'handoff',
        '本人操作与交接',
        table('本人操作与交接', 'cover_checks', outcomeColumns),
        facts('当前对象', ['scope', 'valid_from', 'valid_to', 'review_decision', 'review_comment']),
      ),
    ],
    actions: [cmd('批准代班授权', 'approve', '12-02-09', true), cmd('退回代班申请', 'return', '12-02-07')],
    note: reviewNote,
  },
  {
    id: '12-03-01',
    title: '基础字典',
    kind: 'dictionary',
    layout: 'list',
    source: 'therapy_types',
    mode: 'native',
    tree: 'dictionary',
    filterLabels: ['字典名称', '权威来源', '生效状态'],
    views: [
      v(
        'categories',
        '字典分类',
        table('字典分类', 'dictionary_categories', [
          c('category', '分类'),
          c('authority', '权威来源'),
          c('local_scope', '本地维护'),
          c('status', '状态', true),
        ]),
      ),
    ],
    actions: [
      nav('临床项目编码', '12-03-02', true),
      nav('经络穴位字典', '12-03-03'),
      nav('资源字典', '12-03-04'),
      nav('主数据映射', '12-03-05'),
    ],
    note: '权威来源与本地维护字段分别显示；治疗、收费和医保编码独立关联。',
  },
  {
    id: '12-03-02',
    title: '诊断与康复项目编码维护',
    kind: 'dictionary',
    layout: 'form',
    defaults: { target_doctype: 'Therapy Type' },
    views: [
      v(
        'project',
        '项目属性',
        form('项目属性', [
          f('code', '项目编码', 'text', true),
          f('label', '名称', 'text', true),
          f('target_doctype', '所属分类', 'select', true, ['Diagnosis', 'Therapy Type']),
          f('unit', '计量单位', 'text', true),
          f('item_code', '原生服务项编码', 'text', true),
          f('item_group', '原生服务项分组', 'select', true),
          'duration',
          'authority',
          'source_reference',
          'source_version',
          f('valid_from', '生效日期', 'datetime', true),
        ]),
        table('编码关系', 'code_relations', [
          c('type', '编码类型'),
          c('code', '编码或状态'),
          c('entry', '维护入口'),
        ]),
      ),
      v(
        'impact',
        '属性变更影响',
        table('属性变更影响', 'dictionary_impact', [
          c('object', '引用对象'),
          c('change', '变更生效后'),
          c('history', '历史处理'),
        ]),
        facts('当前对象', ['code', 'label', 'target_doctype', 'unit', 'authority', 'valid_from']),
      ),
    ],
    actions: [cmd('提交字典审核', 'submit', '12-03-07', true), nav('查看收费映射', '/rehab/08/03')],
    note: '本地项目编码与原生名称分别保留。诊断、科室和治疗项目的原生名称是来源标识，改名须新建版本并保留旧映射。单位变更须核对引用，不将诊断或治疗编码直接作为收费编码。',
  },
  {
    id: '12-03-03',
    title: '中医分类经络与穴位字典',
    kind: 'dictionary',
    layout: 'form',
    source: 'acupoints',
    defaults: { target_doctype: 'Rehab Acupoint' },
    views: [
      v(
        'acupoints',
        '中医目录条目',
        form('中医目录条目', [
          f('entry_kind', '所属分类', 'select', true, ['中医项目', '经络', '体穴', '耳穴']),
          f('label', '条目名称', 'text', true),
          f('meridian', '所属经络'),
          f('code', '标准编码', 'text', true),
          f('location', '定位说明', 'textarea'),
          f('authority', '目录来源', 'select', true, ['Local', '国家标准', '行业规范']),
          'source_reference',
          'source_version',
        ]),
        table('关联内容', 'references', [c('item', '引用项'), c('source', '来源'), c('handling', '处理')]),
      ),
      v(
        'references',
        '来源与模板引用',
        table('来源与模板引用', 'acupoint_references', [
          c('item', '资料'),
          c('reference', '引用内容'),
          c('responsible', '维护责任'),
        ]),
        facts('当前对象', [
          'entry_kind',
          'label',
          'meridian',
          'code',
          'location',
          'authority',
          'source_reference',
        ]),
      ),
    ],
    actions: [
      cmd('提交中医字典审核', 'submit', '12-03-07', true),
      nav('查看中医记录模板', '/rehab/11/02?state=11-02-05'),
    ],
    note: '分类采用院方目录；经络、穴位及定位依据须经专业来源核验，不提供治疗选穴建议。',
  },
  {
    id: '12-03-04',
    title: '设备场地与容量字典',
    kind: 'dictionary',
    layout: 'form',
    source: 'resources',
    defaults: { target_doctype: 'Rehab Resource' },
    views: [
      v(
        'resource',
        '资源配置',
        form('资源配置', [
          'code',
          'label',
          'resource_type',
          f('company', '所属院区', 'select', true),
          f('department', '场地', 'select', true),
          f('capacity', '并发容量', 'number', true),
          f('unit', '计量单位', 'text', true),
          f('valid_from', '生效日期', 'datetime', true),
          'native_service_unit',
          'source_reference',
        ]),
        table('关联资源', 'resource_references', [
          c('resource', '资源'),
          c('constraint', '约束依据'),
          c('impact', '影响'),
        ]),
      ),
      v(
        'impact',
        '未来排程影响',
        table('未来排程影响', 'resource_impact', [
          c('object', '核对对象'),
          c('evaluation', '评估内容'),
          c('handling', '处理'),
        ]),
        facts('当前对象', ['resource_type', 'company', 'department', 'capacity', 'unit', 'valid_from']),
      ),
    ],
    actions: [cmd('查看变更影响', 'save', '12-03-07', true), nav('查看设备资产', '/rehab/10/01')],
    note: '容量须有依据且为正整数；变更后重校验未来安排，保留已有任务及原始容量版本。',
  },
  {
    id: '12-03-05',
    title: '多系统主数据编码映射',
    kind: 'code_mapping',
    layout: 'form',
    views: [
      v(
        'mapping',
        '外部编码映射',
        form('外部编码映射', [
          'system',
          'external_code',
          'target_doctype',
          'target_name',
          'authority',
          'source_version',
        ]),
        table('主数据对照', 'code_mappings', [
          c('object', '对象'),
          c('system', '来源系统'),
          c('external_code', '来源编码'),
          c('target_name', '本地标识'),
        ]),
      ),
      v(
        'verification',
        '映射来源核验',
        table('映射来源核验', 'mapping_checks', [
          c('object', '对象'),
          c('key', '校验键'),
          c('conflict', '冲突处理'),
        ]),
        facts('当前对象', ['system', 'source_version', 'company', 'target_doctype', 'target_name']),
      ),
    ],
    actions: [nav('导入映射表', '12-03-06', true), cmd('提交映射审核', 'submit', '12-03-07')],
    note: '人员、患者与科室映射冲突须人工核对；保留旧标识关系，分开就诊与疗程标识。',
  },
  {
    id: '12-03-06',
    title: '字典批量导入冲突预览',
    kind: 'dictionary_import',
    layout: 'detail',
    views: [
      v(
        'preview',
        '导入预览',
        table('导入预览', 'preview', [
          c('row', '行号'),
          c('code', '来源编码'),
          c('status', '处理结果', true),
          c('reason', '问题说明'),
        ]),
        form('逐行校验', [
          'system',
          'batch_number',
          'source_reference',
          f('item_group', '原生服务项分组', 'select', true),
          'rows',
        ]),
      ),
    ],
    actions: [
      cmd('下载异常清单', 'download', undefined, true),
      cmd('提交有效行审核', 'submit', '12-03-07'),
      cmd('重新上传', 'preview'),
    ],
    note: '按实际预览确认有效行范围；保留所有异常行。重复批次和来源编码必须识别，不能默默覆盖。',
  },
  {
    id: '12-03-07',
    title: '字典发布前影响与审核',
    kind: 'dictionary',
    layout: 'review',
    kinds: ['dictionary', 'dictionary_import', 'code_mapping'],
    steps: ['载入对象', '专业审核', '处理回执'],
    reviewChoices: reviewChoices('同意发布'),
    views: [
      v(
        'review',
        '专业审核',
        table('发布影响', 'dictionary_impact', [
          c('object', '对象'),
          c('change', '受影响内容'),
          c('effect', '生效方式'),
        ]),
        form('专业审核', ['code', 'valid_from', ...reviewFields('专业意见')]),
      ),
      v(
        'scope',
        '逐条发布范围',
        table('逐条发布范围', 'dictionary_publish_scope', [
          c('type', '条目类型'),
          c('evidence', '审核依据'),
          c('scope', '发布结果'),
        ]),
        facts('当前对象', ['code', 'valid_from', 'review_decision', 'review_comment']),
      ),
    ],
    actions: [cmd('审核发布字典', 'approve', '12-03-08', true), cmd('退回修正', 'return', '12-03-01')],
    note: `${reviewNote} 外部权威字段不通过本地发布覆盖，字典、资源和收费映射分别专业审核。`,
  },
  {
    id: '12-03-08',
    title: '字典历史及关联模板入口',
    kind: 'history',
    layout: 'timeline',
    mode: 'events',
    views: [
      v(
        'history',
        '历史与引用',
        timeline('历史与引用'),
        facts('字典历史', ['code', 'source_version', 'source_reference', 'target_doctype', 'reviewer']),
      ),
    ],
    actions: [
      nav('治疗模板与版本', '/rehab/11/02', true),
      nav('中医项目收费映射', '/rehab/08/03?state=08-03-05'),
      nav('返回字典分类', '12-03-01'),
    ],
    note: '关联入口携带当前对象，不重复创建映射。历史版本只读，修订另建新版本。',
  },
];

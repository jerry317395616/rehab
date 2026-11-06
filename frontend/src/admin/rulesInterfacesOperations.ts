import type { AdminScreen } from './types';

// Source: V11 system administration prototypes. All rows come from server projections.
export const screensB: AdminScreen[] = [
  {
    id: '12-04-01',
    title: '流程与规则配置概览',
    kind: 'rule',
    layout: 'list',
    mode: 'records',
    kinds: ['rule'],
    filterLabels: ['规则名称', '业务域', '版本状态'],
    listTabs: [
      {
        key: 'all',
        title: '全部规则',
        mode: 'records',
        kinds: ['rule'],
        dataset: 'rows',
      },
      {
        key: '医嘱',
        title: '医嘱',
        mode: 'records',
        kinds: ['rule'],
        dataset: 'rules:医嘱',
      },
      {
        key: '筛查',
        title: '筛查',
        mode: 'records',
        kinds: ['rule'],
        dataset: 'rules:筛查',
      },
      {
        key: '排程',
        title: '排程',
        mode: 'records',
        kinds: ['rule'],
        dataset: 'rules:排程',
      },
      {
        key: '消息',
        title: '消息',
        mode: 'records',
        kinds: ['rule'],
        dataset: 'rules:消息',
      },
    ],
    views: [
      {
        key: 'all',
        title: '全部规则',
        main: {
          title: '流程与排程规则',
          type: 'table',
          dataset: 'rows',
          columns: [
            {
              key: 'title',
              title: '规则',
              status: false,
            },
            {
              key: 'domain',
              title: '业务域',
              status: false,
            },
            {
              key: 'scope',
              title: '维护对象',
              status: false,
            },
            {
              key: 'status',
              title: '状态',
              status: true,
            },
          ],
        },
      },
    ],
    actions: [
      {
        label: '审批模式',
        action: 'navigate',
        to: '12-04-02',
        primary: true,
      },
      {
        label: '筛查规则',
        action: 'navigate',
        to: '12-04-03',
        primary: false,
      },
      {
        label: '消息配置',
        action: 'navigate',
        to: '12-04-04',
        primary: false,
      },
      {
        label: '排程资源规则',
        action: 'navigate',
        to: '12-04-05',
        primary: false,
      },
      {
        label: '默认排程视窗',
        action: 'navigate',
        to: '12-04-07',
        primary: false,
      },
    ],
    note: '技术配置与专业审核分开。已生效规则创建新版本修订，模拟失败不能发布。',
  },
  {
    id: '12-04-02',
    title: '医嘱审批模式与前置门禁',
    kind: 'rule',
    layout: 'form',
    defaults: {
      domain: '医嘱',
    },
    views: [
      {
        key: 'mode',
        title: '审批模式',
        main: {
          title: '审批模式',
          type: 'form',
          fields: ['company', 'configuration', 'valid_from', 'inflight_plan'],
        },
        side: {
          title: '门禁检查',
          type: 'table',
          dataset: 'sources',
          columns: [
            {
              key: 'name',
              title: '节点',
              status: false,
            },
            {
              key: 'requirement',
              title: '核验对象',
              status: false,
            },
            {
              key: 'result',
              title: '未满足时',
              status: true,
            },
          ],
        },
      },
    ],
    actions: [
      {
        label: '模拟审批场景',
        action: 'simulate',
        to: '12-04-08',
        primary: true,
      },
      {
        label: '提交模式审核',
        action: 'submit',
        to: '12-04-09',
        primary: false,
      },
    ],
    note: '临床确认、有效签章、专业资质与实际执行门禁不能通过管理员开关绕过。模式切换保留既有医嘱和执行事实。',
  },
  {
    id: '12-04-03',
    title: '病种风险筛查条件与排除',
    kind: 'rule',
    layout: 'form',
    defaults: {
      domain: '筛查',
    },
    views: [
      {
        key: 'conditions',
        title: '筛查条件',
        main: {
          title: '筛查条件',
          type: 'form',
          fields: ['configuration', 'source_reference', 'scope'],
        },
        side: {
          title: '条件组合',
          type: 'table',
          dataset: 'sources',
          columns: [
            {
              key: 'name',
              title: '条件',
              status: false,
            },
            {
              key: 'expected',
              title: '命中后',
              status: false,
            },
            {
              key: 'actual',
              title: '处理',
              status: false,
            },
          ],
        },
      },
      {
        key: 'exclusions',
        title: '筛查排除与缺项',
        main: {
          title: '筛查排除与缺项',
          type: 'table',
          dataset: 'preview',
          columns: [
            {
              key: 'name',
              title: '输入样例',
              status: false,
            },
            {
              key: 'expected',
              title: '命中条件',
              status: false,
            },
            {
              key: 'actual',
              title: '输出',
              status: false,
            },
          ],
        },
        side: {
          title: '当前规则',
          type: 'facts',
          fields: ['title', 'domain', 'scope', 'valid_from', 'valid_to', 'inflight_plan', 'source_reference'],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '运行筛查模拟',
        action: 'simulate',
        to: '12-04-08',
        primary: true,
      },
      {
        label: '提交专业审核',
        action: 'submit',
        to: '12-04-09',
        primary: false,
      },
    ],
    note: '临床条件引用院方确认的专业来源；缺失数据进入人工核对，不能默认无风险。排除保留原因。',
  },
  {
    id: '12-04-04',
    title: '消息事件渠道与去重规则',
    kind: 'rule',
    layout: 'form',
    defaults: {
      domain: '消息',
    },
    views: [
      {
        key: 'delivery',
        title: '渠道配置',
        main: {
          title: '渠道配置',
          type: 'form',
          fields: ['configuration', 'scope', 'source_reference'],
        },
        side: {
          title: '事件样例',
          type: 'table',
          dataset: 'sources',
          columns: [
            {
              key: 'name',
              title: '输入',
              status: false,
            },
            {
              key: 'expected',
              title: '预期',
              status: false,
            },
            {
              key: 'actual',
              title: '业务任务',
              status: false,
            },
          ],
        },
      },
      {
        key: 'receipts',
        title: '通知与任务回执',
        main: {
          title: '通知与任务回执',
          type: 'table',
          dataset: 'receipts',
          columns: [
            {
              key: 'channel_status',
              title: '渠道',
              status: false,
            },
            {
              key: 'business_status',
              title: '业务含义',
              status: false,
            },
            {
              key: 'next_action',
              title: '后续操作',
              status: false,
            },
          ],
        },
        side: {
          title: '当前规则',
          type: 'facts',
          fields: ['title', 'domain', 'scope', 'valid_from', 'valid_to', 'inflight_plan', 'source_reference'],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '预览与测试通知',
        action: 'simulate',
        to: '12-04-08',
        primary: true,
      },
      {
        label: '提交消息规则审核',
        action: 'submit',
        to: '12-04-09',
        primary: false,
      },
    ],
    note: '送达、已读与任务处理分别记录。按原业务事件去重，渠道重试不新建治疗或整改任务。',
  },
  {
    id: '12-04-05',
    title: '人员资质与场地设备容量',
    kind: 'rule',
    layout: 'form',
    defaults: {
      domain: '排程',
    },
    views: [
      {
        key: 'resources',
        title: '资源约束',
        main: {
          title: '资源约束',
          type: 'form',
          fields: ['configuration', 'scope', 'source_reference', 'inflight_plan'],
        },
        side: {
          title: '资源核验',
          type: 'table',
          dataset: 'sources',
          columns: [
            {
              key: 'name',
              title: '资源',
              status: false,
            },
            {
              key: 'requirement',
              title: '条件',
              status: false,
            },
            {
              key: 'result',
              title: '不满足时',
              status: true,
            },
          ],
        },
      },
    ],
    actions: [
      {
        label: '配置冲突级别',
        action: 'save',
        to: '12-04-06',
        primary: true,
      },
      {
        label: '模拟资源冲突',
        action: 'simulate',
        to: '12-04-08',
        primary: false,
      },
    ],
    note: 'HR 班次仅提供可用性输入；仍须联合核验患者、人员、场地及设备。资质及安全硬限制不得绕过。',
  },
  {
    id: '12-04-06',
    title: '冲突阻断与授权例外配置',
    kind: 'rule',
    layout: 'form',
    defaults: {
      domain: '排程',
    },
    views: [
      {
        key: 'conflicts',
        title: '冲突与例外',
        main: {
          title: '冲突与例外',
          type: 'form',
          fields: ['configuration', 'source_reference', 'scope'],
        },
        side: {
          title: '冲突策略',
          type: 'table',
          dataset: 'sources',
          columns: [
            {
              key: 'name',
              title: '冲突',
              status: false,
            },
            {
              key: 'severity',
              title: '默认级别',
              status: false,
            },
            {
              key: 'exception_allowed',
              title: '允许例外',
              status: false,
            },
            {
              key: 'evidence',
              title: '依据',
              status: false,
            },
          ],
        },
      },
    ],
    actions: [
      {
        label: '模拟例外行为',
        action: 'simulate',
        to: '12-04-08',
        primary: true,
      },
      {
        label: '提交规则审核',
        action: 'submit',
        to: '12-04-09',
        primary: false,
      },
    ],
    note: '硬冲突持续阻断；仅院方准许的偏好可由获授权人员说明调整。填写原因不等于获准。',
  },
  {
    id: '12-04-07',
    title: '默认排程视窗与日期配置',
    kind: 'rule',
    layout: 'form',
    defaults: {
      domain: '排程',
    },
    views: [
      {
        key: 'defaults',
        title: '查询默认值',
        main: {
          title: '查询默认值',
          type: 'form',
          fields: ['configuration', 'valid_from', 'valid_to', 'scope'],
        },
        side: {
          title: '预览结果',
          type: 'table',
          dataset: 'preview',
          columns: [
            {
              key: 'name',
              title: '项目',
              status: false,
            },
            {
              key: 'value',
              title: '当前设置',
              status: false,
            },
            {
              key: 'result',
              title: '核验',
              status: true,
            },
          ],
        },
      },
    ],
    actions: [
      {
        label: '预览排程视窗',
        action: 'navigate',
        to: '/rehab/04/01',
        primary: true,
      },
      {
        label: '提交默认值审核',
        action: 'submit',
        to: '12-04-09',
        primary: false,
      },
    ],
    note: '日期窗口和每页条数为医院可配置默认值，不是固定业务上限；结束日期须不早于开始日期，查询始终受权限约束。',
  },
  {
    id: '12-04-08',
    title: '规则模拟与失败阻断',
    kind: 'rule',
    layout: 'detail',
    views: [
      {
        key: 'expected',
        title: '预期与实际',
        main: {
          title: '预期与实际',
          type: 'table',
          dataset: 'preview',
          columns: [
            {
              key: 'row',
              title: '样例',
              status: false,
            },
            {
              key: 'expected',
              title: '预期',
              status: false,
            },
            {
              key: 'actual',
              title: '实际',
              status: false,
            },
            {
              key: 'passed',
              title: '结论',
              status: true,
            },
          ],
          fields: ['test_cases'],
        },
        side: {
          title: '模拟结果',
          type: 'facts',
          fields: [
            'domain',
            'source_reference',
            {
              key: 'simulation_passed',
              label: '全部样本通过',
            },
            {
              key: 'revision',
              label: '本次版本',
            },
          ],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '重新运行模拟',
        action: 'simulate',
        primary: true,
      },
      {
        label: '修正消息规则',
        action: 'navigate',
        to: '12-04-04',
        primary: false,
        requires: 'record',
      },
      {
        label: '查看专业审核',
        action: 'submit',
        to: '12-04-09',
        primary: false,
      },
    ],
    note: '模拟保留输入、预期、实际和规则版本；失败项未关闭不得提交专业审核或发布。',
  },
  {
    id: '12-04-09',
    title: '规则审批与生效范围确认',
    kind: 'rule',
    layout: 'review',
    steps: ['载入对象', '专业审核', '处理回执'],
    views: [
      {
        key: 'review',
        title: '专业审核',
        main: {
          title: '生效影响',
          type: 'table',
          dataset: 'impact',
          columns: [
            {
              key: 'name',
              title: '对象',
              status: false,
            },
            {
              key: 'scope',
              title: '本次范围',
              status: false,
            },
            {
              key: 'result',
              title: '结果',
              status: false,
            },
          ],
        },
        side: {
          title: '专业审核',
          type: 'facts',
          fields: [
            'domain',
            'scope',
            'valid_from',
            'inflight_plan',
            {
              key: 'simulation_passed',
              label: '模拟结论',
            },
          ],
          dataset: 'context',
        },
      },
      {
        key: 'transition',
        title: '版本过渡安排',
        main: {
          title: '版本过渡安排',
          type: 'table',
          dataset: 'sources',
          columns: [
            {
              key: 'name',
              title: '对象',
              status: false,
            },
            {
              key: 'strategy',
              title: '处理策略',
              status: false,
            },
            {
              key: 'evidence',
              title: '依据',
              status: false,
            },
          ],
        },
        side: {
          title: '当前规则',
          type: 'facts',
          fields: ['title', 'domain', 'scope', 'valid_from', 'valid_to', 'inflight_plan', 'source_reference'],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '确认按范围发布',
        action: 'approve',
        to: '12-04-10',
        primary: true,
      },
      {
        label: '退回配置',
        action: 'return',
        to: '12-04-01',
        primary: false,
      },
    ],
    reviewChoices: [
      {
        value: 'approve',
        label: '同意限定范围发布',
      },
      {
        value: 'return',
        label: '退回修改',
      },
    ],
    note: '各规则域由对应专业职责独立审核。生效范围、时点和在途策略核验后发布，不追溯改写临床或费用事实。',
  },
  {
    id: '12-04-10',
    title: '规则版本与暂停范围核验',
    kind: 'rule',
    layout: 'timeline',
    views: [
      {
        key: 'versions',
        title: '版本轨迹',
        main: {
          title: '版本轨迹',
          type: 'timeline',
          dataset: 'events',
        },
        side: {
          title: '版本与适用条件',
          type: 'facts',
          fields: [
            'scope',
            'valid_from',
            'valid_to',
            {
              key: 'revision',
              label: '当前版本',
            },
            'inflight_plan',
          ],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '查看业务应用',
        action: 'navigate',
        to: '/rehab/04/01',
        primary: true,
      },
      {
        label: '复制规则新版本',
        action: 'copy',
        to: '12-04-01',
        primary: false,
      },
      {
        label: '查看审计记录',
        action: 'navigate',
        to: '12-06-02',
        primary: false,
        requires: 'record',
      },
    ],
    note: '暂停核验同时限定患者、项目、治疗师和时间；保留已发布版本、在途影响及全部历史使用证据。',
  },
  {
    id: '12-05-01',
    title: '院内接口与交换状态',
    kind: 'connection',
    layout: 'list',
    mode: 'records',
    kinds: ['connection'],
    filterLabels: ['接口名称', '交换结果', '来源'],
    listTabs: [
      {
        key: 'connections',
        title: '接口监控',
        mode: 'records',
        kinds: ['connection'],
      },
      {
        key: 'logs',
        title: '交换日志',
        mode: 'native',
        source: 'integration_logs',
      },
      {
        key: 'retry',
        title: '补偿队列',
        mode: 'native',
        source: 'integration_logs',
        dataset: 'exchange_chain',
      },
      {
        key: 'migration',
        title: '历史迁移',
        mode: 'records',
        kinds: ['migration'],
      },
    ],
    views: [
      {
        key: 'connections',
        title: '接口监控',
        main: {
          title: '接口清单',
          type: 'table',
          dataset: 'rows',
          columns: [
            {
              key: 'title',
              title: '接口',
              status: false,
            },
            {
              key: 'system',
              title: '来源',
              status: false,
            },
            {
              key: 'technical_status',
              title: '接收结果',
              status: true,
            },
            {
              key: 'business_status',
              title: '业务结果',
              status: true,
            },
          ],
        },
      },
      {
        key: 'exceptions',
        title: '异常交换队列',
        main: {
          title: '异常交换队列',
          type: 'table',
          dataset: 'exchange_chain',
          columns: [
            {
              key: 'request_id',
              title: '报文',
              status: false,
            },
            {
              key: 'business_status',
              title: '业务状态',
              status: true,
            },
            {
              key: 'next_action',
              title: '可用处理',
              status: false,
            },
          ],
        },
        side: {
          title: '当前交换对象',
          type: 'facts',
          fields: [
            {
              key: 'source_name',
              label: '业务对象',
            },
            {
              key: 'business_type',
              label: '业务类型',
            },
            {
              key: 'source_version',
              label: '原版本',
            },
            {
              key: 'request_id',
              label: '原请求号',
            },
            {
              key: 'technical_status',
              label: '技术接收',
            },
            {
              key: 'business_status',
              label: '业务回执',
            },
          ],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '接口配置',
        action: 'navigate',
        to: '12-05-02',
        primary: true,
      },
      {
        label: '接口日志',
        action: 'navigate',
        to: '12-05-04',
        primary: false,
        requires: 'selection',
      },
      {
        label: '失败补传',
        action: 'navigate',
        to: '12-05-05',
        primary: false,
        requires: 'selection',
      },
      {
        label: '历史数据迁移',
        action: 'navigate',
        to: '12-05-10',
        primary: false,
      },
    ],
    note: '技术接收、业务处理、签名及归档回执分开显示；未配置的厂商不显示已连通或成功。',
  },
  {
    id: '12-05-02',
    title: '接口连接与权威来源配置',
    kind: 'connection',
    layout: 'form',
    views: [
      {
        key: 'connection',
        title: '连接配置',
        main: {
          title: '连接配置',
          type: 'form',
          fields: [
            'system',
            'provider',
            'authority',
            'endpoint',
            'configuration_reference',
            'protocol_version',
          ],
        },
        side: {
          title: '连接参数',
          type: 'table',
          dataset: 'sources',
          columns: [
            {
              key: 'name',
              title: '配置项',
              status: false,
            },
            {
              key: 'value',
              title: '当前值',
              status: false,
            },
            {
              key: 'verification',
              title: '核验方式',
              status: false,
            },
          ],
        },
      },
      {
        key: 'credentials',
        title: '联调与凭据核验',
        main: {
          title: '联调与凭据核验',
          type: 'table',
          dataset: 'checks',
          columns: [
            {
              key: 'name',
              title: '核查项',
              status: false,
            },
            {
              key: 'evidence',
              title: '核查依据',
              status: false,
            },
            {
              key: 'passed',
              title: '结果',
              status: true,
            },
          ],
        },
        side: {
          title: '当前对象',
          type: 'facts',
          fields: ['system', 'provider', 'authority', 'protocol_version', 'responsible'],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '字段与状态映射',
        action: 'save',
        to: '12-05-03',
        primary: true,
      },
      {
        label: '联调验证',
        action: 'save',
        to: '12-05-09',
        primary: false,
      },
    ],
    note: '凭据只保存受控配置引用，不填写或显示密码、密钥、令牌；配置保存不代表生产权威系统变更或已完成联调。',
  },
  {
    id: '12-05-03',
    title: '医嘱与主标识字段映射',
    kind: 'interface_mapping',
    layout: 'form',
    views: [
      {
        key: 'mapping',
        title: '业务标识对照',
        main: {
          title: '业务标识对照',
          type: 'form',
          fields: [
            'system',
            'business_type',
            'mapping',
            'authority',
            'source_reference',
            { key: 'test_cases', label: '实际映射样例与预期结果', type: 'json' },
          ],
        },
        side: {
          title: '字段映射',
          type: 'facts',
          fields: ['business_type', 'system', 'authority', 'source_reference'],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '运行映射测试',
        action: 'test_mapping',
        to: '12-05-09',
        primary: true,
      },
      {
        label: '保存映射草稿',
        action: 'save',
        to: '12-05-02',
        primary: false,
      },
    ],
    note: '患者、就诊、疗程分别映射；未知状态及签章缺失不能默认确认。历史协议版本持续可追溯。',
  },
  {
    id: '12-05-04',
    title: '接口日志与完整业务链',
    kind: 'interface_log',
    layout: 'timeline',
    source: 'integration_logs',
    mode: 'native',
    views: [
      {
        key: 'chain',
        title: '交换记录',
        main: {
          title: '交换记录',
          type: 'timeline',
          dataset: 'exchange_chain',
        },
        side: {
          title: '当前交换对象',
          type: 'facts',
          fields: [
            {
              key: 'source_name',
              label: '业务对象',
            },
            {
              key: 'business_type',
              label: '业务类型',
            },
            {
              key: 'source_version',
              label: '原版本',
            },
            {
              key: 'request_id',
              label: '原请求号',
            },
            {
              key: 'technical_status',
              label: '技术接收',
            },
            {
              key: 'business_status',
              label: '业务回执',
            },
          ],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '处理失败补偿',
        action: 'navigate',
        to: '12-05-05',
        primary: true,
        requires: 'selection',
      },
      {
        label: '查看源对象',
        action: 'navigate',
        to: '/rehab/03/04',
        primary: false,
        requires: 'selection',
      },
      {
        label: '受控导出日志',
        action: 'download',
        primary: false,
      },
    ],
    note: '仅载入当前对象、版本及原请求的日志。超时不直接判失败，归档待回执只查原请求；凭据始终遮蔽。',
  },
  {
    id: '12-05-05',
    title: '补传前核验与逐条补偿',
    kind: 'interface_retry',
    layout: 'steps',
    source: 'integration_logs',
    mode: 'native',
    steps: ['载入对象', '原请求核验', '处理回执'],
    views: [
      {
        key: 'retry',
        title: '原请求核验',
        main: {
          title: '逐条补偿范围',
          type: 'table',
          dataset: 'exchange_chain',
          columns: [
            {
              key: 'request_id',
              title: '报文',
              status: false,
            },
            {
              key: 'business_type',
              title: '业务类型',
              status: false,
            },
            {
              key: 'allowed_action',
              title: '允许处理',
              status: false,
            },
          ],
        },
        side: {
          title: '当前交换对象',
          type: 'facts',
          fields: [
            {
              key: 'source_name',
              label: '业务对象',
            },
            {
              key: 'business_type',
              label: '业务类型',
            },
            {
              key: 'source_version',
              label: '原版本',
            },
            {
              key: 'request_id',
              label: '原请求号',
            },
            {
              key: 'technical_status',
              label: '技术接收',
            },
            {
              key: 'business_status',
              label: '业务回执',
            },
          ],
          dataset: 'context',
        },
      },
      {
        key: 'basis',
        title: '补传依据',
        main: {
          title: '补传依据',
          type: 'table',
          dataset: 'sources',
          columns: [
            {
              key: 'name',
              title: '核验项',
              status: false,
            },
            {
              key: 'value',
              title: '当前所选原对象',
              status: false,
            },
            {
              key: 'result',
              title: '结论',
              status: true,
            },
          ],
        },
        side: {
          title: '当前交换对象',
          type: 'facts',
          fields: [
            {
              key: 'source_name',
              label: '业务对象',
            },
            {
              key: 'business_type',
              label: '业务类型',
            },
            {
              key: 'source_version',
              label: '原版本',
            },
            {
              key: 'request_id',
              label: '原请求号',
            },
            {
              key: 'technical_status',
              label: '技术接收',
            },
            {
              key: 'business_status',
              label: '业务回执',
            },
          ],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '确认补传所选报文',
        action: 'retry',
        to: '12-05-04',
        primary: true,
      },
      {
        label: '查询未知费用',
        action: 'navigate',
        to: '/rehab/08/01?state=08-01-04',
        primary: false,
        requires: 'selection',
      },
      {
        label: '取消',
        action: 'cancel',
        to: '12-05-01',
        primary: false,
      },
    ],
    note: '切换来源同时重载对象、版本、报文与原请求并清空补传依据。仅明确未处理且前置问题已修复时复用原业务键；未知结果先查询。',
  },
  {
    id: '12-05-06',
    source: 'orders',
    mode: 'native',
    title: 'CA 签名与档案回执联动',
    kind: 'archive',
    layout: 'detail',
    views: [
      {
        key: 'receipts',
        title: '文书回执状态',
        main: {
          title: '文书回执状态',
          type: 'table',
          dataset: 'archive_receipts',
          columns: [
            {
              key: 'source_name',
              title: '文书版本',
              status: false,
            },
            {
              key: 'signature_status',
              title: '签名',
              status: true,
            },
            {
              key: 'archive_status',
              title: '归档状态',
              status: true,
            },
            {
              key: 'allowed_action',
              title: '可用操作',
              status: false,
            },
          ],
        },
        side: {
          title: '当前交换对象',
          type: 'facts',
          fields: [
            {
              key: 'source_name',
              label: '业务对象',
            },
            {
              key: 'business_type',
              label: '业务类型',
            },
            {
              key: 'source_version',
              label: '原版本',
            },
            {
              key: 'request_id',
              label: '原请求号',
            },
            {
              key: 'technical_status',
              label: '技术接收',
            },
            {
              key: 'business_status',
              label: '业务回执',
            },
          ],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '查看签署业务',
        action: 'navigate',
        to: '/rehab/07/02',
        primary: false,
        requires: 'selection',
      },
      {
        label: '查询归档回执',
        action: 'query_receipt',
        to: '12-05-04',
        primary: true,
      },
      {
        label: '处理发送失败',
        action: 'navigate',
        to: '12-05-05',
        primary: false,
        requires: 'selection',
      },
    ],
    note: '本人独立签署权限与接口查询权限分别核验。手写图像不等于 CA 验签；待回执只查询，明确失败且原文书、版本、摘要及请求一致时才允许补传。',
  },
  {
    id: '12-05-07',
    source: 'clinical_records',
    mode: 'native',
    title: 'LIS PACS 授权引用与来源',
    kind: 'reference',
    layout: 'detail',
    views: [
      {
        key: 'reports',
        title: '报告来源',
        main: {
          title: '报告来源',
          type: 'table',
          dataset: 'report_references',
          columns: [
            {
              key: 'source_name',
              title: '来源号',
              status: false,
            },
            {
              key: 'type',
              title: '类型',
              status: false,
            },
            {
              key: 'reference_mode',
              title: '引用方式',
              status: false,
            },
          ],
        },
        side: {
          title: '来源与版本',
          type: 'facts',
          fields: [
            {
              key: 'patient',
              label: '患者标识',
            },
            {
              key: 'encounter',
              label: '本次就诊',
            },
            {
              key: 'source_system',
              label: '报告来源',
            },
            {
              key: 'source_version',
              label: '原版本',
            },
            {
              key: 'scope',
              label: '授权范围',
            },
          ],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '进入患者全景',
        action: 'navigate',
        to: '/rehab/02/02',
        primary: true,
        requires: 'selection',
      },
      {
        label: '查看交换记录',
        action: 'navigate',
        to: '12-05-04',
        primary: false,
        requires: 'selection',
      },
      {
        label: '查看接口配置',
        action: 'navigate',
        to: '12-05-02',
        primary: false,
        requires: 'selection',
      },
    ],
    note: '仅展示实际采购并获授权的来源引用；源报告更新保留版本，已签记录不静默替换引用。',
  },
  {
    id: '12-05-08',
    source: 'alert_deliveries',
    mode: 'native',
    title: '身份考勤与患者服务交换',
    kind: 'connection',
    layout: 'detail',
    views: [
      {
        key: 'services',
        title: '跨系统交换',
        main: {
          title: '跨系统交换',
          type: 'table',
          dataset: 'exchange_chain',
          columns: [
            {
              key: 'source_name',
              title: '来源标识',
              status: false,
            },
            {
              key: 'business_type',
              title: '对象',
              status: false,
            },
            {
              key: 'allowed_action',
              title: '处理',
              status: false,
            },
          ],
        },
        side: {
          title: '交换核对',
          type: 'facts',
          fields: [
            'system',
            'authority',
            'protocol_version',
            {
              key: 'technical_status',
              label: '渠道状态',
            },
            {
              key: 'business_status',
              label: '业务状态',
            },
          ],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '核实身份映射',
        action: 'navigate',
        to: '12-01-04',
        primary: true,
        requires: 'selection',
      },
      {
        label: '查看考勤核对',
        action: 'navigate',
        to: '/rehab/09/02?state=09-02-04',
        primary: false,
        requires: 'selection',
      },
      {
        label: '重推原事件',
        action: 'navigate',
        to: '12-05-05',
        primary: false,
        requires: 'selection',
      },
    ],
    note: '以权威标识映射身份，不按姓名猜测。重推原通知不重新创建任务，渠道送达和已读不代表业务完成。',
  },
  {
    id: '12-05-09',
    title: '接口版本变更与联调验证',
    kind: 'protocol_test',
    layout: 'form',
    views: [
      {
        key: 'compatibility',
        title: '兼容验证',
        main: {
          title: '业务回归',
          type: 'form',
          fields: ['system', 'protocol_version', 'scope', 'test_results', 'evidence_reference'],
        },
        side: {
          title: '兼容验证',
          type: 'table',
          dataset: 'protocol_tests',
          columns: [
            {
              key: 'name',
              title: '场景',
              status: false,
            },
            {
              key: 'evidence',
              title: '核验点',
              status: false,
            },
            {
              key: 'passed',
              title: '结论',
              status: true,
            },
          ],
        },
      },
      {
        key: 'exceptions',
        title: '异常分支与回归',
        main: {
          title: '异常分支与回归',
          type: 'table',
          dataset: 'protocol_tests',
          columns: [
            {
              key: 'name',
              title: '测试输入',
              status: false,
            },
            {
              key: 'expected',
              title: '预期行为',
              status: false,
            },
            {
              key: 'passed',
              title: '结论',
              status: true,
            },
          ],
        },
        side: {
          title: '当前对象',
          type: 'facts',
          fields: ['system', 'protocol_version', 'scope', 'evidence_reference'],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '提交发布审核',
        action: 'submit',
        to: '12-07-08',
        primary: true,
      },
      {
        label: '返回字段映射',
        action: 'navigate',
        to: '12-05-03',
        primary: false,
        requires: 'record',
      },
    ],
    note: '联调须有实际执行报告，未接入适配器不能生成通过回执。升级必须验证未知状态、缺少签章、重复报文及旧版本兼容。',
  },
  {
    id: '12-05-10',
    title: '历史数据迁移计划与映射',
    kind: 'migration',
    layout: 'form',
    views: [
      {
        key: 'migration',
        title: '验证迁移',
        main: {
          title: '验证迁移',
          type: 'form',
          fields: [
            'source_system',
            'scope',
            'mapping',
            'isolated_target',
            'rollback_plan',
            { key: 'source_rows', label: '来源索引与分层关系', type: 'json' },
          ],
        },
        side: {
          title: '迁移对象',
          type: 'table',
          dataset: 'sources',
          columns: [
            {
              key: 'name',
              title: '对象',
              status: false,
            },
            {
              key: 'relationship',
              title: '主键或关系',
              status: false,
            },
            {
              key: 'result',
              title: '核验',
              status: true,
            },
          ],
        },
      },
      {
        key: 'isolation',
        title: '隔离验证与回退',
        main: {
          title: '隔离验证与回退',
          type: 'table',
          dataset: 'checks',
          columns: [
            {
              key: 'name',
              title: '核查项',
              status: false,
            },
            {
              key: 'evidence',
              title: '核查依据',
              status: false,
            },
            {
              key: 'passed',
              title: '结果',
              status: true,
            },
          ],
        },
        side: {
          title: '当前对象',
          type: 'facts',
          fields: ['source_system', 'isolated_target', 'scope', 'rollback_plan', 'evidence_reference'],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '运行验证迁移',
        action: 'run_migration',
        to: '12-05-11',
        primary: true,
      },
      {
        label: '查看编码映射',
        action: 'navigate',
        to: '12-03-05',
        primary: false,
      },
    ],
    note: '只在已批准隔离环境验证，禁止覆盖生产。费用迁移保留历史事实，不生成新的 HIS 请求。',
  },
  {
    id: '12-05-11',
    title: '迁移数量关系与附件核对',
    kind: 'migration',
    layout: 'detail',
    views: [
      {
        key: 'reconciliation',
        title: '逐项核对',
        main: {
          title: '逐项核对',
          type: 'table',
          dataset: 'checks',
          columns: [
            {
              key: 'name',
              title: '核查项',
              status: false,
            },
            {
              key: 'evidence',
              title: '核查依据',
              status: false,
            },
            {
              key: 'passed',
              title: '结果',
              status: true,
            },
          ],
        },
        side: {
          title: '迁移差异',
          type: 'facts',
          fields: ['isolated_target', 'evidence_reference', 'scope', 'status'],
          dataset: 'context',
        },
      },
      {
        key: 'failures',
        title: '未通过项明细',
        main: {
          title: '未通过项明细',
          type: 'table',
          dataset: 'failed_checks',
          columns: [
            {
              key: 'name',
              title: '对象',
              status: false,
            },
            {
              key: 'evidence',
              title: '当前差异',
              status: false,
            },
            {
              key: 'remediation',
              title: '修复路径',
              status: false,
            },
          ],
        },
        side: {
          title: '当前对象',
          type: 'facts',
          fields: ['source_system', 'isolated_target', 'status', 'evidence_reference'],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '补齐源附件后复测',
        action: 'navigate',
        to: '12-05-10',
        primary: true,
        requires: 'record',
      },
      {
        label: '查看回退与切换',
        action: 'navigate',
        to: '12-05-12',
        primary: false,
        requires: 'record',
      },
    ],
    note: '数量相同不代表迁移完整。关系、字段、附件或签名任一核查不通过，均阻断切换。',
  },
  {
    id: '12-05-12',
    title: '迁移复核通过与切换回退确认',
    kind: 'migration',
    layout: 'steps',
    steps: ['载入对象', '切换申请', '处理回执'],
    views: [
      {
        key: 'switch',
        title: '切换申请',
        main: {
          title: '提交依据',
          type: 'table',
          dataset: 'checks',
          columns: [
            {
              key: 'name',
              title: '核查项',
              status: false,
            },
            {
              key: 'evidence',
              title: '核查依据',
              status: false,
            },
            {
              key: 'passed',
              title: '结果',
              status: true,
            },
          ],
        },
        side: {
          title: '切换申请',
          type: 'facts',
          fields: ['source_system', 'isolated_target', 'scope', 'rollback_plan', 'evidence_reference'],
          dataset: 'context',
        },
      },
      {
        key: 'basis',
        title: '切换与回退依据',
        main: {
          title: '切换与回退依据',
          type: 'table',
          dataset: 'evidence',
          columns: [
            {
              key: 'file_name',
              title: '材料',
              status: false,
            },
            {
              key: 'actor_name',
              title: '提交者',
              status: false,
            },
            {
              key: 'status',
              title: '核验状态',
              status: true,
            },
          ],
        },
        side: {
          title: '当前对象',
          type: 'facts',
          fields: ['source_system', 'isolated_target', 'rollback_plan', 'status'],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '提交受控切换审批',
        action: 'submit',
        to: '12-07-08',
        primary: true,
      },
      {
        label: '返回核对报告',
        action: 'navigate',
        to: '12-05-11',
        primary: false,
        requires: 'record',
      },
    ],
    note: '全部复核及回退证据齐全才可提交计划；审批不等于已经生产切换。保护切换窗口内新增业务并保留全过程证据。',
  },
  {
    id: '12-06-01',
    title: '登录访问与审计检索',
    kind: 'audit_log',
    layout: 'list',
    mode: 'native',
    source: 'activity_logs',
    filterLabels: ['事件类别', '操作者', '检索时间'],
    listTabs: [
      {
        key: 'all',
        title: '全部事件',
        mode: 'native',
        source: 'activity_logs',
      },
      {
        key: 'changes',
        title: '关键操作',
        mode: 'native',
        source: 'admin_events',
      },
      {
        key: 'outputs',
        title: '受控输出',
        mode: 'native',
        source: 'audit_outputs',
      },
      {
        key: 'sessions',
        title: '运维会话',
        dataset: 'remote_sessions',
      },
    ],
    views: [
      {
        key: 'all',
        title: '全部事件',
        main: {
          title: '审计事件',
          type: 'table',
          dataset: 'rows',
          columns: [
            {
              key: 'creation',
              title: '时间',
              status: false,
            },
            {
              key: 'operation',
              title: '类别',
              status: false,
            },
            {
              key: 'subject',
              title: '对象',
              status: false,
            },
            {
              key: 'user_name',
              title: '操作者',
              status: false,
            },
            {
              key: 'status',
              title: '结果',
              status: true,
            },
          ],
        },
      },
    ],
    actions: [
      {
        label: '查看关键操作',
        action: 'navigate',
        to: '12-06-02',
        primary: true,
        requires: 'selection',
      },
      {
        label: '输出审计',
        action: 'navigate',
        to: '12-06-03',
        primary: false,
      },
      {
        label: '运维审计',
        action: 'navigate',
        to: '12-06-04',
        primary: false,
      },
      {
        label: '安全检查',
        action: 'navigate',
        to: '12-06-05',
        primary: false,
      },
    ],
    note: '仅提供授权检索与受控输出，不提供编辑或删除原审计证据。审计权限不授予临床正文访问。',
  },
  {
    id: '12-06-02',
    title: '关键操作证据与前后变化',
    kind: 'audit_evidence',
    layout: 'detail',
    source: 'activity_logs',
    mode: 'native',
    views: [
      {
        key: 'changes',
        title: '变更前后',
        main: {
          title: '变更前后',
          type: 'table',
          dataset: 'audit_changes',
          columns: [
            {
              key: 'field',
              title: '维度',
              status: false,
            },
            {
              key: 'before',
              title: '操作前',
              status: false,
            },
            {
              key: 'after',
              title: '操作后',
              status: false,
            },
          ],
        },
        side: {
          title: '事件证据',
          type: 'facts',
          fields: [
            {
              key: 'source_name',
              label: '原对象',
            },
            {
              key: 'actor_name',
              label: '操作者',
            },
            {
              key: 'event_time',
              label: '事件时间',
            },
            {
              key: 'status',
              label: '结果',
            },
          ],
          dataset: 'context',
        },
      },
      {
        key: 'chain',
        title: '审计证据链',
        main: {
          title: '审计证据链',
          type: 'table',
          dataset: 'sources',
          columns: [
            {
              key: 'name',
              title: '证据',
              status: false,
            },
            {
              key: 'reference',
              title: '标识与内容',
              status: false,
            },
            {
              key: 'purpose',
              title: '用途',
              status: false,
            },
          ],
        },
        side: {
          title: '当前对象',
          type: 'facts',
          fields: [
            {
              key: 'source_name',
              label: '原对象',
            },
            {
              key: 'actor_name',
              label: '操作者',
            },
            {
              key: 'event_time',
              label: '事件时间',
            },
            {
              key: 'status',
              label: '结果',
            },
          ],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '查看关联授权',
        action: 'navigate',
        to: '12-02-09',
        primary: true,
        requires: 'selection',
      },
      {
        label: '导出受控证据',
        action: 'download',
        primary: false,
      },
      {
        label: '返回检索',
        action: 'navigate',
        to: '12-06-01',
        primary: false,
      },
    ],
    note: '调阅当前所选事件与其原授权快照，不切换成其他事件。缺失审计创建整改问题，不补造历史。',
  },
  {
    id: '12-06-03',
    source: 'audit_outputs',
    mode: 'native',
    title: '数据导出与打印用途审计',
    kind: 'export_request',
    layout: 'detail',
    views: [
      {
        key: 'outputs',
        title: '输出审计记录',
        main: {
          title: '输出审计记录',
          type: 'table',
          dataset: 'rows',
          columns: [
            {
              key: 'name',
              title: '记录号',
              status: false,
            },
            {
              key: 'output_type',
              title: '方式',
              status: false,
            },
            {
              key: 'scope',
              title: '对象范围',
              status: false,
            },
            {
              key: 'status',
              title: '结果',
              status: true,
            },
          ],
        },
        side: {
          title: '输出用途',
          type: 'facts',
          fields: ['purpose', 'scope', 'sensitive_fields', 'valid_to'],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '查看输出权限',
        action: 'navigate',
        to: '12-02-05',
        primary: true,
        requires: 'selection',
      },
      {
        label: '查看事件详情',
        action: 'navigate',
        to: '12-06-02',
        primary: false,
        requires: 'selection',
      },
      {
        label: '记录异常问题',
        action: 'navigate',
        to: '12-06-06',
        primary: false,
        requires: 'selection',
      },
    ],
    note: '被拒绝的越权输出也须保留审计。选择输出记录后仅查看其原事件，审计员不能因此下载全部患者数据。',
  },
  {
    id: '12-06-04',
    title: '远程运维会话与操作录像关联',
    kind: 'remote_session',
    layout: 'form',
    views: [
      {
        key: 'sessions',
        title: '运维会话',
        main: {
          title: '运维会话',
          type: 'table',
          dataset: 'remote_sessions',
          columns: [
            {
              key: 'name',
              title: '会话',
              status: false,
            },
            {
              key: 'scope',
              title: '授权范围',
              status: false,
            },
            {
              key: 'evidence_reference',
              title: '关联证据',
              status: false,
            },
          ],
        },
        side: {
          title: '会话关联',
          type: 'form',
          fields: [
            {
              key: 'provider',
              label: '会话来源',
            },
            {
              key: 'scope',
              label: '授权范围',
            },
            { key: 'purpose', label: '会话用途', type: 'textarea', required: true },
            'responsible',
            {
              key: 'access_mode',
              label: '授权模式',
              type: 'select',
              options: ['ReadOnly', 'Repair'],
              required: true,
            },
            { key: 'related_incident', label: '关联故障工单', required: true },
            {
              key: 'approval_reference',
              label: '独立批准单',
            },
            {
              key: 'valid_from',
              label: '批准开始',
              type: 'datetime',
            },
            {
              key: 'valid_to',
              label: '批准结束',
              type: 'datetime',
            },
            {
              key: 'recording_reference',
              label: '录像关联',
            },
          ],
          dataset: 'context',
        },
      },
    ],
    actions: [
      { label: '保存会话申请', action: 'save', to: '12-06-04' },
      { label: '提交独立批准', action: 'submit', to: '12-06-04', requires: 'record' },
      { label: '批准会话范围', action: 'approve', to: '12-06-04', requires: 'record' },
      { label: '开始本人会话登记', action: 'start', to: '12-06-04', requires: 'record' },
      {
        label: '登记实际会话与录像证据',
        action: 'record_remote_session',
        to: '12-06-04',
        requires: 'record',
      },
      { label: '核验会话登记', action: 'verify_remote_session', to: '12-06-04', requires: 'record' },
      {
        label: '打开院内审计记录',
        action: 'navigate',
        to: '12-06-02',
        primary: true,
        requires: 'selection',
      },
      {
        label: '查看关联工单',
        action: 'navigate',
        to: '12-07-04',
        primary: false,
        requires: 'selection',
      },
      {
        label: '记录异常操作',
        action: 'navigate',
        to: '12-06-06',
        primary: false,
        requires: 'selection',
      },
    ],
    note: '只读诊断与配置修复分别授权，不能混用会话批准范围。录像由实际接入的平台提供，未接入时不伪造查看结果。',
  },
  {
    id: '12-06-05',
    title: '安全检查计划与报告登记',
    kind: 'security_check',
    layout: 'form',
    views: [
      {
        key: 'plan',
        title: '检查计划',
        main: {
          title: '检查计划',
          type: 'form',
          fields: ['scheduled_on', 'scope', 'responsible', 'evidence_reference', 'checks'],
        },
        side: {
          title: '报告核验',
          type: 'table',
          dataset: 'checks',
          columns: [
            {
              key: 'name',
              title: '核查项',
              status: false,
            },
            {
              key: 'evidence',
              title: '核查依据',
              status: false,
            },
            {
              key: 'passed',
              title: '结果',
              status: true,
            },
          ],
        },
      },
      {
        key: 'report',
        title: '正式报告登记',
        main: {
          title: '正式报告登记',
          type: 'evidence',
          dataset: 'evidence',
          columns: [
            {
              key: 'file_name',
              title: '材料',
              status: false,
            },
            {
              key: 'actor_name',
              title: '提交者',
              status: false,
            },
            {
              key: 'status',
              title: '核验状态',
              status: true,
            },
          ],
        },
        side: {
          title: '当前对象',
          type: 'facts',
          fields: [
            'scheduled_on',
            'scope',
            'responsible',
            'evidence_reference',
            {
              key: 'report_date',
              label: '实际检查日期',
            },
          ],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '保存检查计划',
        action: 'save',
        to: '12-06-01',
        primary: true,
      },
      {
        label: '登记检查问题',
        action: 'navigate',
        to: '12-06-06',
        primary: false,
        requires: 'record',
      },
    ],
    note: '正式报告必须可读、有效，编号、范围及实际检查日期一致且已独立核验；未完成的计划不得登记检查问题。',
  },
  {
    id: '12-06-06',
    title: '安全问题整改与责任分派',
    kind: 'security_issue',
    layout: 'form',
    views: [
      {
        key: 'assignment',
        title: '整改任务',
        main: {
          title: '整改任务',
          type: 'form',
          fields: [
            'check_record',
            'responsible',
            'due_on',
            'severity',
            'scope',
            'remediation_plan',
            'evidence_reference',
          ],
        },
        side: {
          title: '报告与责任',
          type: 'table',
          dataset: 'sources',
          columns: [
            {
              key: 'name',
              title: '证据',
              status: false,
            },
            {
              key: 'status',
              title: '业务状态',
              status: true,
            },
            {
              key: 'next_action',
              title: '下一步',
              status: false,
            },
          ],
        },
      },
      {
        key: 'receipt',
        title: '责任分派与接收',
        main: {
          title: '责任分派与接收',
          type: 'table',
          dataset: 'receipts',
          columns: [
            {
              key: 'stage',
              title: '阶段',
              status: false,
            },
            {
              key: 'actor_name',
              title: '责任人',
              status: false,
            },
            {
              key: 'status',
              title: '处理',
              status: true,
            },
          ],
        },
        side: {
          title: '当前对象',
          type: 'facts',
          fields: ['check_record', 'responsible', 'due_on', 'scope', 'remediation_plan'],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '提交整改分派',
        action: 'submit',
        to: '12-06-06',
        primary: true,
      },
      {
        label: '责任人打开整改任务',
        action: 'navigate',
        to: '12-06-09',
        primary: false,
        requires: 'record',
      },
      {
        label: '查看授权配置',
        action: 'navigate',
        to: '12-02-01',
        primary: false,
      },
    ],
    note: '分派只建立责任人待办，不代责任人开始实施。当前操作者不是责任人时，不得打开反馈入口或提交实施结果。',
  },
  {
    id: '12-06-07',
    title: '安全整改复测与关闭',
    kind: 'security_issue',
    layout: 'review',
    steps: ['载入对象', '复测结论', '处理回执'],
    views: [
      {
        key: 'retest',
        title: '复测场景',
        main: {
          title: '复测场景',
          type: 'form',
          fields: ['checks'],
        },
        side: {
          title: '复测结论',
          type: 'facts',
          fields: ['check_record', 'responsible', 'reviewer', 'evidence_reference'],
          dataset: 'context',
        },
      },
      {
        key: 'proof',
        title: '独立复核证据',
        main: {
          title: '独立复核证据',
          type: 'evidence',
          dataset: 'evidence',
          columns: [
            {
              key: 'file_name',
              title: '材料',
              status: false,
            },
            {
              key: 'actor_name',
              title: '提交者',
              status: false,
            },
            {
              key: 'status',
              title: '核验状态',
              status: true,
            },
          ],
        },
        side: {
          title: '当前对象',
          type: 'facts',
          fields: ['check_record', 'responsible', 'reviewer', 'evidence_reference'],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '确认关闭问题',
        action: 'verify',
        to: '12-06-01',
        primary: true,
      },
      {
        label: '退回整改',
        action: 'return',
        to: '12-06-09',
        primary: false,
      },
    ],
    reviewChoices: [
      {
        value: 'approve',
        label: '通过',
      },
      {
        value: 'return',
        label: '未通过',
      },
    ],
    note: '全部关键场景通过才能关闭。改选未通过立即禁用关闭，清除旧同意说明并填写具体失败场景和退回理由；复核员须独立于登记人和实施人。',
  },
  {
    id: '12-06-08',
    title: '敏感字段保护与越权拒绝证据',
    kind: 'audit_evidence',
    layout: 'detail',
    source: 'admin_events',
    mode: 'native',
    status: 'Denied',
    views: [
      {
        key: 'boundary',
        title: '当时权限',
        main: {
          title: '当时权限',
          type: 'table',
          dataset: 'authorization_snapshot',
          columns: [
            {
              key: 'name',
              title: '维度',
              status: false,
            },
            {
              key: 'scope',
              title: '授权范围',
              status: false,
            },
            {
              key: 'result',
              title: '本次结果',
              status: true,
            },
          ],
        },
        side: {
          title: '拒绝证据',
          type: 'facts',
          fields: [
            {
              key: 'actor_name',
              label: '被审计人',
            },
            {
              key: 'source_name',
              label: '必要对象标识',
            },
            {
              key: 'role_reference',
              label: '角色快照',
            },
            {
              key: 'reason',
              label: '拒绝原因',
            },
          ],
          dataset: 'context',
        },
      },
      {
        key: 'snapshot',
        title: '历史授权快照',
        main: {
          title: '历史授权快照',
          type: 'table',
          dataset: 'authorization_snapshot',
          columns: [
            {
              key: 'name',
              title: '证据',
              status: false,
            },
            {
              key: 'scope',
              title: '授权范围',
              status: false,
            },
            {
              key: 'result',
              title: '访问结果',
              status: true,
            },
          ],
        },
        side: {
          title: '当前对象',
          type: 'facts',
          fields: [
            {
              key: 'actor_name',
              label: '被审计人',
            },
            {
              key: 'source_name',
              label: '必要对象标识',
            },
            {
              key: 'event_time',
              label: '原事件时间',
            },
          ],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '查看当时授权',
        action: 'navigate',
        to: '12-02-09',
        primary: true,
        requires: 'selection',
      },
      {
        label: '查看原始审计记录',
        action: 'navigate',
        to: '12-06-02',
        primary: false,
        requires: 'selection',
      },
      {
        label: '返回审计列表',
        action: 'navigate',
        to: '12-06-01',
        primary: false,
      },
    ],
    note: '只读既有事件与当时授权，不代被审计者申请或授予权限。仅显示必要标识，不调阅越界患者正文或明文凭据。',
  },
  {
    id: '12-06-09',
    title: '整改执行与反馈',
    kind: 'security_issue',
    layout: 'form',
    views: [
      {
        key: 'implementation',
        title: '整改实施',
        main: {
          title: '整改实施',
          type: 'form',
          fields: [
            'remediation_plan',
            {
              key: 'reason',
              label: '实际实施与自测结果',
              type: 'textarea',
              required: true,
            },
            'evidence_reference',
          ],
        },
        side: {
          title: '整改材料',
          type: 'evidence',
          dataset: 'evidence',
          columns: [
            {
              key: 'file_name',
              title: '材料',
              status: false,
            },
            {
              key: 'actor_name',
              title: '提交者',
              status: false,
            },
            {
              key: 'status',
              title: '核验状态',
              status: true,
            },
          ],
        },
      },
      {
        key: 'evidence',
        title: '实施与自测附件',
        main: {
          title: '实施与自测附件',
          type: 'evidence',
          dataset: 'evidence',
          columns: [
            {
              key: 'file_name',
              title: '材料',
              status: false,
            },
            {
              key: 'actor_name',
              title: '提交者',
              status: false,
            },
            {
              key: 'status',
              title: '核验状态',
              status: true,
            },
          ],
        },
        side: {
          title: '当前对象',
          type: 'facts',
          fields: ['responsible', 'remediation_plan', 'evidence_reference', 'status'],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '提交复测',
        action: 'feedback',
        to: '12-06-09',
        primary: true,
      },
      {
        label: '保存反馈草稿',
        action: 'save_feedback',
        to: '12-06-09',
        primary: false,
      },
      {
        label: '查看原问题',
        action: 'navigate',
        to: '12-06-06',
        primary: false,
        requires: 'record',
      },
    ],
    note: '仅本人责任任务可编辑反馈。有效附件及实际实施、自测完整后冻结反馈版本并生成待复测回执，重复提交返回原回执，责任人不能自行关闭。',
  },
  {
    id: '12-07-01',
    title: '运行监控与服务待办',
    kind: 'incident',
    layout: 'list',
    mode: 'records',
    kinds: ['incident', 'inspection', 'restore_drill', 'release'],
    filterLabels: ['业务类型', '责任组', '待办状态'],
    listTabs: [
      {
        key: 'todo',
        title: '服务待办',
        mode: 'records',
        kinds: ['incident', 'inspection', 'restore_drill', 'release'],
      },
      {
        key: 'inspection',
        title: '巡检计划',
        mode: 'records',
        kinds: ['inspection'],
      },
      {
        key: 'restore',
        title: '备份恢复',
        mode: 'records',
        kinds: ['backup_policy', 'restore_drill'],
      },
      {
        key: 'release',
        title: '发布记录',
        mode: 'records',
        kinds: ['release'],
      },
    ],
    views: [
      {
        key: 'todo',
        title: '服务待办',
        main: {
          title: '服务待办',
          type: 'table',
          dataset: 'rows',
          columns: [
            {
              key: 'name',
              title: '事项',
              status: false,
            },
            {
              key: 'kind',
              title: '业务类型',
              status: false,
            },
            {
              key: 'assigned_to_name',
              title: '责任岗位',
              status: false,
            },
            {
              key: 'status',
              title: '状态',
              status: true,
            },
          ],
        },
      },
    ],
    actions: [
      {
        label: '创建故障工单',
        action: 'navigate',
        to: '12-07-02',
        primary: true,
      },
      {
        label: '例行巡检',
        action: 'navigate',
        to: '12-07-05',
        primary: false,
      },
      {
        label: '备份与恢复',
        action: 'navigate',
        to: '12-07-06',
        primary: false,
      },
      {
        label: '版本发布',
        action: 'navigate',
        to: '12-07-08',
        primary: false,
      },
    ],
    note: '服务正常不等于临床数据一致。监控、实际业务核对和服务待办分别记录，响应目标以本院约定为准。',
  },
  {
    id: '12-07-02',
    title: '故障受理与服务渠道',
    kind: 'incident',
    layout: 'form',
    views: [
      {
        key: 'intake',
        title: '报修信息',
        main: {
          title: '报修信息',
          type: 'form',
          fields: ['channel', 'occurred_at', 'scope', 'reason', 'responsible'],
        },
        side: {
          title: '时间记录',
          type: 'timeline',
          dataset: 'events',
        },
      },
    ],
    actions: [
      {
        label: '受理并定级',
        action: 'save',
        to: '12-07-03',
        primary: true,
      },
      {
        label: '查看接口异常',
        action: 'navigate',
        to: '12-05-04',
        primary: false,
      },
    ],
    note: '报修、受理及实际响应时间分别保留。附件仅含必要脱敏内容，不填写密码或认证凭据。',
  },
  {
    id: '12-07-03',
    title: '故障等级与响应目标',
    kind: 'incident',
    layout: 'form',
    views: [
      {
        key: 'sla',
        title: '等级与时限',
        main: {
          title: '等级与时限',
          type: 'form',
          fields: ['severity', 'scope', 'sla_reference', 'response_due', 'recovery_due', 'responsible'],
        },
        side: {
          title: '处置依据',
          type: 'table',
          dataset: 'sources',
          columns: [
            {
              key: 'name',
              title: '约定项',
              status: false,
            },
            {
              key: 'value',
              title: '现场情况',
              status: false,
            },
            {
              key: 'evidence',
              title: '记录',
              status: false,
            },
          ],
        },
      },
    ],
    actions: [
      {
        label: '分派并开始处理',
        action: 'start',
        to: '12-07-04',
        primary: true,
      },
      {
        label: '升级处理',
        action: 'navigate',
        to: '12-07-11',
        primary: false,
        requires: 'record',
      },
    ],
    note: '等级按实际业务影响和合同确定，不以修改受理时间消除超时；分派和本人实际开始分别留痕。',
  },
  {
    id: '12-07-04',
    title: '故障处理应用优化与回归',
    kind: 'incident',
    layout: 'timeline',
    views: [
      {
        key: 'handling',
        title: '处理轨迹',
        main: {
          title: '处理记录',
          type: 'timeline',
          dataset: 'events',
        },
        side: {
          title: '当前工单',
          type: 'facts',
          fields: [
            'title',
            'responsible',
            'scope',
            'severity',
            'sla_reference',
            'response_due',
            'recovery_due',
          ],
          dataset: 'context',
        },
      },
      {
        key: 'evidence',
        title: '修复与回归证据',
        main: {
          title: '修复与回归证据',
          type: 'evidence',
          dataset: 'evidence',
          columns: [
            {
              key: 'file_name',
              title: '材料',
              status: false,
            },
            {
              key: 'actor_name',
              title: '提交者',
              status: false,
            },
            {
              key: 'status',
              title: '核验状态',
              status: true,
            },
          ],
        },
        side: {
          title: '当前工单',
          type: 'facts',
          fields: [
            'title',
            'responsible',
            'scope',
            'severity',
            'sla_reference',
            'response_due',
            'recovery_due',
          ],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '提交关闭核验',
        action: 'feedback',
        to: '12-07-01',
        primary: true,
      },
      {
        label: '转应用优化任务',
        action: 'navigate',
        to: '12-07-08',
        primary: false,
        requires: 'record',
      },
      {
        label: '形成服务知识',
        action: 'navigate',
        to: '12-07-11',
        primary: false,
        requires: 'record',
      },
    ],
    note: '修复完成后仍须实际业务验证与用户确认；配置修复只能引用独立批准的运维会话，不能沿用只读诊断授权。',
  },
  {
    id: '12-07-05',
    title: '例行巡检计划与检查记录',
    kind: 'inspection',
    layout: 'form',
    views: [
      {
        key: 'checks',
        title: '逐项检查',
        main: {
          title: '逐项检查',
          type: 'form',
          fields: ['scheduled_on', 'responsible', 'scope', 'checks'],
        },
        side: {
          title: '巡检记录',
          type: 'facts',
          fields: ['title', 'scheduled_on', 'scope', 'responsible'],
          dataset: 'context',
        },
      },
      {
        key: 'issues',
        title: '异常与已有工单',
        main: {
          title: '异常与已有工单',
          type: 'table',
          dataset: 'impact',
          columns: [
            {
              key: 'name',
              title: '问题',
              status: false,
            },
            {
              key: 'existing_issue',
              title: '关联工单',
              status: false,
            },
            {
              key: 'next_action',
              title: '处理',
              status: false,
            },
          ],
        },
        side: {
          title: '当前对象',
          type: 'facts',
          fields: ['title', 'scheduled_on', 'scope', 'existing_issue'],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '提交巡检报告',
        action: 'feedback',
        to: '12-07-01',
        primary: true,
      },
      {
        label: '异常转工单',
        action: 'inspection_issue',
        to: '12-07-04',
        primary: false,
        requires: 'record',
      },
      { label: '保存检查反馈草稿', action: 'save_feedback', to: '12-07-05', requires: 'record' },
    ],
    note: '未检查不能默认正常，不适用须说明。已有异常工单复用并追加本次证据，仅无关联项才新建工单。',
  },
  {
    id: '12-07-06',
    title: '备份策略与完整性校验',
    kind: 'backup_policy',
    layout: 'form',
    views: [
      {
        key: 'policy',
        title: '策略参数',
        main: {
          title: '策略参数',
          type: 'form',
          fields: ['scope', 'frequency', 'retention_days', 'storage_reference', 'responsible', 'checks'],
        },
        side: {
          title: '备份批次',
          type: 'table',
          dataset: 'backup_inventory',
          columns: [
            {
              key: 'backup_reference',
              title: '批次',
              status: false,
            },
            {
              key: 'created_at',
              title: '执行时点',
              status: false,
            },
            {
              key: 'status',
              title: '结果',
              status: true,
            },
          ],
        },
      },
      {
        key: 'integrity',
        title: '备份完整性',
        main: {
          title: '备份完整性',
          type: 'table',
          dataset: 'checks',
          columns: [
            {
              key: 'name',
              title: '核查项',
              status: false,
            },
            {
              key: 'evidence',
              title: '核查依据',
              status: false,
            },
            {
              key: 'passed',
              title: '结果',
              status: true,
            },
          ],
        },
        side: {
          title: '当前对象',
          type: 'facts',
          fields: ['scope', 'frequency', 'retention_days', 'storage_reference', 'responsible'],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '保存策略',
        action: 'save',
        to: '12-07-06',
        primary: true,
      },
      {
        label: '发起恢复演练',
        action: 'navigate',
        to: '12-07-07',
        primary: false,
        requires: 'selection',
      },
      {
        label: '查看备份问题',
        action: 'navigate',
        to: '12-07-02',
        primary: false,
        requires: 'selection',
      },
    ],
    note: '保存只产生策略新版本及回执，不立即备份或恢复。数据库、文件、签署证据都须核验；无失败或缺失时不创建重复工单。',
  },
  {
    id: '12-07-07',
    title: '隔离恢复演练与完整档案验证',
    kind: 'restore_drill',
    layout: 'form',
    views: [
      {
        key: 'integrity',
        title: '完整性检查',
        main: {
          title: '完整性检查',
          type: 'form',
          fields: [
            'backup_reference',
            'isolated_target',
            'scope',
            'responsible',
            'checks',
            'evidence_reference',
          ],
        },
        side: {
          title: '恢复演练',
          type: 'facts',
          fields: ['backup_reference', 'isolated_target', 'responsible', 'status'],
          dataset: 'context',
        },
      },
      {
        key: 'results',
        title: '恢复目标与结论',
        main: {
          title: '恢复目标与结论',
          type: 'table',
          dataset: 'execution_checks',
          columns: [
            {
              key: 'name',
              title: '核查项',
              status: false,
            },
            {
              key: 'evidence',
              title: '核查依据',
              status: false,
            },
            {
              key: 'passed',
              title: '结果',
              status: true,
            },
          ],
        },
        side: {
          title: '当前对象',
          type: 'facts',
          fields: ['backup_reference', 'isolated_target', 'responsible', 'evidence_reference'],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '提交演练结论',
        action: 'verify_restore',
        to: '12-07-01',
        primary: true,
      },
      {
        label: '登记恢复问题',
        action: 'navigate',
        to: '12-07-02',
        primary: false,
        requires: 'record',
      },
    ],
    note: '仅允许已批准隔离目标。真实恢复记录、完整性核查及责任人确认缺一时，不得提交演练完成结论。',
  },
  {
    id: '12-07-08',
    title: '版本发布申请与回归门槛',
    kind: 'release',
    layout: 'form',
    views: [
      {
        key: 'plan',
        title: '发布计划',
        main: {
          title: '发布计划',
          type: 'form',
          fields: [
            'app_version',
            'window_start',
            'window_end',
            'business_approver',
            'it_approver',
            'backup_reference',
            'rollback_plan',
            'test_results',
          ],
        },
        side: {
          title: '发布门槛',
          type: 'table',
          dataset: 'release_approvals',
          columns: [
            {
              key: 'name',
              title: '证据',
              status: false,
            },
            {
              key: 'actor_name',
              title: '责任人',
              status: false,
            },
            {
              key: 'status',
              title: '要求',
              status: true,
            },
          ],
        },
      },
      {
        key: 'evidence',
        title: '回归与审批依据',
        main: {
          title: '回归与审批依据',
          type: 'evidence',
          dataset: 'evidence',
          columns: [
            {
              key: 'file_name',
              title: '材料',
              status: false,
            },
            {
              key: 'actor_name',
              title: '提交者',
              status: false,
            },
            {
              key: 'status',
              title: '核验状态',
              status: true,
            },
          ],
        },
        side: {
          title: '当前发布',
          type: 'facts',
          fields: [
            'app_version',
            'window_start',
            'window_end',
            'business_approver',
            'it_approver',
            'backup_reference',
            'rollback_plan',
          ],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '提交发布审批',
        action: 'submit',
        to: '12-07-08',
        primary: true,
      },
      {
        label: '查看发布审批',
        action: 'navigate',
        to: '12-07-13',
        primary: false,
        requires: 'record',
      },
      {
        label: '返回完善',
        action: 'navigate',
        to: '12-07-04',
        primary: false,
        requires: 'record',
      },
    ],
    note: '计划关联明确版本、环境、窗口、兼容、回归及回退材料。计划获批不等于已经执行部署。',
  },
  {
    id: '12-07-09',
    title: '发布执行与上线验证',
    kind: 'release',
    layout: 'detail',
    views: [
      {
        key: 'verification',
        title: '上线业务验证',
        main: {
          title: '上线业务验证',
          type: 'table',
          dataset: 'execution_checks',
          columns: [
            {
              key: 'name',
              title: '核查项',
              status: false,
            },
            {
              key: 'evidence',
              title: '核查依据',
              status: false,
            },
            {
              key: 'passed',
              title: '结果',
              status: true,
            },
          ],
        },
        side: {
          title: '当前发布',
          type: 'facts',
          fields: [
            'app_version',
            'window_start',
            'window_end',
            'business_approver',
            'it_approver',
            'backup_reference',
            'rollback_plan',
          ],
          dataset: 'context',
        },
      },
      {
        key: 'deployment',
        title: '部署记录与签认',
        main: {
          title: '部署记录与签认',
          type: 'table',
          dataset: 'receipts',
          columns: [
            {
              key: 'at',
              title: '实际记录',
              status: false,
            },
            {
              key: 'evidence_reference',
              title: '证据',
              status: false,
            },
            {
              key: 'actor_name',
              title: '责任岗位',
              status: false,
            },
          ],
        },
        side: {
          title: '当前发布',
          type: 'facts',
          fields: [
            'app_version',
            'window_start',
            'window_end',
            'business_approver',
            'it_approver',
            'backup_reference',
            'rollback_plan',
          ],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '确认发布完成',
        action: 'verify_execution',
        to: '12-07-01',
        primary: true,
      },
      {
        label: '触发受控回退',
        action: 'navigate',
        to: '12-07-10',
        primary: false,
        requires: 'record',
      },
    ],
    note: '双审批、窗口前备份核验、批准窗口内的独立工程师实际部署记录均满足后才能进入上线验证。关键失败不得确认成功。',
  },
  {
    id: '12-07-10',
    title: '版本回退影响与执行确认',
    kind: 'release',
    layout: 'steps',
    steps: ['载入对象', '回退确认', '处理回执'],
    views: [
      {
        key: 'impact',
        title: '回退确认',
        main: {
          title: '回退影响',
          type: 'table',
          dataset: 'impact',
          columns: [
            {
              key: 'name',
              title: '对象',
              status: false,
            },
            {
              key: 'evidence',
              title: '依据',
              status: false,
            },
            {
              key: 'strategy',
              title: '处理',
              status: false,
            },
          ],
        },
        side: {
          title: '回退确认',
          type: 'facts',
          fields: ['app_version', 'backup_reference', 'rollback_plan', 'evidence_reference'],
          dataset: 'context',
        },
      },
      {
        key: 'preservation',
        title: '新增业务保护',
        main: {
          title: '新增业务保护',
          type: 'table',
          dataset: 'rollback_checks',
          columns: [
            {
              key: 'name',
              title: '对象',
              status: false,
            },
            {
              key: 'evidence',
              title: '保留依据',
              status: false,
            },
            {
              key: 'passed',
              title: '后续核验',
              status: true,
            },
          ],
        },
        side: {
          title: '当前发布',
          type: 'facts',
          fields: [
            'app_version',
            'window_start',
            'window_end',
            'business_approver',
            'it_approver',
            'backup_reference',
            'rollback_plan',
          ],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '按批准方案回退',
        action: 'record_rollback',
        to: '12-07-12',
        primary: true,
      },
      {
        label: '继续诊断',
        action: 'navigate',
        to: '12-07-04',
        primary: false,
        requires: 'record',
      },
    ],
    note: '必须保护窗口新增记录、对外交易和不可逆变更。实际执行由已批准工具完成；本页记录真实执行证据，不以页面确认替代恢复或覆盖生产库。',
  },
  {
    id: '12-07-11',
    title: '服务知识联系人与交接清单',
    kind: 'handover',
    layout: 'form',
    views: [
      {
        key: 'contacts',
        title: '联系与升级路径',
        main: {
          title: '联系与升级路径',
          type: 'form',
          fields: ['responsible', 'contact_person', 'scope'],
        },
        side: {
          title: '联系人与未结事项',
          type: 'facts',
          fields: ['contact_person', 'responsible', 'scope', 'source_reference'],
          dataset: 'context',
        },
      },
      {
        key: 'escalation',
        title: '升级联系记录',
        main: {
          title: '升级联系记录',
          type: 'form',
          fields: ['contact_person', 'contact_record'],
        },
        side: {
          title: '当前对象',
          type: 'facts',
          fields: ['scope', 'responsible', 'contact_person'],
          dataset: 'context',
        },
      },
      {
        key: 'handover',
        title: '交接接收清单',
        main: {
          title: '交接接收清单',
          type: 'form',
          fields: ['checks'],
        },
        side: {
          title: '当前对象',
          type: 'facts',
          fields: ['scope', 'responsible', 'contact_person'],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '保存升级记录',
        action: 'save',
        to: '12-07-11',
        primary: true,
      },
      {
        label: '确认已完成交接项',
        action: 'feedback',
        to: '12-07-01',
        primary: false,
      },
      {
        label: '跟踪未关闭工单',
        action: 'navigate',
        to: '12-07-02',
        primary: false,
        requires: 'record',
      },
      {
        label: '查看运维授权',
        action: 'navigate',
        to: '12-02-01',
        primary: false,
      },
    ],
    note: '联系人取院方实际配置，不使用原型短号。保存联系记录不发送通信；必需材料、接收人及未结事项责任明确后确认交接。',
  },
  {
    id: '12-07-12',
    title: '回退后业务恢复验证',
    kind: 'release',
    layout: 'detail',
    views: [
      {
        key: 'verification',
        title: '逐项验证',
        main: {
          title: '逐项验证',
          type: 'table',
          dataset: 'rollback_checks',
          columns: [
            {
              key: 'name',
              title: '核查项',
              status: false,
            },
            {
              key: 'evidence',
              title: '核查依据',
              status: false,
            },
            {
              key: 'passed',
              title: '结果',
              status: true,
            },
          ],
        },
        side: {
          title: '恢复核验',
          type: 'facts',
          fields: ['app_version', 'evidence_reference', 'rollback_plan', 'status'],
          dataset: 'context',
        },
      },
      {
        key: 'evidence',
        title: '回退恢复证据',
        main: {
          title: '回退恢复证据',
          type: 'evidence',
          dataset: 'evidence',
          columns: [
            {
              key: 'file_name',
              title: '材料',
              status: false,
            },
            {
              key: 'actor_name',
              title: '提交者',
              status: false,
            },
            {
              key: 'status',
              title: '核验状态',
              status: true,
            },
          ],
        },
        side: {
          title: '当前发布',
          type: 'facts',
          fields: [
            'app_version',
            'window_start',
            'window_end',
            'business_approver',
            'it_approver',
            'backup_reference',
            'rollback_plan',
          ],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '确认回退恢复完成',
        action: 'verify_execution',
        to: '12-07-01',
        primary: true,
      },
      {
        label: '转缺陷修复',
        action: 'navigate',
        to: '12-07-04',
        primary: false,
        requires: 'record',
      },
    ],
    note: '当前版本、窗口新增业务和原请求回执分别核验。保留原发布失败和回退记录，修复版本重新验证审批。',
  },
  {
    id: '12-07-13',
    title: '发布计划审批',
    kind: 'release',
    layout: 'review',
    steps: ['载入对象', '本人岗位审批', '处理回执'],
    views: [
      {
        key: 'approval',
        title: '发布计划审批',
        main: {
          title: '计划与执行',
          type: 'table',
          dataset: 'release_approvals',
          columns: [
            {
              key: 'name',
              title: '节点',
              status: false,
            },
            {
              key: 'actor_name',
              title: '责任岗位',
              status: false,
            },
            {
              key: 'status',
              title: '状态',
              status: true,
            },
          ],
        },
        side: {
          title: '当前发布',
          type: 'facts',
          fields: [
            'app_version',
            'window_start',
            'window_end',
            'business_approver',
            'it_approver',
            'backup_reference',
            'rollback_plan',
          ],
          dataset: 'context',
        },
      },
      {
        key: 'gates',
        title: '审批与部署门槛',
        main: {
          title: '审批与部署门槛',
          type: 'table',
          dataset: 'release_approvals',
          columns: [
            {
              key: 'name',
              title: '节点',
              status: false,
            },
            {
              key: 'evidence',
              title: '证据',
              status: false,
            },
            {
              key: 'status',
              title: '当前状态',
              status: true,
            },
          ],
        },
        side: {
          title: '当前发布',
          type: 'facts',
          fields: [
            'app_version',
            'window_start',
            'window_end',
            'business_approver',
            'it_approver',
            'backup_reference',
            'rollback_plan',
          ],
          dataset: 'context',
        },
      },
    ],
    actions: [
      {
        label: '批准发布计划',
        action: 'approve',
        to: '12-07-13',
        primary: true,
      },
      {
        label: '退回申请',
        action: 'return',
        to: '12-07-08',
        primary: false,
      },
      {
        label: '查看发布执行',
        action: 'navigate',
        to: '12-07-09',
        primary: false,
        requires: 'record',
      },
    ],
    reviewChoices: [
      {
        value: 'approve',
        label: '同意发布计划',
      },
      {
        value: 'return',
        label: '退回补充',
      },
    ],
    note: '业务与信息科各以本人身份独立审批，申请人不可代批。切换退回时清空本次同意意见，填写新原因；证据变化须重新审批，批准计划不自动部署。',
  },
];

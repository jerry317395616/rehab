"""Patient-list column contracts. Choices never grant source-field access."""

BASE = {
    'patient': ('患者', True),
    'encounter': ('本次就诊', True),
    'location': ('病区 / 床位', True),
    'setting': ('就诊场景', False),
    'team': ('责任团队', False),
    'course_status': ('疗程状态', False),
    'discharged_at': ('出院日期', False),
    'episodes': ('疗程', False),
    'followup_status': ('随访状态', False),
    'slots': ('预约时段', False),
    'project': ('项目', False),
    'checkin': ('签到', False),
    'tasks': ('当日任务', False),
    'order_status': ('医嘱状态', False),
    'department': ('来源科室', False),
    'bed': ('床位', False),
    'entered_at': ('实际入科时间', False),
    'admitted_at': ('实际入院时间', False),
    'sex': ('性别', False),
    'age': ('年龄', False),
    'last_assessment': ('最近评估时间', False),
    'pending_tasks': ('未完成任务数', False),
    'actions': ('操作', True),
}
DEFAULTS = {
    'current': ['patient', 'encounter', 'setting', 'team', 'course_status', 'actions'],
    'outpatient': ['patient', 'encounter', 'slots', 'project', 'checkin', 'actions'],
    'bedside': ['patient', 'location', 'team', 'tasks', 'order_status', 'actions'],
    'history': ['patient', 'encounter', 'discharged_at', 'episodes', 'followup_status', 'actions'],
    'discharge_pending': ['patient', 'encounter', 'setting', 'team', 'course_status', 'actions'],
}
EXTRAS = ['department', 'bed', 'entered_at', 'last_assessment', 'pending_tasks', 'admitted_at', 'sex', 'age']


def schema(mode, permitted):
    """A caller supplies authorization decisions; this module has no database I/O."""
    if mode not in DEFAULTS:
        raise ValueError('患者视图无效。')
    defaults = DEFAULTS[mode]
    keys = [*defaults, *(key for key in EXTRAS if key not in defaults)]
    result = []
    for key in keys:
        label, required = BASE[key]
        if not required and not permitted(key):
            continue
        if key == 'encounter' and mode == 'history':
            label = '出院就诊号'
        elif key == 'encounter' and mode == 'outpatient':
            label = '门诊就诊号'
        result.append(dict(key=key, label=label, required=required,
                           default=key in defaults,
                           anchor='end' if key == 'actions' else 'start' if required else ''))
    return result


def normalize(value, options, strict=True):
    """Pin identity and actions; remove revoked choices only when restoring preferences."""
    known = {item['key']: item for item in options}
    if value is None:
        value = [item['key'] for item in options if item['default']]
    if not isinstance(value, list) or len(value) > len(BASE) or any(not isinstance(key, str) for key in value):
        raise ValueError('列设置格式无效。')
    if strict and (len(value) != len(set(value)) or any(key not in known for key in value)):
        raise ValueError('列设置包含重复、无效或未获授权的字段，请重新选择。')
    leading = [item['key'] for item in options if item['anchor'] == 'start']
    trailing = [item['key'] for item in options if item['anchor'] == 'end']
    middle = []
    for key in value:
        if key in known and key not in leading + trailing + middle:
            middle.append(key)
    return leading + middle + trailing

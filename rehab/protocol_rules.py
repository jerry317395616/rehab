"""Versioned clinical configuration. No built-in diagnoses, doses or risk results."""
import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
from rehab.assessment_rules import integer

PROTOCOL = 'Rehab Protocol'
USE = 'Rehab Protocol Use'
EVENT = 'Rehab Protocol Event'
SCHEMA = 'rehab-protocol-v1'
KINDS = ('Recommendation', 'Order Set')
STATES = ('Draft', 'In Review', 'Published', 'Superseded', 'Withdrawn', 'Deleted')
_operation = ContextVar('rehab_protocol_operation', default=None)


@contextmanager
def protocol_operation(action):
    token = _operation.set(action)
    try:
        yield
    finally:
        _operation.reset(token)


def operation():
    return _operation.get()


def text(value, label, maximum=2000, optional=False):
    if not isinstance(value, str) or len(value) > maximum or (not optional and not value.strip()) or '\x00' in value:
        raise ValueError(f'{label}须为有效文字，最多 {maximum} 字。')
    return value.strip()


def number(value, label, low, high, optional=False):
    if optional and value is None:
        return None
    value = integer(value, label)
    if not low <= value <= high:
        raise ValueError(f'{label}须在 {low} 至 {high} 之间。')
    return value


def boolean(value, label):
    if not isinstance(value, bool):
        raise ValueError(f'{label}须明确选择是或否。')
    return value


def fingerprint(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):
        raise ValueError('量表版本摘要无效，请重新选择量表。')
    return value


def defaults(value):
    keys = {'duration_min', 'duration_max', 'period_kind', 'period_days', 'period_limit', 'gap_minutes', 'weekdays', 'equipment'}
    if not isinstance(value, dict) or set(value) != keys:
        raise ValueError('治疗默认规则字段不完整，不能包含患者风险核对或签章。')
    result = {key: number(value[key], label, low, high, True) for key, label, low, high in (
        ('duration_min', '默认最短分钟', 1, 720), ('duration_max', '默认最长分钟', 1, 720),
        ('period_days', '默认周期天数', 1, 366), ('period_limit', '默认周期次数', 1, 10000),
        ('gap_minutes', '默认间隔分钟', 0, 100000))}
    if result['duration_min'] is not None and result['duration_max'] is not None and result['duration_min'] > result['duration_max']:
        raise ValueError('默认最短时长不能大于最长时长。')
    if value['period_kind'] not in ('', 'Calendar', 'Rolling') or value['equipment'] not in ('', 'Required', 'Optional'):
        raise ValueError('默认周期或设备规则无效。')
    if not isinstance(value['weekdays'], list) or len(value['weekdays']) > 7:
        raise ValueError('默认星期无效。')
    days = [number(day, '星期', 0, 6) for day in value['weekdays']]
    if len(days) != len(set(days)):
        raise ValueError('默认星期不能重复。')
    return {**result, 'period_kind': value['period_kind'], 'equipment': value['equipment'], 'weekdays': sorted(days)}


def empty_defaults():
    return dict(duration_min=None, duration_max=None, period_kind='', period_days=None, period_limit=None,
                gap_minutes=None, weekdays=[], equipment='')


def normalize(value):
    if isinstance(value, str):
        if len(value) > 150000:
            raise ValueError('方案内容过大。')
        try:
            value = json.loads(value)
        except ValueError:
            raise ValueError('方案不是有效 JSON。') from None
    keys = {'schema', 'title', 'kind', 'category', 'impairment', 'description', 'review_due_on', 'recommend_enabled',
            'recommend_default', 'combination', 'business_type', 'assessment_dispatch', 'treatment_dispatch', 'rule', 'items', 'reference'}
    if not isinstance(value, dict) or set(value) != keys or value.get('schema') != SCHEMA:
        raise ValueError('方案字段与本版本不符。')
    result = {'schema': SCHEMA}
    for key, label, maximum in (('title', '方案名称', 200), ('category', '类型', 100), ('impairment', '功能障碍', 100),
                                ('description', '适用范围及说明', 4000), ('reference', '临床依据与使用权属', 4000)):
        result[key] = text(value[key], label, maximum)
        if key in ('title', 'category', 'impairment') and any(c in result[key] for c in '<>'):
            raise ValueError('名称、类型及功能障碍不能包含尖括号。')
    for key, choices in (('kind', KINDS), ('combination', ('Select', 'All')),
                          ('business_type', ('Assessment', 'Treatment', 'Mixed'))):
        if value[key] not in choices:
            raise ValueError('方案用途、医嘱业务类型或组合方式无效。')
        result[key] = value[key]
    for key in ('recommend_enabled', 'recommend_default', 'assessment_dispatch', 'treatment_dispatch'):
        result[key] = boolean(value[key], key)
    if result['recommend_default'] and not result['recommend_enabled']:
        raise ValueError('关闭推荐时不能设为默认推荐。')
    try:
        result['review_due_on'] = date.fromisoformat(value['review_due_on']).isoformat()
        if result['review_due_on'] != value['review_due_on']:
            raise ValueError()
    except (ValueError, TypeError):
        raise ValueError('请填写有效的复审日期。') from None
    rule = value['rule']
    if result['kind'] == 'Recommendation':
        if not isinstance(rule, dict) or set(rule) != {'template', 'template_digest', 'minimum', 'maximum'}:
            raise ValueError('推荐须绑定量表版本和总分区间。')
        result['rule'] = dict(template=text(rule['template'], '推荐量表', 140), template_digest=fingerprint(rule['template_digest']),
                              minimum=number(rule['minimum'], '最低总分', -100000, 100000), maximum=number(rule['maximum'], '最高总分', -100000, 100000))
        if result['rule']['minimum'] > result['rule']['maximum']:
            raise ValueError('最低总分不能大于最高总分。')
    else:
        if rule is not None or result['recommend_enabled'] or result['recommend_default']:
            raise ValueError('合并医嘱库不使用评估结果推荐开关。')
        result['rule'] = None
    if not isinstance(value['items'], list) or not 1 <= len(value['items']) <= 30:
        raise ValueError('每个方案须包含 1 至 30 个项目。')
    result['items'] = []
    seen = set()
    common = {'key', 'kind', 'title', 'default_selected'}
    for row in value['items']:
        if not isinstance(row, dict) or row.get('kind') not in ('Assessment', 'Treatment'):
            raise ValueError('方案项目类型无效。')
        extra = {'template', 'template_digest', 'stage', 'role'} if row['kind'] == 'Assessment' else {
            'therapy_type', 'sessions_planned', 'frequency', 'clinical_notes', 'order_term', 'defaults'}
        if set(row) != common | extra or not isinstance(row['key'], str) or not re.fullmatch('[a-z][a-z0-9_]{0,39}', row['key']) or row['key'] in seen:
            raise ValueError('方案项目字段或唯一标识无效。')
        seen.add(row['key'])
        item = dict(key=row['key'], kind=row['kind'], title=text(row['title'], '项目名称', 200),
                    default_selected=boolean(row['default_selected'], '默认选择'))
        if row['kind'] == 'Assessment':
            if row['stage'] not in ('Initial', 'Interim', 'Final') or row['role'] not in ('Rehab Physician', 'Rehab Therapist', 'Rehab Nurse'):
                raise ValueError('评估阶段或执行角色无效。')
            item.update(template=text(row['template'], '项目量表', 140), template_digest=fingerprint(row['template_digest']), stage=row['stage'], role=row['role'])
        else:
            if row['order_term'] not in ('', 'Long Term', 'Temporary'):
                raise ValueError('默认医嘱期限无效。')
            item.update(therapy_type=text(row['therapy_type'], '治疗项目', 140),
                        sessions_planned=number(row['sessions_planned'], '默认计划次数', 1, 10000, True),
                        frequency=text(row['frequency'], '默认频次说明', 140, True),
                        clinical_notes=text(row['clinical_notes'], '默认治疗内容', 2000, True),
                        order_term=row['order_term'], defaults=defaults(row['defaults']))
        if result['business_type'] != 'Mixed' and item['kind'] != result['business_type']:
            raise ValueError('项目与医嘱业务类型不一致。')
        result['items'].append(item)
    if result['kind'] == 'Recommendation' and not any(r['kind'] == 'Treatment' for r in result['items']):
        raise ValueError('治疗方案推荐须包含治疗项目。')
    return result


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def matches(value, source, category, impairment):
    rule = value['rule']
    return bool(value['kind'] == 'Recommendation' and value['recommend_enabled'] and rule and
                value['category'] == category and value['impairment'] == impairment and
                source['assessment_template'] == rule['template'] and source['template_digest'] == rule['template_digest'] and
                rule['minimum'] <= source['total_score'] <= rule['maximum'])


def selection(value, selected):
    if not isinstance(selected, list) or not selected or not all(isinstance(k, str) for k in selected) or len(selected) != len(set(selected)):
        raise ValueError('请选择不重复的方案项目。')
    enabled = [r for r in value['items'] if value['assessment_dispatch' if r['kind'] == 'Assessment' else 'treatment_dispatch']]
    known = {r['key'] for r in enabled}
    if not set(selected) <= known or (value['combination'] == 'All' and set(selected) != known):
        raise ValueError('所选项目已停用、超出方案范围或不符合全部组合方式。')
    return [r for r in enabled if r['key'] in selected]

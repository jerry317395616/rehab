"""Closed, deterministic screening rules; no clinical thresholds are supplied."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime
import json
import math
import re

RULE = 'Rehab Screening Rule'
CASE = 'Rehab Screening Case'
EVENT = 'Rehab Screening Event'
BATCH = 'Rehab Screening Batch'
VITALS = ('temperature', 'pulse', 'respiratory_rate', 'bp_systolic', 'bp_diastolic')
REGIONS = ('HeadNeck', 'UpperLimb', 'Trunk', 'LowerLimb', 'WholeBody', 'Other')
_operation = ContextVar('rehab_screening_operation', default=None)


def operation():
    return _operation.get()


@contextmanager
def screening_operation(action):
    token = _operation.set(action)
    try:
        yield
    finally:
        _operation.reset(token)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def text(value, label, maximum=140, blank=False):
    if not isinstance(value, str) or (not value.strip() and not blank) or len(value) > maximum or '\x00' in value:
        raise ValueError(label + '无效。')
    return value.strip()


def number(value, label, low, high, integer=False):
    if value is None:
        return None
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high or (integer and int(value) != value):
        raise ValueError(label + '无效。')
    return int(value) if integer else value


def closed(value, keys):
    if not isinstance(value, dict) or set(value) != set(keys.split()):
        raise ValueError('筛查内容存在缺失或额外字段。')


def normalize_screen_batch(value):
    """Validate a bounded set of distinct admission/rule source snapshots."""
    if isinstance(value, str):
        if len(value) > 20000:
            raise ValueError('筛查批次内容过长。')
        value = json.loads(value)
    if not isinstance(value, list) or not 1 <= len(value) <= 20:
        raise ValueError('每批请选择 1 至 20 条患者与规则匹配。')
    result, seen = [], set()
    for item in value:
        closed(item, 'admission rule source_digest')
        admission = text(item['admission'], '住院号')
        rule = text(item['rule'], '规则编号')
        if any(ord(c) < 32 or ord(c) == 127 for c in admission + rule):
            raise ValueError('筛查编号无效。')
        source_digest = item['source_digest']
        if not isinstance(source_digest, str) or not re.fullmatch(r'[0-9a-f]{64}', source_digest):
            raise ValueError('筛查来源摘要无效。')
        key = (rule, admission)
        if key in seen:
            raise ValueError('同一住院记录与规则不能重复选择。')
        seen.add(key)
        result.append(dict(admission=admission, rule=rule, source_digest=source_digest))
    return sorted(result, key=lambda item: (item['rule'], item['admission']))


def normalize(value):
    if isinstance(value, str):
        value = json.loads(value)
    keys='schema title diagnoses diagnosis_mode age_min age_max admission_hours_max vitals vital_max_age_hours risk region disease_group suggestion reference review_due_on recipient automatic'
    # Older published rules retain their original canonical form and digest.
    if isinstance(value,dict) and 'excluded_diagnoses' in value:keys+=' excluded_diagnoses'
    if isinstance(value,dict) and 'valid_from' in value:keys+=' valid_from'
    if isinstance(value,dict) and 'department_routes' in value:keys+=' department_routes'
    if isinstance(value,dict) and 'care_setting' in value:keys+=' care_setting'
    closed(value, keys)
    if value['schema'] != 'rehab-screening-v1':
        raise ValueError('筛查规则版本无效。')
    out = dict(value)
    for key, maximum in (('title', 200), ('disease_group', 140), ('suggestion', 2000), ('reference', 2000), ('recipient', 140)):
        out[key] = text(value[key], key, maximum)
    if value['diagnosis_mode'] not in ('Any', 'All') or value['risk'] not in ('High', 'Moderate', 'Review') or value['region'] not in REGIONS:
        raise ValueError('诊断匹配方式、风险或身体部位无效。')
    if type(value['automatic']) is not bool:
        raise ValueError('自动筛查须为明确的开关。')
    if value.get('care_setting','Inpatient') not in ('Inpatient','Outpatient'):
        raise ValueError('请选择住院或门诊筛查规则。')
    diagnoses = value['diagnoses']
    if not isinstance(diagnoses, list) or not 1 <= len(diagnoses) <= 30:
        raise ValueError('须选择 1 至 30 个已核对的诊断。')
    out['diagnoses'] = sorted(text(x, '诊断') for x in diagnoses)
    if len(set(out['diagnoses'])) != len(out['diagnoses']):
        raise ValueError('诊断不能重复。')
    if 'excluded_diagnoses' in value:
        excluded=value['excluded_diagnoses']
        if not isinstance(excluded,list) or len(excluded)>30:
            raise ValueError('排除诊断最多选择30项。')
        out['excluded_diagnoses']=sorted(text(x,'排除诊断') for x in excluded)
        if len(set(out['excluded_diagnoses']))!=len(out['excluded_diagnoses']):
            raise ValueError('排除诊断不能重复。')
        if set(out['diagnoses']).intersection(out['excluded_diagnoses']):
            raise ValueError('同一诊断不能同时作为纳入及排除条件。')
    if 'department_routes' in value:
        routes=value['department_routes']
        if not isinstance(routes,list) or len(routes)>100:
            raise ValueError('科室通知配置最多 100 项。')
        clean=[]
        for route in routes:
            closed(route,'department recipient')
            clean.append(dict(department=text(route['department'],'申请科室'),recipient=text(route['recipient'],'临床通知接收人')))
        clean.sort(key=lambda row:(row['department'],row['recipient']))
        if len({(row['department'],row['recipient']) for row in clean})!=len(clean):
            raise ValueError('相同科室和接收人不能重复配置。')
        out['department_routes']=clean
    for key in ('age_min', 'age_max'):
        out[key] = number(value[key], key, 0, 130, integer=True)
    if out['age_min'] is not None and out['age_max'] is not None and out['age_min'] > out['age_max']:
        raise ValueError('年龄下限不能超过上限。')
    out['admission_hours_max'] = number(value['admission_hours_max'], '入院小时上限', 1, 8760)
    if value.get('care_setting','Inpatient')=='Outpatient' and out['admission_hours_max'] is not None:
        raise ValueError('门诊规则不能使用住院入院时窗。')
    if not isinstance(value['vitals'], list) or len(value['vitals']) > len(VITALS):
        raise ValueError('生命体征条件无效。')
    seen = set(); out['vitals'] = []
    for row in value['vitals']:
        closed(row, 'field minimum maximum')
        if row['field'] not in VITALS or row['field'] in seen:
            raise ValueError('生命体征字段无效或重复。')
        seen.add(row['field'])
        lo = number(row['minimum'], '生命体征下限', -10000, 10000)
        hi = number(row['maximum'], '生命体征上限', -10000, 10000)
        if (lo is None and hi is None) or (lo is not None and hi is not None and lo > hi):
            raise ValueError('生命体征范围无效。')
        out['vitals'].append(dict(field=row['field'], minimum=lo, maximum=hi))
    out['vitals'].sort(key=lambda r: r['field'])
    out['vital_max_age_hours'] = number(value['vital_max_age_hours'], '体征有效小时数', 1, 8760)
    if bool(out['vitals']) != (out['vital_max_age_hours'] is not None):
        raise ValueError('生命体征条件必须同时指定数据有效时长。')
    if date.fromisoformat(value['review_due_on']).isoformat() != value['review_due_on']:
        raise ValueError('复审日期无效。')
    if 'valid_from' in value:
        if not isinstance(value['valid_from'],str) or date.fromisoformat(value['valid_from']).isoformat()!=value['valid_from']:
            raise ValueError('生效日期无效。')
        if value['valid_from']>value['review_due_on']:
            raise ValueError('生效日期不能晚于复审日期。')
    return out


def effective_on(value, day):
    # Legacy rules had no separately scheduled start; retain their original meaning.
    day=day.isoformat() if isinstance(day,date) else str(day)
    return (not value.get('valid_from') or value['valid_from']<=day) and value['review_due_on']>=day


def evaluate(rule, facts, now):
    """Three-valued ALL: unavailable required evidence cannot become low risk."""
    reasons, unknown, failed = [], [], []
    setting=rule.get('care_setting','Inpatient')
    if setting!=facts.get('care_setting','Inpatient'):
        return dict(state='Unknown',reasons=[],missing=['规则不适用于当前就诊类型'],unmatched=[])
    diagnoses = facts.get('diagnoses');diagnosis_label='门诊诊断' if setting=='Outpatient' else '住院诊断'
    if not diagnoses:
        unknown.append(diagnosis_label+'缺失或不可读')
    else:
        matching = sorted(set(diagnoses).intersection(rule['diagnoses']))
        passed = bool(matching) if rule['diagnosis_mode'] == 'Any' else set(rule['diagnoses']).issubset(diagnoses)
        (reasons if passed else failed).append(diagnosis_label+('匹配' if passed else '未满足规则'))
        if rule.get('excluded_diagnoses'):
            excluded=set(diagnoses).intersection(rule['excluded_diagnoses'])
            (failed if excluded else reasons).append(diagnosis_label+'命中排除条件' if excluded else '已登记'+diagnosis_label+'未命中排除条件')
    if rule['age_min'] is not None or rule['age_max'] is not None:
        try:
            born = date.fromisoformat(facts['dob']); today = now.date()
            age = today.year-born.year-((today.month, today.day) < (born.month, born.day))
            if age < 0 or age > 130:
                raise ValueError()
            passed = (rule['age_min'] is None or age >= rule['age_min']) and (rule['age_max'] is None or age <= rule['age_max'])
            (reasons if passed else failed).append('年龄符合范围' if passed else '年龄未满足规则')
        except (KeyError, ValueError, TypeError):
            unknown.append('出生日期缺失、不可读或无效')
    if setting=='Inpatient':
        try:
            admitted = datetime.fromisoformat(facts['admitted_at'])
            hours = (now-admitted).total_seconds()/3600
            if hours < 0:
                raise ValueError()
            if rule['admission_hours_max'] is not None:
                passed = hours <= rule['admission_hours_max']
                (reasons if passed else failed).append('处于规则入院时窗' if passed else '已超过规则入院时窗')
        except (KeyError, TypeError, ValueError):
            unknown.append('入院时间缺失或无效')
    if rule['vitals']:
        vital = facts.get('vital')
        try:
            elapsed = (now-datetime.fromisoformat(vital['measured_at'])).total_seconds()/3600
            if not 0 <= elapsed <= rule['vital_max_age_hours']:
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            unknown.append('最新生命体征缺失、不可读、过期或时间无效'); vital = None
        if vital:
            for row in rule['vitals']:
                raw = vital.get(row['field'])
                try:
                    if raw is None or isinstance(raw, bool) or not str(raw).strip():
                        raise ValueError()
                    number_value = float(raw)
                    if not math.isfinite(number_value):
                        raise ValueError()
                    passed = (row['minimum'] is None or number_value >= row['minimum']) and (row['maximum'] is None or number_value <= row['maximum'])
                    (reasons if passed else failed).append(row['field'] + ('符合范围' if passed else '未满足范围'))
                except (TypeError, ValueError, OverflowError):
                    unknown.append(row['field'] + '未记录有效数值')
    # A definite false predicate is NotMatched, while missing evidence remains visible.
    state = 'NotMatched' if failed else ('Unknown' if unknown else 'Matched')
    return dict(state=state, reasons=reasons, missing=unknown, unmatched=failed)

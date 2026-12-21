"""Explicit follow-up schedules and answers; no clinical advice or contact delivery."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
import json
import re

from rehab.assessment_rules import digest, integer, validate_note

SCHEMA = 'rehab-followup-v1'
SCHEMA_V2 = 'rehab-followup-v2'
ROLES = ('Rehab Physician', 'Rehab Therapist', 'Rehab Nurse')
CLINICAL_ROLES = ('Rehab Physician', 'Rehab Nurse', 'Rehab Clinical Reviewer')
MAX_NODES = 100
_action = ContextVar('rehab_followup_action', default=None)


@contextmanager
def followup_operation(action):
    token = _action.set(action)
    try:
        yield
    finally:
        _action.reset(token)


def operation():
    return _action.get()


def parsed(value, maximum=200000):
    if isinstance(value, str):
        if len(value) > maximum:
            raise ValueError('随访内容过大。')
        try:
            return json.loads(value)
        except ValueError:
            raise ValueError('随访内容格式无效。') from None
    return value


def exact(value, keys, label):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise ValueError(label + '字段不完整或包含未知字段。')


def number(value, label, low, high):
    result = integer(value, label)
    if not low <= result <= high:
        raise ValueError(f'{label}须在 {low} 至 {high} 之间。')
    return result


def text(value, label, maximum=200, required=True):
    return validate_note(value, label, required=required, maximum=maximum)


def day(value):
    if isinstance(value, datetime):
        raise ValueError('随访日期须为日历日期。')
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise ValueError('随访日期须使用 YYYY-MM-DD 格式。')
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError('随访日期无效。') from None


def timestamp(value):
    try:
        result = datetime.fromisoformat(value) if isinstance(value, str) else value
    except ValueError:
        raise ValueError('实际随访时间无效。') from None
    if not isinstance(result, datetime) or result.tzinfo is not None:
        raise ValueError('实际随访时间须使用站点本地时间。')
    return result


def decimal_value(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(label + '须为数值。')
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        raise ValueError(label + '无效。') from None
    if not result.is_finite() or abs(result) > 100000 or result.as_tuple().exponent < -3:
        raise ValueError(label + '须为有限数值，最多三位小数且绝对值不超过100000。')
    return result


def json_number(value):
    return int(value) if value == value.to_integral_value() else float(value)


def scale_definition(value):
    exact(value, ('minimum', 'maximum', 'step', 'unit', 'lower_label', 'upper_label'), '评分规则')
    low, high, step = (decimal_value(value[k], label) for k, label in (
        ('minimum', '最低分'), ('maximum', '最高分'), ('step', '评分步长')))
    if not low < high or step <= 0 or step > high-low or (high-low) % step:
        raise ValueError('评分须有有效上下限与正步长，上下限差值须为步长的整数倍。')
    return dict(minimum=json_number(low), maximum=json_number(high), step=json_number(step),
                unit=text(value['unit'], '评分单位', 20),
                lower_label=text(value['lower_label'], '最低分含义', 200),
                upper_label=text(value['upper_label'], '最高分含义', 200))


def question_source(value):
    exact(value, ('question', 'digest', 'direct', 'questionnaires'), '题库版本来源')
    name = text(value['question'], '题库题目版本', 140)
    fingerprint = value['digest']
    if not isinstance(fingerprint, str) or not re.fullmatch('[a-f0-9]{64}', fingerprint):
        raise ValueError('题库题目版本摘要无效。')
    rows = value['questionnaires']
    if not isinstance(value['direct'], bool) or not value['direct'] and not rows:
        raise ValueError('题目须保留直接选择或原问卷来源。')
    if not isinstance(rows, list) or len(rows) > 10:
        raise ValueError('一个题目最多组合十份问卷。')
    seen, result = set(), []
    for row in rows:
        exact(row, ('name', 'digest'), '问卷版本来源')
        item = text(row['name'], '问卷版本', 140)
        if item in seen or not isinstance(row['digest'], str) or not re.fullmatch('[a-f0-9]{64}', row['digest']):
            raise ValueError('问卷版本重复或摘要无效。')
        seen.add(item);result.append(dict(name=item, digest=row['digest']))
    return dict(question=name, digest=fingerprint, direct=value['direct'], questionnaires=sorted(result, key=lambda r: r['name']))


def bank_question_key(name):
    return 'q' + digest([name])[:32]


def questions(value, schema=SCHEMA):
    if not isinstance(value, list) or not 1 <= len(value) <= 40:
        raise ValueError('随访内容须包含 1 至 40 项问题。')
    result, seen = [], set()
    for row in value:
        if not isinstance(row, dict):
            raise ValueError('随访问题格式无效。')
        fields = ('key', 'label', 'kind', 'required', 'choices')
        if schema == SCHEMA_V2:
            if row.get('kind') == 'Scale':fields += ('scale',)
            if 'source' in row:fields += ('source',)
        exact(row, fields, '随访问题')
        key = row['key']
        if not isinstance(key, str) or not re.fullmatch(r'q[a-z0-9_]{1,39}', key) or key in seen:
            raise ValueError('随访问题标识须有效且唯一。')
        seen.add(key)
        kinds = ('Text', 'Choice', 'YesNo', 'MultiChoice', 'Scale') if schema == SCHEMA_V2 else ('Text', 'Choice', 'YesNo')
        if row['kind'] not in kinds or not isinstance(row['required'], bool):
            raise ValueError('随访问题类型及必填标记无效。')
        choices = row['choices']
        if not isinstance(choices, list) or (row['kind'] not in ('Choice', 'MultiChoice') and choices):
            raise ValueError('只有单选或多选问题可以配置选项。')
        if row['kind'] in ('Choice', 'MultiChoice'):
            if not 2 <= len(choices) <= 20:
                raise ValueError('单选或多选问题须配置 2 至 20 个选项。')
            choices = [text(v, '随访选项', 100) for v in choices]
            if len(set(choices)) != len(choices):
                raise ValueError('随访选项不能重复。')
        item = dict(key=key, label=text(row['label'], '随访问题'), kind=row['kind'], required=row['required'], choices=choices)
        if row['kind'] == 'Scale':item['scale'] = scale_definition(row['scale'])
        if 'source' in row:
            item['source'] = question_source(row['source'])
            if key != bank_question_key(item['source']['question']):
                raise ValueError('题库问题标识与原版本不一致。')
        result.append(item)
    return result


def normalize(value):
    value = parsed(value)
    exact(value, ('schema', 'mode', 'interval_days', 'repeat_count', 'nodes', 'questions'), '随访规则')
    if value['schema'] not in (SCHEMA, SCHEMA_V2) or value['mode'] not in ('Fixed', 'Nodes', 'Combined'):
        raise ValueError('随访规则版本或模式无效。')
    result = dict(schema=value['schema'], mode=value['mode'], interval_days=None, repeat_count=None, nodes=[], questions=questions(value['questions'], value['schema']))
    if value['mode'] in ('Fixed', 'Combined'):
        result['interval_days'] = number(value['interval_days'], '固定间隔天数', 1, 3660)
        result['repeat_count'] = number(value['repeat_count'], '固定节点次数', 1, MAX_NODES)
        if (result['repeat_count'] - 1) * result['interval_days'] > 3660:
            raise ValueError('随访节点须在起始日后 3660 天内。')
    elif value['interval_days'] is not None or value['repeat_count'] is not None:
        raise ValueError('指定节点模式不能包含固定间隔规则。')
    nodes = value['nodes']
    if not isinstance(nodes, list) or len(nodes) > MAX_NODES or (value['mode'] == 'Fixed' and nodes) or (value['mode'] != 'Fixed' and not nodes):
        raise ValueError('请按所选模式配置随访节点。')
    seen = set()
    for row in nodes:
        exact(row, ('key', 'offset_days', 'label'), '随访节点')
        key = row['key']
        if not isinstance(key, str) or not re.fullmatch(r'n[a-z0-9_]{1,39}', key) or key in seen:
            raise ValueError('指定节点标识须有效且唯一。')
        seen.add(key)
        result['nodes'].append(dict(key=key, offset_days=number(row['offset_days'], '节点距起始日天数', 0, 3660), label=text(row['label'], '节点名称')))
    result['nodes'].sort(key=lambda r: (r['offset_days'], r['key']))
    if len(expand(result)) > MAX_NODES:
        raise ValueError('固定与指定节点合计不能超过 100 个日期。')
    return result


def expand(value, starts_on=None):
    """Same-day fixed/custom nodes form one contact with all original keys."""
    rows = list(value['nodes'])
    if value['mode'] in ('Fixed', 'Combined'):
        rows += [dict(key=f'f{i + 1:03d}', offset_days=i * value['interval_days'], label=f'第 {i + 1} 次随访') for i in range(value['repeat_count'])]
    merged = {}
    for row in rows:
        target = merged.setdefault(row['offset_days'], dict(offset_days=row['offset_days'], keys=[], labels=[]))
        target['keys'].append(row['key'])
        target['labels'].append(row['label'])
    result = []
    for offset, row in sorted(merged.items()):
        row['keys'] = sorted(row['keys'])
        row['label'] = ' / '.join(dict.fromkeys(row['labels']))
        if len(row['label']) > 4000:
            raise ValueError('同日合并的随访节点名称过长，请精简名称。')
        if starts_on is not None:
            try:
                row['due_on'] = str(day(starts_on) + timedelta(days=offset))
            except (OverflowError, ValueError):
                raise ValueError('随访日期超出日历范围。') from None
        result.append(row)
    return result


def revision_nodes(value, starts_on, completed_keys):
    """Retain prior successful contact nodes; do not silently complete new keys."""
    completed = set(completed_keys)
    result = []
    for row in expand(value, starts_on):
        overlap = completed.intersection(row['keys'])
        if overlap and not set(row['keys']).issubset(completed):
            raise ValueError('已完成节点与新增节点落在同一天，请调整新增节点日期；不能把新节点标记为已完成。')
        if not overlap:
            result.append(row)
    return result


def answers(value, schema, complete=False):
    value = parsed(value)
    if not isinstance(value, dict) or set(value) - {r['key'] for r in schema}:
        raise ValueError('随访回答包含无效项目。')
    result = {}
    for row in schema:
        current = value.get(row['key'])
        if current is not None:
            if row['kind'] == 'Text':
                current = text(current, '随访回答', 4000, required=False)
            elif row['kind'] == 'YesNo' and not isinstance(current, bool):
                raise ValueError('是/否问题须明确选择，不能把空值当作否。')
            elif row['kind'] == 'Choice' and current not in row['choices']:
                raise ValueError('随访回答不是当前版本的有效选项。')
            elif row['kind'] == 'MultiChoice':
                if not isinstance(current, list) or any(not isinstance(v, str) for v in current) or len(set(current)) != len(current) or set(current)-set(row['choices']):
                    raise ValueError('多选回答须从当前版本选择，不能重复或包含未知选项。')
                current = [v for v in row['choices'] if v in current] or None
            elif row['kind'] == 'Scale':
                rule = row['scale'];score = decimal_value(current, '评分')
                low, high, step = (Decimal(str(rule[k])) for k in ('minimum', 'maximum', 'step'))
                if not low <= score <= high or (score-low) % step:
                    raise ValueError('评分须在当前量表上下限及步长范围内。')
                current = json_number(score)
        if complete and row['required'] and (current is None or current == ''):
            raise ValueError('请填写所有必答随访问题。')
        result[row['key']] = current
    return result


RECORD_FIELDS = ('performed_at', 'method', 'outcome', 'respondent', 'relationship', 'identity_confirmed', 'answers', 'summary', 'needs_action', 'action_plan', 'early_reason')


def record(value, schema, complete=False):
    value = parsed(value)
    # Omit the optional key for legacy records to preserve canonical archive digests.
    optional = set(value).intersection({'revisit_on', 'home'}) if isinstance(value, dict) else set()
    exact(value, (*RECORD_FIELDS, *optional), '随访记录')
    result = {k: value[k] for k in RECORD_FIELDS}
    choices = {'method': ('Telephone', 'InPerson', 'Video', 'Other'), 'outcome': ('Completed', 'NoAnswer', 'Declined', 'Unable'),
               'respondent': ('Patient', 'Guardian', 'Other', 'NotReached'), 'needs_action': ('Yes', 'No', 'NotAssessed')}
    for key, options in choices.items():
        if result[key] not in options and (complete or result[key] not in (None, '')):
            raise ValueError('请明确选择随访方式、联系结果、对象及后续处置情况。')
    if result['identity_confirmed'] is not None and not isinstance(result['identity_confirmed'], bool):
        raise ValueError('身份核对须明确选择是或否。')
    result['performed_at'] = str(timestamp(result['performed_at'])) if result['performed_at'] else None
    if complete and not result['performed_at']:
        raise ValueError('请填写实际联系时间。')
    for key, label, limit in (('relationship', '联系对象关系', 200), ('summary', '随访结论或未完成原因', 4000), ('action_plan', '后续处置方案', 4000), ('early_reason', '提前随访原因', 2000)):
        result[key] = text(result[key], label, limit, required=complete and (key == 'summary' or (key == 'action_plan' and result['needs_action'] == 'Yes')))
    connected = result['outcome'] == 'Completed'
    if 'home' in optional:
        if not connected or result['identity_confirmed'] is not True or result['respondent'] not in ('Patient', 'Guardian', 'Other'):
            raise ValueError('仅在成功联系并核实对象身份后登记居家指导。')
        home = value['home']
        exact(home, ('program', 'precautions', 'feedback'), '居家指导')
        result['home'] = {
            key: text(home[key], label, 2000, required=complete and key != 'feedback')
            for key, label in (('program', '实际指导内容'), ('precautions', '注意事项'), ('feedback', '执行反馈'))
        }
    if 'revisit_on' in optional:
        due = day(value['revisit_on'])
        if not connected or result['needs_action'] != 'Yes':
            raise ValueError('只有成功联系并明确需要后续处置时，才能安排复诊提醒。')
        if result['performed_at'] and due < timestamp(result['performed_at']).date():
            raise ValueError('复诊日期不能早于实际联系日期。')
        result['revisit_on'] = str(due)
    result['answers'] = answers(result['answers'], schema, complete=complete and connected)
    if complete:
        if connected:
            if result['identity_confirmed'] is not True or result['respondent'] == 'NotReached' or result['needs_action'] == 'NotAssessed':
                raise ValueError('完成随访须核实联系对象身份并明确后续处置情况。')
            if result['respondent'] != 'Patient' and not result['relationship']:
                raise ValueError('请填写代答人或其他联系对象与患者的关系。')
        else:
            if any(v is not None and v != '' for v in result['answers'].values()) or result['needs_action'] != 'NotAssessed':
                raise ValueError('未完成联系不能伪造患者回答或临床处置评估。')
            if result['outcome'] == 'NoAnswer' and (result['respondent'] != 'NotReached' or result['identity_confirmed'] is not False):
                raise ValueError('无人接听应登记为未接通，不能标记身份已确认。')
    return result


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def record_digest(doc):
    return digest({k: str(doc.get(k) or '') for k in ('name', 'followup_plan', 'followup_task', 'patient', 'company', 'recorded_by', 'task_snapshot', 'record_json', 'submitted_at')})

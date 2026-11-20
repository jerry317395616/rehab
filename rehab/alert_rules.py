"""Closed alert predicates. Dates are site-local; no free-form SQL or Python rules."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta
import json

SOURCES = {
    'PreDischarge': ('Inpatient Record', 'expected_discharge', 'days', '预出院'),
    'OrderReviewOverdue': ('Rehab Order', 'submitted_at', 'minutes', '医嘱待临床确认超时'),
    'OrderSignatureOverdue': ('Rehab Order', 'reviewed_at', 'minutes', '历史医嘱确认核对提醒'),
    'QualityCaseReviewOverdue': ('Rehab Quality Case', 'review_requested_at', 'minutes', '质控病例待审核超时'),
    'QualityCaseSourceStale': ('Rehab Quality Case', 'reviewed_at', 'event', '质控病例来源需重新核对'),
    'ScreeningReviewOverdue': ('Rehab Screening Case', 'review_requested_at', 'minutes', '早期筛查待复核超时'),
    'QualityReportReviewOverdue': ('Rehab Quality Report', 'review_requested_at', 'minutes', '质控报表待审核超时'),
    'QualityResourceReviewOverdue': ('Rehab Quality Resource Ledger', 'review_requested_at', 'minutes', '质控资源台账待审核超时'),
    'QualityDatasetReviewOverdue': ('Rehab Quality Dataset', 'review_requested_at', 'minutes', '质控数据集待审核超时'),
    'AssessmentOverdue': ('Rehab Assessment Task', 'due_date', 'days', '评估逾期'),
    'TreatmentOverdue': ('Rehab Treatment Task', 'ends_at', 'minutes', '治疗逾期'),
    'NursingOverdue': ('Rehab Nursing Task', 'due_at', 'minutes', '护理逾期'),
    'FollowupOverdue': ('Rehab Followup Task', 'due_on', 'days', '随访逾期'),
    'ClinicalDraftOverdue': ('Rehab Clinical Record', 'creation', 'minutes', '治疗/护理记录草稿超时'),
    'ClinicalAdverse': ('Rehab Clinical Record', 'submitted_at', 'event', '治疗/护理不良事件'),
    'EvaluationAdverse': ('Rehab Course Evaluation', 'submitted_at', 'event', '疗程评估不良事件'),
    'FollowupAction': ('Rehab Followup Record', 'submitted_at', 'event', '随访需进一步处置'),
}
IMMEDIATE_KINDS = {'Rehab Clinical Record': 'ClinicalAdverse',
                   'Rehab Course Evaluation': 'EvaluationAdverse',
                   'Rehab Followup Record': 'FollowupAction'}


def submitted_for_fast_scan(doctype, value):
    if doctype not in IMMEDIATE_KINDS or not value or value.get('status') != 'Submitted':
        return False
    return value.get('docstatus') == (0 if doctype == 'Rehab Followup Record' else 1)


_operation = ContextVar('rehab_alert_operation', default=None)


@contextmanager
def alert_operation(action):
    token = _operation.set(action)
    try:
        yield
    finally:
        _operation.reset(token)


def operation():
    return _operation.get()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def normalize(value):
    if isinstance(value, str):
        value = json.loads(value)
    keys = {'kind', 'threshold', 'lookback_days', 'department', 'recipient_mode', 'recipients', 'priority'}
    if not isinstance(value, dict) or set(value) not in (keys, keys | {'escalation'}):
        raise ValueError('预警规则字段不完整或包含不支持的条件。')
    result = dict(value)
    if value['kind'] not in SOURCES:
        raise ValueError('不支持该预警场景。')
    for field, maximum in (('threshold', 43200 if SOURCES[value['kind']][2] == 'minutes' else 365), ('lookback_days', 366)):
        number = value[field]
        if isinstance(number, bool) or not isinstance(number, int) or not (0 if field == 'threshold' else 1) <= number <= maximum:
            raise ValueError('预警阈值或回查范围无效。')
    if SOURCES[value['kind']][2] == 'event' and value['threshold'] != 0:
        raise ValueError('明确事件预警不接受推测性的风险阈值。')
    if value['recipient_mode'] not in ('Self', 'Assignee', 'Selected') or value['priority'] not in ('Normal', 'Urgent'):
        raise ValueError('接收方式或优先级无效。')
    if not isinstance(value['department'], str) or len(value['department']) > 140:
        raise ValueError('科室无效。')
    users = value['recipients']
    if not isinstance(users, list) or len(users) > 20 or len(set(users)) != len(users) or any(not isinstance(u, str) or not u or len(u) > 140 for u in users):
        raise ValueError('最多选择 20 名不同的接收人。')
    if (value['recipient_mode'] == 'Selected') != bool(users):
        raise ValueError('指定接收人模式须选择人员，其他模式不接受额外人员。')
    if value['recipient_mode'] == 'Assignee' and value['kind'] not in ('AssessmentOverdue', 'TreatmentOverdue', 'NursingOverdue', 'FollowupOverdue', 'OrderReviewOverdue', 'QualityCaseReviewOverdue', 'QualityReportReviewOverdue', 'QualityResourceReviewOverdue', 'QualityDatasetReviewOverdue', 'ScreeningReviewOverdue'):
        raise ValueError('该场景没有明确任务执行人，请选择本人或指定人员。')
    if value['kind']=='QualityResourceReviewOverdue' and value['department']:
        raise ValueError('资源台账属于机构范围，不能指定科室。')
    result['recipients'] = sorted(users)
    if 'escalation' in value:
        e=value['escalation']
        if not isinstance(e,dict) or set(e)!={'after_minutes','recipients'}:raise ValueError('升级规则字段无效。')
        minutes=e['after_minutes'];targets=e['recipients']
        if type(minutes) is not int or not 1<=minutes<=43200:raise ValueError('升级等待时间须为1至43200分钟。')
        if not isinstance(targets,list) or not 1<=len(targets)<=10 or any(not isinstance(u,str) or not u or len(u)>140 for u in targets) or len(set(targets))!=len(targets):raise ValueError('升级须指定1至10名不同接收人。')
        result['escalation']=dict(after_minutes=minutes,recipients=sorted(targets))
    return result


def instant(value):
    if isinstance(value, datetime):
        result = value
    else:
        result = datetime.fromisoformat(str(value))
    if result.tzinfo is not None:
        raise ValueError('预警时间必须使用站点本地时间。')
    return result


def escalation_due(policy,alert,at):
    """An original must remain open until the exact opt-in deadline."""
    escalation=policy.get('escalation')
    if not escalation or alert.get('status')!='Open' or not alert.get('active_key') or alert.get('escalated_from') or not alert.get('detected_at'):
        return False
    return instant(alert['detected_at'])+timedelta(minutes=escalation['after_minutes'])<=instant(at)


def delivery_recipient_allowed(policy,alert,parent,direct,at):
    """Evaluate the explicitly configured recipient, including a live escalation parent."""
    if not alert.get('escalated_from'):
        return alert.get('recipient') in direct
    if not isinstance(parent,dict) or parent.get('name')!=alert.get('escalated_from') or not escalation_due(policy,parent,at):return False
    fields=('family','kind','company','patient','department','source_doctype','source_name')
    if any(str(parent.get(k) or '')!=str(alert.get(k) or '') for k in fields):return False
    recipient=alert.get('recipient')
    return bool(parent.get('recipient') in direct and recipient!=parent.get('recipient') and recipient not in direct and recipient in policy['escalation']['recipients'])


REVIEW_CYCLE_KINDS=frozenset(('QualityCaseReviewOverdue','QualityReportReviewOverdue','QualityResourceReviewOverdue','QualityDatasetReviewOverdue'))
CYCLE_KINDS=REVIEW_CYCLE_KINDS|{'ScreeningReviewOverdue'}
INSTITUTIONAL_KINDS=frozenset(('QualityReportReviewOverdue','QualityResourceReviewOverdue','QualityDatasetReviewOverdue'))
OVERDUE_KINDS=frozenset(('AssessmentOverdue','TreatmentOverdue','NursingOverdue','FollowupOverdue','ClinicalDraftOverdue','OrderReviewOverdue','OrderSignatureOverdue'))|REVIEW_CYCLE_KINDS

def same_occurrence(kind,facts,source):
    """A re-submitted case is a new review, even before the next scan."""
    if kind not in CYCLE_KINDS:return True
    try:
        if isinstance(facts,str):facts=json.loads(facts)
        return bool(isinstance(facts,dict) and facts.get('review_cycle') and facts['review_cycle']==source.get('review_cycle') and facts.get('source_time') and source.get('review_requested_at') and instant(facts['source_time'])==instant(source['review_requested_at']))
    except (ValueError,TypeError,KeyError,OverflowError):return False

def overdue_window(policy,at):
    """Exact source-time bounds for overdue discovery, not alert clearing."""
    if policy['kind'] not in OVERDUE_KINDS:return None
    at=instant(at);since=at-timedelta(days=policy['lookback_days'])
    if SOURCES[policy['kind']][2]=='days':
        return since.date(),at.date()-timedelta(days=policy['threshold']+1)
    return since,at-timedelta(minutes=policy['threshold'])


def matches(policy, source, at):
    """No lookback here: an old open occurrence must not clear as time advances."""
    at = instant(at)
    kind = policy['kind']
    if source.get('docstatus') == 2:
        return False
    status = source.get('review_status') if kind=='QualityDatasetReviewOverdue' else source.get('status')
    if kind=='QualityCaseSourceStale':
        return status=='Verified' and source.get('source_stale') is True
    if kind == 'PreDischarge':
        due = source.get('expected_discharge')
        return bool(status == 'Admitted' and due and at.date() <= instant(due).date() <= (at + timedelta(days=policy['threshold'])).date())
    states = {'ScreeningReviewOverdue': ('New',), 'OrderReviewOverdue': ('Pending Review',), 'OrderSignatureOverdue': ('Awaiting Signature',),
              'QualityCaseReviewOverdue': ('In Review',),
              'QualityReportReviewOverdue': ('In Review',),
              'QualityResourceReviewOverdue': ('In Review',), 'QualityDatasetReviewOverdue': ('In Review',),
              'AssessmentOverdue': ('Assigned', 'In Progress'), 'TreatmentOverdue': ('Scheduled', 'Accepted'),
              'NursingOverdue': ('Assigned', 'Verified', 'Mismatch'), 'FollowupOverdue': ('Pending',), 'ClinicalDraftOverdue': ('Draft',)}
    if kind in states:
        value = source.get(SOURCES[kind][1])
        if status not in states[kind] or not value or kind in CYCLE_KINDS and not source.get('review_cycle') or kind=='QualityDatasetReviewOverdue' and source.get('status')!='Completed':
            return False
        due = instant(value)
        return due.date() + timedelta(days=policy['threshold']) < at.date() if SOURCES[kind][2] == 'days' else due + timedelta(minutes=policy['threshold']) <= at
    if kind in ('ClinicalAdverse', 'EvaluationAdverse'):
        return status == 'Submitted' and source.get('docstatus') == 1 and source.get('adverse_event') == 'Yes' and bool(source.get('submitted_at'))
    if kind == 'FollowupAction':
        if status != 'Submitted' or not source.get('submitted_at'):
            return False
        data = source.get('record_json')
        data = json.loads(data) if isinstance(data, str) else data
        return isinstance(data, dict) and data.get('needs_action') == 'Yes'
    return False

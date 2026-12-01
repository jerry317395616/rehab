"""Versioned opt-in rules and a permission-aware, retained in-app alert inbox.

No email, SMS, WeChat or Notification Log inserts occur here. In particular the
native Notification Log controller can send email, so it is deliberately unused.
"""
from rehab.function_access import business_whitelist, business_functions
from contextlib import contextmanager
from datetime import timedelta
import json
import re
import time
import uuid
import frappe
from frappe.realtime import get_user_room
from redis.exceptions import LockError
from frappe.utils import now_datetime, get_datetime
from rehab.alert_permissions import RULE, ALERT, EVENT, permission
from rehab.alert_rules import SOURCES, REVIEW_CYCLE_KINDS, CYCLE_KINDS, alert_operation, canonical, normalize, matches, overdue_window, escalation_due, delivery_recipient_allowed, same_occurrence
from rehab.alert_sources import eligible, fields_allowed, identity, visible, latest_screening_event
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.care_catalog import check_version
from rehab.permissions import is_manager
from rehab.scheduling_writes import controlled_write

RULE_FIELDS = ('name', 'title', 'company', 'family', 'version', 'status', 'kind', 'created_by', 'changed_by', 'changed_at', 'change_reason',
               'last_scan_at', 'last_scan_count', 'last_scan_error', 'scan_cursor', 'reconcile_cursor', 'modified')
ALERT_FIELDS = ('name', 'rule', 'kind', 'company', 'patient', 'department', 'source_doctype', 'source_name', 'recipient', 'priority', 'status',
                'detected_at', 'in_app_status', 'acknowledged_by', 'acknowledged_at', 'resolved_by', 'resolved_at', 'resolution_note', 'cleared_at', 'modified')
BATCH = 50
QUALITY_SOURCE_BATCH = 10


def batch_size(kind):
    return QUALITY_SOURCE_BATCH if kind in ('QualityCaseSourceStale','ScreeningReviewOverdue') else BATCH


def deny(message='您没有该预警或规则的操作权限。'):
    frappe.throw(message, frappe.PermissionError)


def access():
    if not eligible(frappe.session.user):
        deny()


def clean(value, label, maximum=500, required=True):
    if not isinstance(value, str) or len(value.strip()) > maximum or (required and not value.strip()):
        frappe.throw(f'{label}无效。')
    return value.strip()


def version(doc, value):
    try:
        check_version(doc, value)
    except (ValueError, TypeError, OverflowError):
        frappe.throw('预警版本编号无效，请刷新后重试。')


def policy(value):
    try:
        return normalize(value)
    except (ValueError, TypeError, KeyError):
        frappe.throw('预警规则无效，请核对场景、阈值、回查范围及接收对象。')


@contextmanager
def as_user(user):
    previous = frappe.session.user
    frappe.set_user(user)
    try:
        yield
    finally:
        frappe.set_user(previous)


def save(doc, action):
    with alert_operation(action):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc


def lock(dt, name):
    frappe.db.sql(f'select name from `tab{dt}` where name=%s for update nowait', (name,))
    return frappe.get_doc(dt, name, for_update=True)


def read(dt, name):
    access()
    doc = frappe.get_doc(dt, clean(name, '单据编号', 140))
    doc.check_permission('read')
    if not permission(doc, 'read'):
        deny()
    return doc


def can_manage(doc=None):
    roles = set(business_functions())
    return bool((is_manager() or roles.intersection({'Rehab Physician', 'Rehab Nurse', 'Rehab Therapist', 'Rehab Clinical Reviewer'})) and
                (doc is None or is_manager() or doc.created_by == frappe.session.user))


def check_policy(company, rules, user=None):
    user = user or frappe.session.user
    if not _visible_link('Company', company, user) or not fields_allowed(rules['kind'], user):
        deny('须有机构、来源单据及该场景所需字段的当前读取权限。')
    if rules['department'] and not _visible_link('Medical Department', rules['department'], user):
        deny('没有所选科室的读取权限。')
    for recipient in rules['recipients'] + rules.get('escalation',{}).get('recipients',[]):
        if not eligible(recipient):
            frappe.throw('指定接收人须为已启用并具有康复角色的系统用户。')


def row(doc, fields):
    return {k: doc.get(k) for k in fields}


def event(doc, action, note='', previous=None):
    save(frappe.get_doc(dict(doctype=EVENT, alert=doc.name, action=action, actor=frappe.session.user,
        event_time=now_datetime(), note=note, before_status=previous, after_status=doc.status)), 'event')


def notify(recipient):
    # An explicit user room also works inside a background job with a task_id.
    frappe.publish_realtime('rehab_alert_inbox_changed', {}, room=get_user_room(recipient), after_commit=True)


def recipients(rule, rules, source):
    assignee = source.get('recipient') if rules['kind']=='ScreeningReviewOverdue' else source.get('clinical_reviewer') if rules['kind']=='OrderReviewOverdue' else source.get('reviewer') if rules['kind'] in REVIEW_CYCLE_KINDS else source.get('assigned_to')
    users = [rule.created_by] if rules['recipient_mode'] == 'Self' else ([assignee] if rules['recipient_mode'] == 'Assignee' else rules['recipients'])
    if rules['recipient_mode']=='Assignee' and rules['kind']=='OrderReviewOverdue':
        users=[u for u in users if u and (u=='Administrator' or 'Rehab Clinical Reviewer' in business_functions(u))]
    if rules['recipient_mode']=='Assignee' and rules['kind'] in REVIEW_CYCLE_KINDS:
        from rehab.knowledge_permissions import reviewer
        users=[u for u in users if u and reviewer(u)]
    return [user for user in users if user and visible(rules['kind'], source.name, user)]


def source_facts(source):
    facts=source.as_dict()
    if source.doctype=='Rehab Screening Case':
        # Frappe intentionally excludes non-schema attributes from as_dict().
        facts.update(review_requested_at=source.get('review_requested_at'),review_cycle=source.get('review_cycle'))
    return facts


def scoped(rule, rules, source, at):
    keys = identity(source)
    if keys['company'] != rule.company or (rules['department'] and keys['department'] != rules['department']):
        return False
    if not visible(rules['kind'], source.name, rule.created_by):
        return False
    if rules['kind'] == 'FollowupOverdue' and frappe.db.get_value('Rehab Followup Plan', source.followup_plan, 'status') != 'Active':
        return False
    facts=source.as_dict()
    if rules['kind']=='ScreeningReviewOverdue':
        event=latest_screening_event(source.name)
        if not event or event.rule!=source.rule or not event.event_time:
            frappe.throw('筛查待复核事件不完整，请核对来源记录。')
        # Runtime-only projection of the actual immutable event; never saved to
        # the screening document or reconstructed from its last modification.
        source.review_requested_at=event.event_time;source.review_cycle=event.name
        facts=source_facts(source)
    if rules['kind']=='QualityCaseSourceStale':
        if source.status!='Verified':return False
        from rehab.quality_case_api import current
        facts['source_stale']=not current(source)
    return matches(rules, facts, at)


def candidates(rule, rules, at, cursor='', limit=BATCH):
    kind = rules['kind']; dt, timefield, unit, _ = SOURCES[kind]
    # Lookback is explicit and applies only to finding new sources, never to
    # clearing retained occurrences. Seek pagination cannot silently skip rows.
    since = at - timedelta(days=rules['lookback_days'])
    # A source may change long after its case was verified. A review timestamp
    # cannot bound when the later change happened; scan all visible verified cases.
    filters = {'company': rule.company} if kind in ('QualityCaseSourceStale','ScreeningReviewOverdue') else {'company': rule.company, timefield: ['>=', since.date() if unit == 'days' else since]}
    if rules['department']:
        department_field = 'medical_department' if kind == 'PreDischarge' else 'clinical_department' if dt == 'Rehab Order' else 'department'
        if frappe.get_meta(dt).has_field(department_field):
            filters[department_field] = rules['department']
    bounds=overdue_window(rules,at)
    if bounds is not None:
        filters[timefield]=['between',list(bounds)]
    if kind == 'PreDischarge':
        upper_day = (at + timedelta(days=rules['threshold'])).date()
        filters[timefield] = ['between', [at.date(), str(upper_day) + ' 23:59:59.999999']]
        filters['status'] = 'Admitted'
    elif kind=='ScreeningReviewOverdue':
        filters['status']='New'
    elif kind=='QualityCaseSourceStale':
        filters['status']='Verified'
    elif kind in ('ClinicalAdverse', 'EvaluationAdverse', 'FollowupAction'):
        filters['status'] = 'Submitted'
    else:
        states = {'OrderReviewOverdue': ['Pending Review'], 'OrderSignatureOverdue': ['Awaiting Signature'],
                  'QualityCaseReviewOverdue': ['In Review'],
                  'QualityReportReviewOverdue': ['In Review'],
                  'QualityResourceReviewOverdue': ['In Review'],
                  'QualityDatasetReviewOverdue': ['In Review'],
                  'AssessmentOverdue': ['Assigned', 'In Progress'], 'TreatmentOverdue': ['Scheduled', 'Accepted'],
                  'NursingOverdue': ['Assigned', 'Verified', 'Mismatch'], 'FollowupOverdue': ['Pending'], 'ClinicalDraftOverdue': ['Draft']}
        if kind=='QualityDatasetReviewOverdue':
            filters['status']='Completed';filters['review_status']=['in',states[kind]]
        else:filters['status'] = ['in', states[kind]]
    if cursor:
        filters['name'] = ['>', cursor]
    names = frappe.get_list(dt, filters=filters, fields=['name'], order_by='name asc', limit_page_length=limit)
    return [frappe.get_doc(dt, item.name) for item in names]


def within_discovery_window(rules,source,at):
    # Screening event time is derived after permission checks, not a DB field.
    return (rules['kind']!='ScreeningReviewOverdue' or
            bool(source.get('review_requested_at') and get_datetime(source.review_requested_at)>=at-timedelta(days=rules['lookback_days'])))


@business_whitelist()
def get_options():
    access()
    from rehab.alert_delivery_api import get_options as delivery_options
    delivery=delivery_options()
    users = frappe.get_all('User', filters={'enabled': 1, 'user_type': 'System User'}, fields=['name', 'full_name'], limit_page_length=5000)
    return {'scenes': [{'kind': kind, 'label': data[3], 'unit': data[2], 'available': fields_allowed(kind, frappe.session.user)} for kind, data in SOURCES.items()],
            'users': [u for u in users if eligible(u.name)], 'can_create': can_manage(), 'user': frappe.session.user,
            'wechat': {'configured': delivery['configured'], 'status': delivery['status']},
            'server_time': str(now_datetime())}


@business_whitelist()
def get_rules():
    access()
    rows = frappe.get_list(RULE, fields=list(RULE_FIELDS), order_by='modified desc', limit_page_length=101)
    return {'rules': rows[:100], 'has_more': len(rows) > 100, 'can_create': can_manage()}


@business_whitelist()
def get_rule(name):
    doc = read(RULE, name)
    return {'rule': row(doc, RULE_FIELDS), 'policy': json.loads(doc.rule_json), 'can_manage': can_manage(doc)}


@business_whitelist(methods=['POST'])
def detection_monitor(name,start,end):
    """Aggregate only alert records currently visible to this user."""
    from rehab.alert_monitor_rules import period,detection_delay,summarize
    from rehab.protocol_permissions import fields_allowed as permitted_fields
    from rehab.protocol_api import checked
    doc=read(RULE,name);first,after=checked(period,start,end)
    required={'rule','kind','company','patient','department','source_doctype','source_name','recipient','detected_at','facts_json','rule_snapshot','rule_digest'}
    if not frappe.has_permission(ALERT,'read') or not permitted_fields(ALERT,required):
        deny('缺少预警事实及规则快照的当前读取权限。')
    rows=frappe.get_list(ALERT,filters=[['rule','=',doc.name],['detected_at','>=',str(first)],['detected_at','<',str(after)]],
        fields=['name'],order_by='detected_at asc,name asc',limit_page_length=1001)
    if len(rows)>1000:frappe.throw('当前范围超过1000条预警，请缩短检测日期范围。')
    values=[]
    for item in rows:
        if not _visible_link(ALERT,item.name):continue
        alert=frappe.get_doc(ALERT,item.name);alert.check_permission('read')
        if alert.rule!=doc.name:frappe.throw('预警来源与规则不一致。')
        values.append(detection_delay(alert))
    return dict(rule=doc.name,start=str(first),end=end,summary=summarize(values),as_of=str(now_datetime()),
        last_scan_at=str(doc.last_scan_at or ''),last_scan_count=doc.last_scan_count,last_scan_error=doc.last_scan_error,
        scan_incomplete=bool(doc.scan_cursor or doc.reconcile_cursor),
        note='仅统计当前账号有权查看的已生成站内预警，按冻结的时间阈值计算至系统生成的延迟；规则后启用、来源补录或权限变化可能增加该值。不能代表全院覆盖、客户端展示时间、已读或外部渠道送达。')


@business_whitelist()
def preview(company, rules):
    access()
    if not can_manage():
        deny()
    rules = policy(rules); check_policy(company, rules)
    current = frappe._dict(company=company, created_by=frappe.session.user)
    at = now_datetime(); limit=batch_size(rules['kind']); sources = candidates(current, rules, at,limit=limit)
    hits = []
    for source in sources:
        if scoped(current, rules, source, at) and within_discovery_window(rules,source,at):
            users = recipients(current, rules, source)
            hits.append({'source_doctype': source.doctype, 'source_name': source.name, **identity(source), 'recipients': users})
    return {'hits': hits, 'checked': len(sources), 'batch_limit': limit, 'more_candidates_possible': len(sources) == limit,
            'not_written': True, 'at': str(at)}


@business_whitelist(methods=['POST'])
@controlled_write
def create_rule(company, title, rules, request_id, copy_from=None):
    access()
    if not can_manage():
        deny()
    title = clean(title, '规则名称', 140); rules = policy(rules); check_policy(company, rules)
    if not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,128}', request_id):
        frappe.throw('建立请求编号无效。')
    key = digest([frappe.session.user, request_id]); payload = digest([company, title, rules, copy_from])
    existing = frappe.db.get_value(RULE, {'request_key': key}, 'name')
    if existing:
        old = read(RULE, existing)
        if old.request_payload_digest != payload:
            frappe.throw('同一建立请求不能改变规则内容。')
        return {**get_rule(existing), 'reused': True}
    family, version = uuid.uuid4().hex, 1
    if copy_from:
        old = read(RULE, copy_from)
        if not can_manage(old) or old.company != company or old.created_by != frappe.session.user:
            deny('新版本须由原规则责任人在同一机构建立。')
        root = frappe.db.get_value(RULE, {'family': old.family, 'version': 1}, 'name'); lock(RULE, root)
        family = old.family
        version = max(frappe.get_all(RULE, filters={'family': family}, pluck='version', limit_page_length=0)) + 1
        if version > 100:
            frappe.throw('单规则系列最多保留 100 个版本，请建立新的独立规则。')
    doc = save(frappe.get_doc(dict(doctype=RULE, company=company, title=title, family=family, version=version, version_key=digest([family, version]),
        status='Draft', kind=rules['kind'], rule_json=canonical(rules), rule_digest=digest(rules), created_by=frappe.session.user,
        request_key=key, request_payload_digest=payload)), 'create')
    return {**get_rule(doc.name), 'reused': False}


@business_whitelist(methods=['POST'])
@controlled_write
def change_rule(name, expected_modified, action, reason):
    doc = read(RULE, name)
    if not can_manage(doc) or action not in ('enable', 'disable'):
        deny()
    reason = clean(reason, '启停说明')
    root = frappe.db.get_value(RULE, {'family': doc.family, 'version': 1}, 'name'); lock(RULE, root)
    doc = lock(RULE, name); version(doc, expected_modified)
    if action == 'enable':
        if doc.status != 'Draft':
            frappe.throw('仅草稿可启用；需调整规则请建立新版本。')
        rules = policy(doc.rule_json); check_policy(doc.company, rules, doc.created_by)
        for other in frappe.get_all(RULE, filters={'family': doc.family, 'status': 'Enabled'}, pluck='name', limit_page_length=0):
            previous = lock(RULE, other)
            previous.update(dict(status='Disabled', changed_by=frappe.session.user, changed_at=now_datetime(), change_reason='新版本启用：' + reason))
            save(previous, 'disable')
    elif doc.status != 'Enabled':
        frappe.throw('仅已启用规则可停用。')
    doc.update(dict(status='Enabled' if action == 'enable' else 'Disabled', changed_by=frappe.session.user, changed_at=now_datetime(), change_reason=reason))
    save(doc, action)
    return get_rule(name)


def detect(rule, rules, source, at):
    created = 0
    for user in recipients(rule, rules, source):
        key = digest([rule.family, source.doctype, source.name, user])
        if frappe.db.exists(ALERT, {'active_key': key}):
            continue
        timefield = SOURCES[rules['kind']][1]
        facts = {'status': source.review_status if rules['kind']=='QualityDatasetReviewOverdue' else source.status, 'time_field': timefield, 'source_time': '' if rules['kind']=='QualityCaseSourceStale' else str(source.get(timefield) or ''), 'detected_at': str(at)}
        if rules['kind'] in CYCLE_KINDS:facts['review_cycle']=source.review_cycle
        doc = save(frappe.get_doc(dict(doctype=ALERT, rule=rule.name, family=rule.family, kind=rules['kind'], **identity(source),
            source_doctype=source.doctype, source_name=source.name, recipient=user, priority=rules['priority'], status='Open', detected_at=at,
            facts_json=canonical(facts), rule_snapshot=rule.rule_json, rule_digest=rule.rule_digest, active_key=key, in_app_status='Created')), 'detect')
        event(doc, 'detect', '已建立站内预警；未证明接收人已查看或外部渠道已送达。')
        from rehab.alert_delivery_api import safe_queue_for_alert
        safe_queue_for_alert(doc)
        # No medical content is put on a transport or permanently copied to native notification logs.
        notify(user)
        created += 1
    return created


def escalate(rule, rules, parent, source, at):
    """Create one bounded reminder per open original and eligible recipient."""
    if not escalation_due(rules,parent.as_dict(),at):return 0
    targets=rules['escalation']['recipients'];direct=set(recipients(rule,rules,source));created=0
    for user in targets:
        if user==parent.recipient or user in direct or not visible(parent.kind,parent.source_name,user,parent):continue
        key=digest(['escalation',rule.family,parent.name,user])
        if frappe.db.exists(ALERT,{'active_key':key}):continue
        facts={'status':source.review_status if parent.kind=='QualityDatasetReviewOverdue' else source.status,'time_field':SOURCES[parent.kind][1],
               'source_time':'' if parent.kind=='QualityCaseSourceStale' else str(source.get(SOURCES[parent.kind][1]) or ''),'detected_at':str(at),
               'escalation':True,'unconfirmed_after_minutes':rules['escalation']['after_minutes']}
        if parent.kind in CYCLE_KINDS:facts['review_cycle']=source.review_cycle
        child=save(frappe.get_doc(dict(doctype=ALERT,rule=rule.name,family=rule.family,kind=parent.kind,
            company=parent.company,patient=parent.patient,department=parent.department,source_doctype=parent.source_doctype,
            source_name=parent.source_name,recipient=user,priority=rules['priority'],status='Open',detected_at=at,
            escalated_from=parent.name,facts_json=canonical(facts),rule_snapshot=rule.rule_json,
            rule_digest=rule.rule_digest,active_key=key,in_app_status='Created')),'detect')
        event(child,'detect','原预警在设定时间内未确认，已建立站内升级提醒；不代表临床处理或外部送达。')
        from rehab.alert_delivery_api import safe_queue_for_alert
        safe_queue_for_alert(child);notify(user);created+=1
    return created


def reconcile(rule, rules, at, limit=BATCH):
    filters = {'family': rule.family, 'active_key': ['is', 'set']}
    if rule.reconcile_cursor:
        filters['name'] = ['>', rule.reconcile_cursor]
    rows = frappe.get_all(ALERT, filters=filters, fields=['name','escalated_from'], order_by='name asc', limit_page_length=limit)
    escalated=0
    for item in rows:
        parent=lock(ALERT,item.escalated_from) if item.escalated_from else None
        doc = lock(ALERT, item.name)
        # Loss of access is never represented as clinical/source resolution.
        if not visible(doc.kind, doc.source_name, rule.created_by, doc):
            continue
        source = frappe.get_doc(doc.source_doctype, doc.source_name)
        source_matches = rules['kind'] == doc.kind and scoped(rule, rules, source, at) and same_occurrence(doc.kind,doc.facts_json,source_facts(source))
        direct=recipients(rule,rules,source)
        if doc.escalated_from:
            if not parent or doc.escalated_from!=parent.name:frappe.throw('升级预警的来源关系已变化。')
            assigned=source_matches and delivery_recipient_allowed(rules,doc.as_dict(),parent.as_dict(),direct,at)
            if assigned and not visible(doc.kind,doc.source_name,doc.recipient,doc):
                continue  # Lost recipient access is not source resolution.
            still=assigned and visible(doc.kind,doc.source_name,doc.recipient,doc)
        else:
            still=source_matches and doc.recipient in direct
            if still:escalated+=escalate(rule,rules,doc,source,at)
        if not still:
            before = doc.status
            doc.active_key = None; doc.cleared_at = at
            if doc.status != 'Resolved':
                doc.status = 'Source Cleared'
            save(doc, 'clear')
            event(doc, 'clear', '原预警已确认或处理、来源条件或当前升级配置不再匹配；不代表临床处置已完成。' if doc.escalated_from else '来源状态、当前规则条件或接收配置不再匹配；不代表临床处置已完成。', before)
            notify(doc.recipient)
    rule.reconcile_cursor = rows[-1].name if len(rows) == limit else None
    return escalated


def scan_one(name):
    # One family lock serializes manual/periodic scans and version replacement.
    original = frappe.get_doc(RULE, name)
    root = frappe.db.get_value(RULE, {'family': original.family, 'version': 1}, 'name'); lock(RULE, root)
    rule = lock(RULE, name)
    if rule.status != 'Enabled':
        return {'checked': 0, 'created': 0, 'inactive': True}
    rules = policy(rule.rule_json); at = now_datetime()
    if not eligible(rule.created_by) or not fields_allowed(rules['kind'], rule.created_by) or not _visible_link('Company', rule.company, rule.created_by):
        rule.update(dict(last_scan_at=at, last_scan_count=0, last_scan_error='规则责任人已停用或失去来源/机构/字段权限'))
        save(rule, 'scan')
        return {'checked': 0, 'created': 0, 'blocked': True}
    with as_user(rule.created_by):
        if rules['department'] and not _visible_link('Medical Department', rules['department']):
            rule.update(dict(last_scan_at=at, last_scan_count=0, last_scan_error='规则责任人已失去科室权限')); save(rule, 'scan')
            return {'checked': 0, 'created': 0, 'blocked': True}
        limit=batch_size(rules['kind']);escalated=reconcile(rule, rules, at,limit=limit)
        sources = candidates(rule, rules, at, rule.scan_cursor or '',limit=limit)
        created = sum(detect(rule, rules, source, at) for source in sources if scoped(rule, rules, source, at) and within_discovery_window(rules,source,at))
        rule.update(dict(last_scan_at=at, last_scan_count=len(sources), last_scan_error=None, scan_cursor=sources[-1].name if len(sources) == limit else None))
        save(rule, 'scan')
    return {'checked': len(sources), 'created': created, 'escalated': escalated, 'more_candidates_possible': len(sources) == limit, 'at': str(at)}


@business_whitelist(methods=['POST'])
@controlled_write
def scan_rule(name):
    doc = read(RULE, name)
    if not can_manage(doc):
        deny()
    return scan_one(name)


@business_whitelist()
def get_inbox(status=None, page=1):
    access()
    try:
        page = int(str(page))
    except (ValueError, TypeError):
        frappe.throw('页码无效。')
    if not 1 <= page <= 10000:
        frappe.throw('页码无效。')
    filters = {}
    if status:
        if status not in ('Open', 'Acknowledged', 'Resolved', 'Source Cleared'):
            frappe.throw('预警状态无效。')
        filters['status'] = status
    rows = frappe.get_list(ALERT, filters=filters, fields=list(ALERT_FIELDS), order_by='detected_at desc, name desc',
                           limit_start=(page - 1) * 30, limit_page_length=31)
    return {'alerts': rows[:30], 'has_more': len(rows) > 30, 'page': page}


@business_whitelist(methods=['POST'])
def get_my_attention():
    """Pending alerts for this recipient, rechecking current source scope."""
    access()
    from rehab.protocol_permissions import fields_allowed as permitted_fields
    fields = {'recipient', 'kind', 'priority', 'status', 'detected_at'}
    if not frappe.has_permission(ALERT, 'read') or not permitted_fields(ALERT, fields):
        deny('当前账号未获授权读取预警字段。')
    filters = {'recipient': frappe.session.user, 'status': ['in', ['Open', 'Acknowledged']]}
    rows = frappe.get_list(ALERT, filters=filters, fields=['name', 'kind', 'priority', 'status', 'detected_at'],
                           order_by='detected_at desc,name desc', limit_page_length=13)
    total = frappe.get_list(ALERT, filters=filters, fields=[{'COUNT': 'name', 'as': 'total'}],
                            order_by=None, limit_page_length=0)
    return {'alerts': rows[:12], 'count': int(total[0].total) if total else 0,
            'has_more': len(rows) > 12, 'as_of': str(now_datetime()),
            'external_delivery_proven': False}


@business_whitelist()
def get_alert(name):
    doc = read(ALERT, name)
    history = frappe.get_list(EVENT, filters={'alert': name}, fields=['action', 'actor', 'event_time', 'note', 'before_status', 'after_status'],
                              order_by='creation asc, name asc', limit_page_length=200)
    return {'alert': row(doc, ALERT_FIELDS), 'policy': json.loads(doc.rule_snapshot), 'facts': json.loads(doc.facts_json), 'history': history,
            'can_acknowledge': doc.status == 'Open', 'can_resolve': doc.status in ('Open', 'Acknowledged'),
            'clinical_resolution_inferred': False, 'external_delivery_proven': False}


@business_whitelist(methods=['POST'])
@controlled_write
def handle_alert(name, expected_modified, action, note):
    doc = read(ALERT, name)
    doc = lock(ALERT, doc.name); version(doc, expected_modified)
    if not permission(doc, 'read'):
        deny()
    if action not in ('acknowledge', 'resolve') or doc.status not in (('Open',) if action == 'acknowledge' else ('Open', 'Acknowledged')):
        frappe.throw('预警状态已变化，请刷新后重试。')
    note = clean(note, '处理说明', 2000)
    previous = doc.status
    if action == 'acknowledge':
        doc.update(dict(status='Acknowledged', acknowledged_by=frappe.session.user, acknowledged_at=now_datetime()))
    else:
        doc.update(dict(status='Resolved', resolved_by=frappe.session.user, resolved_at=now_datetime(), resolution_note=note))
    save(doc, action); event(doc, action, note, previous); notify(doc.recipient)
    return get_alert(name)


def tick():
    """Bounded scheduler entry shared by periodic and faster site dispatchers."""
    if frappe.conf.maintenance_mode or frappe.conf.pause_scheduler:
        return {'paused': True}
    if frappe.session.user != 'Administrator':
        deny()
    # The site scheduler and the faster timer must not repeatedly select the
    # same first ten rules or compete for their family locks. Expiry prevents
    # a crashed process from permanently stopping dispatch.
    dispatch=frappe.cache.lock('rehab-alert-dispatch:'+frappe.local.site,timeout=180,blocking_timeout=0)
    if not dispatch.acquire(blocking=False):return {'busy':True}
    try:
        if frappe.conf.maintenance_mode or frappe.conf.pause_scheduler:return {'paused':True}
        names = frappe.get_all(RULE, filters={'status': 'Enabled'}, fields=['name'], order_by='last_scan_at asc, name asc', limit_page_length=10)
        results=[];started=time.monotonic()
        for item in names:
            # Finish a started rule transaction, but do not start another one
            # once this pass has already spent 40 seconds.
            if time.monotonic()-started>=40:break
            try:
                result=scan_one(item.name);frappe.db.commit()
                results.append({'rule':item.name,**result})
            except Exception:
                frappe.db.rollback()
                results.append({'rule':item.name,'failed':True})
                # Avoid letting a bad/contended rule starve later rules.
                frappe.db.set_value(RULE,item.name,{'last_scan_at':now_datetime(),'last_scan_error':'扫描失败，待重试或复核'},update_modified=False)
                frappe.db.commit()
        return {'rules':results,'batch_rule_limit':10,'batch_source_limit':BATCH,'time_budget_seconds':40}
    finally:
        try:dispatch.release()
        except LockError:pass

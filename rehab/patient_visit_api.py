"""Hospital-issued one-time arrival codes; no task execution, signature or charge."""
from rehab.function_access import business_whitelist, business_functions
import base64
import io
import json
import secrets
from datetime import timedelta
import frappe
from frappe.utils import now_datetime, get_datetime, today
from frappe.rate_limiter import rate_limit
from rehab.screening_api import atomic
from rehab.protocol_api import actor_lock, request_key, checked, version
from rehab.permissions import is_manager
from rehab.assessment_api import _visible_link
from rehab.patient_portal_api import own, live, patient_lock, deny, as_user
from rehab.patient_service_rules import (CODE, CHECKIN, VISIT_POLICY, TOKEN_SECONDS, canonical,
    digest, text, consent, parse_code, make_code, code_hash, visit_ready, page)
from rehab.patient_service_sources import (TASK_FIELDS, ORDER_FIELDS, staff_grant, operator, task_source,
    may_issue, patient_source, task_view, check_code_source, projection_allowed)
from rehab.patient_service_api import save, event, lock, previous, require_fields, history, policy_check

CODE_VIEW = {'name', 'access', 'treatment_task', 'issued_by', 'issued_at', 'expires_at', 'status', 'modified'}
CHECKIN_VIEW = {'name', 'access', 'patient', 'company', 'treatment_task', 'visit_code', 'confirmed_by', 'confirmed_at', 'status', 'voided_at', 'void_reason', 'source_json', 'source_digest', 'modified'}


@business_whitelist(methods=['POST'])
def get_accesses(company, search='', page_number=1):
    from rehab.patient_portal_permissions import base_query
    from rehab.assessment_api import _query_for
    from rehab.knowledge_permissions import staff
    company=checked(text,company,'机构编号')
    if not staff() or not _visible_link('Company', company) or not projection_allowed('Rehab Patient Access', {'patient','company','status','expires_on','care_contact'}):
        deny()
    p = checked(page, page_number); search = checked(text, search, '患者检索', 100, True)
    dt = 'Rehab Patient Access'; q = base_query(dt=dt); params = [company]
    if not is_manager() and 'Rehab Auditor' not in business_functions():
        who = frappe.db.escape(frappe.session.user)
        q += f' and (`tab{dt}`.care_contact={who} or exists (select 1 from `tabRehab Treatment Task` vt where vt.patient=`tab{dt}`.patient and vt.company=`tab{dt}`.company and vt.assigned_to={who} and vt.name in ({_query_for("Rehab Treatment Task",frappe.session.user)})))'
    if search:
        q += f' and (p.patient_name like %s or `tab{dt}`.patient like %s)'; params += ['%'+search+'%', '%'+search+'%']
    rows = frappe.db.sql(f'select `tab{dt}`.name,`tab{dt}`.patient,p.patient_name,`tab{dt}`.status,`tab{dt}`.expires_on from `tab{dt}` inner join tabPatient p on p.name=`tab{dt}`.patient where `tab{dt}`.company=%s and ({q}) order by `tab{dt}`.creation desc,`tab{dt}`.name desc limit 21 offset '+str((p-1)*20), params, as_dict=True)
    return dict(accesses=rows[:20], page=p, has_more=len(rows)>20)


def eligible(source):
    checked(visit_ready, source, now_datetime())


def code_value(doc):
    binding = [frappe.local.site, doc.access, doc.treatment_task, str(doc.issued_at), str(doc.expires_at), doc.source_digest]
    value = checked(make_code, frappe.local.conf.get('encryption_key'), doc.nonce, binding)
    if code_hash(value) != doc.token_hash:
        frappe.throw('签发记录摘要不一致。')
    return value


def issued_result(doc, grant):
    source = check_code_source(doc, grant)
    if not projection_allowed(CODE, CODE_VIEW) or doc.issued_by != frappe.session.user:
        deny()
    if doc.status != 'Issued' or get_datetime(doc.expires_at) <= now_datetime():
        frappe.throw('原签发码已失效或已使用，请重新签发。')
    eligible(source)
    value = code_value(doc)
    import pyqrcode
    buffer = io.BytesIO(); pyqrcode.create(value).png(buffer, scale=6, quiet_zone=4)
    return dict(code={k: doc.get(k) for k in CODE_VIEW}, value=value,
        qr_image='data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode(),
        valid_for_seconds=max(0, int((get_datetime(doc.expires_at)-now_datetime()).total_seconds())),
        task=task_view(source), server_now=str(now_datetime()), clinical_execution_changed=False)


@business_whitelist(methods=['POST'])
def get_options(name, page_number=1):
    grant = staff_grant(checked(text, name, '本人授权编号'))
    p = checked(page, page_number)
    from rehab.knowledge_permissions import staff
    if not staff():
        deny()
    from rehab.protocol_permissions import fields_allowed
    if not fields_allowed('Rehab Treatment Task', TASK_FIELDS):
        deny('没有当天治疗安排来源字段的读取权限。')
    filters = dict(patient=grant.patient, company=grant.company,
        starts_at=['between', [today()+' 00:00:00', today()+' 23:59:59.999999']])
    rows = frappe.get_list('Rehab Treatment Task', filters=filters, fields=['name'],
        order_by='starts_at,name', limit_start=(p-1)*20, limit_page_length=21)
    tasks = []
    for row in rows[:20]:
        try:
            source = task_source(row.name, grant.patient, grant.company)
            task = task_view(source); task['can_issue'] = may_issue(grant, source)
            try:visit_ready(source,now_datetime())
            except ValueError:task['can_issue'] = False
            tasks.append(task)
        except frappe.PermissionError:
            continue
    return dict(tasks=tasks, page=p, has_more=len(rows)>20, can_issue=operator(),
        patient=grant.patient, company=grant.company, token_lifetime_seconds=TOKEN_SECONDS)


@business_whitelist(methods=['POST'])
@rate_limit(limit=20, seconds=60, user_based=True, ip_based=False)
@atomic
def issue_code(name, treatment_task, identity_reference, request_id, identity_confirmed=False):
    actor_lock(); grant = staff_grant(checked(text, name, '授权编号'), True)
    live(grant, True, True)
    source = task_source(checked(text, treatment_task, '治疗安排'), grant.patient, grant.company, lock=True)
    if not may_issue(grant, source) or not projection_allowed(CODE, CODE_VIEW):
        deny('仅有当前来源权限的管理者、指定团队联系人或指定治疗师可现场签发。')
    checked(consent, identity_confirmed); reference = checked(text, identity_reference, '实际现场本人核对依据', 1000)
    # Both the hospital issuer and the patient's delegation must still see the source.
    delegated = patient_source(grant, 'task', treatment_task)
    if digest(delegated) != digest(source):
        deny()
    eligible(source)
    key = request_key('visit-code', request_id); payload = digest([grant.name, treatment_task, reference])
    old = previous(CODE, key, payload)
    if old:
        return issued_result(old, grant)
    if frappe.db.exists(CHECKIN, {'service_key': digest([grant.patient, grant.company, treatment_task])}):
        frappe.throw('本次安排已经完成有效签到，不能重复签发。')
    active = digest([grant.name, treatment_task])
    old_name = frappe.db.get_value(CODE, {'active_key': active}, 'name')
    if old_name:
        prior = lock(CODE, old_name)
        prior.status = 'Expired' if get_datetime(prior.expires_at) <= now_datetime() else 'Cancelled'
        prior.active_key = None; save(prior); event(prior, 'Code replaced', '医院重新现场核对并签发，原码终止。')
    now = now_datetime(); expires = min(now+timedelta(seconds=TOKEN_SECONDS), get_datetime(source['task']['ends_at']))
    nonce = secrets.token_hex(32); source_digest = digest(source)
    binding = [frappe.local.site, grant.name, treatment_task, str(now), str(expires), source_digest]
    value = checked(make_code, frappe.local.conf.get('encryption_key'), nonce, binding)
    doc = save(frappe.get_doc(dict(doctype=CODE, access=grant.name, patient=grant.patient, company=grant.company,
        treatment_task=treatment_task, issued_by=frappe.session.user, issued_at=now, expires_at=expires,
        identity_reference=reference, nonce=nonce, token_hash=code_hash(value), status='Issued', active_key=active,
        source_json=canonical(source), source_digest=source_digest, request_key=key, request_digest=payload)))
    event(doc, 'Code issued', '医院记录实际现场身份核对后签发短时本人就诊码。')
    return issued_result(doc, grant)


def own_code(grant, value, for_update=False):
    token = checked(code_hash, value)
    found = frappe.db.get_value(CODE, {'token_hash': token, 'access': grant.name}, 'name')
    if not found:
        deny('就诊码不可用，请医院重新现场核对。')
    doc = lock(CODE, found) if for_update else frappe.get_doc(CODE, found)
    try:
        valid = secrets.compare_digest(code_value(doc), checked(parse_code, value))
    except frappe.ValidationError:
        valid = False
    if not valid:
        deny('就诊码签发凭据已变化，请联系医院重新核对。')
    return doc


@business_whitelist(methods=['POST'])
@rate_limit(limit=30, seconds=60, user_based=True, ip_based=False)
def preview_code(name, value):
    grant, _ = own(name)
    doc = own_code(grant, checked(parse_code, value))
    source = check_code_source(doc, grant)
    if doc.status != 'Issued' or get_datetime(doc.expires_at) <= now_datetime():
        deny('就诊码已失效或已使用，请联系医院重新核对。')
    eligible(source)
    return dict(task=task_view(source), company=grant.company, expires_at=doc.expires_at,
        policy=VISIT_POLICY, policy_digest=digest(VISIT_POLICY), clinical_execution_changed=False)


@business_whitelist(methods=['POST'])
@rate_limit(limit=20, seconds=60, user_based=True, ip_based=False)
@atomic
def confirm_checkin(name, value, policy_digest, request_id, confirmed=False):
    patient_lock(); grant, _ = own(name, True, True)
    value = checked(parse_code, value); policy_check(VISIT_POLICY, policy_digest, confirmed)
    key = request_key('visit-confirm', request_id); payload = digest([grant.name, code_hash(value), policy_digest])
    old = previous(CHECKIN, key, payload)
    if old:
        patient_source(grant, 'task', old.treatment_task)
        return dict(name=old.name, status=old.status, confirmed_at=old.confirmed_at, reused=True, clinical_execution_changed=False)
    doc = own_code(grant, value, True)
    source = check_code_source(doc, grant, True)
    if doc.status != 'Issued' or get_datetime(doc.expires_at) <= now_datetime():
        deny('就诊码已失效或已使用。')
    eligible(source)
    service_key = digest([grant.patient, grant.company, doc.treatment_task])
    if frappe.db.exists(CHECKIN, {'service_key': service_key}):
        frappe.throw('本次治疗安排已有有效签到，不能重复确认。')
    result = save(frappe.get_doc(dict(doctype=CHECKIN, access=grant.name, patient=grant.patient, company=grant.company,
        treatment_task=doc.treatment_task, visit_code=doc.name, confirmed_by=frappe.session.user,
        confirmed_at=now_datetime(), status='Confirmed', service_key=service_key,
        source_json=doc.source_json, source_digest=doc.source_digest, policy_json=canonical(VISIT_POLICY),
        policy_digest=digest(VISIT_POLICY), request_key=key, request_digest=payload)))
    doc.status = 'Redeemed'; doc.active_key = None; save(doc)
    event(result, 'Arrival confirmed', '患者本人确认行政到诊签到；未变更医嘱、接单、治疗、签章或费用。')
    event(doc, 'Code redeemed', '单次就诊码已由绑定患者本人确认使用。')
    from rehab.kiosk_actions import stop_pending
    stop_pending(grant.patient,grant.company,doc.treatment_task)
    return dict(name=result.name, status=result.status, confirmed_at=result.confirmed_at, reused=False, clinical_execution_changed=False)


@business_whitelist(methods=['POST'])
def get_my_checkins(name, page_number=1):
    grant, _ = own(name); require_fields(CHECKIN, CHECKIN_VIEW, grant.granted_by)
    require_fields('Rehab Treatment Task', TASK_FIELDS, grant.granted_by); require_fields('Rehab Order', ORDER_FIELDS, grant.granted_by)
    p = checked(page, page_number)
    with as_user(grant.granted_by):
        rows = frappe.get_list(CHECKIN, filters={'access': grant.name}, fields=['name'], order_by='creation desc,name desc', limit_start=(p-1)*20, limit_page_length=21)
    out = []
    for row in rows[:20]:
        doc = frappe.get_doc(CHECKIN, row.name)
        try:source = patient_source(grant, 'task', doc.treatment_task)
        except frappe.PermissionError:continue
        out.append(dict(name=doc.name, task=task_view(source), status=doc.status, confirmed_at=doc.confirmed_at, voided_at=doc.voided_at))
    return dict(checkins=out, page=p, has_more=len(rows)>20, administrative_only=True)


@business_whitelist(methods=['POST'])
@atomic
def cancel_code(name, expected_modified, reason):
    actor_lock(); lookup = frappe.get_doc(CODE, checked(text, name, '签发记录编号')); grant = staff_grant(lookup.access, True)
    doc = lock(CODE, lookup.name)
    source = task_source(doc.treatment_task, grant.patient, grant.company)
    if not may_issue(grant, source) or (not is_manager() and doc.issued_by != frappe.session.user):
        deny()
    version(doc, expected_modified)
    if doc.status != 'Issued':
        frappe.throw('仅未使用的签发码可撤销。')
    reason = checked(text, reason, '撤销依据', 1000)
    doc.status = 'Cancelled'; doc.active_key = None; save(doc); event(doc, 'Code cancelled', reason)
    return dict(name=doc.name, status=doc.status)


@business_whitelist(methods=['POST'])
def get_checkins(name, page_number=1):
    grant = staff_grant(checked(text, name, '授权编号')); p = checked(page, page_number)
    require_fields(CHECKIN, CHECKIN_VIEW)
    rows = frappe.get_list(CHECKIN, filters={'patient': grant.patient, 'company': grant.company}, fields=['name'],
        order_by='creation desc,name desc', limit_start=(p-1)*20, limit_page_length=21)
    out = []
    for row in rows[:20]:
        doc = frappe.get_doc(CHECKIN, row.name); source = task_source(doc.treatment_task, doc.patient, doc.company)
        out.append(dict(name=doc.name, task=task_view(source), status=doc.status, confirmed_at=doc.confirmed_at,
            confirmed_by=doc.confirmed_by, modified=doc.modified, voided_at=doc.voided_at, void_reason=doc.void_reason,
            can_void=doc.status=='Confirmed' and may_issue(grant, source)))
    return dict(checkins=out, page=p, has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
def get_codes(name, page_number=1):
    grant = staff_grant(checked(text, name, '授权编号')); p = checked(page, page_number)
    if not projection_allowed(CODE, CODE_VIEW):
        deny()
    from rehab.patient_service_permissions import checkin_query
    q = checkin_query().replace('`tab'+CHECKIN+'`', '`tab'+CODE+'`')
    rows = frappe.db.sql(f'select name from `tab{CODE}` where access=%s and ({q}) order by creation desc,name desc limit 21 offset '+str((p-1)*20), (grant.name,), as_dict=True)
    result = []
    for row in rows[:20]:
        doc = frappe.get_doc(CODE, row.name); source = task_source(doc.treatment_task, doc.patient, doc.company)
        result.append(dict(code={k: doc.get(k) for k in CODE_VIEW}, task=task_view(source),
            expired=doc.status=='Issued' and get_datetime(doc.expires_at)<=now_datetime(),
            can_cancel=doc.status=='Issued' and may_issue(grant, source) and (is_manager() or doc.issued_by==frappe.session.user)))
    return dict(codes=result, page=p, has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
def get_code_history(name):
    from rehab.patient_service_rules import EVENT
    doc = frappe.get_doc(CODE, checked(text, name, '签发留痕编号')); staff_grant(doc.access)
    task_source(doc.treatment_task, doc.patient, doc.company)
    if not projection_allowed(CODE, CODE_VIEW|{'identity_reference'}):
        deny()
    fields = ['actor', 'action', 'event_time', 'detail']
    require_fields(EVENT, {'reference_doctype', 'reference_name', *fields})
    # No generic Code document access or token regeneration is granted by this audit projection.
    rows = frappe.get_all(EVENT, filters={'reference_doctype': CODE, 'reference_name': doc.name},
        fields=fields, order_by='creation desc,name desc', limit_page_length=100)
    return dict(code={k: doc.get(k) for k in CODE_VIEW}, identity_reference=doc.identity_reference, events=rows)


@business_whitelist(methods=['POST'])
@atomic
def void_checkin(name, expected_modified, reason):
    actor_lock(); lookup = frappe.get_doc(CHECKIN, checked(text, name, '签到记录'))
    grant = staff_grant(lookup.access, True)
    frappe.db.sql('select name from tabPatient where name=%s for update nowait', (grant.patient,))
    doc = lock(CHECKIN, lookup.name); require_fields(CHECKIN, CHECKIN_VIEW); version(doc, expected_modified)
    source = task_source(doc.treatment_task, doc.patient, doc.company)
    if not may_issue(grant, source):
        deny()
    if doc.status != 'Confirmed':
        frappe.throw('仅有效签到可登记作废。')
    doc.update(dict(status='Voided', service_key=None, voided_by=frappe.session.user, voided_at=now_datetime(),
        void_reason=checked(text, reason, '实际作废依据', 1000)))
    save(doc); event(doc, 'Arrival voided', doc.void_reason)
    return dict(name=doc.name, status=doc.status, clinical_execution_changed=False)

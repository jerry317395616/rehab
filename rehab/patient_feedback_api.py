"""Versioned voluntary service experience feedback tied to real native treatment records."""
from rehab.function_access import business_whitelist, business_functions
import json
import uuid
from datetime import date
import frappe
from frappe.utils import now_datetime, today
from frappe.rate_limiter import rate_limit
from rehab.screening_api import atomic
from rehab.protocol_api import actor_lock, checked, request_key, version
from rehab.permissions import is_manager
from rehab.knowledge_permissions import staff
from rehab.assessment_api import _visible_link
from rehab.patient_portal_api import own, patient_lock, portal_account, deny, as_user
from rehab.patient_service_rules import (FORM, RESPONSE, FEEDBACK_POLICY, canonical, digest,
    text, page, consent, normalize_form, answers, blueprint, distribution)
from rehab.patient_service_sources import read_form, patient_source, session_source, session_view, FORM_FIELDS, SESSION_FIELDS
from rehab.patient_service_api import save, event, lock, previous, require_fields, history, policy_check

RESPONSE_FIELDS = {'name', 'access', 'patient', 'company', 'therapy_session', 'feedback_form', 'form_family',
    'submitted_by', 'submitted_at', 'status', 'withdrawn_at', 'withdraw_reason', 'case_status',
    'form_json', 'form_digest', 'answers_json', 'answers_digest', 'source_json', 'source_digest', 'modified'}


def manager():
    if not staff() or not is_manager():
        deny('仅具有本机构当前权限的康复管理者可维护服务评价问卷。')


def family_lock(doc):
    if not frappe.db.sql(f'select name from `tab{FORM}` where family=%s and version=1 for update nowait', (doc.family,)):
        frappe.throw('问卷原始版本不存在。')


def form_result(doc):
    content = checked(normalize_form, doc.content_json)
    if digest(content) != doc.content_digest:
        frappe.throw('问卷内容摘要不一致。')
    return dict(form={k: doc.get(k) for k in ('name', 'company', 'title', 'family', 'version', 'status', 'review_due_on', 'created_by', 'published_by', 'published_at', 'modified', 'content_digest')},
        content=content, can_edit=staff() and is_manager() and doc.status=='Draft',
        can_publish=staff() and is_manager() and doc.status=='Draft',
        can_withdraw=staff() and is_manager() and doc.status in ('Published', 'Superseded'),can_report=can_report())


def can_report():
    from rehab.protocol_permissions import fields_allowed
    from rehab.patient_portal_permissions import PATIENT_FIELDS
    return bool(staff() and (is_manager() or 'Rehab Auditor' in business_functions())
        and fields_allowed('Patient',PATIENT_FIELDS) and fields_allowed('Therapy Session',SESSION_FIELDS)
        and fields_allowed(RESPONSE,RESPONSE_FIELDS))


def publishable(doc):
    if doc.status != 'Published' or str(doc.review_due_on) < today():
        frappe.throw('问卷已停用、被新版本替代或超过复核日期，请重新选择。')


@business_whitelist(methods=['POST'])
def get_form_options(company=None):
    if not staff():
        deny()
    if company:company=checked(text,company,'机构编号')
    if company and not _visible_link('Company', company):
        deny()
    companies=frappe.get_list('Company',fields=['name'],limit_page_length=501)
    if len(companies)>500:frappe.throw('当前可见机构超过500个，请先限定账号的机构范围。')
    return dict(can_create=is_manager(), can_report=can_report(), blueprint=blueprint() if is_manager() else None, companies=companies)


@business_whitelist(methods=['POST'])
def get_forms(company, page_number=1):
    company=checked(text,company,'机构编号')
    if not staff() or not _visible_link('Company', company):
        deny()
    require_fields(FORM, FORM_FIELDS)
    p = checked(page, page_number)
    rows = frappe.get_list(FORM, filters={'company': company}, fields=['name', 'title', 'version', 'status', 'review_due_on'],
        order_by='creation desc,name desc', limit_start=(p-1)*20, limit_page_length=21)
    return dict(forms=rows[:20], page=p, has_more=len(rows)>20, can_create=is_manager(), can_report=can_report())


@business_whitelist(methods=['POST'])
def get_form(name):
    return form_result(read_form(checked(text, name, '问卷版本')))


def normalized(content):
    value = checked(normalize_form, content)
    if value['review_due_on'] < today():
        frappe.throw('问卷复核日期不能在过去。')
    return value


@business_whitelist(methods=['POST'])
@atomic
def create_form(company, content, request_id, previous_form=None):
    actor_lock(); manager()
    company=checked(text,company,'机构编号')
    if not _visible_link('Company', company):
        deny()
    require_fields(FORM, FORM_FIELDS)
    value = normalized(content); key = request_key('feedback-form', request_id)
    payload = digest([company, value, previous_form]); old = previous(FORM, key, payload)
    if old:
        return get_form(old.name)
    family, number = uuid.uuid4().hex, 1
    if previous_form:
        prior = read_form(checked(text, previous_form, '原始问卷版本'))
        if prior.company != company:
            deny()
        family_lock(prior); family = prior.family
        number = int(frappe.db.sql(f'select max(version) from `tab{FORM}` where family=%s', (family,))[0][0])+1
    doc = save(frappe.get_doc(dict(doctype=FORM, company=company, title=value['title'], family=family, version=number,
        version_key=digest([family, number]), status='Draft', review_due_on=value['review_due_on'],
        created_by=frappe.session.user, last_edited_by=frappe.session.user, content_json=canonical(value),
        content_digest=digest(value), request_key=key, request_digest=payload)))
    event(doc, 'Form drafted', '建立服务评价问卷草稿；尚不向患者启用。')
    return form_result(doc)


@business_whitelist(methods=['POST'])
@atomic
def update_form(name, expected_modified, content):
    actor_lock(); manager(); current = read_form(name); family_lock(current)
    doc = read_form(name, lock=True); version(doc, expected_modified)
    if doc.status != 'Draft':
        frappe.throw('已发布问卷内容不能改写，请复制为新版本。')
    value = normalized(content)
    doc.update(dict(title=value['title'], review_due_on=value['review_due_on'], content_json=canonical(value),
        content_digest=digest(value), last_edited_by=frappe.session.user))
    save(doc); event(doc, 'Draft edited', '医院修改尚未发布的服务问卷草稿。')
    return form_result(doc)


@business_whitelist(methods=['POST'])
@atomic
def publish_form(name, expected_modified, reason, confirmed=False):
    actor_lock(); manager(); current = read_form(name); family_lock(current)
    doc = read_form(name, lock=True); version(doc, expected_modified); checked(consent, confirmed)
    reason = checked(text, reason, '医院实际核对发布依据', 1000)
    if doc.status != 'Draft' or str(doc.review_due_on) < today():
        frappe.throw('须核对有效复核日期的草稿问卷后发布。')
    published = frappe.get_all(FORM, filters={'family': doc.family, 'status': 'Published'}, pluck='name')
    for old_name in published:
        old = read_form(old_name, lock=True)
        if old.version >= doc.version:
            frappe.throw('本系列已有更新版本，不能发布较旧草稿。')
        old.status = 'Superseded'; save(old); event(old, 'Form superseded', '本系列已发布更新版本；原始评价保留原问卷。')
    doc.status = 'Published'; doc.published_by = frappe.session.user; doc.published_at = now_datetime()
    save(doc); event(doc, 'Form published', reason)
    return form_result(doc)


@business_whitelist(methods=['POST'])
@atomic
def withdraw_form(name, expected_modified, reason):
    actor_lock(); manager(); current = read_form(name); family_lock(current)
    doc = read_form(name, lock=True); version(doc, expected_modified)
    if doc.status not in ('Published', 'Superseded'):
        frappe.throw('仅已发布或旧版问卷可停止后续使用。')
    doc.status = 'Withdrawn'; doc.withdraw_reason = checked(text, reason, '停止使用说明', 1000)
    save(doc); event(doc, 'Form withdrawn', doc.withdraw_reason)
    return form_result(doc)


@business_whitelist(methods=['POST'])
def get_patient_forms(name):
    grant, _ = own(name); require_fields(FORM, FORM_FIELDS, grant.granted_by)
    with as_user(grant.granted_by):
        rows = frappe.get_list(FORM, filters={'company': grant.company, 'status': 'Published', 'review_due_on': ['>=', today()]},
            fields=['name', 'title', 'version'], order_by='title,version desc', limit_page_length=501)
    if len(rows)>500:
        frappe.throw('当前机构启用问卷过多，请医院整理后重试。')
    return dict(forms=rows)


@business_whitelist(methods=['POST'])
def preview_feedback(name, therapy_session, feedback_form):
    grant, _ = own(name); source = patient_source(grant, 'session', therapy_session)
    require_fields(RESPONSE, RESPONSE_FIELDS, grant.granted_by)
    doc = read_form(feedback_form, grant.granted_by)
    if doc.company != grant.company:
        deny()
    publishable(doc)
    existing = frappe.db.get_value(RESPONSE, {'response_key': digest([grant.patient, grant.company, therapy_session, doc.family])}, 'name')
    return dict(session=session_view(source), source_digest=digest(source), form={k:doc.get(k) for k in ('name','title','version','content_digest','review_due_on')},
        content=json.loads(doc.content_json), already_submitted=bool(existing), policy=FEEDBACK_POLICY,
        policy_digest=digest(FEEDBACK_POLICY))


@business_whitelist(methods=['POST'])
@rate_limit(limit=12, seconds=60, user_based=True, ip_based=False)
@atomic
def submit_feedback(name, therapy_session, feedback_form, source_digest, form_digest, policy_digest, content, request_id, confirmed=False):
    patient_lock(); grant, _ = own(name, True, True)
    source = patient_source(grant, 'session', therapy_session, True)
    require_fields(RESPONSE, RESPONSE_FIELDS, grant.granted_by)
    doc = read_form(feedback_form, grant.granted_by, True)
    if doc.company != grant.company:
        deny()
    policy_check(FEEDBACK_POLICY, policy_digest, confirmed)
    form_content = checked(normalize_form, doc.content_json); value = checked(answers, form_content, content)
    key = request_key('feedback-response', request_id)
    payload = digest([grant.name, therapy_session, feedback_form, source_digest, form_digest, policy_digest, value])
    old = previous(RESPONSE, key, payload)
    if old:
        return dict(name=old.name, status=old.status, reused=True)
    publishable(doc)
    if digest(source) != source_digest or doc.content_digest != form_digest:
        frappe.throw('实际服务或问卷版本已变化，请重新阅读后决定是否评价。')
    response_key = digest([grant.patient, grant.company, therapy_session, doc.family])
    if frappe.db.exists(RESPONSE, {'response_key': response_key}):
        frappe.throw('本次服务已经提交过此问卷系列的评价，不能重复填写或覆盖原分数。')
    result = save(frappe.get_doc(dict(doctype=RESPONSE, access=grant.name, patient=grant.patient, company=grant.company,
        therapy_session=therapy_session, feedback_form=doc.name, form_family=doc.family, response_key=response_key,
        submitted_by=frappe.session.user, submitted_at=now_datetime(), status='Submitted', case_status='Open',
        form_json=doc.content_json, form_digest=doc.content_digest, answers_json=canonical(value), answers_digest=digest(value),
        source_json=canonical(source), source_digest=digest(source), policy_json=canonical(FEEDBACK_POLICY),
        policy_digest=digest(FEEDBACK_POLICY), request_key=key, request_digest=payload)))
    event(result, 'Feedback submitted', '患者本人自愿提交实际服务评价；不修改诊疗记录或收费。')
    return dict(name=result.name, status=result.status, reused=False)


def validated_response(doc):
    form = checked(normalize_form, doc.form_json); value = checked(answers, form, doc.answers_json)
    if digest(form) != doc.form_digest or digest(value) != doc.answers_digest or digest(json.loads(doc.source_json)) != doc.source_digest:
        frappe.throw('评价归档内容摘要不一致。')
    return value


@business_whitelist(methods=['POST'])
def get_my_feedback(name, page_number=1):
    grant, _ = own(name); require_fields(RESPONSE, RESPONSE_FIELDS, grant.granted_by)
    require_fields('Therapy Session', SESSION_FIELDS, grant.granted_by); require_fields(FORM, FORM_FIELDS, grant.granted_by)
    p = checked(page, page_number)
    filters={'access': grant.name, 'submitted_by': frappe.session.user}
    with as_user(grant.granted_by):
        rows = frappe.get_list(RESPONSE, filters=filters, fields=['name'],
            order_by='creation desc,name desc', limit_start=(p-1)*20, limit_page_length=21)
    result = []
    for row in rows[:20]:
        doc = frappe.get_doc(RESPONSE, row.name)
        try:
            source = patient_source(grant, 'session', doc.therapy_session)
            read_form(doc.feedback_form, grant.granted_by)
        except frappe.PermissionError:
            continue
        result.append(dict(name=doc.name, session=session_view(source), form=json.loads(doc.form_json),
            content=validated_response(doc), submitted_at=doc.submitted_at, status=doc.status, case_status=doc.case_status,
            can_withdraw=doc.status=='Submitted'))
    return dict(responses=result, page=p, has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
def get_owned_feedback_handles(page_number=1):
    if not portal_account():
        deny()
    p = checked(page, page_number)
    # No copied patient, institution, questionnaire, answers or clinical context.
    rows = frappe.get_all(RESPONSE, filters={'submitted_by': frappe.session.user, 'status': 'Submitted'},
        fields=['name', 'submitted_at'], order_by='creation desc,name desc', limit_start=(p-1)*20, limit_page_length=21)
    return dict(handles=rows[:20], page=p, has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
@atomic
def withdraw_feedback(name, reason):
    patient_lock(); name = checked(text, name, '本人评价编号')
    found = frappe.db.get_value(RESPONSE, {'name': name, 'submitted_by': frappe.session.user}, 'name')
    if not found:
        deny()
    doc = lock(RESPONSE, found)
    if doc.status == 'Submitted':
        doc.status = 'Withdrawn'; doc.withdrawn_at = now_datetime(); doc.withdraw_reason = checked(text, reason, '本人撤回说明', 1000)
        save(doc); event(doc, 'Feedback withdrawn', '本人撤回后续统计使用；原始内容与操作事件留存。')
    return dict(name=doc.name, status=doc.status)


def staff_response(name, for_update=False):
    if not staff():
        deny()
    doc = lock(RESPONSE, checked(text, name, '评价编号')) if for_update else frappe.get_doc(RESPONSE, checked(text, name, '评价编号'))
    doc.check_permission('read'); require_fields(RESPONSE, RESPONSE_FIELDS)
    source = session_source(doc.therapy_session, doc.patient, doc.company)
    read_form(doc.feedback_form)
    return doc, source


@business_whitelist(methods=['POST'])
def get_feedback(name):
    doc, source = staff_response(name)
    return dict(response={k: doc.get(k) for k in ('name', 'patient', 'company', 'feedback_form', 'submitted_at', 'status', 'case_status', 'modified')},
        form=json.loads(doc.form_json), content=validated_response(doc), session=session_view(source),
        can_handle=is_manager() and doc.status=='Submitted' and doc.case_status!='Closed', events=history(doc))


@business_whitelist(methods=['POST'])
@atomic
def handle_feedback(name, expected_modified, action, reason):
    actor_lock(); manager(); doc, _ = staff_response(name, True); version(doc, expected_modified)
    if doc.status != 'Submitted' or action not in ('acknowledge', 'close') or doc.case_status=='Closed':
        frappe.throw('仅尚未关闭且未撤回的评价可登记医院处理进度。')
    reason = checked(text, reason, '实际服务改进处理记录', 2000)
    target = 'Acknowledged' if action=='acknowledge' else 'Closed'
    if target == doc.case_status:
        frappe.throw('本评价已经处于所选处理状态。')
    doc.case_status = target; save(doc); event(doc, 'Hospital '+target, reason)
    return get_feedback(doc.name)


@business_whitelist(methods=['POST'])
def get_summary(feedback_form, start_date, end_date, page_number=1):
    if not staff() or not (is_manager() or 'Rehab Auditor' in business_functions()):
        deny()
    form = read_form(feedback_form); require_fields(RESPONSE, RESPONSE_FIELDS)
    from rehab.patient_portal_permissions import PATIENT_FIELDS
    require_fields('Patient', PATIENT_FIELDS); require_fields('Therapy Session', SESSION_FIELDS)
    try:
        start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
        if end<start or (end-start).days>366:
            raise ValueError()
    except (ValueError, TypeError):
        frappe.throw('请选择最多367个日历日的明确评价期间。')
    p = checked(page, page_number)
    rows = frappe.get_list(RESPONSE, filters={'feedback_form': form.name,
        'submitted_at': ['between', [str(start)+' 00:00:00', str(end)+' 23:59:59.999999']]},
        fields=sorted(RESPONSE_FIELDS), order_by='creation desc,name desc', limit_page_length=10001)
    if len(rows)>10000:
        frappe.throw('当前可读评价超过10000份，请缩小期间；系统未抽样或截断统计。')
    values = []; withdrawn = 0
    for row in rows:
        if row.status=='Withdrawn':
            withdrawn += 1
        else:
            if row.form_digest!=form.content_digest or row.form_family!=form.family:
                frappe.throw('原始问卷与评价版本摘要不一致。')
            values.append(validated_response(row))
    listing = []
    for row in rows[(p-1)*20:p*20]:
        listing.append({k: row.get(k) for k in ('name', 'patient', 'submitted_at', 'status', 'case_status')})
    return dict(form=form_result(form)['form'], questions=json.loads(form.content_json)['questions'],
        distributions=checked(distribution, form.content_json, values), included_count=len(values), withdrawn_count=withdrawn,
        responses=listing, page=p, has_more=len(rows)>p*20, as_of=str(now_datetime()),
        scope='当前原生患者、治疗记录、机构及字段权限内的本问卷版本评价；撤回答案不进入分类统计，不代表疗效或全院覆盖率。')

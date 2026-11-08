"""Hospital-authored clinical consent and distinct-party acknowledgement capture."""
import json
import frappe
from frappe.utils import now_datetime
from rehab.assessment_api import _visible_link
from rehab.knowledge_permissions import staff, reviewer
from rehab.permissions import is_manager
from rehab.protocol_api import checked, actor_lock
from rehab.patient_portal_rules import text, page
from rehab.patient_portal_api import as_user, live
from rehab.screening_api import atomic
from rehab.consent_rules import (TEMPLATE, CASE, SIGNATURE, EVENT, WARNING, PARTIES, ROLES,
    canonical, digest, operation, template_content, roster, capture)
from rehab.consent_sources import deny, source, participant, current, field_scope, filtered_read
from rehab.execution_rules import RUN


def access():
    if not staff():
        deny()


def author():
    return staff() and (is_manager() or 'Rehab Physician' in frappe.get_roles())


def can_issue(doctype, doc=None):
    return bool(author() or (doctype == RUN and doc and doc.actor == frappe.session.user
        and staff() and 'Rehab Therapist' in frappe.get_roles()))


def save(doc, action):
    with operation(action):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc


def event(doc, action, reason=''):
    save(frappe.get_doc(dict(doctype=EVENT, company=doc.company, template=doc.name if doc.doctype == TEMPLATE else doc.template,
        consent_case=doc.name if doc.doctype == CASE else None, actor=frappe.session.user, action=action,
        actor_name=frappe.db.get_value('User',frappe.session.user,'full_name') or '已认证参与人',
        event_time=now_datetime(), reason=reason, content_digest=doc.content_digest if doc.doctype == TEMPLATE else doc.snapshot_digest)), 'event')


def template(name, lock=False):
    access(); name = checked(text, name, '模板编号')
    if lock:
        frappe.db.sql(f'select name from `tab{TEMPLATE}` where name=%s for update nowait', (name,))
    doc = frappe.get_doc(TEMPLATE, name, for_update=lock)
    if not _visible_link('Company', doc.company) or (doc.status in ('Draft', 'In Review', 'Rejected') and not is_manager() and frappe.session.user not in (doc.created_by, doc.reviewer)):
        deny()
    return doc


def template_result(doc):
    return dict(template={k: doc.get(k) for k in ('name', 'company', 'family', 'version', 'status', 'created_by', 'reviewer', 'reviewed_by', 'reviewed_at', 'review_note', 'modified', 'content_digest')},
        content=json.loads(doc.content_json), can_edit=author() and doc.status == 'Draft' and (is_manager() or doc.created_by == frappe.session.user),
        can_review=reviewer() and doc.status == 'In Review' and doc.reviewer == frappe.session.user and frappe.session.user not in (doc.created_by, doc.last_edited_by),
        can_withdraw=author() and doc.status == 'Published', warning=WARNING)


@frappe.whitelist(methods=['POST'])
def get_sources(source_doctype, company, patient=None):
    access()
    if not _visible_link('Company', company) or not field_scope(source_doctype, frappe.session.user): deny()
    if source_doctype == RUN:
        # The private execution table has no generic list permission. First
        # select authorized native task rows, then recheck each exact run.
        filters = {'company': company, 'status': ['in', ['Accepted', 'Completed']]}
        if not author():
            if 'Rehab Therapist' not in frappe.get_roles(): deny()
            filters['assigned_to'] = frappe.session.user
        if patient:
            if not _visible_link('Patient', patient): deny()
            filters['patient'] = patient
        tasks = frappe.get_list('Rehab Treatment Task', filters=filters, pluck='name',
            order_by='modified desc', limit_page_length=51)
        rows = []
        for task in tasks[:50]:
            run = frappe.db.get_value(RUN, {'treatment_task': task, 'status': 'Ended'}, 'name')
            value = filtered_read(lambda: source(RUN, run, frappe.session.user)) if run else None
            if value: rows.append(dict(name=run, patient=value[0].patient))
        return dict(rows=rows, has_more=len(tasks)>50)
    if not author(): deny()
    filters={'company': company}
    if patient:
        if not _visible_link('Patient', patient): deny()
        filters['patient']=patient
    if source_doctype=='Rehab Order': filters.update(docstatus=0, status=['in', ['Awaiting Signature', 'Authorized']], reviewed_at=['is', 'set'])
    elif source_doctype=='Rehab Assessment Task': filters.update(docstatus=1, status='Completed')
    elif source_doctype=='Rehab Treatment Task': filters.update(docstatus=0, status='Completed')
    else: deny()
    rows=frappe.get_list(source_doctype, filters=filters, fields=['name', 'patient'], order_by='modified desc', limit_page_length=51)
    out=[]
    for row in rows[:50]:
        if not filtered_read(lambda: source(source_doctype, row.name, frappe.session.user)): continue
        out.append(dict(name=row.name, patient=row.patient))
    return dict(rows=out, has_more=len(rows)>50)


@frappe.whitelist(methods=['POST'])
def get_options(company=None, source_doctype=None, source_name=None):
    access(); users=[]; grants=[]
    if company and not _visible_link('Company', company):
        deny()
    if source_name:
        doc, _ = source(source_doctype, checked(text, source_name, '来源编号'), frappe.session.user)
        if not can_issue(source_doctype, doc): deny()
        if company and company != doc.company: deny()
        company = doc.company
    else:
        doc = None
    if company and (author() or (doc and can_issue(source_doctype, doc))):
        for row in frappe.get_all('User', filters={'enabled': 1, 'user_type': 'System User'}, fields=['name', 'full_name'], limit_page_length=5001):
            if filtered_read(lambda: staff(row.name) and _visible_link('Company', company, row.name)):
                parties = [p for p in ROLES if filtered_read(lambda: participant(p, row.name, doc))] if doc else []
                users.append(dict(name=row.name, full_name=row.full_name, can_review=reviewer(row.name), parties=parties))
        if doc:
            for name in frappe.get_all('Rehab Patient Access', filters={'patient': doc.patient, 'company': company, 'status': 'Active'}, pluck='name', limit_page_length=101):
                grant = frappe.get_doc('Rehab Patient Access', name)
                if not filtered_read(lambda: live(grant)): continue
                grants.append(dict(name=name, expires_on=str(grant.expires_on)))
    return dict(companies=frappe.get_list('Company', pluck='name', limit_page_length=1000), users=users,
        accesses=grants, company=company, can_author=author(), can_issue=bool(doc and can_issue(source_doctype, doc)), warning=WARNING, provider_status='NotConfigured')


@frappe.whitelist(methods=['POST'])
def get_templates(company=None, page_number=1):
    access(); p=checked(page, page_number)
    companies=frappe.get_list('Company', pluck='name', limit_page_length=5001)
    if company and company not in companies: deny()
    rows=frappe.get_all(TEMPLATE, filters={'company': company or ['in', companies or ['__none__']]}, pluck='name', order_by='creation desc,name desc', limit_page_length=2001)
    if len(rows)>2000: frappe.throw('模板过多，请按机构缩小范围。')
    out=[]
    for name in rows:
        value=filtered_read(lambda: template_result(template(name)))
        if value: out.append(value)
    return dict(rows=out[(p-1)*20:p*20], page=p, has_more=len(out)>p*20)


@frappe.whitelist(methods=['POST'])
def get_template(name):
    return template_result(template(name))


@frappe.whitelist(methods=['POST'])
@atomic
def create_template(company, family, version, content):
    actor_lock()
    if not author() or not _visible_link('Company', company): deny()
    value=checked(template_content, content); family=checked(text, family, '模板系列')
    from rehab.live_rules import integer
    version=checked(integer, version, '模板版本', 1, 100000)
    key=digest([company, family, version])
    if frappe.db.exists(TEMPLATE, {'version_key': key}): frappe.throw('该机构、系列和版本已存在，请使用新版本。')
    doc=save(frappe.get_doc(dict(doctype=TEMPLATE, company=company, family=family, version=version, version_key=key,
        title=value['title'], purpose=value['purpose'], content_json=canonical(value), content_digest=digest(value),
        status='Draft', created_by=frappe.session.user, last_edited_by=frappe.session.user)), 'create')
    event(doc, 'Created'); return template_result(doc)


@frappe.whitelist(methods=['POST'])
@atomic
def edit_template(name, expected_digest, content):
    actor_lock(); doc=template(name, True)
    if not template_result(doc)['can_edit']: deny()
    if doc.content_digest != expected_digest: frappe.throw('模板版本已变化，请刷新。')
    value=checked(template_content, content)
    doc.update(dict(title=value['title'], purpose=value['purpose'], content_json=canonical(value), content_digest=digest(value), last_edited_by=frappe.session.user))
    save(doc, 'edit'); event(doc, 'Edited'); return template_result(doc)


@frappe.whitelist(methods=['POST'])
@atomic
def submit_template(name, expected_digest, reviewer_user):
    actor_lock(); doc=template(name, True)
    if not template_result(doc)['can_edit']: deny()
    if doc.content_digest != expected_digest: frappe.throw('模板版本已变化，请刷新。')
    if not isinstance(reviewer_user,str) or frappe.db.get_value('User',reviewer_user,'name')!=reviewer_user or not reviewer(reviewer_user) or reviewer_user in (doc.created_by, doc.last_edited_by) or not _visible_link('Company', doc.company, reviewer_user):
        frappe.throw('请指定可读本机构、与编写人不同的医院临床审核人。')
    doc.update(dict(status='In Review', reviewer=reviewer_user)); save(doc, 'review'); event(doc, 'Submitted for review')
    return template_result(doc)


@frappe.whitelist(methods=['POST'])
@atomic
def review_template(name, expected_digest, decision, reason):
    actor_lock(); doc=template(name, True)
    if not template_result(doc)['can_review']: deny()
    if doc.content_digest != expected_digest: frappe.throw('模板版本已变化，请刷新。')
    if decision not in ('Publish', 'Reject'): frappe.throw('审核决定无效。')
    reason=checked(text, reason, '审核说明', 2000)
    doc.update(dict(status='Published' if decision=='Publish' else 'Rejected', reviewed_by=frappe.session.user, reviewed_at=now_datetime(), review_note=reason))
    save(doc, 'review'); event(doc, decision, reason); return template_result(doc)


@frappe.whitelist(methods=['POST'])
@atomic
def withdraw_template(name, reason):
    actor_lock(); doc=template(name, True)
    if not template_result(doc)['can_withdraw']: deny()
    reason=checked(text, reason, '撤回说明', 2000)
    doc.update(dict(status='Withdrawn', review_note=reason)); save(doc, 'withdraw'); event(doc, 'Template withdrawn', reason)
    return template_result(doc)


def staff_case(name, lock=False):
    access(); name=checked(text, name, '文书编号')
    if lock: frappe.db.sql(f'select name from `tab{CASE}` where name=%s for update nowait', (name,))
    case=frappe.get_doc(CASE, name, for_update=lock)
    doc, snapshot, fresh=current(case, lock)
    who=next((p for p, row in snapshot['participants'].items() if row['user']==frappe.session.user), None)
    if who:
        if not participant(who, frappe.session.user, doc): deny()
    elif not (is_manager() or 'Rehab Auditor' in frappe.get_roles() or case.issued_by==frappe.session.user):
        deny()
    if not who:
        source(case.source_doctype, case.source_name, frappe.session.user, lock, ready=False)
    return case, snapshot, fresh, who


def result(case, snapshot, fresh, party=None, patient=False):
    content=json.loads(canonical(snapshot))
    if patient:
        content['participants']={p: {'name': r['name']} for p, r in content['participants'].items()}
        if content['purpose']=='TreatmentSigning':
            content['source'].pop('assigned_to', None)
            content['source'].get('session', {}).pop('practitioner_user', None)
            for record in content['source'].get('clinical_records', []):
                record.pop('recorded_by', None)
    rows=frappe.get_all(SIGNATURE, filters={'consent_case': case.name}, fields=['name', 'party', 'actor_name', 'captured_at', 'capture_json', 'capture_digest', 'signature_verified'], order_by='creation asc,name asc', limit_page_length=5)
    for row in rows:
        row['capture']=json.loads(row.pop('capture_json'))
    tpl=frappe.get_doc(TEMPLATE, case.template)
    can_capture=bool(party and case.status=='Open' and fresh and tpl.status=='Published' and not any(row.party==party for row in rows))
    from rehab.integrations import document_verification
    verification=document_verification(case,snapshot,fresh)
    return dict(case={k: case.get(k) for k in ('name', 'status', 'issued_at', 'snapshot_digest', 'closed_at', 'close_reason')},
        snapshot=content, captures=rows, fresh=fresh, can_capture=can_capture, party=party,
        can_withdraw=bool(party=='Patient' and case.status in ('Open', 'Collected')),
        can_cancel=bool(not patient and author() and case.status in ('Open', 'Collected') and (is_manager() or case.issued_by==frappe.session.user)),
        provider_status=verification['provider_status'], signature_verified=bool(verification.get('verified') and verification.get('scope')=='Clinical'), software_verified=bool(verification.get('verified') and verification.get('scope')=='Demonstration'), verification=verification, warning=verification.get('label') or WARNING,
        events=frappe.get_all(EVENT, filters={'consent_case': case.name}, fields=['action', 'actor_name', 'event_time', 'reason'], order_by='creation asc,name asc', limit_page_length=100))


@frappe.whitelist(methods=['POST'])
@atomic
def issue(template_name, source_doctype, source_name, access_name, participants, issue_key):
    actor_lock()
    if not author() and not (source_doctype == RUN and staff() and 'Rehab Therapist' in frappe.get_roles()): deny()
    issue_key=checked(text, issue_key, '发出请求编号', 80)
    tpl=template(template_name, True)
    if tpl.status!='Published': frappe.throw('请选择已独立审核发布的模板。')
    doc, original=source(source_doctype, checked(text, source_name, '来源编号'), frappe.session.user, True)
    if not can_issue(source_doctype, doc): deny()
    purpose={'Rehab Order':'ClinicalConsent', 'Rehab Assessment Task':'AssessmentSigning',
             'Rehab Treatment Task':'TreatmentSigning', RUN:'TreatmentSigning'}[source_doctype]
    if tpl.company!=doc.company or tpl.purpose!=purpose: frappe.throw('模板的机构和用途须与来源一致。')
    grant=frappe.get_doc('Rehab Patient Access', checked(text, access_name, '本人授权'), for_update=True)
    person=live(grant, lock=True)
    if grant.patient!=doc.patient or grant.company!=doc.company: deny()
    if source_doctype in ('Rehab Treatment Task', RUN):
        source(source_doctype, doc.name, grant.granted_by, lock=True)
    value=json.loads(tpl.content_json)
    actors=checked(roster, participants, value['parties'], grant.portal_user)
    selected={}
    for party, user in actors.items():
        if frappe.db.get_value('User',user,'name')!=user: frappe.throw('请使用系统提供的规范本人账号，不接受大小写或其他账号别名。')
        if not participant(party, user, doc): frappe.throw('指定参与方须为具备当前机构、患者及所需资料字段权限的本人账号。')
        name=person.patient_name if party=='Patient' else frappe.db.get_value('User', user, 'full_name')
        if not name: frappe.throw('指定参与人缺少已核对的姓名。')
        selected[party]=dict(user=user, name=name)
    snapshot=dict(template=tpl.name, version=tpl.version, title=tpl.title, purpose=tpl.purpose, body=value['body'],
        patient_name=person.patient_name, company=doc.company, source=original, participants=selected)
    identity=digest([frappe.session.user, issue_key])
    old=frappe.db.get_value(CASE, {'issue_key': identity}, 'name')
    if old:
        previous=frappe.get_doc(CASE, old)
        if previous.snapshot_digest!=digest(snapshot) or previous.access!=grant.name: frappe.throw('该请求编号已用于其他内容，请刷新后重新发出。')
        return get_case(old)
    if source_doctype == RUN:
        if frappe.db.exists(CASE, {'source_doctype': RUN, 'source_name': doc.name,
                'status': ['in', ['Open', 'Collected']]}) or frappe.db.exists(CASE,
                {'source_doctype': 'Rehab Treatment Task', 'source_name': doc.treatment_task,
                 'status': ['in', ['Open', 'Collected']]}):
            frappe.throw('本次执行已有待签或已采集文书，请打开原文书；修订须先按文书流程关闭原待签版本。')
    case=save(frappe.get_doc(dict(doctype=CASE, template=tpl.name, company=doc.company, patient=doc.patient, access=grant.name,
        portal_user=grant.portal_user, source_doctype=source_doctype, source_name=doc.name, source_digest=digest(original),
        snapshot_json=canonical(snapshot), snapshot_digest=digest(snapshot), status='Open', signature_verified=0,
        issued_by=frappe.session.user, issued_at=now_datetime(), issue_key=identity)), 'issue')
    event(case, 'Issued'); return get_case(case.name)


@frappe.whitelist(methods=['POST'])
def get_case(name):
    case, snapshot, fresh, party=staff_case(name)
    return result(case, snapshot, fresh, party)


@frappe.whitelist(methods=['POST'])
def get_cases(company=None, patient=None, page_number=1):
    access(); p=checked(page, page_number)
    companies=frappe.get_list('Company', pluck='name', limit_page_length=5001)
    if company and company not in companies: deny()
    filters={'company': company or ['in', companies or ['__none__']]}
    if patient:
        if not _visible_link('Patient', patient): deny()
        filters['patient']=patient
    names=frappe.get_all(CASE, filters=filters, pluck='name', order_by='creation desc,name desc', limit_page_length=2001)
    if len(names)>2000: frappe.throw('文书过多，请按机构或患者缩小范围。')
    out=[]
    for name in names:
        value=filtered_read(lambda: staff_case(name))
        if not value: continue
        case, snapshot, fresh, party=value
        out.append(dict(name=name, title=snapshot['title'], patient_name=snapshot['patient_name'], status=case.status, issued_at=case.issued_at, fresh=fresh, party=party))
    return dict(rows=out[(p-1)*20:p*20], page=p, has_more=len(out)>p*20)


def do_capture(case, snapshot, fresh, party, expected_digest, content):
    if not party: deny()
    if case.snapshot_digest!=expected_digest: frappe.throw('文书版本已变化，请重新阅读。')
    actor=snapshot['participants'][party]
    actual=frappe.db.get_value('Patient', case.patient, 'patient_name') if party=='Patient' else frappe.db.get_value('User', frappe.session.user, 'full_name')
    if actor['user']!=frappe.session.user or actual!=actor['name']: deny('本人姓名或指定账号已变化，请医院重新发出文书。')
    value=checked(capture, content, actor['name'])
    old=frappe.db.get_value(SIGNATURE, {'consent_case': case.name, 'party': party}, ['name','capture_digest'], as_dict=True)
    if old:
        if old.capture_digest!=digest(value): frappe.throw('本参与方已有不可覆盖的采集记录。')
        if fresh and case.status in ('Open','Collected'):
            from rehab.integrations import verify_capture
            verify_capture(case,frappe.get_doc(SIGNATURE,old.name))
        return
    if case.status!='Open' or not fresh: frappe.throw('文书已关闭或临床来源已变化，请医院核对并重新发出。')
    tpl=frappe.get_doc(TEMPLATE, case.template, for_update=True)
    if tpl.status!='Published': frappe.throw('医院已撤回该模板，不能继续采集。')
    signature=save(frappe.get_doc(dict(doctype=SIGNATURE, consent_case=case.name, company=case.company, party=party,
        actor=frappe.session.user, actor_name=actor['name'], captured_at=now_datetime(), snapshot_digest=case.snapshot_digest,
        capture_json=canonical(value), capture_digest=digest(value), signature_verified=0, party_key=digest([case.name, party]))), 'capture')
    if value['decision']=='Decline':
        case.update(dict(status='Declined', closed_by=frappe.session.user, closed_at=now_datetime(), close_reason=value['reason']))
        save(case, 'capture')
    elif frappe.db.count(SIGNATURE, {'consent_case': case.name})==len(snapshot['participants']):
        case.update(dict(status='Collected', closed_by=frappe.session.user, closed_at=now_datetime(), close_reason='已收齐采集记录；CA未验证。'))
        save(case, 'capture')
    event(case, 'Captured '+party+' '+value['decision'], value['reason'])
    if value['decision']=='Confirm':
        from rehab.integrations import verify_capture
        verify_capture(case,signature)


@frappe.whitelist(methods=['POST'])
@atomic
def capture_signature(name, expected_digest, content):
    actor_lock(); case, snapshot, fresh, party=staff_case(name, True)
    do_capture(case, snapshot, fresh, party, expected_digest, content)
    return get_case(name)


@frappe.whitelist(methods=['POST'])
@atomic
def cancel_case(name, reason):
    actor_lock(); case, snapshot, fresh, party=staff_case(name, True)
    if not result(case, snapshot, fresh, party)['can_cancel']: deny()
    reason=checked(text, reason, '关闭说明', 2000)
    case.update(dict(status='Cancelled', closed_by=frappe.session.user, closed_at=now_datetime(), close_reason=reason))
    save(case, 'cancel'); event(case, 'Cancelled', reason); return get_case(name)


@frappe.whitelist(methods=['POST'])
@atomic
def request_verification(name):
    actor_lock();case,snapshot,fresh,party=staff_case(name,True)
    from rehab.integrations import verify_capture,document_verification,signature_provider
    if not signature_provider(case.company):frappe.throw('CA服务尚未确定，采集记录保持未验证；接入后须校验文书、来源及每位签署人的摘要。')
    if not fresh:frappe.throw('文书原文或本人授权已变化，须重新核对。')
    if party:
        signature=frappe.db.get_value(SIGNATURE,{'consent_case':case.name,'party':party},'name')
        if signature:verify_capture(case,frappe.get_doc(SIGNATURE,signature))
    return document_verification(case,snapshot,fresh)

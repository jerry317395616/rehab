"""Discharged-patient follow-up: explicit plans, retained revisions and real attempts."""
from rehab.function_access import business_whitelist, business_functions
import json
import re
import uuid
from datetime import timedelta
import frappe
from frappe.utils import get_datetime, getdate, get_system_timezone, now_datetime
from rehab.assessment_api import _assignee, _visible_link
from rehab.assessment_rules import digest
from rehab.care_catalog import check_version
from rehab.followup_permissions import PLAN, TASK, TEMPLATE, permission, source_fields_allowed
from rehab.followup_rules import (CLINICAL_ROLES, ROLES, canonical, day, expand, followup_operation, normalize,
                                  number, record, record_digest, revision_nodes, text, timestamp)
from rehab.permissions import has_app_permission, is_manager
from rehab.scheduling_writes import controlled_write

REVISION = 'Rehab Followup Revision'
RECORD = 'Rehab Followup Record'
EVENT = 'Rehab Followup Event'
PAGE_SIZE = 30
IDENTITY = ('patient', 'patient_name', 'company', 'department', 'inpatient_record', 'admitted_at', 'discharged_at')
PLAN_FIELDS = ('name', *IDENTITY, 'title', 'followup_type', 'status', 'starts_on', 'assigned_to', 'assigned_role', 'created_by', 'revision', 'contact_basis', 'contact_allowed',
               'activated_by', 'activated_at', 'activation_note', 'contact_withdrawn_at', 'closed_at', 'closed_by', 'close_reason', 'modified')
TASK_FIELDS = ('name', 'followup_plan', 'patient', 'patient_name', 'company', 'node_label', 'original_due_on', 'due_on', 'assigned_to', 'assigned_role', 'status', 'revision', 'completed_record', 'closed_reason', 'modified')


def rule(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (ValueError, TypeError) as error:
        frappe.throw(str(error))


def deny(message='您没有该随访业务的操作权限。'):
    frappe.throw(message, frappe.PermissionError)


def access():
    if not has_app_permission() or (frappe.session.user != 'Administrator' and not source_fields_allowed()):
        deny('须具有康复角色、患者/机构及原生住院记录和入出院时间字段读取权限。')


def catalog_access():
    if not has_app_permission() or (frappe.session.user != 'Administrator' and not set(business_functions()).intersection((*ROLES, *CLINICAL_ROLES, 'Rehab Manager', 'Rehab Auditor'))):
        deny()


def can_plan():
    return is_manager() or bool(set(CLINICAL_ROLES).intersection(business_functions()))


def clinical():
    if frappe.session.user != 'Administrator' and not set(CLINICAL_ROLES).intersection(business_functions()):
        deny('随访计划及模板须由具有康复临床审核、医生或护士角色的人员确认。')


def manages(doc):
    return bool(is_manager() or (doc.created_by == frappe.session.user and can_plan()))


def request_key(action, request_id):
    if not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,128}', request_id):
        frappe.throw('请提供有效的随访请求编号。')
    return digest([frappe.session.user, action, request_id])


def read(doctype, name, lock=False):
    catalog_access() if doctype == TEMPLATE else access()
    name = rule(text, name, '随访单据', 140)
    doc = frappe.get_doc(doctype, name, for_update=lock)
    doc.check_permission('read')
    if not permission(doc, 'read'):
        deny()
    return doc


def save(doc, action):
    with followup_operation(action):
        if doc.is_new():
            doc.insert(ignore_permissions=True)
        else:
            doc.save(ignore_permissions=True)
    return doc


def snapshot(doc):
    keys = {'Rehab Followup Plan': ('status', 'revision', 'policy_digest', 'assigned_to', 'assigned_role', 'starts_on', 'contact_allowed', 'closed_at', 'close_reason'),
            'Rehab Followup Task': ('status', 'due_on', 'assigned_to', 'assigned_role', 'completed_record', 'closed_reason'),
            'Rehab Followup Record': ('status', 'performed_at', 'outcome', 'content_digest', 'discard_reason')}
    return {k: str(doc.get(k) or '') for k in keys.get(doc.doctype, ())}


def event(plan, action, before=None, target=None, reason=''):
    values = dict(doctype=EVENT, followup_plan=plan.name, action=action, actor=frappe.session.user, event_time=now_datetime(), reason=reason,
                  before_snapshot=canonical(before or {}), after_snapshot=canonical(snapshot(target or plan)))
    if target and target.doctype == TASK:
        values['followup_task'] = target.name
    elif target and target.doctype == RECORD:
        values.update(followup_task=target.followup_task, record=target.name)
    save(frappe.get_doc(values), 'event_create')


def episode(name, user=None, lock=False):
    user = user or frappe.session.user
    if not source_fields_allowed(user) or not _visible_link('Inpatient Record', name, user):
        deny('您或指定执行人没有原生住院记录及入出院时间的读取权限。')
    doc = frappe.get_doc('Inpatient Record', name, for_update=lock)
    if not all(_visible_link(dt, value, user) for dt, value in (('Patient', doc.patient), ('Company', doc.company))):
        deny()
    if doc.medical_department and not _visible_link('Medical Department', doc.medical_department, user):
        deny('没有出院科室读取权限。')
    if doc.docstatus == 2 or doc.status != 'Discharged' or not doc.admitted_datetime or not doc.discharge_datetime:
        frappe.throw('随访计划须关联已实际出院、具有完整入出院时间的原生住院记录。')
    admitted, discharged = get_datetime(doc.admitted_datetime), get_datetime(doc.discharge_datetime)
    if discharged < admitted or discharged > now_datetime():
        frappe.throw('原生入出院时间不一致或出院尚未发生。')
    patient = frappe.get_doc('Patient', doc.patient)
    patient.apply_fieldlevel_read_permissions()
    return dict(inpatient_record=doc.name, patient=doc.patient, patient_name=patient.get('patient_name') or doc.patient,
                company=doc.company, department=doc.medical_department or None, admitted_at=str(admitted), discharged_at=str(discharged))


def check_source(doc, lock=False):
    current = episode(doc.inpatient_record, lock=lock)
    if doc.source_digest != digest(json.loads(doc.source_snapshot)) or any(str(current[k] or '') != str(doc.get(k) or '') for k in IDENTITY if k != 'patient_name'):
        frappe.throw('原生出院身份、科室或入出院时间已变更，请核对原计划并保留历史后重新建立。')
    return current


def locked(name, expected_modified=None, verify_source=True):
    original = read(PLAN, name)
    # Native episode first, then plan, then task/record. All writers use this order.
    if verify_source:
        episode(original.inpatient_record, lock=True)
    else:
        frappe.db.sql('select name from `tabInpatient Record` where name=%s for update', (original.inpatient_record,))
    doc = read(PLAN, name, lock=True)
    if expected_modified is not None:
        check_version(doc, expected_modified)
    if verify_source:
        check_source(doc)
    check_policy(doc)
    return doc


def check_policy(doc):
    payload = json.loads(doc.policy_json)
    if doc.policy_digest != digest(payload) or canonical(payload) != doc.policy_json or normalize(payload['rules']) != payload['rules'] or str(doc.starts_on) != payload['starts_on']:
        frappe.throw('随访计划规则摘要不一致，不能继续执行。')
    return payload


def eligible(user, role, source):
    current = frappe.db.sql('select enabled,user_type from tabUser where name=%s for update nowait', (user,), as_dict=True)
    if not current or not current[0].enabled or current[0].user_type != 'System User':
        frappe.throw('随访执行人须为当前启用的系统用户。')
    if user != 'Administrator' and role not in business_functions(user):
        frappe.throw('随访执行人的指定康复角色已撤回。')
    _assignee(user, role, source['patient'], source['company'])
    episode(source['inpatient_record'], user=user)


def policy(rules, starts_on, reference, template=None):
    rules = rule(normalize, rules)
    value = dict(schema='rehab-followup-policy-v1', rules=rules, starts_on=str(rule(day, starts_on)), reference=rule(text, reference, '随访规则及内容依据', 4000), template=None)
    if template:
        original = read(TEMPLATE, template)
        if original.status not in ('Published', 'Retired'):
            frappe.throw('请使用经临床审核发布的随访模板。')
        original_rules = rule(normalize, original.rules_json)
        if original.rules_digest != digest(original_rules):
            frappe.throw('随访模板原版本摘要不一致。')
        value['template'] = dict(name=original.name, family=original.family, version=original.version, digest=original.rules_digest, customized=rules != original_rules)
    return value


def configure(doc, title, starts_on, assigned_to, assigned_role, rules, reference, contact_basis, template=None):
    source = check_source(doc)
    eligible(assigned_to, assigned_role, source)
    if template and frappe.db.get_value(TEMPLATE, template, 'status') == 'Retired':
        previous = json.loads(doc.policy_json).get('template') if doc.get('policy_json') else None
        if not previous or previous.get('name') != template:
            frappe.throw('已停用模板仅供原计划追溯，不能用于新计划或改绑。')
    value = policy(rules, starts_on, reference, template)
    from rehab.followup_bank_api import validate_sources
    validate_sources(value['rules'],doc.company,json.loads(doc.policy_json)['rules'] if doc.get('policy_json') else None)
    if rule(day, starts_on) < getdate(source['discharged_at']):
        frappe.throw('随访起始日不能早于实际出院日期。')
    if template and frappe.db.get_value(TEMPLATE, template, 'company') != doc.company:
        frappe.throw('随访模板须属于同一机构。')
    doc.update(dict(title=rule(text, title, '随访计划名称', 140), starts_on=value['starts_on'], assigned_to=assigned_to, assigned_role=assigned_role,
                    policy_json=canonical(value), policy_digest=digest(value), contact_basis=rule(text, contact_basis or '', '联系依据及授权记录', 4000, required=False)))


def progress(rows):
    counts = {key: sum(r.status == key for r in rows) for key in ('Pending', 'Completed', 'Not Completed', 'Cancelled', 'Superseded')}
    current = sum(counts[k] for k in ('Pending', 'Completed', 'Not Completed', 'Cancelled'))
    return dict(counts, total=current, overdue=sum(r.status == 'Pending' and getdate(r.due_on) < getdate() for r in rows))


def public_plan(doc):
    tasks = frappe.get_list(TASK, filters={'followup_plan': doc.name, 'status': ['in', ['Pending', 'Completed', 'Not Completed', 'Cancelled']]}, fields=list(TASK_FIELDS), order_by='due_on,name', limit_page_length=201)
    if len(tasks) > 200:
        frappe.throw('随访现行及历史成功节点超过范围，须核对后继续。')
    valid, source_error = True, None
    try:
        check_source(doc)
    except (frappe.ValidationError, frappe.PermissionError) as error:
        valid, source_error = False, str(error)
    return dict(plan={k: doc.get(k) for k in PLAN_FIELDS}, policy=check_policy(doc), tasks=tasks, progress=progress(tasks), source_valid=valid, source_error=source_error,
                capabilities=dict(can_manage=manages(doc), can_stop_contact=manages(doc) or bool(frappe.db.exists(TASK, {'followup_plan': doc.name, 'assigned_to': frappe.session.user})),
                                  can_confirm=manages(doc) and (frappe.session.user == 'Administrator' or bool(set(CLINICAL_ROLES).intersection(business_functions())))),
                timezone=get_system_timezone(), signature_status='Not Connected', contact_delivery='Manual', admission_id_basis='原生住院记录编号，非 HIS 就诊流水号。')


@business_whitelist()
def get_plan(name):
    return public_plan(read(PLAN, name))


@business_whitelist(methods=['POST'])
@controlled_write
def create_plan(inpatient_record, title, followup_type, starts_on, assigned_to, assigned_role, rules, reference, contact_basis='', template=None, request_id=None):
    access()
    if not can_plan():
        deny()
    source = episode(inpatient_record, lock=True)
    key = request_key('plan', request_id)
    kind = rule(text, followup_type, '随访类型', 100)
    payload_digest = digest(dict(source=source, title=title, kind=kind, starts_on=starts_on, assigned_to=assigned_to, assigned_role=assigned_role,
                                 rules=rule(normalize, rules), reference=reference, contact_basis=contact_basis, template=template))
    previous = frappe.db.sql(f'select name,request_payload_digest from `tab{PLAN}` where request_key=%s for update', (key,), as_dict=True)
    if previous:
        if previous[0].request_payload_digest != payload_digest:
            frappe.throw('相同随访请求编号不能用于不同计划。')
        return dict(**public_plan(read(PLAN, previous[0].name)), reused=True)
    episode_key = digest([inpatient_record, kind])
    if frappe.db.sql(f'select name from `tab{PLAN}` where episode_key=%s for update', (episode_key,)):
        frappe.throw('该出院记录和随访类型已有未关闭计划，请使用原计划或先记录终止原因。')
    doc = frappe.get_doc(dict(doctype=PLAN, **source, title=title, followup_type=kind, status='Draft', created_by=frappe.session.user,
                              source_snapshot=canonical(source), source_digest=digest(source), episode_key=episode_key, request_key=key,
                              request_payload_digest=payload_digest, revision=0, contact_allowed=0))
    configure(doc, title, starts_on, assigned_to, assigned_role, rules, reference, contact_basis, template)
    save(doc, 'plan_create')
    event(doc, 'PlanCreated')
    return dict(**public_plan(doc), reused=False)


def revision(doc, reason):
    save(frappe.get_doc(dict(doctype=REVISION, followup_plan=doc.name, revision=doc.revision, revision_key=digest([doc.name, doc.revision]),
                            policy_json=doc.policy_json, policy_digest=doc.policy_digest, changed_by=frappe.session.user, changed_at=now_datetime(), reason=reason)), 'revision_create')


def no_drafts(plan, task=None):
    filters = 'followup_plan=%s' if not task else 'followup_task=%s'
    if frappe.db.sql(f"select name from `tab{RECORD}` where {filters} and status='Draft' for update", (task or plan,)):
        frappe.throw('存在尚未归档的随访草稿，请先保存归档或填写原因弃用，避免计划变更覆盖正在填写的记录。')


def materialize(doc, reason=''):
    rules = check_policy(doc)['rules']
    rows = frappe.db.sql(f"select name,node_keys from `tab{TASK}` where followup_plan=%s and status='Completed' for update", (doc.name,), as_dict=True)
    completed = [key for row in rows for key in json.loads(row.node_keys)]
    nodes = rule(revision_nodes, rules, doc.starts_on, completed)
    if len(rows) + len(nodes) > 200:
        frappe.throw('累计保留的已完成节点与新计划日期超过 200 项，请按新的随访阶段建立独立计划。')
    pending = frappe.db.sql(f"select name from `tab{TASK}` where followup_plan=%s and status in ('Pending','Not Completed') for update", (doc.name,), as_dict=True)
    for row in pending:
        old = frappe.get_doc(TASK, row.name)
        before = snapshot(old)
        old.update(dict(status='Superseded', closed_reason=reason, closed_at=now_datetime()))
        save(old, 'task_supersede'); event(doc, 'TaskSuperseded', before, old, reason)
    for node in nodes:
        snapshot_value = dict(schema='rehab-followup-task-v1', revision=doc.revision, policy_digest=doc.policy_digest, node=node, questions=rules['questions'])
        task = frappe.get_doc(dict(doctype=TASK, followup_plan=doc.name, **{k: doc.get(k) for k in IDENTITY}, revision=doc.revision,
                                  node_keys=canonical(node['keys']), node_label=node['label'], original_due_on=node['due_on'], due_on=node['due_on'],
                                  assigned_to=doc.assigned_to, assigned_role=doc.assigned_role, status='Pending', task_snapshot=canonical(snapshot_value),
                                  snapshot_digest=digest(snapshot_value), task_key=digest([doc.name, doc.revision, node['keys']])))
        save(task, 'task_create')


@business_whitelist(methods=['POST'])
@controlled_write
def update_plan(name, expected_modified, title, starts_on, assigned_to, assigned_role, rules, reference, contact_basis='', template=None, reason=''):
    doc = locked(name, expected_modified)
    if not manages(doc) or doc.status not in ('Draft', 'Active'):
        deny()
    before = snapshot(doc)
    if doc.status == 'Active':
        clinical(); no_drafts(doc.name)
        reason = rule(text, reason, '修改随访计划原因', 2000)
        if doc.revision >= 50:
            frappe.throw('一个随访阶段最多保留 50 个规则版本。')
    configure(doc, title, starts_on, assigned_to, assigned_role, rules, reference, contact_basis, template)
    if doc.status == 'Active':
        doc.revision += 1
        save(doc, 'plan_revision'); revision(doc, reason); materialize(doc, reason)
    else:
        save(doc, 'plan_draft')
    event(doc, 'PlanRevised' if doc.status == 'Active' else 'DraftUpdated', before, reason=reason)
    return public_plan(doc)


@business_whitelist(methods=['POST'])
@controlled_write
def activate_plan(name, expected_modified, confirmation, contact_confirmed=0):
    doc = locked(name, expected_modified)
    if not manages(doc) or doc.status != 'Draft':
        deny()
    clinical()
    from rehab.followup_bank_api import validate_sources
    validate_sources(check_policy(doc)['rules'],doc.company)
    if str(contact_confirmed) not in ('1', 'true', 'True') or not doc.contact_basis:
        frappe.throw('请核实允许联系并填写联系依据及授权记录；系统不自动推定患者同意。')
    eligible(doc.assigned_to, doc.assigned_role, check_source(doc))
    before = snapshot(doc)
    doc.update(dict(status='Active', contact_allowed=1, activated_by=frappe.session.user, activated_at=now_datetime(),
                    activation_note=rule(text, confirmation, '随访计划临床确认说明', 2000), revision=1))
    save(doc, 'plan_activate'); revision(doc, doc.activation_note); materialize(doc, doc.activation_note); event(doc, 'PlanActivated', before, reason=doc.activation_note)
    return public_plan(doc)


def active(doc):
    if doc.status != 'Active' or not doc.contact_allowed or doc.contact_withdrawn_at:
        frappe.throw('随访计划尚未启用、已关闭或已停止联系，不能继续执行。')


def lock_task(name, expected_modified=None, verify_source=True):
    original = read(TASK, name)
    plan = locked(original.followup_plan, verify_source=verify_source)
    task = read(TASK, name, lock=True)
    if expected_modified is not None:
        check_version(task, expected_modified)
    payload = json.loads(task.task_snapshot)
    if task.snapshot_digest != digest(payload) or canonical(payload) != task.task_snapshot:
        frappe.throw('随访任务原始问题快照摘要无效。')
    return plan, task


def performer(plan, task):
    active(plan)
    if task.status != 'Pending' or task.assigned_to != frappe.session.user:
        deny('仅当前指定执行人可以填写待执行随访任务。')
    eligible(task.assigned_to, task.assigned_role, check_source(plan))


def record_snapshot(plan, task):
    frozen = json.loads(task.task_snapshot)
    return dict(task=task.name, plan=plan.name, revision=task.revision, node=frozen['node'], questions=frozen['questions'],
                snapshot_digest=task.snapshot_digest, assigned_to=task.assigned_to, assigned_role=task.assigned_role, due_on=str(task.due_on),
                contact_basis_digest=digest(plan.contact_basis))


def temporal(plan, task, value):
    if not value['performed_at']:
        return
    at = rule(timestamp, value['performed_at'])
    if at > now_datetime() or at < get_datetime(plan.discharged_at) or at < get_datetime(plan.activated_at):
        frappe.throw('实际随访须发生在本计划启用及出院后，且不能声称未来已完成。')
    if at.date() < getdate(task.due_on) and not value['early_reason']:
        frappe.throw('提前执行随访须填写实际提前联系的原因。')


def public_record(doc):
    return dict(record={k: doc.get(k) for k in ('name', 'followup_plan', 'followup_task', 'patient', 'company', 'recorded_by', 'status', 'performed_at', 'outcome',
                                               'submitted_at', 'content_digest', 'discard_reason', 'discarded_by', 'discarded_at', 'modified', 'signature_status')},
                snapshot=json.loads(doc.task_snapshot), values=json.loads(doc.record_json))


@business_whitelist()
def get_record(name):
    return public_record(read(RECORD, name))


@business_whitelist()
def get_task(name):
    task = read(TASK, name)
    plan = read(PLAN, task.followup_plan)
    history = frappe.get_list(RECORD, filters={'followup_task': name}, fields=['name', 'status', 'outcome', 'performed_at', 'recorded_by', 'modified'], order_by='creation desc', limit_page_length=31)
    draft = next((r.name for r in history if r.status == 'Draft'), None)
    valid, source_error = True, None
    try:
        current = check_source(plan)
    except (frappe.ValidationError, frappe.PermissionError) as error:
        valid, source_error, current = False, str(error), {'patient_name': plan.patient_name}
    contact = frappe.get_doc('Patient', plan.patient); contact.apply_fieldlevel_read_permissions()
    capable = bool(valid and plan.status == 'Active' and plan.contact_allowed and task.status == 'Pending' and task.assigned_to == frappe.session.user
                   and task.assigned_role in business_functions() and frappe.db.get_value('User', frappe.session.user, 'enabled'))
    return dict(task={k: task.get(k) for k in TASK_FIELDS}, plan={k: plan.get(k) for k in ('name', 'title', 'status', 'contact_basis', 'activated_at', 'discharged_at')},
                snapshot=json.loads(task.task_snapshot), history=history[:30], history_has_more=len(history) > 30, draft=public_record(read(RECORD, draft)) if draft else None,
                current_patient_name=current['patient_name'], contact={k: contact.get(k) for k in ('mobile', 'phone', 'email') if contact.get(k)},
                capabilities=dict(can_record=capable, can_manage=manages(plan)), source_valid=valid, source_error=source_error,
                timezone=get_system_timezone(), automatic_contact=False)


@business_whitelist(methods=['POST'])
@controlled_write
def save_record(followup_task, values, name=None, expected_modified=None, request_id=None):
    plan, task = lock_task(followup_task)
    performer(plan, task)
    frozen = record_snapshot(plan, task)
    value = rule(record, values, frozen['questions'])
    temporal(plan, task, value)
    if name:
        doc = read(RECORD, name, lock=True)
        if doc.followup_task != task.name or doc.recorded_by != frappe.session.user or doc.status != 'Draft':
            deny()
        check_version(doc, expected_modified)
        if json.loads(doc.task_snapshot) != frozen:
            frappe.throw('草稿对应的任务、执行人或日期已变更，请保留草稿并核对。')
        before = snapshot(doc)
        doc.update(dict(record_json=canonical(value), performed_at=value['performed_at'], outcome=value['outcome']))
        save(doc, 'record_save'); event(plan, 'RecordDraftSaved', before, doc)
    else:
        key = request_key('record', request_id)
        payload_digest = digest(dict(task=task.name, values=value))
        previous = frappe.db.sql(f'select name,request_payload_digest from `tab{RECORD}` where request_key=%s for update', (key,), as_dict=True)
        if previous:
            if previous[0].request_payload_digest != payload_digest:
                frappe.throw('相同随访记录请求编号不能用于不同内容。')
            return dict(**public_record(read(RECORD, previous[0].name)), reused=True)
        no_drafts(plan.name, task.name)
        doc = frappe.get_doc(dict(doctype=RECORD, followup_plan=plan.name, followup_task=task.name, patient=plan.patient, company=plan.company,
                                  recorded_by=frappe.session.user, status='Draft', performed_at=value['performed_at'], outcome=value['outcome'],
                                  task_snapshot=canonical(frozen), record_json=canonical(value), draft_key=digest([task.name]), request_key=key,
                                  request_payload_digest=payload_digest, signature_status='Not Connected'))
        save(doc, 'record_create'); event(plan, 'RecordDraftCreated', target=doc)
    return dict(**public_record(doc), reused=False)


@business_whitelist(methods=['POST'])
@controlled_write
def submit_record(name, expected_modified, request_id):
    initial = read(RECORD, name)
    plan, task = lock_task(initial.followup_task)
    doc = read(RECORD, name, lock=True)
    key = request_key('record_submit', request_id)
    if doc.status == 'Submitted' and doc.submit_request_key == key and doc.recorded_by == frappe.session.user:
        return dict(**public_record(doc), reused=True)
    performer(plan, task)
    if doc.recorded_by != frappe.session.user or doc.status != 'Draft' or json.loads(doc.task_snapshot) != record_snapshot(plan, task):
        deny()
    check_version(doc, expected_modified)
    value = rule(record, doc.record_json, json.loads(doc.task_snapshot)['questions'], complete=True)
    temporal(plan, task, value)
    before = snapshot(doc)
    doc.update(dict(status='Submitted', submitted_at=now_datetime(), submit_request_key=key, draft_key=None))
    doc.content_digest = record_digest(doc)
    save(doc, 'record_submit'); event(plan, 'RecordArchived', before, doc)
    if value['outcome'] in ('Completed', 'Declined', 'Unable'):
        before = snapshot(task)
        task.status = 'Completed' if value['outcome'] == 'Completed' else 'Not Completed'
        task.completed_record = doc.name if value['outcome'] == 'Completed' else None
        task.closed_reason = value['summary']; task.closed_at = now_datetime()
        save(task, 'task_complete' if value['outcome'] == 'Completed' else 'task_close')
        event(plan, 'TaskCompleted' if value['outcome'] == 'Completed' else 'TaskNotCompleted', before, task, value['summary'])
    return dict(**public_record(doc), reused=False)


REVISIT_EVENT = 'RevisitReviewed'


def resolve_revisit(name, expected_modified, reason, encounter=None):
    """Log an internal review without changing the clinical record or claiming attendance."""
    initial = read(RECORD, name)
    plan, task = lock_task(initial.followup_task)
    doc = read(RECORD, name, lock=True)
    check_version(doc, expected_modified)
    if (doc.recorded_by != frappe.session.user or task.assigned_to != frappe.session.user
            or task.assigned_role not in business_functions() or task.status != 'Completed'
            or task.completed_record != doc.name or plan.status not in ('Active', 'Closed')
            or not plan.contact_allowed or plan.contact_withdrawn_at
            or doc.followup_plan != plan.name or doc.status != 'Submitted' or doc.outcome != 'Completed'
            or doc.content_digest != record_digest(doc) or not json.loads(doc.record_json).get('revisit_on')):
        deny()
    if frappe.db.sql(f"select name from `tab{EVENT}` where `record`=%s and action=%s for update",
                     (doc.name, REVISIT_EVENT)):
        frappe.throw('复诊提醒已处理，请刷新待办。')
    note = rule(text, reason, '复诊提醒处理说明', 2000)
    evidence = {}
    if encounter:
        from rehab.followup_visit import check
        evidence['checked_encounter'] = digest([doc.name, check(plan.patient, plan.company, encounter, doc.performed_at, lock=True)])
    event(plan, REVISIT_EVENT, before=evidence, target=doc, reason=note)
    return public_record(doc)


def discard(plan, doc, reason):
    before = snapshot(doc)
    doc.update(dict(status='Discarded', draft_key=None, discard_reason=reason, discarded_by=frappe.session.user, discarded_at=now_datetime()))
    save(doc, 'record_discard'); event(plan, 'RecordDraftDiscarded', before, doc, reason)


@business_whitelist(methods=['POST'])
@controlled_write
def discard_record(name, expected_modified, reason):
    initial = read(RECORD, name)
    plan, task = lock_task(initial.followup_task, verify_source=False)
    doc = read(RECORD, name, lock=True)
    if doc.status != 'Draft' or not (doc.recorded_by == frappe.session.user or manages(plan)):
        deny()
    check_version(doc, expected_modified)
    discard(plan, doc, rule(text, reason, '随访草稿弃用原因', 2000))
    return public_record(doc)


@business_whitelist(methods=['POST'])
@controlled_write
def change_task(name, expected_modified, action, reason, due_on=None, assigned_to=None, assigned_role=None):
    plan, task = lock_task(name, expected_modified)
    active(plan)
    if action not in ('reschedule', 'reassign', 'close', 'reopen'):
        frappe.throw('随访任务操作无效。')
    manager = manages(plan)
    if action in ('reassign', 'reopen') and not manager:
        deny()
    if not manager and task.assigned_to != frappe.session.user:
        deny()
    if action == 'reopen':
        if task.status != 'Not Completed':
            frappe.throw('只能重新安排已记录未完成原因的随访节点。')
    elif task.status != 'Pending':
        frappe.throw('只能操作待执行的随访任务。')
    no_drafts(plan.name, task.name)
    reason = rule(text, reason, '随访任务变更原因', 2000)
    before = snapshot(task)
    if action in ('reschedule', 'reopen'):
        new_due = rule(day, due_on)
        if new_due < getdate() or new_due < getdate(task.original_due_on) or new_due > getdate(plan.starts_on) + timedelta(days=3660):
            frappe.throw('延期或补访日期须为今天起、不得早于原节点，且在随访起始日后 3660 天内。')
        task.due_on = str(new_due)
    if action in ('reassign', 'reopen'):
        task.assigned_to = assigned_to or task.assigned_to
        task.assigned_role = assigned_role or task.assigned_role
        eligible(task.assigned_to, task.assigned_role, check_source(plan))
    if action == 'close':
        task.update(dict(status='Not Completed', closed_reason=reason, closed_at=now_datetime()))
    elif action == 'reopen':
        task.update(dict(status='Pending', closed_reason=None, closed_at=None))
    save(task, {'close': 'task_close', 'reopen': 'task_reopen'}.get(action, 'task_update'))
    event(plan, {'reschedule': 'TaskDeferred', 'reassign': 'TaskReassigned', 'close': 'TaskNotCompleted', 'reopen': 'TaskReopened'}[action], before, task, reason)
    return get_task(task.name)


@business_whitelist(methods=['POST'])
@controlled_write
def close_plan(name, expected_modified, action, reason):
    if action not in ('close', 'terminate', 'withdraw'):
        frappe.throw('随访计划关闭方式无效。')
    doc = locked(name, expected_modified, verify_source=action == 'close')
    if doc.status not in ('Draft', 'Active'):
        frappe.throw('该随访计划已经关闭。')
    if not manages(doc) and not (action == 'withdraw' and frappe.db.exists(TASK, {'followup_plan': doc.name, 'assigned_to': frappe.session.user})):
        deny()
    reason = rule(text, reason, '随访总结、终止或停止联系原因', 4000)
    before = snapshot(doc)
    if action == 'close':
        clinical(); active(doc); no_drafts(doc.name)
        if frappe.db.sql(f"select name from `tab{TASK}` where followup_plan=%s and status='Pending' for update", (doc.name,)):
            frappe.throw('仍有待执行随访，须完成、登记未完成原因或明确终止；不能直接标记闭环。')
    else:
        drafts = frappe.db.sql(f"select name from `tab{RECORD}` where followup_plan=%s and status='Draft' for update", (doc.name,), as_dict=True)
        for row in drafts:
            discard(doc, frappe.get_doc(RECORD, row.name), '计划停止：' + reason)
        tasks = frappe.db.sql(f"select name from `tab{TASK}` where followup_plan=%s and status='Pending' for update", (doc.name,), as_dict=True)
        for row in tasks:
            task = frappe.get_doc(TASK, row.name); old = snapshot(task)
            task.update(dict(status='Cancelled', closed_reason=reason, closed_at=now_datetime()))
            save(task, 'task_cancel'); event(doc, 'TaskCancelled', old, task, reason)
    doc.update(dict(status='Closed' if action == 'close' else 'Terminated', closed_by=frappe.session.user, closed_at=now_datetime(), close_reason=reason, episode_key=None))
    if action == 'withdraw':
        doc.contact_allowed = 0; doc.contact_withdrawn_at = now_datetime()
    save(doc, 'plan_withdraw' if action == 'withdraw' else 'plan_close'); event(doc, {'close': 'PlanClosed', 'terminate': 'PlanTerminated', 'withdraw': 'ContactWithdrawn'}[action], before, reason=reason)
    return public_plan(doc)


def public_template(doc):
    return dict(template={k: doc.get(k) for k in ('name', 'title', 'company', 'followup_type', 'family', 'version', 'status', 'reference', 'created_by', 'reviewed_by', 'reviewed_at',
                                                  'review_note', 'retired_by', 'retired_at', 'retirement_reason', 'rules_digest', 'modified')}, rules=rule(normalize, doc.rules_json),
                can_edit=doc.status == 'Draft' and can_plan() and (is_manager() or doc.created_by == frappe.session.user))


@business_whitelist()
def get_template(name):
    return public_template(read(TEMPLATE, name))


@business_whitelist(methods=['POST'])
@controlled_write
def create_template(company, title, followup_type, rules, reference, request_id, copy_from=None):
    catalog_access()
    if not can_plan() or not _visible_link('Company', company):
        deny()
    frappe.db.sql('select name from tabCompany where name=%s for update', (company,))
    value = rule(normalize, rules)
    key = request_key('template', request_id)
    payload_digest = digest(dict(company=company, title=title, followup_type=followup_type, rules=value, reference=reference, copy_from=copy_from))
    previous = frappe.db.sql(f'select name,request_payload_digest from `tab{TEMPLATE}` where request_key=%s for update', (key,), as_dict=True)
    if previous:
        if previous[0].request_payload_digest != payload_digest:
            frappe.throw('相同模板请求不能用于不同内容。')
        return dict(**public_template(read(TEMPLATE, previous[0].name)), reused=True)
    from rehab.followup_bank_api import validate_sources
    validate_sources(value,company)
    family, version_number = uuid.uuid4().hex, 1
    if copy_from:
        source = read(TEMPLATE, copy_from, lock=True)
        if source.company != company:
            frappe.throw('复制模板须保留原机构。')
        family = source.family
        version_number = 1 + int(frappe.db.sql(f'select coalesce(max(version),0) from `tab{TEMPLATE}` where company=%s and family=%s', (company, family))[0][0])
    doc = frappe.get_doc(dict(doctype=TEMPLATE, company=company, title=rule(text, title, '随访模板名称', 140), followup_type=rule(text, followup_type, '随访类型', 100),
                              family=family, version=version_number, version_key=digest([company, family, version_number]), status='Draft', rules_json=canonical(value), rules_digest=digest(value),
                              reference=rule(text, reference, '模板依据', 4000), created_by=frappe.session.user, request_key=key, request_payload_digest=payload_digest))
    save(doc, 'template_create')
    return dict(**public_template(doc), reused=False)


@business_whitelist(methods=['POST'])
@controlled_write
def update_template(name, expected_modified, title, followup_type, rules, reference):
    doc = read(TEMPLATE, name, lock=True)
    if not can_plan() or doc.status != 'Draft' or not (is_manager() or doc.created_by == frappe.session.user):
        deny()
    check_version(doc, expected_modified)
    value = rule(normalize, rules)
    from rehab.followup_bank_api import validate_sources
    validate_sources(value,doc.company,rule(normalize,doc.rules_json))
    doc.update(dict(title=rule(text, title, '模板名称', 140), followup_type=rule(text, followup_type, '随访类型', 100), rules_json=canonical(value), rules_digest=digest(value), reference=rule(text, reference, '模板依据', 4000)))
    save(doc, 'template_save')
    return public_template(doc)


@business_whitelist(methods=['POST'])
@controlled_write
def change_template(name, expected_modified, action, reason):
    initial = read(TEMPLATE, name)
    # Configuration updates serialize on the company before taking version locks.
    frappe.db.sql('select name from tabCompany where name=%s for update', (initial.company,))
    doc = read(TEMPLATE, name, lock=True)
    if not can_plan() or not (is_manager() or doc.created_by == frappe.session.user or 'Rehab Clinical Reviewer' in business_functions()):
        deny()
    check_version(doc, expected_modified)
    reason = rule(text, reason, '临床审核或停用说明', 2000)
    if action == 'publish':
        clinical()
        if doc.status != 'Draft':
            frappe.throw('只能审核发布草稿模板。')
        from rehab.followup_bank_api import validate_sources
        validate_sources(rule(normalize,doc.rules_json),doc.company)
        prior = frappe.db.sql(f"select name from `tab{TEMPLATE}` where company=%s and family=%s and status='Published' for update", (doc.company, doc.family), as_dict=True)
        for row in prior:
            old = frappe.get_doc(TEMPLATE, row.name)
            old.update(dict(status='Retired', retired_by=frappe.session.user, retired_at=now_datetime(), retirement_reason='由新版本替代：' + doc.name))
            save(old, 'template_retire')
        doc.update(dict(status='Published', reviewed_by=frappe.session.user, reviewed_at=now_datetime(), review_note=reason))
        save(doc, 'template_publish')
    elif action == 'retire':
        if doc.status not in ('Draft', 'Published'):
            frappe.throw('模板已停用。')
        doc.update(dict(status='Retired', retired_by=frappe.session.user, retired_at=now_datetime(), retirement_reason=reason))
        save(doc, 'template_retire')
    else:
        frappe.throw('随访模板操作无效。')
    return public_template(doc)


def date_filters(filters, field, first, last):
    first, last = rule(day, first) if first else None, rule(day, last) if last else None
    if first and last and (last < first or (last - first).days > 3660):
        frappe.throw('日期范围须有效且不超过 3660 天。')
    if first and last:
        filters[field] = ['between', [str(first) + ' 00:00:00', str(last) + ' 23:59:59.999999']]
    elif first:
        filters[field] = ['>=', str(first)]
    elif last:
        filters[field] = ['<=', str(last) + ' 23:59:59.999999']


def literal(search):
    search = rule(text, search or '', '搜索词', 100, required=False)
    return '%' + search.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'


def visible_patient_query(search):
    return frappe.get_list('Patient', fields=['name'], or_filters={k: ['like', literal(search)] for k in ('name', 'patient_name')}, limit_page_length=0, run=False)


@business_whitelist()
def get_admissions(search='', company='', admitted_from='', admitted_to='', discharged_from='', discharged_to='', page=1):
    access()
    page = rule(number, page, '页码', 1, 10000)
    filters = dict(status='Discharged', docstatus=['!=', 2])
    if company:
        if not _visible_link('Company', company):
            deny()
        filters['company'] = company
    date_filters(filters, 'admitted_datetime', admitted_from, admitted_to)
    date_filters(filters, 'discharge_datetime', discharged_from, discharged_to)
    ip = frappe.qb.DocType('Inpatient Record')
    patient_scope = frappe.get_list('Patient', fields=['name'], limit_page_length=0, run=False)
    company_scope = frappe.get_list('Company', fields=['name'], limit_page_length=0, run=False)
    department_scope = frappe.get_list('Medical Department', fields=['name'], limit_page_length=0, run=False)
    from rehab.encounter_reference_api import matched_admissions
    matched=matched_admissions(search,company or '') if search else []
    def query(fields, start=0, length=0):
        q = frappe.get_list('Inpatient Record', fields=fields, filters=filters, order_by='discharge_datetime desc,name desc', start=start, limit_page_length=length, run=False)
        q = q.where(ip.patient.isin(patient_scope) & ip.company.isin(company_scope) & ip.discharge_datetime.isnotnull() & (ip.discharge_datetime <= now_datetime()))
        q = q.where(ip.medical_department.isnull() | (ip.medical_department == '') | ip.medical_department.isin(department_scope))
        if search:
            condition=ip.name.like(literal(search)) | ip.patient.isin(visible_patient_query(search))
            if matched:condition=condition | ip.name.isin(matched)
            q = q.where(condition)
        return q.run(as_dict=True)
    fields = ['name', 'patient', 'patient_name', 'company', 'medical_department', 'admitted_datetime', 'discharge_datetime']
    rows = query(fields, (page - 1) * PAGE_SIZE, PAGE_SIZE)
    count = query([{'COUNT': 'name', 'as': 'total'}])
    return dict(admissions=rows, total=int(count[0].total), page=page, page_size=PAGE_SIZE, admission_id_basis='住院编号为原生编号；医院就诊号仅按经独立核对且来源仍一致的完整编号检索。')


@business_whitelist()
def get_options(inpatient_record=None):
    catalog_access()
    companies = frappe.get_list('Company', fields=['name'], limit_page_length=201)
    if len(companies) > 200:
        frappe.throw('可见机构过多，请限定机构。')
    result = dict(can_plan=can_plan(), can_review=frappe.session.user == 'Administrator' or bool(set(CLINICAL_ROLES).intersection(business_functions())),
                  source_read_allowed=source_fields_allowed(), companies=companies, timezone=get_system_timezone(), server_time=str(now_datetime()), assignees=[], templates=[], source=None)
    if not inpatient_record:
        return result
    access(); source = episode(inpatient_record); result['source'] = source
    result['templates'] = frappe.get_list(TEMPLATE, filters={'company': source['company'], 'status': 'Published'}, fields=['name', 'title', 'followup_type', 'version'], limit_page_length=201)
    if len(result['templates']) > 200:
        frappe.throw('机构随访模板过多，请先整理停用版本。')
    if can_plan():
        users = frappe.get_all('User', filters={'enabled': 1, 'user_type': 'System User'}, fields=['name', 'full_name'], limit_page_length=2001)
        if len(users) > 2000:
            frappe.throw('账号范围过大，请通过指定人员接口校验执行人，避免截断候选人员。')
        for user in users:
            matching = set(ROLES).intersection(business_functions(user.name))
            for role in sorted(matching):
                if not source_fields_allowed(user.name) or not all(_visible_link(dt, name, user.name) for dt, name in
                    (('Patient', source['patient']), ('Company', source['company']), ('Inpatient Record', source['inpatient_record']))):
                    continue
                if source['department'] and not _visible_link('Medical Department', source['department'], user.name):
                    continue
                result['assignees'].append(dict(name=user.name, full_name=user.full_name, role=role))
    return result


@business_whitelist()
def get_board(search='', patient='', company='', status='', followup_type='', page=1):
    access(); page = rule(number, page, '页码', 1, 10000)
    filters = {}
    for field, value, target in (('patient', patient, 'Patient'), ('company', company, 'Company')):
        if value:
            if not _visible_link(target, value):
                deny()
            filters[field] = value
    if status:
        if status not in ('Draft', 'Active', 'Closed', 'Terminated'):
            frappe.throw('随访状态无效。')
        filters['status'] = status
    if followup_type:
        filters['followup_type'] = rule(text, followup_type, '随访类型', 100)
    t = frappe.qb.DocType(PLAN)
    def query(fields, start=0, length=0):
        q = frappe.get_list(PLAN, fields=fields, filters=filters, order_by='modified desc,name', start=start, limit_page_length=length, run=False)
        if search:
            pattern = literal(search)
            q = q.where(t.patient.isin(visible_patient_query(search)) | t.inpatient_record.like(pattern) | t.title.like(pattern))
        return q.run(as_dict=True)
    rows = query(list(PLAN_FIELDS), (page - 1) * PAGE_SIZE, PAGE_SIZE)
    for row in rows:
        tasks = frappe.get_list(TASK, filters={'followup_plan': row.name, 'status': ['in', ['Pending', 'Completed', 'Not Completed', 'Cancelled']]}, fields=['status', 'due_on'], limit_page_length=201)
        if len(tasks) > 200:
            frappe.throw('随访节点超过当前显示范围，请核对原计划。')
        row['progress'] = progress(tasks)
    count = query([{'COUNT': 'name', 'as': 'total'}])
    return dict(plans=rows, total=int(count[0].total), page=page, page_size=PAGE_SIZE, counts_basis='仅统计当前用户可见的现行任务及保留的成功联系；无人接听不计完成。')


@business_whitelist()
def get_templates(company='', page=1):
    catalog_access(); page = rule(number, page, '页码', 1, 10000)
    filters = {'company': company} if company else {}
    rows = frappe.get_list(TEMPLATE, filters=filters, fields=['name', 'title', 'company', 'followup_type', 'status', 'version', 'modified'], start=(page - 1) * PAGE_SIZE, limit_page_length=PAGE_SIZE, order_by='modified desc,name')
    count = frappe.get_list(TEMPLATE, filters=filters, fields=[{'COUNT': 'name', 'as': 'total'}], order_by=None)
    return dict(templates=rows, total=int(count[0].total), page=page, page_size=PAGE_SIZE)


@business_whitelist()
def get_history(name, kind='events', page=1):
    doc = read(PLAN, name); page = rule(number, page, '页码', 1, 10000)
    if kind == 'events':
        doctype, fields = EVENT, ['name', 'action', 'actor', 'event_time', 'reason', 'followup_task', 'record', 'before_snapshot', 'after_snapshot']
    elif kind == 'revisions':
        doctype, fields = REVISION, ['name', 'revision', 'policy_json', 'policy_digest', 'changed_by', 'changed_at', 'reason']
    elif kind == 'records':
        doctype, fields = RECORD, ['name', 'followup_task', 'status', 'performed_at', 'outcome', 'recorded_by', 'submitted_at', 'discard_reason']
    elif kind == 'tasks':
        doctype, fields = TASK, list(TASK_FIELDS)
    else:
        frappe.throw('随访历史类型无效。')
    filters = {'followup_plan': doc.name}
    rows = frappe.get_list(doctype, filters=filters, fields=fields, start=(page - 1) * PAGE_SIZE, limit_page_length=PAGE_SIZE, order_by='creation desc,name')
    count = frappe.get_list(doctype, filters=filters, fields=[{'COUNT': 'name', 'as': 'total'}], order_by=None)
    return dict(kind=kind, rows=rows, total=int(count[0].total), page=page, page_size=PAGE_SIZE)


@business_whitelist()
def preview_rules(rules, starts_on):
    catalog_access()
    value = rule(normalize, rules)
    return dict(nodes=rule(expand, value, starts_on), rules_digest=digest(value))

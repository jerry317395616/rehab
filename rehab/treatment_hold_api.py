"""Scoped, auditable treatment holds; a hold does not change the signed order."""
import frappe
from frappe.utils import getdate, now_datetime, nowdate, sanitize_html

from rehab import patient_center_api as pc
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.patient_episode_rules import context, identifier
from rehab.permissions import is_manager
from rehab.protocol_api import actor_lock, checked, request_key, version
from rehab.screening_api import atomic
from rehab.screening_rules import text
from rehab.scheduling_writes import controlled_write
from rehab.treatment_hold_rules import HOLD, applies, hold_operation, order_encounter

PUBLIC = ('name', 'patient', 'company', 'encounter_key', 'rehab_order', 'treatment_task', 'therapist',
          'status', 'reason', 'clinical_reference', 'review_due', 'paused_by', 'paused_at',
          'resumed_by', 'resumed_at', 'resume_note', 'modified')


def clinical_manager():
    return is_manager() or bool({'Rehab Physician', 'Rehab Clinical Reviewer'}.intersection(frappe.get_roles()))


def _deny():
    frappe.throw('当前账号无权处理此治疗暂停记录。', frappe.PermissionError)


def _visit(patient, key):
    pc.access()
    person = pc.patient_doc(patient)
    key = checked(identifier, key, '就诊关联')
    checked(context, key)
    _, visit = pc.encounter_context(person, key)
    if not visit or not _visible_link('Company', visit['company']):
        _deny()
    return person, visit


def _order(name, person, visit):
    from rehab.scheduling_api import _order as read_order
    doc = read_order(name)
    if doc.patient != person.name or doc.company != visit['company'] or order_encounter(doc) != visit['key']:
        frappe.throw('医嘱须明确属于当前患者和本次就诊。')
    return doc


def _task(name, order):
    from rehab.scheduling_api import _read
    doc = _read(name)
    if doc.rehab_order != order.name or doc.patient != order.patient or doc.company != order.company:
        frappe.throw('治疗任务和所选医嘱不一致。')
    return doc


def _can_show(doc):
    if is_manager() or doc.paused_by == frappe.session.user:
        return True
    if clinical_manager() and not doc.rehab_order:
        ref = checked(context, doc.encounter_key)
        return _visible_link(ref['kind'], ref['name'])
    if clinical_manager() and doc.rehab_order:
        order = frappe.get_doc('Rehab Order', doc.rehab_order)
        return bool(order.has_permission('read'))
    if doc.treatment_task:
        from rehab.scheduling_api import task_permission
        task = frappe.get_doc('Rehab Treatment Task', doc.treatment_task)
        return task_permission(task, 'read')
    return False


def _public(doc):
    return {key: doc.get(key) for key in PUBLIC}


def _save(doc, action):
    with hold_operation(action):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc


def active_for(order, therapist=None, task=None, lock=False):
    """Policy query ignores row visibility but never discloses hidden records."""
    if lock:
        frappe.db.sql('select name from tabPatient where name=%s for update', (order.patient,))
    rows = frappe.db.sql(
        'select name,patient,company,encounter_key,rehab_order,treatment_task,therapist,status,paused_at '
        'from `tabRehab Treatment Hold` where patient=%s and company=%s and status=%s'
        + (' for update' if lock else ''), (order.patient, order.company, 'Active'), as_dict=True)
    return [row for row in rows if applies(row, order, therapist, task)]


def assert_allowed(order, therapist=None, task=None, lock=True):
    if active_for(order, therapist, task, lock):
        frappe.throw('该治疗范围存在未解除的暂停，请核对暂停原因及恢复依据。')


@frappe.whitelist(methods=['POST'])
def list_holds(patient, encounter_key):
    person, visit = _visit(patient, encounter_key)
    names = frappe.get_all(HOLD, filters={'patient': person.name, 'company': visit['company'],
        'encounter_key': visit['key']}, pluck='name', order_by='paused_at desc,name desc', limit_page_length=1001)
    if len(names) > 1000:
        frappe.throw('暂停记录过多，请联系管理员核对。')
    rows = []
    for name in names:
        doc = frappe.get_doc(HOLD, name)
        if _can_show(doc):
            rows.append(_public(doc))
    return dict(rows=rows, can_manage=clinical_manager(), can_pause_task='Rehab Therapist' in frappe.get_roles())


@frappe.whitelist(methods=['POST'])
def candidates(patient, encounter_key):
    person, visit = _visit(patient, encounter_key)
    required = {'patient', 'company', 'care_setting', 'inpatient_record', 'patient_encounter', 'therapy_type', 'status'}
    if not pc.allowed('Rehab Order', required):
        return dict(orders=[], tasks=[], can_manage=clinical_manager())
    rows = pc.visible_rows('Rehab Order', {'patient': person.name, 'company': visit['company']},
        fields=['patient', 'company', 'care_setting', 'inpatient_record', 'patient_encounter', 'therapy_type', 'status'])
    orders = [dict(name=r.name, therapy_type=r.therapy_type, status=r.status) for r in rows
              if order_encounter(r) == visit['key'] and r.status not in ('Rejected', 'Cancelled')]
    tasks = []
    if orders and pc.allowed('Rehab Treatment Task', {'rehab_order', 'patient', 'company', 'therapy_type', 'assigned_to', 'status', 'starts_at'}):
        rows = pc.visible_rows('Rehab Treatment Task', {'rehab_order': ['in', [r['name'] for r in orders]],
            'status': ['in', ['Scheduled', 'Accepted']]}, fields=['rehab_order', 'patient', 'company', 'therapy_type', 'assigned_to', 'status', 'starts_at'])
        tasks = [dict(name=r.name, rehab_order=r.rehab_order, therapy_type=r.therapy_type,
                      assigned_to=r.assigned_to, status=r.status, starts_at=str(r.starts_at))
                 for r in rows if r.patient == person.name and r.company == visit['company'] and
                 (clinical_manager() or r.assigned_to == frappe.session.user)]
    return dict(orders=orders, tasks=tasks, can_manage=clinical_manager())


@frappe.whitelist(methods=['POST'])
@controlled_write
@atomic
def create_hold(patient, encounter_key, reason, request_id, rehab_order=None, treatment_task=None,
                therapist=None, clinical_reference='', review_due=None):
    person, visit = _visit(patient, encounter_key)
    actor_lock()
    frappe.db.sql('select name from tabPatient where name=%s for update', (person.name,))
    person, visit = _visit(patient, encounter_key)
    reason = sanitize_html(checked(text, reason, '暂停原因', 2000))
    clinical_reference = sanitize_html(checked(text, clinical_reference or '', '临床依据', 2000, True))
    if review_due and getdate(review_due) < getdate(nowdate()):
        frappe.throw('预计复核日期不能早于今天。')
    order = _order(rehab_order, person, visit) if rehab_order else None
    if not order:
        reference = checked(context, visit['key'])
        if not clinical_manager() or not _visible_link(reference['kind'], reference['name']):
            _deny()
    if treatment_task and not order:
        frappe.throw('单次任务暂停须选择对应医嘱。')
    task = _task(treatment_task, order) if treatment_task else None
    if task and task.status not in ('Scheduled', 'Accepted'):
        frappe.throw('只能暂停未关闭的治疗任务。')
    if therapist:
        therapist = checked(identifier, therapist, '治疗师')
        if 'Rehab Therapist' not in frappe.get_roles(therapist):
            frappe.throw('限定人员须具有康复治疗师角色。')
    if task and therapist and task.assigned_to != therapist:
        frappe.throw('限定治疗师须与所选任务当前执行人一致。')
    if not clinical_manager():
        if not task or task.assigned_to != frappe.session.user or 'Rehab Therapist' not in frappe.get_roles():
            _deny()
        therapist = frappe.session.user
    key = request_key('treatment_hold_create', request_id)
    payload = digest([person.name, visit['company'], visit['key'], rehab_order or None, treatment_task or None,
                      therapist or None, reason, clinical_reference, str(review_due or '')])
    existing = frappe.db.get_value(HOLD, {'request_key': key}, ['name', 'request_digest'], as_dict=True)
    if existing:
        if existing.request_digest != payload:
            frappe.throw('请求编号已用于不同暂停内容，请刷新后重试。')
        doc = frappe.get_doc(HOLD, existing.name)
        if not _can_show(doc): _deny()
        return dict(hold=_public(doc), reused=True)
    doc = _save(frappe.get_doc(dict(doctype=HOLD, patient=person.name, company=visit['company'],
        encounter_key=visit['key'], rehab_order=rehab_order or None, treatment_task=treatment_task or None,
        therapist=therapist or None, status='Active', reason=reason, clinical_reference=clinical_reference,
        review_due=review_due or None, paused_by=frappe.session.user, paused_at=now_datetime(),
        request_key=key, request_digest=payload)), 'create')
    return dict(hold=_public(doc), reused=False)


@frappe.whitelist(methods=['POST'])
@controlled_write
@atomic
def resume_hold(name, expected_modified, note):
    pc.access()
    name = checked(identifier, name, '暂停记录')
    doc = frappe.get_doc(HOLD, name)
    person, visit = _visit(doc.patient, doc.encounter_key)
    actor_lock()
    frappe.db.sql('select name from tabPatient where name=%s for update', (person.name,))
    doc = frappe.get_doc(HOLD, name, for_update=True)
    if doc.company != visit['company'] or not _can_show(doc): _deny()
    if not doc.rehab_order:
        reference = checked(context, visit['key'])
        if not _visible_link(reference['kind'], reference['name']): _deny()
    if not clinical_manager():
        if not doc.treatment_task or doc.paused_by != frappe.session.user or doc.therapist != frappe.session.user:
            _deny()
    if doc.rehab_order: _order(doc.rehab_order, person, visit)
    if doc.treatment_task: _task(doc.treatment_task, _order(doc.rehab_order, person, visit))
    checked(version, doc, expected_modified)
    if doc.status != 'Active': frappe.throw('该暂停记录已解除。')
    note = sanitize_html(checked(text, note, '恢复依据', 2000))
    doc.update(dict(status='Resumed', resumed_by=frappe.session.user, resumed_at=now_datetime(), resume_note=note))
    _save(doc, 'resume')
    return dict(hold=_public(doc), message='已解除此条暂停；其他暂停和原有医嘱、签章及排程校验仍然生效。')

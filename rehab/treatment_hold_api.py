"""Scoped, auditable treatment holds; a hold does not change the signed order."""
from rehab.function_access import business_whitelist, business_functions
import frappe
from datetime import timedelta
from frappe.utils import get_datetime, getdate, now_datetime, nowdate, sanitize_html

from rehab import patient_center_api as pc
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.patient_episode_rules import context, identifier
from rehab.permissions import is_manager
from rehab.protocol_api import actor_lock, checked, request_key, version
from rehab.screening_api import atomic
from rehab.screening_rules import text
from rehab.scheduling_writes import controlled_write
from rehab.treatment_hold_rules import HOLD, applies, hold_operation, order_encounter, requires_replan, overlaps_hold, covers_time

PUBLIC = ('name', 'patient', 'company', 'encounter_key', 'rehab_order', 'treatment_task', 'therapist',
          'status', 'reason', 'clinical_reference', 'review_due', 'paused_by', 'paused_at',
          'resumed_by', 'resumed_at', 'resume_note', 'modified', 'therapy_type', 'scope_starts_at', 'scope_ends_at','scope_dimension','reason_category')


def clinical_manager():
    return is_manager() or bool({'Rehab Physician', 'Rehab Clinical Reviewer'}.intersection(business_functions()))


def can_stop():
    return is_manager() or 'Rehab Physician' in business_functions()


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
    if 'Rehab Therapist' in business_functions():
        from rehab.scheduling_api import _read
        filters = {'patient': doc.patient, 'company': doc.company, 'assigned_to': frappe.session.user,
                   'status': ['in', ['Scheduled', 'Accepted']]}
        if doc.rehab_order: filters['rehab_order'] = doc.rehab_order
        names = frappe.get_list('Rehab Treatment Task', filters=filters, pluck='name', limit_page_length=1001)
        if len(names)>1000: frappe.throw('治疗任务过多，请联系管理员核对。')
        for name in names:
            task = _read(name)
            order = frappe.get_doc('Rehab Order', task.rehab_order)
            if order.has_permission('read') and applies(doc, order, task.assigned_to, task.name):
                return True
    return False


def _public(doc):
    value = {key: doc.get(key) for key in PUBLIC}
    if not clinical_manager() and doc.paused_by != frappe.session.user and not doc.treatment_task:
        value['reason'] = '请联系负责医生核对暂停原因。'
        value['clinical_reference'] = None
        value['resume_note'] = None
    return value


def _save(doc, action):
    with hold_operation(action):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc


def active_for(order, therapist=None, task=None, lock=False, rows=None, starts_at=None, ends_at=None):
    """Policy query ignores row visibility but never discloses hidden records."""
    if lock and rows is not None:raise ValueError('locked checks require a current database read')
    if lock:
        frappe.db.sql('select name from tabPatient where name=%s for update', (order.patient,))
    if rows is None:
        rows = frappe.db.sql(
            'select name,patient,company,encounter_key,rehab_order,treatment_task,therapist,status,paused_at,therapy_type,scope_starts_at,scope_ends_at '
            "from `tabRehab Treatment Hold` where patient=%s and company=%s and status in ('Active','Stopped')"
            + (' for update' if lock else ''), (order.patient, order.company), as_dict=True)
    supplied_interval=bool(starts_at)
    if not starts_at and task and not str(task).startswith('__'):
        interval=frappe.db.get_value('Rehab Treatment Task',task,['starts_at','ends_at'],as_dict=True)
        if interval:starts_at,ends_at=interval.starts_at,interval.ends_at
    return [row for row in rows if applies(row, order, therapist, task) and
        (covers_time(row, starts_at or now_datetime(), ends_at) or not supplied_interval and covers_time(row,now_datetime()))]


def assert_allowed(order, therapist=None, task=None, lock=True, starts_at=None, ends_at=None):
    if active_for(order, therapist, task, lock, starts_at=starts_at, ends_at=ends_at):
        frappe.throw('该治疗范围已暂停或已停止执行，请核对相关记录。')


def order_stopped(order, lock=False, include_scheduled=False):
    if not order_encounter(order):return False
    rows=frappe.db.sql("select name from `tabRehab Treatment Hold` where patient=%s and company=%s and encounter_key=%s "
        "and rehab_order=%s and status='Stopped' "+('' if include_scheduled else 'and (scope_starts_at is null or scope_starts_at<=%s) ')+"limit 1"+(' for update' if lock else ''),
        (order.patient,order.company,order_encounter(order),order.name)+(() if include_scheduled else (now_datetime(),)))
    return bool(rows)


def assert_charge(order, row, *, lock=True):
    """Permit charging documented treatment before a hold; never prebill under it."""
    task_name = None
    therapist = None
    session = None
    if row.get('reference_dt') == 'Therapy Session' and row.get('reference_dn'):
        session = frappe.get_doc('Therapy Session', row.get('reference_dn'), for_update=lock)
        task_name = session.get('rehab_treatment_task')
        if session.get('practitioner'):
            therapist = frappe.db.get_value('Healthcare Practitioner', session.get('practitioner'), 'user_id')
    holds = active_for(order, therapist, task_name, lock=lock)
    if not holds:return
    if not session or session.get('docstatus') != 1 or not session.get('start_date') or not session.get('start_time') or not session.get('duration'):
        frappe.throw('暂停或停止期间收费须关联暂停前已完成的治疗记录。')
    try:
        duration = float(session.get('duration'))
        if duration <= 0: raise ValueError('invalid duration')
        end = get_datetime(str(session.get('start_date'))+' '+str(session.get('start_time'))) + timedelta(minutes=duration)
    except (ValueError, TypeError, OverflowError):
        frappe.throw('治疗记录的实际时间无效，请先核对。')
    start=get_datetime(str(session.get('start_date'))+' '+str(session.get('start_time')))
    if any(overlaps_hold(dict(hold),order,therapist,task_name,start,end) for hold in holds):
        frappe.throw('暂停或停止后的治疗不能作为暂停前已完成项目收费。')


def replan_required(order, task, lock=False, rows=None):
    if lock and rows is not None:raise ValueError('locked checks require a current database read')
    if task.status not in ('Scheduled', 'Accepted'):
        return False
    if lock:
        frappe.db.sql('select name from tabPatient where name=%s for update', (order.patient,))
    if rows is None:
        rows = frappe.db.sql(
            'select patient,company,encounter_key,rehab_order,treatment_task,therapist,status,paused_at,resumed_at,therapy_type,scope_starts_at,scope_ends_at '
            'from `tabRehab Treatment Hold` where patient=%s and company=%s and status=%s '
            'and paused_at<%s and resumed_at>=%s' + (' for update' if lock else ''),
            (order.patient, order.company, 'Resumed', task.ends_at, task.ends_at), as_dict=True)
    return any(requires_replan(row, order, task.assigned_to, task.name, task.ends_at) for row in rows)


def assert_replanned(order, task):
    if replan_required(order, task, lock=True):
        frappe.throw('暂停跨越原定治疗时间，请先改期或按实际情况处理该任务。')


def assert_interval(order, therapist, task, starts_at, ends_at):
    """Do not allow backdated execution to cross a past pause after resume."""
    frappe.db.sql('select name from tabPatient where name=%s for update', (order.patient,))
    rows=frappe.db.sql('select patient,company,encounter_key,rehab_order,treatment_task,therapist,status,paused_at,resumed_at,therapy_type,scope_starts_at,scope_ends_at '
        'from `tabRehab Treatment Hold` where patient=%s and company=%s and status in (%s,%s,%s) for update',
        (order.patient,order.company,'Active','Resumed','Stopped'),as_dict=True)
    relevant=[row for row in rows if applies({**row,'status':'Active'},order,therapist,task)]
    if not relevant:return
    if not starts_at or not ends_at:frappe.throw('存在暂停历史，请先填写实际治疗起止时间以便核对。')
    start,end=get_datetime(starts_at),get_datetime(ends_at)
    if end<=start:frappe.throw('实际治疗结束时间须晚于开始时间。')
    if any(overlaps_hold(row,order,therapist,task,start,end) for row in relevant):
        frappe.throw('实际治疗时间与暂停或停止执行期间重叠，请核对并按中断治疗流程记录。')


@business_whitelist(methods=['POST'])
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
    return dict(rows=rows, can_manage=clinical_manager(), can_stop=can_stop(), can_pause_task='Rehab Therapist' in business_functions())


@business_whitelist(methods=['POST'])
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
    if orders and pc.allowed('Rehab Treatment Task', {'rehab_order', 'patient', 'company', 'therapy_type', 'assigned_to', 'status', 'starts_at', 'ends_at'}):
        rows = pc.visible_rows('Rehab Treatment Task', {'rehab_order': ['in', [r['name'] for r in orders]],
            'status': ['in', ['Scheduled', 'Accepted']]}, fields=['rehab_order', 'patient', 'company', 'therapy_type', 'assigned_to', 'status', 'starts_at', 'ends_at', 'modified'])
        tasks = [dict(name=r.name, rehab_order=r.rehab_order, therapy_type=r.therapy_type,
                      assigned_to=r.assigned_to, status=r.status, starts_at=str(r.starts_at), ends_at=str(r.ends_at), modified=str(r.modified))
                 for r in rows if r.patient == person.name and r.company == visit['company'] and
                 (clinical_manager() or r.assigned_to == frappe.session.user)]
    return dict(orders=orders, tasks=tasks, can_manage=clinical_manager(), can_stop=can_stop())


@business_whitelist(methods=['POST'])
@controlled_write
@atomic
def create_hold(patient, encounter_key, reason, request_id, rehab_order=None, treatment_task=None,
                therapist=None, clinical_reference='', review_due=None, stop=0,
                therapy_type=None, scope_starts_at=None, scope_ends_at=None,scope_dimension=None,reason_category=None,stop_effective_at=None):
    person, visit = _visit(patient, encounter_key)
    actor_lock()
    frappe.db.sql('select name from tabPatient where name=%s for update', (person.name,))
    person, visit = _visit(patient, encounter_key)
    reason = sanitize_html(checked(text, reason, '暂停原因', 2000))
    clinical_reference = sanitize_html(checked(text, clinical_reference or '', '临床依据', 2000, True))
    if review_due and getdate(review_due) < getdate(nowdate()):
        frappe.throw('预计复核日期不能早于今天。')
    order = _order(rehab_order, person, visit) if rehab_order else None
    if stop not in (0,1,'0','1'):frappe.throw('治疗结束选项无效。')
    stop = stop in (1,'1')
    if stop and (not can_stop() or not order or treatment_task or therapist):
        _deny()
    if stop and order.status not in ('Pending Review','Awaiting Signature','Authorized'):
        frappe.throw('只能结束已提交且尚未关闭的康复医嘱治疗。')
    if not order:
        reference = checked(context, visit['key'])
        if not clinical_manager() or not _visible_link(reference['kind'], reference['name']):
            _deny()
    if treatment_task and not order:
        frappe.throw('单次任务暂停须选择对应医嘱。')
    task = _task(treatment_task, order) if treatment_task else None
    scope={}
    if stop_effective_at:
        from frappe.utils import get_datetime
        if not stop or therapy_type or scope_starts_at or scope_ends_at or scope_dimension or reason_category:frappe.throw('停止生效时间只适用于明确的一张医嘱。')
        effective=get_datetime(stop_effective_at)
        if effective<now_datetime().replace(second=0,microsecond=0):frappe.throw('停止生效时间不得早于当前医院分钟。')
        scope=dict(scope_starts_at=effective)
    if therapy_type or scope_starts_at or scope_ends_at:
        if stop:frappe.throw('停止医嘱不能限定为临时时段或单个项目。')
        if therapy_type:
            therapy_type=checked(identifier,therapy_type,'治疗项目')
            if not _visible_link('Therapy Type',therapy_type):_deny()
            if order and order.therapy_type!=therapy_type:frappe.throw('所选项目与医嘱不一致。')
        if not scope_starts_at or not scope_ends_at:frappe.throw('限定时段须完整填写开始与结束时间。')
        from rehab.patient_v7_policy import period
        start,end=checked(period,scope_starts_at,scope_ends_at)
        if end<=start or start<now_datetime().replace(second=0,microsecond=0):frappe.throw('暂停开始时间不得早于当前分钟，结束时间须晚于开始时间。')
        scope=dict(therapy_type=therapy_type,scope_starts_at=start,scope_ends_at=end)
    if scope_dimension or reason_category:
        from rehab.patient_v7_policy import pause_scope
        checked(pause_scope,dict(scope_dimension=scope_dimension,reason_category=reason_category,therapy_type=therapy_type,rehab_order=rehab_order,treatment_task=treatment_task,therapist=therapist,scope_starts_at=scope_starts_at,scope_ends_at=scope_ends_at))
        scope.update(scope_dimension=scope_dimension,reason_category=reason_category)
    if task and task.status not in ('Scheduled', 'Accepted'):
        frappe.throw('只能暂停未关闭的治疗任务。')
    if therapist:
        therapist = checked(identifier, therapist, '治疗师')
        if 'Rehab Therapist' not in business_functions(therapist):
            frappe.throw('限定人员须具有康复治疗师角色。')
    if task and therapist and task.assigned_to != therapist:
        frappe.throw('限定治疗师须与所选任务当前执行人一致。')
    if not clinical_manager():
        if not task or task.assigned_to != frappe.session.user or 'Rehab Therapist' not in business_functions():
            _deny()
        therapist = frappe.session.user
    key = request_key('treatment_hold_create', request_id)
    payload = digest([person.name, visit['company'], visit['key'], rehab_order or None, treatment_task or None,
                      therapist or None, reason, clinical_reference, str(review_due or ''),stop])
    if scope:payload=digest([payload,{k:str(v) if v is not None else None for k,v in scope.items()}])
    existing = frappe.db.get_value(HOLD, {'request_key': key}, ['name', 'request_digest'], as_dict=True)
    if existing:
        if existing.request_digest != payload:
            frappe.throw('请求编号已用于不同暂停内容，请刷新后重试。')
        doc = frappe.get_doc(HOLD, existing.name)
        if not _can_show(doc): _deny()
        return dict(hold=_public(doc), reused=True)
    if stop and order_stopped(order,lock=True,include_scheduled=True):
        frappe.throw('该医嘱已有停止执行登记。')
    doc = _save(frappe.get_doc(dict(doctype=HOLD, patient=person.name, company=visit['company'],
        encounter_key=visit['key'], rehab_order=rehab_order or None, treatment_task=treatment_task or None,
        therapist=therapist or None, status='Stopped' if stop else 'Active', reason=reason, clinical_reference=clinical_reference,
        review_due=review_due or None, paused_by=frappe.session.user, paused_at=now_datetime(),
        request_key=key, request_digest=payload,**scope)), 'stop' if stop else 'create')
    return dict(hold=_public(doc), reused=False)


@business_whitelist(methods=['POST'])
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
    # The reason is free text and may represent a clinical contraindication;
    # only a clinical reviewer/physician or manager may authorize resumption.
    if not clinical_manager():
        _deny()
    if doc.rehab_order: _order(doc.rehab_order, person, visit)
    if doc.treatment_task: _task(doc.treatment_task, _order(doc.rehab_order, person, visit))
    checked(version, doc, expected_modified)
    if doc.status != 'Active': frappe.throw('该暂停记录已解除。')
    note = sanitize_html(checked(text, note, '恢复依据', 2000))
    doc.update(dict(status='Resumed', resumed_by=frappe.session.user, resumed_at=now_datetime(), resume_note=note))
    _save(doc, 'resume')
    return dict(hold=_public(doc), message='已解除此条暂停；其他暂停和原有医嘱、签章及排程校验仍然生效。')

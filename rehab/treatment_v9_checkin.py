"""Administrative arrival queue. Never claims, starts, signs or charges treatment."""
from rehab.function_access import business_whitelist
import json
import secrets
from datetime import timedelta

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils import nowdate, now_datetime, get_datetime

from rehab import treatment_v9_store as S
from rehab import scheduling_api as N
from rehab import schedule_workbench_api as B
from rehab.assessment_rules import digest
from rehab.patient_portal_rules import canonical
from rehab.protocol_api import version
from rehab.screening_api import atomic
from rehab.treatment_v9_scheduling_rules import arrival_transition, arrival_time, mask_name, appointment_signature

LABELS = {'Not Arrived': '未到达', 'Waiting': '候诊中', 'Called': '已叫号', 'Present': '已到场待核验',
          'Missed': '已过号', 'Cancelled': '已取消到达', 'Stale': '原安排已变更，请重新核对'}
ACTIONS = {'checkin_arrive', 'checkin_call', 'checkin_present', 'checkin_miss', 'checkin_requeue', 'checkin_cancel', 'checkin_restore'}


def operator():
    B.access()
    if not S.can_write():
        S.deny('当前岗位仅可读取签到，不能登记到达或叫号。')


def task_context(name, lock=False, for_arrival=False):
    task = N._read(name)
    if lock:
        # Same patient lock as kiosk/native arrival, then task: duplicate channels serialize.
        frappe.db.sql('select name from tabPatient where name=%s for update', (task.patient,))
        task = frappe.get_doc(N.TASK, task.name, for_update=True)
    order = N._order(task.rehab_order, lock=lock)
    if for_arrival:
        return task, order, S.task_encounter(task, order, lock=lock)
    from rehab.treatment_hold_rules import order_encounter
    encounter = order_encounter(order)
    if not encounter:
        frappe.throw('任务缺少明确的本次就诊，请先核对原医嘱。')
    S.context(task.patient, encounter)
    return task, order, encounter


def _ready(task, order, lock=True):
    from rehab.patient_service_sources import task_source
    from rehab.patient_service_rules import visit_ready
    from rehab.discharge_status import assert_schedulable
    from rehab.treatment_hold_api import assert_allowed, assert_replanned, replan_required
    S.rule(visit_ready, task_source(task.name, task.patient, task.company), now_datetime())
    assert_schedulable(order, lock=lock)
    assert_allowed(order, task.assigned_to, task.name, lock=lock)
    if lock:
        assert_replanned(order, task)
    elif replan_required(order, task):
        frappe.throw('暂停跨越原定治疗时间，请先改期或按实际情况处理该任务。')


def _preflight_task(name):
    operator()
    task, order, _ = task_context(name, for_arrival=True)
    _ready(task, order, lock=False)
    return task


def queue_preflight(name):
    """Queue actions require a current check-in, unlike initial arrival."""
    from rehab.execution_api import by_task
    from rehab.treatment_progress import queue_actions

    task = _preflight_task(name)
    actions = queue_actions(state(task)['status'])
    if not actions:
        frappe.throw('当前候诊状态不支持本次操作，请刷新核对。')
    if by_task(task):
        frappe.throw('已有实际执行，不能再改候诊状态。')
    return dict(actions=actions)


def arrival_preflight(name):
    task = _preflight_task(name)
    doc = _ledger(task)
    if doc:
        value, bookings = json.loads(doc.content_json), _booking(task)
        if not _changed(task, value, bookings):
            frappe.throw('请先核对当前预约已有的签到记录。')
        _check_replacement(task, doc, value, bookings)
        if _native(task):
            frappe.throw('已有原生签到，请先核对签到来源。')
    elif (native := _native(task)) and not _native_fresh(task, native):
        frappe.throw('原生签到对应预约已变化，请先处理原签到。')
    return dict(allowed=True)


def _ledger(task, lock=False):
    # A non-locking snapshot taken before the patient lock can miss a concurrent arrival.
    names = frappe.db.sql(f"""select name from `tab{S.RECORD}`
        where kind='Arrival' and source_doctype=%s and source_name=%s
        order by creation desc,name desc limit 2""" + (' for update' if lock else ''),
        (N.TASK, task.name), pluck=True)
    if len(names) > 1:
        frappe.throw('同一任务存在重复队列档案，请先核对历史；不能继续发号。')
    return S.read(names[0], lock, 'Arrival') if names else None


def _native(task):
    from rehab.patient_service_rules import CHECKIN
    from rehab.patient_service_sources import projection_allowed
    fields = {'name', 'patient', 'company', 'treatment_task', 'confirmed_by', 'confirmed_at', 'status', 'source_json'}
    if not projection_allowed(CHECKIN, fields):
        S.deny('缺少原生签到所需来源字段权限。')
    rows = frappe.get_all(CHECKIN, filters={'patient': task.patient, 'company': task.company,
        'treatment_task': task.name, 'status': 'Confirmed'}, fields=sorted(fields), order_by='creation', limit_page_length=2)
    if len(rows) > 1:
        frappe.throw('同一任务有多份有效签到，请先核对。')
    return rows[0] if rows else None


def _number(task):
    # Stable across channels and retries; opaque identifier contains no patient/visit data.
    return 'K' + digest(['rehab-v9-arrival', task.name])[:8].upper()


def _native_fresh(task, original):
    try:
        value = json.loads(original.source_json)['task']
        return all(str(value.get(k) or '') == str(task.get(k) or '') for k in ('name', 'patient', 'company', 'rehab_order', 'assigned_to', 'starts_at', 'ends_at', 'room'))
    except (ValueError, TypeError, KeyError):
        return False


def _booking(task, lock=False):
    from rehab.treatment_bookings import history
    from rehab.schedule_change_rules import freeze, PLAN
    rows = history(task, lock)
    if lock and rows and json.loads(rows[-1].source_json) != freeze(task, PLAN):
        frappe.throw('当前任务与预约版本不一致，请核对历史后再办理到诊。')
    return rows


def _changed(task, value, bookings):
    if value['source_signature'] != appointment_signature(task):
        return True
    # history() verifies and orders the chain. A closing entry records the
    # outcome, not a new slot. Only look back one link, and only on a closed
    # task with identical schedule snapshots. Never search for an older match:
    # moving away and back to the same slot still invalidates that arrival.
    current = bookings[-1] if bookings else None
    if current and current.action in ('Completed', 'NotCompleted'):
        expected = 'Completed' if current.action == 'Completed' else 'Not Completed'
        if (task.status != expected or len(bookings) < 2
                or current.source_json != bookings[-2].source_json):
            return True
        current = bookings[-2]
    if current and current.action == 'Cancelled':
        return True
    if value.get('booking'):
        return not current or value['booking'] != current.name
    # Pre-version ledgers may have been moved away and back to the same slot.
    return bool(current and current.action in ('Rescheduled', 'Transferred')
                and get_datetime(current.recorded_at) > get_datetime(value['recorded_at']))


def _check_replacement(task, doc, value, bookings, lock=False):
    from rehab.execution_api import by_task
    from rehab.treatment_v9_scheduling_rules import prior_arrival
    if (doc.status not in ('Waiting', 'Called', 'Missed', 'Present')
            or task.status not in ('Scheduled', 'Accepted') or task.get('rehab_group_session')
            or value.get('native_checkin') or not prior_arrival(value, bookings) or by_task(task, lock=lock)):
        frappe.throw('无法确认原签到与改约版本的关系，或已有执行，请核对该任务。')
    return bookings[-1]


def state(task):
    doc = _ledger(task)
    native = _native(task)
    if doc:
        value = json.loads(doc.content_json)
        status = 'Stale' if _changed(task, value, _booking(task)) else doc.status
        if value.get('native_checkin') and (not native or native.name != value['native_checkin']) and doc.status != 'Cancelled':
            status = 'Stale'
        label = LABELS[status]
        if task.status in ('Completed', 'Not Completed') and status != 'Stale':
            label = f'{label}（历史记录）'
        return dict(name=doc.name, status=status, label=label, queue_number=value['queue_number'],
                    modified=str(doc.modified), actual_at=value['actual_at'], position_at=value.get('position_at'),
                    calls=value.get('calls', 0), last_called_at=value.get('last_called_at'),
                    source='native' if value.get('native_checkin') else 'manual', record=S.public(doc))
    if native:
        fresh = _native_fresh(task, native)
        return dict(name=None, status='Waiting' if fresh else 'Stale', label=LABELS['Waiting' if fresh else 'Stale'],
                    queue_number=_number(task), modified=None, actual_at=str(native.confirmed_at),
                    position_at=str(native.confirmed_at), calls=0, source='native', native_checkin=native.name)
    return dict(name=None, status='Not Arrived', label=LABELS['Not Arrived'], queue_number=None,
                modified=None, actual_at=None, calls=0, source=None)


def queue(filters, page):
    B.access()
    args={k:v for k,v in filters.items() if k in ('date','company','department','patient','area','care_setting','search','scope')}
    encounter=filters.get('encounter') or filters.get('encounter_key') or ''
    if encounter and encounter!='current':args['encounter_key']=encounter
    episode=filters.get('patient_episode') or filters.get('episode') or ''
    episode_orders=None
    if episode:
        if not filters.get('patient') or not encounter or encounter=='current':frappe.throw('按疗程查看签到须明确患者及本次就诊。')
        from rehab.patient_episode_api import selected_sources
        episode_orders=set(selected_sources(episode,filters['patient'],encounter)['sources']['orders'])
    board = B.get_board(**args)
    from rehab.treatment_workstation_api import staff_name
    rows = []
    for task in board['tasks']:
        if task.status not in N.ACTIVE or episode_orders is not None and task.rehab_order not in episode_orders:
            continue
        arrival = state(task)
        row = dict(task, arrival=arrival, queue_number=arrival['queue_number'], arrival_status=arrival['status'],
                   arrival_label=arrival['label'], assigned_to_name=staff_name(task.assigned_to))
        rows.append(row)
    counts = {key: sum(r['arrival_status'] == key for r in rows) for key in LABELS}
    wanted = filters.get('status')
    if wanted and wanted not in LABELS:
        frappe.throw('签到候诊状态无效。')
    if wanted:
        rows = [r for r in rows if r['arrival_status'] == wanted]
    rows.sort(key=lambda r: (r['arrival'].get('position_at') or str(r['starts_at']), r['name']))
    return dict(rows=rows[(page-1)*20:page*20], total=len(rows), page=page, has_more=page*20<len(rows),
                counts=counts, date=board['date'], timezone=board['timezone'], can_manage=S.can_write(),
                clinical_execution_changed=False, message='签到只登记到达，治疗前仍须由责任治疗师本人核验。')


def detail(name):
    task, order, encounter = task_context(name)
    value = B.get_context(task.name)
    value.update(arrival=state(task), encounter=encounter, can_manage=S.can_write())
    return value


def preview(action, data):
    operator()
    if action == 'checkin_display':
        return display(data.get('company'), data.get('area'))
    task, order, encounter = task_context(data.get('name') or data.get('task'), for_arrival=action == 'checkin_arrive')
    _ready(task, order)
    return dict(task=task.name, patient=task.patient, patient_name=task.patient_name, encounter=encounter,
                starts_at=str(task.starts_at), ends_at=str(task.ends_at), arrival=state(task),
                ready=True, clinical_execution_changed=False)


def _save_value(doc, value, action, note=''):
    doc.content_json = canonical(value)
    doc.content_digest = digest(value)
    return S.save(doc, action, note)


def _create(task, encounter, data, native=None, *, previous=None):
    rows = _booking(task, lock=True)
    booking = rows[-1].name if rows else None
    number = 'K' + digest(['rehab-v9-arrival', task.name, booking])[:8].upper() if previous else _number(task)
    value = dict(queue_number=number, source_signature=appointment_signature(task), booking=booking,
                 actual_at=str(native.confirmed_at) if native else str(data['actual_at']),
                 recorded_at=str(now_datetime()), position_at=str(now_datetime()), calls=0,
                 method='Patient confirmed' if native else data['method'],
                 reason='导入本人既有签到，保留原来源' if native else data['reason'],
                 processed_by=frappe.session.user, native_checkin=native.name if native else None,
                 native_refs=[dict(doctype=N.TASK, name=task.name)], events=[])
    if previous:
        # One live ledger per task. The append-only event log retains the previous
        # full snapshot; never carry its identity check, call count or position forward.
        old = json.loads(previous.content_json)
        value['events'].append(dict(action='checkin_replace', actor=frappe.session.user,
                                    at=value['recorded_at'], previous_digest=previous.content_digest,
                                    previous_queue=old['queue_number'], booking=booking))
        previous.status, previous.responsible = 'Waiting', task.assigned_to
        _save_value(previous, value, 'checkin_replace', '改约后重新核对身份并登记到诊')
        return previous
    return S.create('Arrival', '行政签到与候诊', value, task.company, task.patient, encounter,
                    source_doctype=N.TASK, source_name=task.name, responsible=task.assigned_to, status='Waiting')


def command(action, data, request):
    operator()
    name = data.get('task') or data.get('name')
    from rehab.treatment_progress import CHECKIN
    # Use the same exact task/encounter check for the responsible therapist's
    # queue transitions as for arrival. Other staff still need visit access.
    task, order, encounter = task_context(name, True, for_arrival=action == 'checkin_arrive' or action in CHECKIN)
    _ready(task, order)
    doc = _ledger(task, True)
    native = _native(task)
    if action == 'checkin_arrive':
        version(task, data.get('expected_modified'))
        replacement = None
        if doc:
            value, bookings = json.loads(doc.content_json), _booking(task, lock=True)
            if doc.status == 'Cancelled':
                frappe.throw('原签到已取消，请使用恢复到达入口并保留取消历史。')
            if not _changed(task, value, bookings):
                if state(task)['status'] == 'Stale':
                    frappe.throw('当前预约的签到凭据已失效，请核对原始记录。')
                return dict(S.public(doc), arrival=state(task), reused=True, clinical_execution_changed=False), S.refs_for(doc), {}
            replacement = _check_replacement(task, doc, value, bookings, lock=True)
            if native:
                frappe.throw('已有原生签到，请先核对签到来源。')
        if native:
            if not _native_fresh(task, native):
                frappe.throw('原生签到对应预约已变化，请先处理原签到。')
            doc = _create(task, encounter, {}, native)
        else:
            if data.get('identity_confirmed') not in (1, True, '1'):
                frappe.throw('请当面核对患者身份和本次预约。')
            person = S.V.P.patient_doc(task.patient)
            if data.get('patient_id') != task.patient or data.get('patient_name') != person.patient_name:
                frappe.throw('患者身份核对不一致，未登记到达。')
            method = data.get('method')
            if method not in ('Manual', 'Offline Reconciled', '证件与本人核对', '腕带与本人核对', '离线补登记'):
                frappe.throw('请选择实际身份核验方式。')
            reason = S.rule(S.text, data.get('reason'), '人工到达或离线补登记原因', True, 2000)
            at = S.rule(arrival_time, data.get('actual_at'), now_datetime(), task.starts_at)
            if replacement and at < get_datetime(replacement.recorded_at).replace(microsecond=0):
                frappe.throw('请重新核对到达时间，不能沿用改约前的签到时间。')
            doc = _create(task, encounter, dict(actual_at=at, method=method, reason=reason), previous=doc)
    else:
        if not doc:
            if not native or not _native_fresh(task, native):
                frappe.throw('本次预约尚未有效签到，不能叫号或重排。')
            doc = _create(task, encounter, {}, native)
        else:
            version(doc, data.get('expected_modified'))
        value = json.loads(doc.content_json)
        if _changed(task, value, _booking(task, lock=True)) or state(task)['status'] == 'Stale':
            frappe.throw('预约已变更，请先核对原签到，不可沿用旧队列。')
        from rehab.execution_api import by_task
        if by_task(task):
            frappe.throw('已有实际执行，不能再改候诊状态；请保留原签到并到治疗工作台处理。')
        reason = S.rule(S.text, data.get('reason') or '', '候诊处理原因', action in ('checkin_miss', 'checkin_requeue', 'checkin_cancel', 'checkin_restore'), 2000)
        if action == 'checkin_restore':
            if doc.status != 'Cancelled':
                frappe.throw('仅已取消到达可恢复，原排队号和历史保持。')
            doc.status = 'Waiting'
            value['position_at'] = str(now_datetime())
        else:
            doc.status = S.rule(arrival_transition, doc.status, action)
        if action == 'checkin_call':
            value['calls'] += 1
            value['last_called_at'] = str(now_datetime())
        if action == 'checkin_requeue':
            value['position_at'] = str(now_datetime())
        value['events'].append(dict(action=action, actor=frappe.session.user, at=str(now_datetime()), reason=reason))
        if len(value['events']) > 1000:
            frappe.throw('本任务候诊操作超过在线核对范围，请联系管理人员。')
        _save_value(doc, value, action, reason)
    return dict(S.public(doc), arrival=state(task), clinical_execution_changed=False, billing_created=False), S.refs_for(doc), dict(patient=task.patient, encounter=encounter)


@business_whitelist(methods=['POST'])
def display(company=None, area=None, scope=None):
    """Only masked call facts leave this endpoint, including for dedicated display users."""
    from rehab.display_api import context
    from rehab.patient_portal_api import as_user
    company, basis, areas, unmapped, day = context(company, area, scope, None)
    permitted = {r.name for r in areas}
    rows = []
    with as_user(basis):
        B.access()
        board = B.get_board(date=str(day), company=company, area=area or '')
        for task in board['tasks']:
            if not unmapped and task.get('area') not in permitted:
                continue
            arrival = state(task)
            if arrival['status'] not in ('Called', 'Waiting'):
                continue
            if arrival['status'] == 'Called' and (not arrival.get('last_called_at') or get_datetime(arrival['last_called_at']) < now_datetime()-timedelta(minutes=10)):
                continue
            rows.append(dict(queue_number=arrival['queue_number'], name=mask_name(task.patient_name),
                             location=task.get('room_label') or '请至导诊台', status=arrival['status']))
    return dict(rows=rows[:100], refresh_seconds=5, server_now=str(now_datetime()),
                message='请备好就诊凭证，留意叫号；到场后仍须接受治疗前核验。')


@business_whitelist(methods=['POST'])
def kiosk_status():
    from rehab.kiosk_api import get_status
    return dict(get_status(), idle_timeout_seconds=45, staff_access=False)


def _kiosk_pass(value, lock=False):
    """Accept only a hospital-signed pass bound to this authenticated terminal."""
    from rehab import kiosk_api as K
    from rehab.kiosk_rules import PASS, parse, token_hash
    from rehab.patient_service_api import lock as locked
    from rehab.protocol_api import checked
    value = checked(parse, value)
    station = K.station_for_user(lock)
    name = frappe.db.get_value(PASS, {'token_hash': token_hash(value), 'station': station.name}, 'name')
    if not name:
        S.deny('未找到本终端的有效到诊凭证，请联系导诊台。')
    original = frappe.get_doc(PASS, name)
    grant = locked('Rehab Patient Access', original.access) if lock else frappe.get_doc('Rehab Patient Access', original.access)
    K.live(grant, True, lock)
    token = locked(PASS, name) if lock else original
    K.validate_pass(token, False)
    if not secrets.compare_digest(K.pass_value(token), value):
        S.deny('到诊凭证校验失败，请联系导诊台。')
    source = K.current_sources(token, station, grant, lock)
    if token.status not in ('Issued', 'Redeemed') or get_datetime(token.expires_at) <= now_datetime():
        S.deny('到诊凭证已失效，请重新获取。')
    return station, token, grant, source


def _kiosk_receipt(station, token, grant):
    from rehab.patient_portal_api import as_user
    with as_user(station.created_by):
        task, order, _ = task_context(token.treatment_task)
        _ready(task, order)
        value = state(task)
        patient = S.V.P.patient_doc(task.patient)
        room = frappe.get_doc('Rehab Resource', task.room)
        room.check_permission('read')
        return dict(patient_name=mask_name(patient.patient_name), starts_at=str(task.starts_at), ends_at=str(task.ends_at),
                    location=room.resource_name, arrival={k:value.get(k) for k in ('status', 'label', 'queue_number', 'actual_at')},
                    reused=value['status'] not in ('Not Arrived', 'Cancelled', 'Stale'),
                    staff_access=False, administrative_only=True)


@business_whitelist(methods=['POST'])
@rate_limit(limit=60, seconds=60, user_based=True, ip_based=False)
def kiosk_preview(value):
    if isinstance(value, str) and value.startswith('rehab-delegated:v9:'):
        from rehab.treatment_v9_patient import kiosk_preview as delegated_preview
        return delegated_preview(value)
    from rehab.kiosk_api import preview_key
    station, token, grant, source = _kiosk_pass(value)
    result = _kiosk_receipt(station, token, grant)
    result.update(preview_digest=preview_key(token, station), ready=not result['reused'],
                  valid_for_seconds=max(0,int((get_datetime(token.expires_at)-now_datetime()).total_seconds())))
    return result


@business_whitelist(methods=['POST'])
@rate_limit(limit=60, seconds=60, user_based=True, ip_based=False)
@atomic
def kiosk_confirm(value, preview_digest, request_id, confirmed=False):
    if isinstance(value, str) and value.startswith('rehab-delegated:v9:'):
        from rehab.treatment_v9_patient import kiosk_confirm as delegated_confirm
        return delegated_confirm(value, preview_digest, request_id, confirmed)
    from rehab import kiosk_api as K
    if confirmed not in (True, 1, '1'):
        frappe.throw('请本人核对预约后确认到达。')
    station, token, grant, source = _kiosk_pass(value, True)
    if preview_digest != K.preview_key(token, station):
        S.deny('预约确认已变化，请重新扫描。')
    receipt = _kiosk_receipt(station, token, grant)
    if receipt['reused']:
        return receipt
    if receipt['arrival']['status'] in ('Cancelled', 'Stale'):
        frappe.throw('本预约需导诊人员核对，当前未登记新到达。')
    K.confirm(value, preview_digest, request_id, confirmed)
    return _kiosk_receipt(station, token, grant)


@business_whitelist(methods=['POST'])
@rate_limit(limit=10, seconds=60, user_based=True, ip_based=False)
@atomic
def kiosk_help(request_id):
    from rehab.kiosk_api import station_for_user
    from rehab.patient_portal_api import as_user
    from rehab.patient_v7_policy import request_id as normalize
    request_id = S.rule(normalize, request_id)
    # The terminal's Website User row is locked and validated by its dedicated
    # station resolver; the clinical actor_lock intentionally accepts staff only.
    station = station_for_user(True)
    actor = frappe.session.user
    with as_user(station.created_by):
        names = frappe.get_all(S.RECORD, filters={'kind':'ArrivalHelp', 'source_name':station.name,
            'title':'终端人工协助 '+digest([actor,request_id])[:16]}, pluck='name', limit_page_length=1)
        if names:
            doc = S.read(names[0], kind='ArrivalHelp')
        else:
            doc = S.create('ArrivalHelp', '终端人工协助 '+digest([actor,request_id])[:16],
                dict(station=station.name, processed_by=actor, request=request_id, location=station.location,
                     reason='自助终端请求人工协助；不含患者信息', native_refs=[]), station.company,
                source_name=station.name, responsible=station.created_by, status='Pending')
            S.V.notify_user(station.created_by, '到诊终端请求人工协助', '/rehab/04/02', S.RECORD, doc.name)
    return dict(service_number=doc.name, message='已登记人工协助，请至导诊台出示服务号。',
                staff_access=False, arrival_changed=False, billing_created=False)

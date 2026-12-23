"""Controlled treatment planning. Planning never supplies clinical authorization."""
from rehab.function_access import business_whitelist, business_functions
import json
import re
from datetime import timedelta

import frappe
from frappe.utils import get_datetime, getdate, now_datetime

from rehab.assessment_api import _check_links, _query_for, _visible_link
from rehab.assessment_rules import digest, integer, validate_note
from rehab.eligibility import assert_authorized_order
from rehab.permissions import ROLES, is_manager
from rehab.scheduling_rules import ACTIVE, CLOSED, candidates, interval, scheduling_operation, transition
from rehab.scheduling_writes import controlled_write,atomic_task_action
from rehab.team_lead_scope import planning_read
from rehab import booking_context as booking_context

TASK = "Rehab Treatment Task"
EVENT = "Rehab Treatment Event"
FIELDS = ("name", "rehab_order", "patient", "patient_name", "company", "department", "therapy_type",
    "assigned_to", "scheduled_by", "starts_at", "ends_at", "room", "equipment", "status", "modified",
    "area", "area_label", "therapy_team", "team_label", "team_member_alias", "accepted_by", "accepted_at")
DETAIL = (*FIELDS, "notes", "clinical_notes_snapshot", "risk_acknowledged_by", "risk_acknowledged_at",
    "therapy_session", "closed_by", "closed_at", "close_reason")


def _deny(message="您没有该治疗排程的操作权限。"):
    frappe.throw(message, frappe.PermissionError)


def _access():
    from rehab.therapy_resources import native_right
    if frappe.session.user == "Guest" or not (is_manager() or ROLES.intersection(business_functions()) or native_right("read")):
        _deny()


def _planner():
    from rehab.therapy_resources import native_right
    return is_manager() or "Rehab Physician" in business_functions() or native_right("create")


def _rule(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ValueError as error:
        frappe.throw(str(error))


def task_query(user=None):
    user = user or frappe.session.user
    from rehab.therapy_resources import native_right
    if user == "Guest" or not (is_manager(user) or ROLES.intersection(business_functions(user)) or native_right("read", user)):
        return "1=0"
    try:
        result = [f"`tab{TASK}`.patient in ({_query_for('Patient', user)})",
                  f"`tab{TASK}`.company in ({_query_for('Company', user)})"]
    except frappe.PermissionError:
        return "1=0"
    if not is_manager(user) and not native_right("create",user) and "Rehab Auditor" not in business_functions(user):
        actor = frappe.db.escape(user)
        from rehab.therapy_resources import installed, STAFF
        collaboration=(f" or exists(select 1 from `tab{STAFF}` sc where sc.parent=`tab{TASK}`.name and sc.parenttype='Rehab Treatment Task' and sc.therapist={actor})" if installed() else "")
        delegated = (f" or exists (select 1 from `tabRehab Nursing Task` nt where nt.treatment_task=`tab{TASK}`.name and nt.assigned_to={actor})"
                     if "Rehab Nurse" in business_functions(user) else "")
        from rehab.ward_nursing_scope import condition as ward_condition
        ward=ward_condition(f'`tab{TASK}`',user)
        if ward:delegated+=' or '+ward
        from rehab.transfer_rules import reading
        scope=reading(user)
        pending=' or `tab'+TASK+'`.name in ('+','.join(frappe.db.escape(n) for n in scope['tasks'])+')' if scope and scope['tasks'] else ''
        from rehab.team_lead_scope import condition
        team_lead=f" or {condition(f'`tab{TASK}`',user)}" if 'Rehab Therapist' in business_functions(user) else ''
        result.append(f"(`tab{TASK}`.assigned_to={actor} or `tab{TASK}`.scheduled_by={actor}{delegated}{pending}{team_lead}{collaboration})")
    return " and ".join(result)


def task_permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    user = user or frappe.session.user
    action = ptype or permission_type or "read"
    if action not in ("read", "select", "report", "print") or user == "Guest":
        return False
    from rehab.therapy_resources import native_right
    if not (is_manager(user) or ROLES.intersection(business_functions(user)) or native_right("read",user)):
        return False
    from rehab.execution_charge_scope import companies, readable
    if action in ("read", "select") and companies(user):
        return readable(doc, user)
    if not _visible_link("Patient", doc.patient, user) or not _visible_link("Company", doc.company, user):
        return False
    from rehab.transfer_rules import reading
    scope=reading(user)
    pending=bool(scope and (doc.patient,doc.company)==(scope['patient'],scope['company']) and doc.rehab_order in scope['orders'] and doc.name in scope['tasks'])
    if pending or is_manager(user) or native_right("create",user) or "Rehab Auditor" in business_functions(user) or user in (doc.assigned_to, doc.scheduled_by):
        return True
    if frappe.db.exists("Rehab Task Collaborator", {"parent":doc.name,"parenttype":TASK,"therapist":user}):
        return True
    if "Rehab Nurse" in business_functions(user) and frappe.db.exists("Rehab Nursing Task",{"treatment_task":doc.name,"assigned_to":user}):
        return True
    from rehab.ward_nursing_scope import allows as ward_allows
    if ward_allows(doc.company,doc.department,user):return True
    from rehab.team_lead_scope import allows_task
    return action in ("read", "select") and "Rehab Therapist" in business_functions(user) and allows_task(doc,user)


def event_query(user=None):
    return f"`tab{EVENT}`.treatment_task in ({_query_for(TASK, user or frappe.session.user)})"


def event_permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    if (ptype or permission_type or "read") not in ("read", "select", "report", "print"):
        return False
    return task_permission(frappe.get_doc(TASK, doc.treatment_task), "read", user=user)


def _read(name):
    _access()
    if not isinstance(name, str) or not name or len(name) > 140:
        frappe.throw("治疗任务编号无效。")
    doc = frappe.get_doc(TASK, name)
    doc.check_permission("read")
    if not task_permission(doc, "read"):
        _deny()
    return doc


def _order(name, lock=False, planning=False):
    if not isinstance(name, str) or not name or len(name) > 140:
        frappe.throw("康复医嘱编号无效。")
    doc = frappe.get_doc("Rehab Order", name, for_update=lock)
    doc.check_permission("read")
    _check_links(doc.patient, doc.company)
    if planning and doc.status not in ("Pending Review", "Awaiting Signature", "Authorized"):
        frappe.throw("只能为已提交且未关闭的康复医嘱安排治疗。")
    return doc


def _public(doc):
    doc.apply_fieldlevel_read_permissions()
    value = doc.as_dict()
    result = {key: value[key] for key in DETAIL if key in value}
    for key in ("room", "equipment"):
        result[key + "_label"] = frappe.db.get_value("Rehab Resource", doc.get(key), "resource_name") if doc.get(key) else None
    from rehab.therapy_resources import PLAN_FIELDS
    result.update({key: doc.get(key) for key in PLAN_FIELDS})
    result['rehab_collaborators']=[dict(therapist=r.therapist,joined_at=r.joined_at,left_at=r.left_at) for r in doc.get('rehab_collaborators') or []]
    result['rehab_equipments']=[dict(equipment=r.equipment) for r in doc.get('rehab_equipments') or []]
    result['current_admission']=_admission_context(doc.rehab_order)
    from rehab.inpatient_context import readable_document
    order=readable_document('Rehab Order',doc.rehab_order)
    from rehab.prescription_policy import rules
    result['prescription']=rules(order) if order else None
    return result


def _admission_context(order_name):
    from rehab.inpatient_context import readable_document,current_admission
    order=readable_document('Rehab Order',order_name)
    if not order or order.get('care_setting')!='Inpatient':return None
    return current_admission(order.patient,order.company,order.get('inpatient_record'))


def _snapshot(doc):
    from rehab.therapy_resources import PLAN_FIELDS
    result = {key: str(doc.get(key) or "") for key in (*PLAN_FIELDS,"assigned_to", "starts_at", "ends_at", "room", "equipment", "status", "therapy_session",'area','area_label','therapy_team','team_label','team_member_alias')}
    result['participation']=json.dumps([dict(therapist=r.therapist,joined_at=str(r.joined_at or ''),left_at=str(r.left_at or '')) for r in doc.get('rehab_collaborators') or []],sort_keys=True)
    return result


def _save(doc, action, before=None, reason=""):
    with scheduling_operation(action):
        if doc.is_new():
            doc.insert(ignore_permissions=True)
        else:
            doc.save(ignore_permissions=True)
        frappe.get_doc({"doctype": EVENT, "treatment_task": doc.name, "action": action,
            "actor": frappe.session.user, "event_time": now_datetime(),
            "from_status": (before or {}).get("status", ""), "to_status": doc.status,
            "reason": reason, "before_snapshot": json.dumps(before or {}, ensure_ascii=False),
            "after_snapshot": json.dumps(_snapshot(doc), ensure_ascii=False)}).insert(ignore_permissions=True)
        from rehab.treatment_bookings import record
        record(doc,action,reason)
    return _public(doc)


def _lock_people(patient, people):
    from rehab.patient_history_scope import capture,lock_patients
    lock_patients(capture(patient))
    for user in sorted(set(people)):
        frappe.db.sql("select name from tabUser where name=%s for update", (user,))


def _therapist(user, order):
    if not isinstance(user, str) or not user or len(user) > 140:
        frappe.throw("治疗师账号无效。")
    value = frappe.db.get_value("User", user, ["enabled", "user_type"], as_dict=True)
    if not value or not value.enabled or value.user_type != "System User" or "Rehab Therapist" not in business_functions(user):
        frappe.throw("执行人须为已启用且具有康复治疗师角色的系统账号。")
    from rehab.treatment_execution_role import require
    require(order, user)
    _check_links(order.patient, order.company, user)
    if not _visible_link('Medical Department',order.clinical_department,user):
        frappe.throw('指定执行人没有所选科室的读取权限。',frappe.PermissionError)
    if not _visible_link('Therapy Type',order.therapy_type,user):
        frappe.throw('指定执行人没有所选治疗项目的读取权限。',frappe.PermissionError)


def _resource(name, kind, order, lock=False):
    if not name:
        if kind == "Room":
            frappe.throw("请选择治疗场地。")
        return
    if not isinstance(name, str) or len(name) > 140:
        frappe.throw("资源编号无效。")
    doc = frappe.get_doc("Rehab Resource", name, for_update=lock)
    doc.check_permission("read")
    if not doc.enabled or doc.resource_type != kind or doc.company != order.company or doc.department != order.clinical_department:
        frappe.throw("场地或设备须启用，并属于医嘱对应的机构和科室。")
    return doc


@booking_context.slot_scope
def _slot(order, assignee, starts_at, ends_at, room, equipment=None, exclude=None, lock=True, therapy_team=None,dose_exclude=None,native_appointment=None,preview_released_hold=None,conflict_details=False,collaborators=None,equipment_list=None,booking_mode=None,*,execution_task=None):
    from rehab.schedule_conflict_details import guard, occupied
    from rehab.discharge_status import assert_schedulable
    assert_schedulable(order,lock=lock)
    from rehab.treatment_hold_api import assert_allowed
    # A new booking has its own identity; a single existing task retains its
    # identity on reschedule. Batch exclusions remain conservative.
    task_identity = exclude if isinstance(exclude, str) else ('__new_task__' if not exclude else None)
    if preview_released_hold:
        # Private read-only preview only. No whitelisted write exposes this
        # argument; real scheduling always uses the unmodified hold guard.
        from rehab import treatment_hold_api as holds
        if lock or not holds.clinical_manager():holds._deny()
        original=frappe.get_doc(holds.HOLD,preview_released_hold)
        if original.patient!=order.patient or original.company!=order.company or not holds._can_show(original):holds._deny()
        if any(h.name!=original.name for h in holds.active_for(order,assignee,task_identity,starts_at=starts_at,ends_at=ends_at)):
            frappe.throw('该任务仍受其他暂停或停止执行记录影响。')
    else:assert_allowed(order, assignee, task_identity, lock=lock, starts_at=starts_at, ends_at=ends_at)
    if execution_task is None:
        start, end = _rule(interval, starts_at, ends_at)
    else:
        # Only a locked accepted task may use the server's precise clock.
        # Booking input remains restricted to whole minutes.
        task = execution_task
        if not (lock and task.status == 'Accepted' and task.name == exclude
                and task.assigned_to == assignee == frappe.session.user
                and task.rehab_order == order.name and task.patient == order.patient
                and task.room == room and task.equipment == equipment
                and task.get('therapy_team') == therapy_team):
            _deny()
        from rehab.execution_rules import projected_finish
        from rehab.prescription_policy import rules
        _rule(interval, task.starts_at, task.ends_at)
        start, end = starts_at, ends_at
        if _rule(projected_finish, task, rules(order), start) != end:
            _deny()
    from rehab.booking_settings import assert_slot as assert_fixed_slot
    assert_fixed_slot(order, start, end)
    if not exclude:
        from rehab.assignment_api import assert_assignment
        assert_assignment(order, assignee, therapy_team, start, lock)
    if start < now_datetime().replace(second=0, microsecond=0):
        frappe.throw("不能安排过去的治疗时段。")
    if getdate(start) < getdate(order.start_date) or (order.end_date and getdate(end) > getdate(order.end_date)):
        frappe.throw("治疗时段必须在医嘱有效日期范围内。")
    _therapist(assignee, order)
    from rehab.therapy_resources import uses_staff
    staff_busy = uses_staff(order, exclude)
    resources={}
    for name,kind in sorted(((room,'Room'),(equipment,'Equipment')),key=lambda pair:pair[0] or ''):
        with guard(conflict_details,order,kind,name):
            resources[kind]=_resource(name,kind,order,lock=lock)
    if native_appointment:
        from rehab.appointment_link import choose
        choose(native_appointment,order,assignee,start,end,resources['Room'],lock)
    from rehab.planning_masters import check_area,check_team
    with guard(conflict_details,order,'Room',room):
        check_area(resources['Room'],order,lock)
        from rehab import room_policy
        room_config=room_policy.policy(room,lock)
        room_policy.check(room_config,order.therapy_type,start,end)
        if "capacity" in room_config:
            room_policy.check_seats(room,room_config,[(start,end)],lock,exclude)
    with guard(conflict_details,order,'Staff',assignee):
        check_team(therapy_team,assignee,order,start,end,lock,validate_mentor=True)
    device=resources['Equipment']
    from rehab.therapy_catalog import assert_execution
    assert_execution(order, device, start, end, exclude, lock)
    from rehab.project_equipment import assert_match
    with guard(conflict_details,order,'Equipment',equipment):
        assert_match(order.therapy_type, device, lock)
        if device and device.get('area') and device.get('area')!=resources['Room'].get('area') and not device.get('portable'):
            frappe.throw('固定设备与治疗场地须属于同一区域；移动设备须由管理者明确配置。')
        if equipment:
            from rehab.equipment_availability import assert_available
            assert_available(frappe.get_doc("Rehab Resource", equipment), start, end, lock)
    if resources['Room'].get('native_service_unit'):
        from rehab.service_unit_capacity import assert_capacity
        with guard(conflict_details,order,'Room',room):
            assert_capacity(resources['Room'].native_service_unit,order.company,[(start,end)],lock=lock,exclude_task=exclude,exclude_appointment=native_appointment)
    from rehab.admin_qualification import assert_current as assert_credential
    with guard(conflict_details,order,'Staff',assignee):
        assert_credential(assignee,order.company,order.clinical_department,order.therapy_type,start,end,lock)
    from rehab.admin_runtime import assert_schedule as assert_admin_schedule
    assert_admin_schedule(order,start,end,exclude,lock)
    from rehab.roster_absence import assert_available as assert_staff_available
    with guard(conflict_details,order,'Staff',assignee):
        if staff_busy:assert_staff_available(order.company, assignee, start, end, lock)
    shifts = frappe.db.sql("select name from `tabRehab Staff Shift` where therapist=%s and company=%s "
        "and department=%s and therapy_type=%s and enabled=1 and coalesce(credential_reference,'')!='' and coalesce(verified_by,'')!='' and starts_at<=%s and ends_at>=%s limit 1"
        + (" for update" if lock else ""), (assignee, order.company, order.clinical_department, order.therapy_type, start, end))
    with guard(conflict_details,order,'Staff',assignee):
        if staff_busy and not shifts:
            frappe.throw("执行人在该时段没有覆盖此机构、科室和治疗项目的已核验班次。")
    # Resource conflicts deliberately ignore record visibility. Return no patient/task identifiers.
    from rehab.execution_history import occupancy
    occupied(order,assignee,room,equipment,
             occupancy([order.patient],[assignee] if staff_busy else [],[equipment] if room_config.get("capacity",1)>1 else [room,equipment],start,end,lock,exclude,order.company),
             "所选时段的患者、治疗师、场地或设备已有占用，请调整排程。",conflict_details)
    # Native treatment records occupy both the patient and practitioner account.
    from rehab.native_calendar import therapy_sessions
    occupied(order,assignee,room,equipment,
             therapy_sessions([order.patient],[assignee] if staff_busy else [],start,end,lock=lock,limit=100 if conflict_details else 1),
             "患者或治疗师在所选时段已有原生治疗记录，请核对后调整。",conflict_details)
    if conflict_details:
        from rehab.native_calendar import appointments
        occupied(order,assignee,room,equipment,
                 appointments([order.patient],[assignee] if staff_busy else [],start,end,lock,100,native_appointment),
                 '患者或治疗师在该时段已有原生预约；未确定时段的排队预约按整日占用，请先协调。',True)
    else:
        from rehab.native_calendar import assert_no_appointments
        assert_no_appointments(order.patient,assignee if staff_busy else None,start,end,lock,exclude_appointment=native_appointment)
    from rehab.prescription_policy import assert_slot
    assert_slot(order,start,end,equipment,booking_context.current().get('change_names') or (exclude if dose_exclude is None else dose_exclude),lock)
    from rehab.therapy_resources import assert_slot
    assert_slot(order, assignee, start, end, room, equipment, exclude, lock, therapy_team, collaborators, equipment_list, booking_mode, native_appointment)
    return start, end


@business_whitelist()
@planning_read
def get_board(date=None, patient=None, status=None, group_by="assigned_to", page=1, company=None, department=None, area=None):
    _access()
    page = _rule(integer, page, "页码")
    if page < 1 or group_by not in ("assigned_to", "room", "equipment", "therapy_type", "therapy_team", "area"):
        frappe.throw("分页或分组参数无效。")
    filters = {}
    for key, value, doctype in (("company",company,"Company"),("department",department,"Medical Department"),("area",area,"Rehab Treatment Area")):
        if value:
            if not _visible_link(doctype,value):_deny("没有所选机构、科室或区域的读取权限。")
            filters[key]=value
    if date:
        try:
            day = getdate(date)
        except (ValueError, TypeError):
            frappe.throw("查询日期无效。")
        filters["starts_at"] = ["between", [str(day) + " 00:00:00", str(day) + " 23:59:59"]]
    if patient:
        _check_links(patient)
        filters["patient"] = patient
    if status:
        if status not in (*ACTIVE, *CLOSED):
            frappe.throw("任务状态无效。")
        filters["status"] = status
    rows = frappe.get_list(TASK, filters=filters, fields=list(FIELDS), order_by="starts_at asc, name asc",
                           limit_start=(page - 1) * 30, limit_page_length=30)
    for row in rows:
        row['current_admission']=_admission_context(row.rehab_order)
        for key in ("room", "equipment"):
            row[key + "_label"] = frappe.db.get_value("Rehab Resource", row.get(key), "resource_name") if row.get(key) else None
    counts = frappe.get_list(TASK, filters=filters, fields=[{"COUNT": "name", "as": "total"}], order_by=None)
    total = int(counts[0].total) if counts else 0
    # Group totals cover all matching visible records, rather than only the current page.
    from collections import Counter
    from rehab.planning_rules import workload
    grouped = frappe.get_list(TASK, filters=filters, fields=[group_by,"status",
        {"COUNT": "name", "as": "total"}], group_by=group_by+",status", order_by=group_by, limit_page_length=0)
    buckets={};overall=Counter()
    for row in grouped:
        buckets.setdefault(row.get(group_by),Counter())[row.status]+=int(row.total)
        overall[row.status]+=int(row.total)
    groups=[{group_by:key,"total":sum(counts.values()),**workload(counts)} for key,counts in buckets.items()]
    for group in groups:
        value = group.get(group_by)
        if group_by in ("room", "equipment") and value:
            group["label"] = frappe.db.get_value("Rehab Resource", value, "resource_name") or value
        elif group_by == "assigned_to" and value:
            group["label"] = frappe.db.get_value("User", value, "full_name") or value
        elif group_by in ("therapy_team","area") and value:
            dt,field=("Rehab Therapy Team","team_name") if group_by=="therapy_team" else ("Rehab Treatment Area","area_name")
            group["label"]=frappe.db.get_value(dt,value,field) or value
        else:
            group["label"] = value or "未指定"
    return {"tasks": rows, "groups": groups, "group_by": group_by, "total": total,
            "progress":workload(overall), "page": page, "has_more": page * 30 < total, "can_plan": _planner(), "can_manage_resources": is_manager()}


@business_whitelist()
def get_task(name):
    doc = _read(name)
    from rehab.protocol_permissions import fields_allowed

    event_fields = ["action", "actor", "event_time", "from_status", "to_status", "reason", "before_snapshot", "after_snapshot"]
    event_access = bool(frappe.has_permission(EVENT, "read") and fields_allowed(EVENT, set(event_fields)))
    events = frappe.get_list(EVENT, filters={"treatment_task": doc.name}, fields=event_fields,
                             order_by="creation asc, name asc", limit_page_length=100) if event_access else []
    linked = bool(doc.get('native_appointment'))
    own = doc.assigned_to == frappe.session.user and "Rehab Therapist" in business_functions()
    active = doc.status in ACTIVE
    pending_signature = frappe.db.get_value("Rehab Order", doc.rehab_order, "status") == "Awaiting Signature"
    return {"task": _public(doc), "pending_signature": pending_signature,
        "events": events, "can_read_events": event_access, "capabilities": {
        "can_accept": own and doc.status == "Scheduled" and not pending_signature, "can_complete": own and doc.status == "Accepted",
        "can_not_complete": own and active, "can_reschedule": active and not linked and not doc.get('rehab_group_session') and _planner(),
        "can_cancel": active and _planner(), "can_transfer": active and not linked and (own or _planner())}}


@business_whitelist()
def get_planning_options(rehab_order):
    _access()
    order = _order(rehab_order, planning=True)
    if not _planner():
        _deny()
    from rehab.staff_project_scope import allowed
    users = []
    for row in frappe.get_all("User", filters={"enabled": 1, "user_type": "System User"}, fields=["name", "full_name"], limit_page_length=5000):
        if ("Rehab Therapist" in business_functions(row.name)
                and _visible_link("Patient", order.patient, row.name) and _visible_link("Company", order.company, row.name)
                and allowed(row.name, order.company, order.therapy_type)):
            users.append(row)
    from rehab.project_equipment import allowed_categories, resource_categories
    categories = allowed_categories(order.therapy_type)
    resources = frappe.get_list("Rehab Resource", filters={"company": order.company,
        "department": order.clinical_department, "enabled": 1}, fields=["name", "resource_name", "resource_type"],
        limit_page_length=0)
    from rehab.room_policy import profiles,permitted
    configs=profiles([r.name for r in resources if r.resource_type=="Room"])
    rooms_before=sum(r.resource_type=="Room" for r in resources)
    resources=[r for r in resources if r.resource_type!="Room" or permitted(configs.get(r.name,{}),order.therapy_type)]
    room_notice="该科室场地已暂停预约或未开放此项目，请核对场地预约设置。" if rooms_before and not any(r.resource_type=="Room" for r in resources) else ""
    if categories:
        names = [row.name for row in resources if row.resource_type == "Equipment"]
        devices = frappe.get_all("Rehab Resource", filters={"name": ["in", names]},
                                 fields=["name", "resource_type", "asset", "equipment_category"]) if names else []
        types = resource_categories(devices)
        resources = [row for row in resources if row.resource_type != "Equipment" or types.get(row.name) in categories]
    from rehab.room_policy import device_choices
    device_rooms=device_choices(resources)
    teams=frappe.get_list("Rehab Therapy Team",filters={"company":order.company,"department":order.clinical_department,"enabled":1},fields=["name","team_name"],order_by="team_name",limit_page_length=501)
    from rehab.prescription_policy import rules
    from rehab.prescription_rules import saved_duration
    prescription=rules(order)
    if len(teams)>500:frappe.throw("治疗组过多，请先限定机构和科室权限。")
    from rehab.assignment_api import context as assignment_context
    return {"assignment": assignment_context(order), "order": {field: order.get(field) for field in ("name", "patient", "patient_name", "company", "clinical_department",
        "therapy_type", "start_date", "end_date", "sessions_planned", "clinical_notes", "status")},
        "therapists": users, "resources": resources, "room_notice":room_notice, "device_rooms":device_rooms, "teams":teams, "prescription":prescription,
        "planned_duration":saved_duration(prescription), "timezone": frappe.utils.get_system_timezone()}


def _planning_payload(rehab_order, assigned_to, starts_at, ends_at, room, equipment, notes, risk_acknowledged,native_appointment=None):
    if risk_acknowledged not in (1, True, "1"):
        frappe.throw("请先阅读并确认医嘱注意事项和排程风险。")
    start, end = _rule(interval, starts_at, ends_at)
    notes = _rule(validate_note, notes or "", "排程备注", maximum=2000)
    if native_appointment and (not isinstance(native_appointment,str) or len(native_appointment)>140):frappe.throw('原生预约编号无效。')
    value={"rehab_order": rehab_order, "assigned_to": assigned_to, "starts_at": str(start), "ends_at": str(end),
            "room": room, "equipment": equipment or None, "notes": notes}
    if native_appointment:value['native_appointment']=native_appointment
    return value


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def schedule(rehab_order, assigned_to, starts_at, ends_at, room, equipment=None, notes="", risk_acknowledged=0, request_id=None, therapy_team=None,native_appointment=None,collaborators=None,equipment_list=None,booking_mode="Advance", require_assignment=False):
    booking_mode = booking_mode or "Advance"
    _access()
    if not _planner():
        _deny()
    payload = _planning_payload(rehab_order, assigned_to, starts_at, ends_at, room, equipment, notes, risk_acknowledged,native_appointment)
    from rehab.therapy_resources import checked, set_plan
    from rehab.therapy_resource_rules import identifiers
    if collaborators is not None:payload['collaborators']=checked(identifiers,collaborators,'协作治疗师')
    if equipment_list is not None:payload['equipment_list']=checked(identifiers,equipment_list,'治疗设备')
    if booking_mode != 'Advance':payload['rehab_booking_mode']=booking_mode
    payload.update(booking_context.schedule_fields())
    if therapy_team:payload['therapy_team']=therapy_team
    if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", request_id):
        frappe.throw("请提供有效的排程请求编号。")
    order = _order(rehab_order, lock=True, planning=True)
    _lock_people(order.patient, [assigned_to, *payload.get("collaborators", [])])
    request_key = digest({"actor": frappe.session.user, "request_id": request_id})
    existing_rows = frappe.db.sql(f"select name, request_payload_digest from `tab{TASK}` where request_key=%s for update", (request_key,), as_dict=True)
    existing = existing_rows[0] if existing_rows else None
    if existing:
        if existing.request_payload_digest != digest(payload):
            frappe.throw("请求编号已用于不同内容，请重新打开排程窗口。")
        return {"task": _public(_read(existing.name)), "reused": True}
    if require_assignment:
        from rehab.booking_authorization import require
        from rehab.booking_console import assignment, duration_for_booking
        from rehab.dispatch_console import counts
        from rehab.prescription_policy import rules

        require(order, lock=True, appointment_date=get_datetime(payload["starts_at"]).date())
        duration = (get_datetime(payload["ends_at"]) - get_datetime(payload["starts_at"])).total_seconds()
        if duration != (duration_for_booking(order, rules(order)) or 0) * 60:
            frappe.throw("所选时段与医嘱的单次预约时长不一致，请刷新可约时段。")
        assignment(order, payload["starts_at"], assigned_to, therapy_team, lock=True)
        if not counts(order, lock=True)["remaining"]:
            frappe.throw("医嘱没有剩余可预约次数。")
    count = len(frappe.db.sql(f"select name from `tab{TASK}` where rehab_order=%s and status in ('Scheduled','Accepted','Completed') for update", (order.name,)))
    if count >= order.sessions_planned:
        frappe.throw("有效排程和已完成任务数量已达到医嘱计划次数。")
    _slot(order, assigned_to, payload["starts_at"], payload["ends_at"], room, equipment, therapy_team=therapy_team,native_appointment=native_appointment,collaborators=payload.get("collaborators"),equipment_list=payload.get("equipment_list"),booking_mode=booking_mode)
    from rehab.planning_masters import booking_labels
    labels=booking_labels(order,assigned_to,room,therapy_team,payload['starts_at'],payload['ends_at'])
    doc = frappe.get_doc({"doctype": TASK, **payload, "patient": order.patient,
        **labels,
        'native_appointment_unit':frappe.get_doc('Rehab Resource',room,for_update=True).native_service_unit if native_appointment else None,
        "equipment_asset": frappe.db.get_value("Rehab Resource", equipment, "asset") if equipment else None,
        "patient_name": order.patient_name, "company": order.company, "department": order.clinical_department,
        "therapy_type": order.therapy_type, "scheduled_by": frappe.session.user, "status": "Scheduled",
        "clinical_notes_snapshot": order.clinical_notes, "risk_acknowledged_by": frappe.session.user,
        "risk_acknowledged_at": now_datetime(), "request_key": request_key, "request_payload_digest": digest(payload)})
    set_plan(doc, payload.get("collaborators", []), payload.get("equipment_list", [equipment] if equipment else []), booking_mode)
    task = _save(doc, "schedule")
    from rehab.booking_wait import booked
    booked(order, doc.name)
    return {"task": task, "reused": False}


@business_whitelist()
def suggest_slots(rehab_order, assigned_to, starts_at, ends_at, duration, room, equipment=None, therapy_team=None):
    _access()
    if not _planner():
        _deny()
    order = _order(rehab_order, planning=True)
    _therapist(assigned_to, order)
    _resource(room, "Room", order)
    _resource(equipment, "Equipment", order)
    duration = _rule(integer, duration, "治疗时长")
    start, end = _rule(interval, starts_at, ends_at)
    # Do not turn an unknown native treatment interval into an empty slot list:
    # the per-candidate loop intentionally suppresses ordinary conflicts.
    from rehab.native_calendar import therapy_sessions
    if len(therapy_sessions([order.patient],[assigned_to],start,end))>20000:
        frappe.throw('原生治疗记录占用范围过大，请缩小日期范围。')
    shifts = frappe.get_all("Rehab Staff Shift", filters={"therapist": assigned_to, "company": order.company,
        "department": order.clinical_department, "therapy_type": order.therapy_type, "enabled": 1},
        fields=["starts_at", "ends_at"], limit_page_length=0)
    slots = []
    for left, right in _rule(lambda: list(candidates(start, end, duration))):
        if left < now_datetime().replace(second=0, microsecond=0) or getdate(left) < getdate(order.start_date) or (order.end_date and getdate(right) > getdate(order.end_date)):
            continue
        if not any(get_datetime(s.starts_at) <= left and get_datetime(s.ends_at) >= right for s in shifts):
            continue
        # Use the same authoritative checks; message logs are restored so rejected candidate slots are not user errors.
        messages = list(frappe.local.message_log or [])
        try:
            _slot(order, assigned_to, left, right, room, equipment, lock=False,therapy_team=therapy_team)
        except frappe.ValidationError:
            continue
        finally:
            frappe.local.message_log = messages
        slots.append({"starts_at": str(left), "ends_at": str(right)})
        if len(slots) == 8:
            break
    return {"slots": slots, "reservation_created": False, "step_minutes": 15}


def _locked_task(name, expected_modified):
    original = _read(name)
    order = _order(original.rehab_order, lock=True)
    from rehab.therapy_resources import people
    _lock_people(order.patient, people(original, occupying=False))
    doc = frappe.get_doc(TASK, name, for_update=True)
    if not expected_modified or str(get_datetime(expected_modified)) != str(get_datetime(doc.modified)):
        frappe.throw("任务已被其他人员修改，请刷新后重新操作。", frappe.TimestampMismatchError)
    return doc, order


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def change_task(name, action, expected_modified, reason="", therapy_session=None):
    if action=='cancel':
        from rehab.schedule_change_rules import mutating
        if not mutating(frappe.session.user,name,'cancel'):frappe.throw('取消预约须进入“交接与异常”的影响确认，明确后续去向和通知对象。')
    doc,before,reason=_prepare_change(name,action,expected_modified,reason,therapy_session)
    saved=_save(doc, action, before, reason)
    if action in ('complete','not_completed','cancel'):
        from rehab.course_api import release_task
        release_task(doc)
    if action in ("cancel","not_completed"):
        from rehab.nursing_api import close_with_treatment
        close_with_treatment(doc,"关联治疗任务已关闭："+reason)
    return {"task": saved, "billing_created": False}


def _prepare_change(name,action,expected_modified,reason='',therapy_session=None):
    _access()
    if action not in ("accept", "not_completed", "cancel", "complete"):
        frappe.throw("无效的治疗任务操作。")
    doc, order = _locked_task(name, expected_modified)
    if action in ('not_completed','cancel'):
        from rehab.prescription_policy import assert_unrecorded
        assert_unrecorded(doc)
    own = doc.assigned_to == frappe.session.user and "Rehab Therapist" in business_functions()
    target = _rule(transition, doc.status, action, assignee=own, manager=_planner())
    reason = _rule(validate_note, reason or "", "操作原因", required=action in ("not_completed", "cancel"), maximum=2000)
    before = _snapshot(doc)
    if action in ("accept", "complete"):
        from rehab.treatment_hold_api import assert_allowed
        assert_allowed(order, doc.assigned_to, doc.name)
        from rehab.appointment_link import validate_task
        validate_task(doc,True)
        assert_authorized_order(order.name, patient=doc.patient, therapy_type=doc.therapy_type, company=doc.company)
        from rehab.nursing_api import assert_ready
        assert_ready(doc.name,completing=action=="complete")
    from rehab.care_api import assert_task_change_allowed
    assert_task_change_allowed(doc,action)
    from rehab.therapy_resources import assert_task, assert_participation
    if action == "accept":
        assert_task(doc)
        from rehab.roster_absence import assert_available as assert_staff_available
        from rehab.therapy_resources import frozen
        if frozen(doc)["requires_therapist"]:
            assert_staff_available(doc.company, doc.assigned_to, doc.starts_at, doc.ends_at, True)
        from rehab.treatment_hold_api import assert_replanned
        assert_replanned(order, doc)
        from rehab.equipment_availability import assert_task_equipment
        assert_task_equipment(doc)
        from rehab.care_catalog import requires_tcm_record
        if requires_tcm_record(doc.company,doc.therapy_type):
            from rehab.course_api import assert_task_gate
            assert_task_gate(doc)
        _therapist(doc.assigned_to, order)
        from rehab.execution_rules import SCHEMA
        doc.execution_schema=SCHEMA
        doc.accepted_by, doc.accepted_at = frappe.session.user, now_datetime()
    elif action == "complete":
        assert_participation(doc, completing=True)
        from rehab.execution_api import require_run
        actual_run=require_run(doc,ended=True)
        from rehab.care_api import assert_clinical_completion
        assert_clinical_completion(doc)
        if not actual_run and get_datetime(doc.ends_at) > now_datetime():
            frappe.throw("计划治疗时段尚未结束，不能提前完成。")
        if not therapy_session:
            frappe.throw("请关联已提交的原生治疗记录。")
        session = frappe.get_doc("Therapy Session", therapy_session, for_update=True)
        from rehab.scheduling_writes import session_confirmed_here
        if not session_confirmed_here(doc.name, session.name):
            session.check_permission("read")
        if session.docstatus != 1 or any(session.get(key) != doc.get(key) for key in ("rehab_order", "patient", "company", "therapy_type")):
            frappe.throw("治疗记录须已提交，并与任务的医嘱、患者、机构和项目一致。")
        from rehab.state import STRUCTURED_CONTENT_SCHEMAS
        if order.get('content_schema') in STRUCTURED_CONTENT_SCHEMAS and session.get('rehab_treatment_task')!=doc.name:
            frappe.throw('结构化医嘱的治疗记录须冻结绑定当前接单任务。')
        practitioner_user = frappe.db.get_value("Healthcare Practitioner", session.practitioner, "user_id") if session.practitioner else None
        if practitioner_user != doc.assigned_to:
            frappe.throw("治疗记录的医务人员账号必须与任务执行人一致。")
        if not session.duration or session.duration <= 0:
            frappe.throw("完成任务需要有效的实际治疗时长。")
        session_start = get_datetime(str(session.start_date) + " " + str(session.start_time))
        session_end = session_start + timedelta(minutes=float(session.duration))
        if session_start < get_datetime(doc.starts_at) or session_end > get_datetime(doc.ends_at):
            from rehab.execution_history_rules import matches_checked_extension
            from rehab.prescription_policy import rules
            if not matches_checked_extension(doc, actual_run, session, rules(order), now_datetime()):
                frappe.throw("治疗记录须位于排定时段内，或与开始时核验的完整执行时段一致。")
        from rehab.equipment_availability import assert_task_equipment
        assert_task_equipment(doc, session_start, session_end)
        doc.therapy_session = session.name
    if action in ("complete", "not_completed", "cancel"):
        doc.closed_by, doc.closed_at, doc.close_reason = frappe.session.user, now_datetime(), reason
    doc.status = target
    return doc,before,reason


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def reschedule(name, expected_modified, starts_at, ends_at, room, equipment=None, reason="", risk_acknowledged=0, therapy_team=None, collaborators=None, equipment_list=None, booking_mode=None):
    _access()
    from rehab.schedule_change_rules import mutating
    if not mutating(frappe.session.user,name,'reschedule'):frappe.throw('改约须先进入“交接与异常”核对原预约、签到和通知影响。')
    if not _planner():
        _deny()
    doc, order = _locked_task(name, expected_modified)
    booking_context.individual_change(doc, 'reschedule')
    if doc.get('native_appointment'):frappe.throw('该任务关联原生预约，请先取消任务并协调原预约，不能单独改期。')
    from rehab.prescription_policy import assert_unrecorded
    assert_unrecorded(doc)
    from rehab.care_api import assert_task_change_allowed
    assert_task_change_allowed(doc,"reschedule")
    _rule(transition, doc.status, "reschedule", manager=True)
    _planning_payload(order.name, doc.assigned_to, starts_at, ends_at, room, equipment, "", risk_acknowledged)
    reason = _rule(validate_note, reason, "改期原因", required=True, maximum=2000)
    before = _snapshot(doc)
    team=doc.get('therapy_team') if therapy_team is None else (therapy_team or None)
    start, end = _slot(order, doc.assigned_to, starts_at, ends_at, room, equipment, exclude=doc.name,therapy_team=team,collaborators=collaborators,equipment_list=equipment_list,booking_mode=booking_mode)
    from rehab.therapy_resources import slot_selection,set_plan
    if doc.get("rehab_resource_snapshot"):
        rules,staff,names,mode=slot_selection(order,doc.assigned_to,equipment,doc.name,collaborators,equipment_list,booking_mode)
        set_plan(doc,staff,names,mode,rules)
    from rehab.planning_masters import booking_labels
    labels=booking_labels(order,doc.assigned_to,room,team,start,end)
    doc.update(dict(starts_at=start, ends_at=end, room=room, equipment=equipment or None,
               **labels,
               equipment_asset=frappe.db.get_value("Rehab Resource", equipment, "asset") if equipment else None,
               status="Scheduled", accepted_by=None, accepted_at=None,
               risk_acknowledged_by=frappe.session.user, risk_acknowledged_at=now_datetime()))
    saved=_save(doc,"reschedule",before,reason)
    from rehab.nursing_api import reset_after_replanning
    reset_after_replanning(doc,"治疗排程已调整，须重新核对："+reason)
    return {"task":saved}


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def transfer(name, expected_modified, assigned_to, mode="single", reason="", therapy_team=None, expected_assignment_token=None,episode=None,preview_token=None,handoff=None,request_id=None,effective_from=None,effective_to=None):
    if not all((episode,preview_token,handoff,request_id)):
        frappe.throw('转派已改为本人接收流程，请进入“交接与异常”选择明确疗程、预览范围并发送转派申请；接收前原责任人保留。')
    from rehab.transfer_api import request
    return request(name,expected_modified,assigned_to,episode,preview_token,reason,handoff,request_id,mode,therapy_team,effective_from,effective_to,expected_assignment_token)


def _prepare_transfer(name, expected_modified, assigned_to, mode="single", reason="", therapy_team=None, expected_assignment_token=None):
    booking_context.individual_change(_read(name), 'transfer')
    _access()
    original = _read(name)
    if not (_planner() or original.assigned_to == frappe.session.user):
        _deny()
    if therapy_team is not None and not _planner():_deny('治疗组调整仅允许排程人员操作。')
    if mode not in ("single", "remaining", "permanent") or (mode in ("remaining", "permanent") and not _planner()):
        _deny("医嘱后续任务整体转派仅允许排程人员操作。")
    reason = _rule(validate_note, reason, "转派原因", required=True, maximum=2000)
    order = _order(original.rehab_order, lock=True, planning=True)
    if mode == 'permanent':
        from rehab.assignment_api import history, check_token
        check_token(history(order), expected_assignment_token)
    names = [original.name]
    if mode in ("remaining", "permanent"):
        names = frappe.get_all(TASK, filters={"rehab_order": order.name, "assigned_to": original.assigned_to,
            "status": ["in", ACTIVE], "starts_at": [">=", original.starts_at]}, pluck="name", limit_page_length=0)
    if len(names) > 100:
        frappe.throw("后续任务超过 100 项，请分批转派。")
    _lock_people(order.patient, [original.assigned_to, assigned_to])
    target = frappe.get_doc(TASK, name, for_update=True)
    if not expected_modified or str(get_datetime(target.modified)) != str(get_datetime(expected_modified)):
        frappe.throw("任务已变化，请刷新后重试。", frappe.TimestampMismatchError)
    if target.status not in ACTIVE or assigned_to == target.assigned_to:
        frappe.throw("请选择不同的执行人，且只能转派未关闭任务。")
    docs = [frappe.get_doc(TASK, item, for_update=True) for item in sorted(names)]
    if any(doc.get('native_appointment') for doc in docs):frappe.throw('转派范围包含关联原生预约的任务，请先取消任务并协调原预约。')
    periods = sorted((get_datetime(doc.starts_at), get_datetime(doc.ends_at)) for doc in docs)
    if any(a[1] > b[0] for a, b in zip(periods, periods[1:])):
        frappe.throw('后续任务时段重叠，无法同时转派给同一执行人，请先调整排程。')
    # Prevalidate the entire batch before saving any task. Existing time intervals are unchanged.
    for doc in docs:
        if not task_permission(doc, "read"):
            _deny()
        from rehab.treatment_hold_api import assert_allowed
        assert_allowed(order, doc.assigned_to, doc.name)
        from rehab.care_api import assert_task_change_allowed
        from rehab.prescription_policy import assert_unrecorded
        assert_unrecorded(doc)
        assert_task_change_allowed(doc,"transfer")
        team=doc.get('therapy_team') if therapy_team is None else (therapy_team or None)
        _slot(order, assigned_to, doc.starts_at, doc.ends_at, doc.room, doc.equipment, exclude=names,therapy_team=team,dose_exclude=doc.name)
    prepared=[]
    for doc in docs:
        before = _snapshot(doc)
        from rehab.planning_masters import booking_labels
        doc.update(booking_labels(order,assigned_to,doc.room,doc.get('therapy_team') if therapy_team is None else (therapy_team or None),doc.starts_at,doc.ends_at))
        doc.update(dict(assigned_to=assigned_to, status="Scheduled", accepted_at=None, accepted_by=None))
        prepared.append((doc,before))
    return prepared,reason


@business_whitelist()
def get_transfer_options(name):
    doc = _read(name)
    if not (_planner() or doc.assigned_to == frappe.session.user) or doc.status not in ACTIVE:
        _deny()
    people = []
    for row in frappe.get_all("User", filters={"enabled": 1, "user_type": "System User"}, fields=["name", "full_name"], limit_page_length=5000):
        if (row.name != doc.assigned_to and "Rehab Therapist" in business_functions(row.name)
            and _visible_link("Patient", doc.patient, row.name) and _visible_link("Company", doc.company, row.name)):
            people.append(row)
    teams=frappe.get_list("Rehab Therapy Team",filters={"company":doc.company,"department":doc.department,"enabled":1},fields=["name","team_name"],order_by="team_name",limit_page_length=501) if _planner() else []
    if len(teams)>500:frappe.throw("治疗组过多，请先限定机构和科室权限。")
    from rehab.assignment_api import context as assignment_context
    return {"therapists": people,"teams":teams,"can_change_team":_planner(),
            "assignment": assignment_context(_order(doc.rehab_order)) if _planner() else None,
            "can_permanent": _planner()}


def protect_completed_session(doc, method=None, *args, **kwargs):
    """Prevent an archived task from referring to a cancelled or rewritten treatment."""
    if doc.is_new():
        return
    if frappe.db.exists(TASK, {"therapy_session": doc.name, "status": "Completed"}):
        frappe.throw("该治疗记录已关联已完成康复任务。当前版本尚不支持执行后冲正，请先联系康复管理员。")


@booking_context.clinical_scope
def validate_native_reservations(doc, method=None):
    """Native writes serialize with task planning and must respect existing reservations."""
    if not doc.patient:
        return  # Native required-field validation remains authoritative.
    account = frappe.db.get_value("Healthcare Practitioner", doc.practitioner, "user_id") if doc.practitioner else None
    _lock_people(doc.patient, [account] if account else [])
    start = end = earliest = None
    try:
        if doc.start_date:
            earliest=get_datetime(getdate(doc.start_date))
            if doc.start_time not in (None, ""):
                start=get_datetime(str(doc.start_date) + " " + str(doc.start_time))
                if not earliest <= start < earliest + timedelta(days=1):start=None
                if start is not None:earliest=start
        if start is not None and doc.duration is not None:
            duration=float(doc.duration)
            if duration>0:end=start+timedelta(minutes=duration)
    except (ValueError, TypeError, OverflowError):
        start=end=None
    from rehab.patient_history_scope import capture as patient_scope
    patient_members=tuple(patient_scope(doc.patient)['patients'])
    if start is None or end is None or end<=start:
        query=f"select name from `tab{TASK}` where status in ('Scheduled','Accepted','Completed') and (patient in %s or assigned_to=%s)"
        values=[patient_members,account or ""]
        if earliest is not None:query+=' and ends_at>%s';values.append(earliest)
        if frappe.db.sql(query+' limit 1 for update nowait',values):
            frappe.throw('患者或治疗师已有可能冲突的康复排程；请先填写并核对治疗记录的日期、开始时间和正时长。')
        return  # Preserve native drafts only when existing reservations cannot conflict.
    if doc.get("rehab_order"):
        from rehab.eligibility import execution_time_error
        order=frappe.get_doc("Rehab Order",doc.rehab_order)
        error=execution_time_error(order,start)
        if error:frappe.throw(error)
        if doc.docstatus==1 and end>now_datetime():
            frappe.throw("实际治疗尚未结束，不能提前提交治疗完成记录。")
    from rehab.appointment_link import columns_exist
    linked_column = ', native_appointment' if columns_exist() else ''
    rows = frappe.db.sql(f"select name, rehab_order, patient, assigned_to, status, starts_at, ends_at{linked_column} from `tab{TASK}` "
        "where status in ('Scheduled','Accepted') and starts_at < %s and ends_at > %s "
        "and (patient in %s or assigned_to=%s) for update", (end, start, patient_members, account or ""), as_dict=True)
    matched=[]
    for row in rows:
        if doc.get('rehab_treatment_task') and row.name != doc.rehab_treatment_task and booking_context.shares(frappe.get_doc(TASK, row.name)) and row.patient not in patient_members:
            continue
        matches = (row.status == "Accepted" and row.rehab_order == doc.get("rehab_order")
            and row.patient == doc.patient and row.assigned_to == account
            and (not doc.get('rehab_treatment_task') or row.name==doc.rehab_treatment_task)
            and get_datetime(row.starts_at) <= start)
        if matches and end > get_datetime(row.ends_at):
            matches = False
            if row.name == doc.get('rehab_treatment_task') and doc.get('rehab_order'):
                from rehab.execution_api import require_run
                from rehab.execution_history_rules import matches_checked_extension
                from rehab.prescription_policy import rules
                task = frappe.get_doc(TASK, row.name, for_update=True)
                run = require_run(task, ended=True, start=start, end=end, writer=True)
                matches = matches_checked_extension(task, run, doc, rules(order), now_datetime())
        if not matches:
            frappe.throw("患者或治疗师在该时段已有康复排程。请先接单，并使用对应任务的医嘱、人员和时段登记治疗。")
        if row.get('native_appointment') and doc.get('appointment') and row.native_appointment != doc.appointment:
            frappe.throw('治疗记录所选原生预约与康复任务关联的预约不一致。')
        from rehab.equipment_availability import assert_task_equipment
        assert_task_equipment(frappe.get_doc(TASK, row.name), start, end)
        matched.append(row.name)
    # Use the same validated actual/native history as planning. A completed
    # task's former planned remainder is no longer a physical reservation.
    # Unknown, inconsistent, open or genuinely overlapping history still
    # blocks this write; only the accepted task matched above is excluded.
    from rehab.execution_history import occupancy
    if occupancy(patient_members,[account] if account else [],[],start,end,True,
                 exclude=matched,company=doc.get('company')):
        frappe.throw('患者或治疗师在该实际时段已有康复占用，请核对原执行和原生治疗记录。')

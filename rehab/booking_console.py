"""Treatment booking list, therapist day view and checked single-slot selection."""
from rehab.function_access import business_whitelist
from rehab.console_menu import TREATMENT_BOOKING, require_workstation

from datetime import timedelta

import frappe
from frappe.utils import get_datetime, getdate, now_datetime, nowdate

from rehab import assignment_api, booking_handoff as handoff, charge_access as A, dispatch_console
from rehab import booking_authorization as B
from rehab.booking_rules import frequency_limit, ranked_reasons
from rehab import schedule_workbench_api as W, scheduling_api as S, therapy_scheduling
from rehab.assignment_rules import selected
from rehab.scheduling_writes import controlled_write
from rehab.screening_api import atomic
from rehab.team_console import labels as directory_labels
from rehab.team_dispatch import assert_no_pending, open_statuses


class BookingSearchLimitError(frappe.ValidationError):
    """The pending order query needs a narrower search before eligibility checks."""


SHIFT_GAP = "责任治疗师没有覆盖完整治疗时长和项目的已核验班次。"
ASSIGNMENT_GAP = "该时段没有匹配所选治疗师的有效责任分派。"


def can_book():
    from rehab.medical_staff import lead_calendar_only

    return not lead_calendar_only() and A.can(S.TASK, "create") and S._planner()


def planner():
    require_workstation(TREATMENT_BOOKING)
    W.access()
    if not can_book():
        S._deny()


@business_whitelist(methods=["GET"])
def options():
    from rehab.medical_staff import lead_choices, lead_calendar_scope

    require_workstation(TREATMENT_BOOKING)
    W.access()
    return A.no_store(dict(
        date=nowdate(), **lead_choices(lead_calendar_scope()), can_book=can_book(),
    ))


def labels(names):
    # Callers supply only references already visible on the authorized calendar,
    # order or a validated slot. Do not expose the general user directory.
    names = set(names) - {None, "", "__unassigned__"}
    result = directory_labels(names)
    missing = names.difference(result)
    if missing and can_book():
        result.update({row.name: row.full_name for row in frappe.get_all(
            "User", filters={"name": ["in", sorted(missing)], "enabled": 1},
            fields=["name", "full_name"]) if row.full_name})
    return result


def visible_task(row, names):
    fields = ("name", "patient_name", "rehab_order", "therapy_type", "assigned_to",
              "starts_at", "ends_at", "room_label", "status", "start_minute", "end_minute", "lane")
    return {**{key: row.get(key) for key in fields},
            "therapist_label": names.get(row.assigned_to) or "治疗师"}


def _lead_schedule(board, scope, patient):
    """Supplement native rows only with the order summaries available in dispatch."""
    company, department = scope
    start = get_datetime(board["date"])
    filters = dict(company=company, department=department, starts_at=["<", start + timedelta(days=1)],
                   ends_at=[">", start])
    if patient:
        filters["patient"] = patient
    fields = ("assigned_to", "starts_at", "ends_at", "status")
    if not A.can(S.TASK, "read") or not set(fields).issubset(A.fields(S.TASK, fields)):
        return {}, True
    rows = frappe.get_all(S.TASK, fields=["name", "rehab_order", "patient", "therapy_type", *fields],
                          filters=filters, order_by="starts_at asc, name asc", limit_page_length=W.MAX_TASKS + 1)
    if len(rows) > W.MAX_TASKS:
        A.fail("当天科室任务过多，无法完整统计，请缩小查询范围。")
    calendar = {r["key"]: r for r in board["rows"]}
    seen = {t.name for r in calendar.values() for t in r["tasks"]}
    checked = {}
    incomplete = False
    added = {}
    for task in rows:
        if task.name in seen:
            continue
        if task.rehab_order not in checked:
            messages = list(frappe.local.message_log or [])
            try:
                doc = dispatch_console.order(task.rehab_order, scope=scope)
                person = A.checked("Patient", doc.patient)
                checked[task.rehab_order] = (doc, person.patient_name)
            except (frappe.PermissionError, frappe.DoesNotExistError, frappe.ValidationError):
                checked[task.rehab_order] = (None, None)
            finally:
                frappe.local.message_log = messages
        doc, patient_name = checked[task.rehab_order]
        if not doc or (task.patient, task.therapy_type) != (doc.patient, doc.therapy_type):
            incomplete = True
            continue
        key = task.assigned_to or "__unassigned__"
        if key not in calendar:
            calendar[key] = dict(key=key, shifts=[], tasks=[])
            board["rows"].append(calendar[key])
        left, right = (W.minute(t, board["date"]) for t in (task.starts_at, task.ends_at))
        task.update(patient_name=patient_name, department=department, start_minute=left,
                    end_minute=right, summary_only=True)
        calendar[key]["tasks"].append(task)
        added[key] = doc
        board["start_minute"] = min(board["start_minute"], int(left // 60) * 60)
        board["end_minute"] = max(board["end_minute"], min(1440, int((right + 59) // 60) * 60))
    if len(calendar) > 150:
        A.fail("资源行超过150行，请缩小查询范围。")
    for key in added:
        row = calendar[key]
        positions, row["lanes"] = W.lanes(row["tasks"])
        for task in row["tasks"]:
            task["lane"] = positions[task.name]
    added.pop("__unassigned__", None)
    names = dispatch_console.person_labels(next(iter(added.values())), list(added), scope) if added else {}
    return names, incomplete


@business_whitelist(methods=["GET"])
def day(date=None, company="", department="", keyword="", therapist="", status="", patient=""):
    from rehab.medical_staff import lead_calendar_scope

    require_workstation(TREATMENT_BOOKING)
    W.access()
    scope = lead_calendar_scope()
    if scope == ():
        now = now_datetime()
        return A.no_store(dict(date=str(W.day_value(date or nowdate())), today=str(now.date()), now=str(now),
                               timezone=frappe.get_system_settings("time_zone"), start_minute=480, end_minute=1080,
                               shifts_available=False, therapists=[], rows=[], records=[], incomplete=True))
    if scope:
        if (company and company != scope[0]) or (department and department != scope[1]):
            A.fail("仅可查阅本人所属机构和医疗科室的治疗日程。", frappe.PermissionError)
        company, department = scope
    keyword = A.text(keyword, 100, empty=True).casefold()
    therapist = A.text(therapist, empty=True)
    if status and status not in (*S.ACTIVE, *S.CLOSED):
        A.fail("预约状态无效。")
    patient = A.text(patient, empty=True)
    board = W.get_board(date=date, company=company, department=department, patient=patient, admission_view="all")
    lead_names, incomplete = _lead_schedule(board, scope, patient) if scope else ({}, False)
    names = labels([row["key"] for row in board["rows"] if row["key"] != "__unassigned__"])
    names.update(lead_names)
    rows, records, therapists = [], [], []
    for row in board["rows"]:
        key = row["key"]
        label = names.get(key) or ("未分配治疗师" if key == "__unassigned__" else "治疗师")
        if not therapist or therapist == key:
            events = []
            for task in row["tasks"]:
                if not S._visible_link("Medical Department", task.department):
                    continue
                match = (not status or status == task.status) and any(
                    keyword in str(task.get(field) or "").casefold()
                    for field in ("patient_name", "patient", "rehab_order", "therapy_type", "name")
                )
                if match:
                    record = visible_task(task, names)
                    if task.get("summary_only"):
                        record["summary_only"] = True
                    records.append(record)
                    if task.status not in ("Cancelled", "Not Completed"):
                        events.append(record)
                elif task.status not in ("Cancelled", "Not Completed"):
                    events.append(dict(start_minute=task.start_minute, end_minute=task.end_minute,
                                       lane=task.lane, busy=True))
            rows.append(dict(key=key, label=label, shifts=row["shifts"], events=events,
                             lanes=max((event["lane"] for event in events), default=0) + 1))
        if key != "__unassigned__":
            therapists.append(dict(value=key, label=label))
    records.sort(key=lambda row: (row["starts_at"], row["name"]))
    return A.no_store(dict(
        date=str(board["date"]), today=board["now"][:10], now=board["now"], timezone=board["timezone"],
        start_minute=board["start_minute"], end_minute=board["end_minute"],
        shifts_available=board["shifts_available"], therapists=therapists, rows=rows, records=records,
        incomplete=incomplete,
    ))


def checked_order(name, lock=False):
    order = A.checked("Rehab Order", name, lock=lock)
    for dt, field in (("Patient", "patient"), ("Company", "company"),
                      ("Medical Department", "clinical_department"), ("Therapy Type", "therapy_type")):
        if not S._visible_link(dt, order.get(field)):
            S._deny()
    return order


def assignment(order, start, assigned_to=None, therapy_team=None, lock=False):
    assert_no_pending(order, lock)
    rule = selected(assignment_api.history(order, lock), start)
    if not rule:
        A.fail("所选时段尚无生效的责任治疗师，请先完成治疗分派。")
    if assigned_to is not None and (
        rule.assigned_to != assigned_to or (rule.therapy_team or "") != (therapy_team or "")
    ):
        A.fail("所选时段的责任分派已变更，请刷新可约时段。")
    return rule


@business_whitelist(methods=["GET"])
def orders(date=None, company="", department="", keyword="", therapist="", at=None,
           include_blocked=0, current=1, page_size=20):
    return _orders(company, department, keyword, therapist, include_blocked, current,
                   page_size, date=date or nowdate(), at=at)


@business_whitelist(methods=["GET"])
def pending_orders(company="", department="", keyword="", therapist="",
                   include_blocked=0, current=1, page_size=20, patient="", stage=""):
    if stage not in ("", "first", "followup", "blocked", "waiting"):
        A.fail("请选择首约、续约、候补或暂不可约。")
    return _orders(company, department, keyword, therapist, include_blocked, current, page_size,
                   patient=A.text(patient, empty=True), stage=stage)


def _orders(company, department, keyword, therapist, include_blocked, current, page_size,
            date=None, at=None, *, patient="", stage=""):
    planner()
    now = now_datetime()
    today = now.date()
    date = W.day_value(date) if date else None
    day_start = get_datetime(date) if date else None
    day_end = day_start + timedelta(days=1) if day_start else None
    target = get_datetime(at) if at else None
    if target and not day_start <= target < day_end:
        A.fail("所选时段与预约日期不一致。")
    filters = W.common(company, department, patient)
    if "department" in filters:
        filters["clinical_department"] = filters.pop("department")
    filters["status"] = ["in", ["Pending Review", "Awaiting Signature", "Authorized"]]
    if date:
        filters["start_date"] = ["<=", date]
    if not W.allowed("Rehab Order", W.ORDER_FIELDS):
        S._deny()
    candidates = W.search_query("Rehab Order", ["name", *sorted(W.ORDER_FIELDS)], filters,
                                A.text(keyword, 100, empty=True), limit_page_length=501,
                                or_filters=[["end_date", "is", "not set"],
                                            ["end_date", ">=", date or today]],
                                order_by="start_date desc,name" if date else "start_date asc,name")
    if len(candidates) > 500:
        A.fail("候选医嘱超过 500 条，请按机构、科室或患者缩小范围。", BookingSearchLimitError)
    pending = open_statuses([row.name for row in candidates])
    result = []
    therapists = set()
    for row in candidates:
        try:
            order = checked_order(row.name)
        except frappe.PermissionError:
            continue
        starts_on = getdate(row.start_date) if row.start_date else today
        first_date = max(today, starts_on)
        start = target or max(now, day_start or get_datetime(first_date))
        end = day_end
        if not date and row.end_date:
            end = get_datetime(row.end_date) + timedelta(days=1)
        rules = assignment_api.history(order)
        reason = "医嘱待临床确认，请联系开单医师核对。" if row.status == "Pending Review" else (
            B.error(order, appointment_date=date or first_date) or dispatch_console.source_error(order)
        )
        points, duration, issue = routing_window(order, rules, start, end, target=bool(target), check=not reason)
        reason = reason or handoff.blocker(pending.get(row.name), True) or issue
        first, rule, invalid = handoff.first_assignment(
            points, therapist, None if reason else lambda route: dispatch_console.invalid_assignment(order, route)
        )
        reason = reason or invalid
        if not date and first:
            first_date = first.date()
        if date and reason and not frappe.utils.cint(include_blocked):
            continue
        counts = queue_counts(order)
        if handoff.stage(counts) == "verify":
            reason = "治疗任务与记录的次数需要核对，请联系科室负责人查看分派详情。"
        elif not counts["remaining"]:
            continue
        if not date and (not reason or frappe.utils.cint(include_blocked) or stage in ("blocked", "waiting")):
            therapists.update(r.assigned_to for _, r in points if r.assigned_to)
        if therapist and not rule:
            continue
        result.append(dict(
            name=row.name, patient_name=row.patient_name, therapy_type=row.therapy_type,
            company=row.company, department=row.clinical_department,
            start_date=str(starts_on), end_date=str(row.end_date) if row.end_date else None,
            first_date=str(first_date), starts_in_future=starts_on > today,
            assigned_to=rule.assigned_to if rule else None,
            counts=counts, reason=reason, status=row.status, duration=duration,
            booking_stage="blocked" if reason else handoff.stage(counts),
            assignment_from=str(rule.effective_from) if rule and not reason else None,
        ))
    size = A.integer(page_size, 1, 100)
    offset = (A.integer(current, 1, 10000) - 1) * size
    if not date:
        from rehab.booking_wait import attach
        attach(result)
    value = handoff.paginate(result, stage, offset, size, frappe.utils.cint(include_blocked))
    if not date:
        value["waiting_count"] = sum("wait" in r for r in result)
    names = labels(therapists | {row["assigned_to"] for row in value["data"] if row["assigned_to"]})
    for row in value["data"]:
        row["therapist_label"] = names.get(row["assigned_to"], "—")
    if not date:
        value["therapists"] = [dict(value=user, label=names[user]) for user in
                               sorted(therapists & names.keys(), key=lambda user: (names[user], user))]
    return A.no_store(value)


@business_whitelist(methods=["GET"])
def planning(name, date=None):
    planner()
    order = checked_order(name)
    day = W.day_value(date or nowdate())
    value = therapy_scheduling.get_planning(name)
    value.pop("assignment", None)
    if not W.allowed("Rehab Order", {"clinical_notes"}):
        value["order"].pop("clinical_notes", None)
    value["duration"] = duration_for_booking(order, value["prescription"])
    value.update(counts=dispatch_console.counts(order), date=day,
                      booking_error=B.error(order, appointment_date=day))
    return A.no_store(value)


def duration_for_booking(order, prescription):
    from rehab.prescription_rules import saved_duration

    duration = saved_duration(prescription)
    if duration is not None:
        return duration
    if W.allowed("Therapy Type", {"default_duration"}):
        return frappe.db.get_value("Therapy Type", order.therapy_type, "default_duration")
    return None


def queue_counts(order):
    """A broken task link must not hide other patients or imply an available session."""
    messages = list(frappe.local.message_log or [])
    try:
        return dispatch_console.counts(order)
    except frappe.PermissionError:
        raise
    except frappe.ValidationError:
        return dict(planned=order.sessions_planned, used=None, completed=None, reserved=None, remaining=None)
    finally:
        frappe.local.message_log = messages


def routing_window(order, history, start, end, *, target=False, check=True):
    """Find routing dates only. No room, equipment, shift or task is reserved."""
    from rehab.prescription_policy import rules
    from rehab.treatment_hold_rules import order_encounter

    duration = stop = None
    if check:
        duration = duration_for_booking(order, rules(order))
        if not duration or not 0 < duration <= 1440:
            return [], None, "未能核对单次治疗时长，请联系管理员核对项目设置与读取权限。"
        encounter = order_encounter(order)
        if encounter:
            stop = frappe.db.get_value(
                "Rehab Treatment Hold",
                dict(patient=order.patient, company=order.company, encounter_key=encounter,
                     rehab_order=order.name, status="Stopped"),
                "scope_starts_at", order_by="scope_starts_at asc",
            )
    points = list(handoff.windows(history, start, end, target=target, duration=duration, stop=stop))
    issue = None
    if not points:
        if stop:
            issue = "停嘱前没有覆盖完整治疗时长的责任分派，请核对医嘱及分派时间。"
        elif history and history[-1].action == "Set":
            issue = "所查范围内没有可安排完整治疗时长的责任分派，请核对生效时间及医嘱有效期。"
        else:
            issue = handoff.blocker(None, False)
    return points, duration, issue


def shift_gap_detail(order, day_filters, day_start, duration, therapists, eligible_shifts):
    fields = ("therapist", "therapy_type", "starts_at", "ends_at", "enabled",
              "verified_by", "credential_reference")
    same_project = any(shift.therapist in therapists for shift in eligible_shifts)
    if same_project:
        summary = f"项目「{order.therapy_type}」的已核验班次无法覆盖本次所需的连续 {duration:g} 分钟。"
    else:
        summary = f"当天没有覆盖项目「{order.therapy_type}」的启用且已核验班次。"
    detail = dict(summary=summary, lines=[], next_step=(
        "请联系科室负责人在「排班管理」核对班次时段和可安排项目，必要时补排已核验班次。"
    ))
    # Eligibility can use internal staffing data. Only expose examples from the
    # caller's readable shifts, and omit project identifiers they cannot read.
    if not A.can("Rehab Staff Shift", "read") or not set(fields).issubset(A.fields("Rehab Staff Shift", fields)):
        return detail
    rows = A.query("Rehab Staff Shift", fields=list(fields), filters={
        **day_filters, "therapist": ["in", sorted(therapists)],
    }, order_by="starts_at asc, ends_at asc, therapy_type asc", limit=51)
    if len(rows) > 50:
        return detail

    verified = [row for row in rows if row.enabled and row.verified_by and row.credential_reference]
    examples = [row for row in verified if (row.therapy_type == order.therapy_type) == same_project]
    now = now_datetime()
    if (same_project and examples and day_start.date() == now.date()
            and all(get_datetime(s.ends_at) <= now for s in eligible_shifts if s.therapist in therapists)):
        detail["summary"] = "责任治疗师今天可安排该项目的已核验班次已结束。"
        detail["next_step"] = (
            "请切换到医嘱有效期内的下一排班日查看可约时段。"
            if not order.get("end_date") or getdate(order.end_date) > now.date()
            else "医嘱今天到期，请联系科室负责人核对能否补排，或由开单医生核对后续安排。"
        )
    if not same_project and examples:
        detail["summary"] = f"责任治疗师当天有已核验班次，班次适用项目未覆盖「{order.therapy_type}」。"
    if not same_project:
        for row in rows:
            if row.therapy_type == order.therapy_type and row not in verified:
                note = "该项目已有班次，状态为停用。" if not row.enabled else "该项目已有启用班次，资质核验尚未完成。"
                if note not in detail["lines"]:
                    detail["lines"].append(note)

    projects = {row.therapy_type for row in examples}
    visible_projects = {
        row.name for row in A.query("Therapy Type", fields=["name"],
                                  filters={"name": ["in", sorted(projects)]}, limit=None)
    } if projects else set()
    windows = {}
    for row in examples:
        left, right = get_datetime(row.starts_at), get_datetime(row.ends_at)
        window = (
            left.strftime("%H:%M" if left.date() == day_start.date() else "%m-%d %H:%M"),
            right.strftime("%H:%M" if right.date() == day_start.date() else "%m-%d %H:%M"),
        )
        readable_labels = windows.setdefault(window, set())
        if row.therapy_type in visible_projects:
            readable_labels.add(row.therapy_type)
    for (left, right), projects_at_time in list(windows.items())[:3]:
        sample = sorted(projects_at_time)
        project_text = "、".join(sample[:4]) + (" 等" if len(sample) > 4 else "")
        detail["lines"].append(
            f"可见已核验班次 {left}–{right}" + (f"，适用项目：{project_text}。" if project_text else "。")
        )
    return detail


@business_whitelist(methods=["POST"])
def slots(data):
    from rehab.booking_settings import fixed_starts
    from rehab.therapy_resource_rules import identifiers
    from rehab.therapy_resources import uses_staff
    from rehab.prescription_policy import rules

    planner()
    value = A.payload(data, ("name", "date", "room", "equipment", "collaborators", "at", "therapist", "task"))
    order = checked_order(value.get("name"))
    start = get_datetime(W.day_value(value.get("date")))
    B.require(order, appointment_date=start.date())
    task = S._read(value["task"]) if value.get("task") else None
    if task and (task.rehab_order != order.name or task.status not in S.ACTIVE):
        S._deny()
    if not task and not dispatch_console.counts(order)["remaining"]:
        A.fail("医嘱没有剩余可预约次数。")
    duration = (get_datetime(task.ends_at) - get_datetime(task.starts_at)).total_seconds() / 60 if task else (
        duration_for_booking(order, rules(order))
    )
    if not duration or not 0 < duration <= 1440:
        A.fail("治疗项目缺少有效的默认时长。")
    room = A.text(value.get("room"))
    equipment = S._rule(identifiers, value.get("equipment") or [], "设备")
    collaborators = S._rule(identifiers, value.get("collaborators") or [], "协作治疗师")
    end = start + timedelta(days=1)
    now = now_datetime().replace(second=0, microsecond=0)
    rule_history = assignment_api.history(order) if not task else []
    if not task:
        assert_no_pending(order)
    target = get_datetime(value["at"]) if value.get("at") else None
    if target and not start <= target < end:
        A.fail("所选时段与预约日期不一致。")
    if end <= now or (target and target < now):
        A.fail("不能安排过去的治疗时段。")
    starts = [target] if target else fixed_starts(order, [start.date()], duration)
    if starts is None:
        from rehab.organization_profiles import settings_for
        step = settings_for(order.company)["booking_step"]
        starts = (start + timedelta(minutes=offset) for offset in range(0, 1440, step))
    elif not starts:
        return A.no_store(dict(slots=[], reasons=["该治疗项目仅按固定时段预约，所选日期、机构、科室和治疗时长没有匹配的固定时段。"]))
    staff_required = uses_staff(order, task.name if task else None)
    staff = {task.assigned_to} if task else {r.assigned_to for r in rule_history if r.action == "Set"}
    day_filters = {"company": order.company, "department": order.clinical_department,
                   "starts_at": ["<", end], "ends_at": [">", start]}
    shifts = frappe.get_all("Rehab Staff Shift", filters={
        **day_filters, "therapy_type": order.therapy_type, "therapist": ["in", list(staff)], "enabled": 1,
        "verified_by": ["is", "set"], "credential_reference": ["!=", ""],
    }, fields=["therapist", "starts_at", "ends_at"]) if staff_required and staff else []
    mode = task.get("rehab_booking_mode") or "Advance" if task else "Advance"
    results, reasons = [], {}
    missing_shift = set()

    def add_reason(reason):
        reasons[reason] = reasons.get(reason, 0) + 1

    for left in starts:
        right = left + timedelta(minutes=duration)
        if left < now:
            continue
        if right > end:
            if target:
                add_reason("所选时段无法在当天完成完整治疗时长。")
            continue
        rule = selected(rule_history, left)
        person = task.assigned_to if task else rule.assigned_to if rule else None
        team = task.therapy_team if task else rule.therapy_team if rule else None
        if not person or value.get("therapist") and person != value["therapist"]:
            add_reason(ASSIGNMENT_GAP)
            continue
        if staff_required and not any(
            shift.therapist == person and get_datetime(shift.starts_at) <= left and get_datetime(shift.ends_at) >= right
            for shift in shifts
        ):
            missing_shift.add(person)
            add_reason(SHIFT_GAP)
            continue
        messages = list(frappe.local.message_log or [])
        try:
            S._slot(order, person, left, right, room, equipment[0] if equipment else None,
                    exclude=task.name if task else None, lock=False, therapy_team=team,
                    equipment_list=equipment, collaborators=collaborators,
                    booking_mode=mode)
        except frappe.PermissionError:
            reason = "当前权限无法核对该时段所需资源。"
        except frappe.ValidationError as error:
            reason = str(error)
        else:
            results.append(dict(starts_at=str(left), ends_at=str(right), assigned_to=person,
                                therapy_team=team))
            continue
        finally:
            frappe.local.message_log = messages
        add_reason(reason)
    names = labels([row["assigned_to"] for row in results])
    for row in results:
        row["therapist_label"] = names.get(row["assigned_to"], "治疗师")
    if not results and not reasons:
        add_reason(f"当天剩余时间不足以安排连续 {duration:g} 分钟的治疗。")
    ranked = ranked_reasons(reasons, (SHIFT_GAP, ASSIGNMENT_GAP))
    response = dict(slots=results, reasons=ranked)
    if not results:
        details = {}
        for reason in ranked:
            if not frequency_limit(reason):
                continue
            existing = A.query(S.TASK, fields=["name", "starts_at", "ends_at"], filters={
                "rehab_order": order.name, "company": order.company, "patient": order.patient,
                "department": order.clinical_department, "therapy_type": order.therapy_type,
                "starts_at": ["between", [start, end - timedelta(microseconds=1)]],
                "status": ["in", sorted(S.ACTIVE)],
            }, order_by="starts_at asc", limit=3)
            lines = [f"本医嘱当天已有预约 {get_datetime(t.starts_at):%H:%M}–{get_datetime(t.ends_at):%H:%M}。"
                     for t in existing if (not task or t.name != task.name)
                     and frappe.get_doc(S.TASK, t.name).has_permission("read")]
            details[reason] = dict(summary=reason, lines=lines,
                next_step=("如需调整，请在「预约记录」中办理原预约改约。" if lines and not task else "")
                + "请在医嘱有效期内查找下一可约日，补排班次不能解除次数限制。")
        if SHIFT_GAP in ranked:
            details[SHIFT_GAP] = shift_gap_detail(order, day_filters, start, duration, missing_shift, shifts)
        if ASSIGNMENT_GAP in ranked:
            details[ASSIGNMENT_GAP] = dict(
                summary="所查时段内没有匹配的生效分派。",
                lines=[],
                next_step="请在「治疗分派」核对当前医嘱的责任治疗师和生效时间，或选择与分派一致的治疗师。",
            )
        if details:
            response["reason_details"] = details
    return A.no_store(response)


@business_whitelist(methods=["POST"])
@atomic
@controlled_write
def create(data):
    planner()
    value = A.payload(data, ("rehab_order", "assigned_to", "starts_at", "ends_at", "room",
                             "equipment_list", "collaborators", "therapy_team", "risk_acknowledged", "request_id"))
    checked_order(value.get("rehab_order"))
    devices = value.get("equipment_list") or []
    if not isinstance(devices, list):
        A.fail("治疗设备无效。")
    return S.schedule(**value, equipment=devices[0] if devices else None, require_assignment=True)


@business_whitelist(methods=["POST"])
@atomic
def change_wait(data):
    from rehab.booking_wait import change

    return change(data)


def course_input(data):
    from rehab.therapy_bookings import batch_data

    planner()
    value = batch_data(data)
    checked_order(value["plan"]["rehab_order"])
    value["workbench"] = True
    return value


@business_whitelist(methods=["POST"])
def preview_course(data):
    from rehab.therapy_bookings import batch_preview

    return A.no_store(batch_preview(course_input(data)))


@business_whitelist(methods=["POST"])
@atomic
@controlled_write
def confirm_course(data):
    from rehab.therapy_bookings import commit_series

    value = A.payload(data, ("course", "preview_token", "request_id"))
    return commit_series(course_input(value.get("course")), value.get("preview_token"), value.get("request_id"))

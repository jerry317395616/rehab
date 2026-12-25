"""Read-only suggestions for the booking workbench. No reservation or clinical mutation."""

from collections import Counter
from datetime import timedelta

import frappe
from frappe.utils import get_datetime, getdate, now_datetime

from rehab import booking_console as C, booking_match as M, charge_access as A
from rehab import assignment_api, booking_authorization, scheduling_api as S
from rehab.schedule_workbench_api import day_value
from rehab.team_dispatch import assert_no_pending
from rehab.booking_settings import fixed_starts
from rehab.dispatch_availability import _conflicts, _permitted
from rehab.function_access import business_whitelist
from rehab.organization_profiles import settings_for
from rehab.project_equipment import resource_categories
from rehab.therapy_resource_rules import identifiers


def _resource_options(plan, value):
    room = A.text(value.get("room"), empty=True)
    devices = S._rule(identifiers, value.get("equipment"), "设备")
    names = [r.name for r in plan["resources"] if r.resource_type == "Equipment"]
    categories = {}
    if names and not devices and plan["rules"]["equipment_types"]:
        categories = resource_categories(
            frappe.get_all(
                "Rehab Resource",
                filters={"name": ["in", names]},
                fields=["name", "resource_type", "asset", "equipment_category"],
            )
        )
    return M.resources(plan, categories, room, devices)


def _scan(value, *, alert=False):
    name = A.text(value.get("name"))
    order = C.checked_order(name)
    now = now_datetime().replace(second=0, microsecond=0)
    first = getdate(day_value(value.get("date")))
    days = A.integer(value.get("days", 1), 1, 7)
    period = value.get("period", "all")
    if period not in ("all", "am", "pm"):
        A.fail("请选择全天、上午或下午。")
    if first < now.date():
        A.fail("不能从过去日期开始排程。")
    therapist = A.text(value.get("therapist"), empty=True)
    pinned = S._rule(identifiers, value.get("collaborators"), "协作人员")
    plan = C.planning(name, str(first))
    if plan["booking_error"]:
        A.fail(plan["booking_error"])
    if not plan["counts"]["remaining"]:
        A.fail("医嘱没有剩余可预约次数。")
    assert_no_pending(order)
    duration = plan["duration"]
    if not duration or not 0 < duration <= 1440:
        A.fail("医嘱缺少有效治疗时长。")
    last = first + timedelta(days=days - 1)
    if order.end_date:
        last = min(getdate(order.end_date), last)
    response = dict(
        first=str(first), last=str(last), choices=[], limited=False, reasons=[], checked=0
    )
    rooms = _resource_options(plan, value)
    if not rooms:
        response["reasons"] = [
            plan.get("room_notice")
            or "没有符合项目、固定区域和设备数量要求的场地组合，请检查资源或放宽筛选。"
        ]
        return response
    staff = {r.name: r.full_name or r.name for r in plan["therapists"]}
    resources = {r.name: r.resource_name or r.name for r in plan["resources"]}
    count = plan["rules"]["therapist_count"]
    history = assignment_api.history(order)
    shifts = []
    if count:
        shifts = frappe.get_all(
            "Rehab Staff Shift",
            filters={
                "company": order.company,
                "department": order.clinical_department,
                "therapy_type": order.therapy_type,
                "enabled": 1,
                "starts_at": ["<", last + timedelta(days=1)],
                "ends_at": [">", first],
                "verified_by": ["is", "set"],
                "credential_reference": ["!=", ""],
            },
            fields=["therapist", "starts_at", "ends_at"],
            limit_page_length=5001,
        )
        if len(shifts) > 5000:
            A.fail("相关班次超过 5000 项，请缩短查询日期。")
    coverage = M.indexed_shifts(shifts)
    # Project busy intervals first, so an occupied morning cannot exhaust the
    # checks for later slots. Full booking validation is still authoritative.
    principals = sorted({r["assigned_to"] for r in history if r["action"] == "Set"})
    busy = {}
    if count and 0 < len(principals) <= 50:
        busy = (
            _conflicts(
                order, principals, get_datetime(first), get_datetime(last) + timedelta(days=1)
            )
            or {}
        )
    permitted = _permitted(order, plan.get("prescription"))
    candidates = set(coverage).intersection(staff)
    span = timedelta(minutes=duration)
    step = settings_for(order.company)["booking_step"]
    reasons = Counter()
    max_checks = 8 if alert else 36
    max_results = 1 if alert else 3
    for offset in range((last - first).days + 1):
        day = first + timedelta(days=offset)
        problem = booking_authorization.error(order, appointment_date=day)
        if problem:
            reasons[problem] += 1
            continue
        if day.weekday() not in (plan.get("prescription") or {}).get("weekdays", range(7)):
            reasons["医嘱限制了治疗星期。"] += 1
            continue
        starts = fixed_starts(order, [day], duration)
        if starts is None:
            starts = (get_datetime(day) + timedelta(minutes=i) for i in range(0, 1440, step))
        checked_today = 0
        found_today = False
        # Spread a finite verification budget across dates, not just the first morning.
        quota = max(1, (max_checks - response["checked"]) // ((last - day).days + 1))
        for start in starts:
            end = start + span
            if start < now or end.date() != day:
                continue
            if (period == "am" and end > get_datetime(day) + timedelta(hours=12)) or (
                period == "pm" and start.hour < 12
            ):
                continue
            route, teams, problem = M.participants(
                history, coverage, start, end, count, candidates, pinned, therapist
            )
            if problem:
                reasons[problem] += 1
                continue
            if any(a < end and b > start for a, b in busy.get(route["assigned_to"], ())):
                reasons["患者或责任治疗师已有安排。"] += 1
                continue
            if permitted and not permitted(start, end):
                reasons["治疗频次、次数或间隔不符合医嘱。"] += 1
                continue
            if checked_today >= quota:
                response["limited"] = True
                break
            primary = route["assigned_to"]
            group = route.get("therapy_team")
            if len(rooms) * len(teams) > min(4, quota - checked_today):
                response["limited"] = True
            for room, devices, collab in M.proposals(
                rooms, teams, checked_today, min(4, quota - checked_today)
            ):
                response["checked"] += 1
                checked_today += 1
                messages = list(frappe.local.message_log or [])
                try:
                    S._slot(
                        order,
                        primary,
                        start,
                        end,
                        room,
                        devices[0] if devices else None,
                        lock=False,
                        therapy_team=group,
                        equipment_list=devices,
                        collaborators=collab,
                        booking_mode="Advance",
                    )
                except frappe.PermissionError:
                    reasons["当前账号无法核对部分排程资源。"] += 1
                    continue
                except frappe.ValidationError as error:
                    reasons[str(error)] += 1
                    continue
                finally:
                    frappe.local.message_log = messages
                response["choices"].append(
                    dict(
                        starts_at=str(start),
                        ends_at=str(end),
                        assigned_to=primary,
                        therapist_label=staff.get(primary, "责任治疗师"),
                        therapy_team=group,
                        room=room,
                        room_label=resources[room],
                        equipment_list=devices,
                        equipment_labels=[resources[d] for d in devices],
                        collaborators=collab,
                        collaborator_labels=[staff[u] for u in collab],
                    )
                )
                found_today = True
                break
            if len(response["choices"]) >= max_results:
                return response
            if found_today and first != last:
                break
    if not response["choices"]:
        response["reasons"] = [item for item, _ in reasons.most_common(3)] or [
            "所选时间范围内没有完整可用时段，请调整时间或检查固定时段。"
        ]
    return response


@business_whitelist(methods=["POST"])
def suggest(data):
    C.planner()
    value = A.payload(
        data, ("name", "date", "days", "period", "therapist", "room", "equipment", "collaborators")
    )
    return A.no_store(_scan(value))


@business_whitelist(methods=["POST"])
def wait_alerts(data):
    """Recheck only the authorized page. A match is an invitation to review, never a hold."""
    C.planner()
    filters = A.payload(
        data, ("company", "department", "therapist", "patient", "keyword", "current")
    )
    queue = C.pending_orders(stage="waiting", page_size=5, **filters)
    result = []
    for row in queue["data"]:
        if row["reason"]:
            continue
        wait = row["wait"]
        day = max(row["first_date"], wait["date"])
        if row.get("end_date") and day > row["end_date"]:
            continue
        messages = list(frappe.local.message_log or [])
        try:
            report = _scan(
                dict(name=row["name"], date=day, therapist=filters.get("therapist")), alert=True
            )
            if report["choices"]:
                result.append(dict(name=row["name"], wait=wait["name"], slot=report["choices"][0]))
        except frappe.PermissionError, frappe.ValidationError:
            continue
        finally:
            frappe.local.message_log = messages
    return A.no_store(dict(matches=result, total=queue["total"]))


@business_whitelist(methods=["GET"])
def dashboard(date, company="", department="", therapist="", days=1):
    from rehab.booking_metrics import summarize

    end = getdate(day_value(date))
    count = A.integer(days, 1, 7)

    def report(day):
        board = C.day(date=str(day), company=company, department=department, therapist=therapist)
        if board.get("incomplete"):
            A.fail("当前权限范围内无法完整统计科室预约，请核对分派与授权。")
        return summarize(board)

    result = report(end)
    result["trend"] = [
        dict(date=str(end - timedelta(days=i)), **report(end - timedelta(days=i))["totals"])
        for i in range(count - 1, 0, -1)
    ] + [dict(date=str(end), **result["totals"])]
    return A.no_store(result)

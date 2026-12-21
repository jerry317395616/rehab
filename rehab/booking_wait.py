"""One outstanding request for the next session, serialized on its source order."""

import re

import frappe

from rehab import booking_authorization, charge_access as A, dispatch_console
from rehab.assessment_rules import digest
from rehab.booking_store import save
from rehab.schedule_workbench_api import day_value

WAIT = "Rehab Booking Wait"


def attach(rows):
    """Only enrich orders already authorized by the pending-order query."""
    if not rows or not frappe.db.table_exists(WAIT):
        return
    by_order = {row["name"]: row for row in rows}
    for row in frappe.get_all(
        WAIT,
        filters={"rehab_order": ["in", list(by_order)], "status": "Waiting"},
        fields=["name", "rehab_order", "requested_day", "creation"],
        limit_page_length=0,
    ):
        by_order[row.rehab_order]["wait"] = dict(
            name=row.name, date=str(row.requested_day), since=str(row.creation)
        )


def current(order):
    rows = frappe.db.sql(
        """select name from `tabRehab Booking Wait`
        where rehab_order=%s and status='Waiting' for update""",
        (order.name,),
    )
    return frappe.get_doc(WAIT, rows[0][0], for_update=True) if rows else None


def change(data):
    from rehab.booking_console import checked_order, planner

    planner()
    v = A.payload(data, ("name", "action", "date", "wait", "request_id"))
    order = checked_order(v.get("name"), lock=True)
    if not frappe.db.table_exists(WAIT):
        A.fail("候补登记尚未启用，请联系管理员同步预约模块。")
    active = current(order)
    if v.get("action") == "withdraw":
        if not active or active.name != v.get("wait"):
            A.fail("候补记录已变化，请刷新后核对。")
        active.status = "Withdrawn"
        save(active)
        return A.no_store(dict(status=active.status))
    if v.get("action") != "join":
        A.fail("候补操作无效。")
    day = day_value(v.get("date"))
    request = A.text(v.get("request_id"))
    if not re.fullmatch(r"[a-zA-Z0-9_-]{8,128}", request):
        A.fail("缺少有效的候补请求编号。")
    key = digest([frappe.session.user, order.name, str(day), request])
    if active:
        if str(active.requested_day) != str(day):
            A.fail("医嘱已有其他日期的候补，请刷新后先核对原登记。")
        return A.no_store(dict(status="Waiting", reused=True))
    if frappe.db.exists(WAIT, {"request_key": key}):
        A.fail("此次候补已经处理，请刷新后核对。")
    booking_authorization.require(order, lock=True, appointment_date=day)
    if problem := dispatch_console.source_error(order, lock=True):
        A.fail(problem)
    if not dispatch_console.counts(order, lock=True)["remaining"]:
        A.fail("医嘱没有剩余可预约次数。")
    save(
        frappe.get_doc(
            dict(
                doctype=WAIT,
                rehab_order=order.name,
                requested_day=day,
                request_key=key,
                status="Waiting",
            )
        )
    )
    return A.no_store(dict(status="Waiting", reused=False))


def booked(order, task):
    """Called inside the booking transaction, only on a newly created task."""
    if frappe.db.table_exists(WAIT) and (active := current(order)):
        active.status = "Booked"
        active.booked_task = task
        save(active)

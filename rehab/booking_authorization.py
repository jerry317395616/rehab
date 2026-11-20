"""A physician's confirmation of an unchanged order for appointment planning."""

import frappe
from frappe.utils import getdate, now_datetime

from rehab import eligibility, state
from rehab.clinical_time_rules import timestamp

EVENT = "Booking Confirmed"
PENDING = "Awaiting Signature"


def review_error(order):
    if order.status != PENDING:
        return "此医嘱须处于临床已确认、待签章状态。"
    error = state.content_error(order) or eligibility.execution_schema_error(order)
    if error:
        return error
    if not order.reviewed_by or order.reviewed_by != order.clinical_reviewer:
        return "医嘱缺少指定临床医生的审核记录。"
    if not order.order_digest or state.content_digest(order) != order.order_digest:
        return "医嘱内容与临床审核版本不一致，请核对原医嘱。"
    try:
        submitted = timestamp(order.submitted_at, "提交时间")
        reviewed = timestamp(order.reviewed_at, "临床确认时间")
        if not submitted <= reviewed <= now_datetime():
            return "医嘱提交或临床确认时间无效。"
    except (TypeError, ValueError):
        return "医嘱缺少有效的提交或临床确认时间。"
    return None


def confirmation(order, lock=False):
    if review_error(order):
        return None
    return frappe.db.get_value("Rehab Order Event", {
        "rehab_order": order.name,
        "action": EVENT,
        "actor": order.reviewed_by,
        "from_status": PENDING,
        "to_status": PENDING,
        "order_digest": order.order_digest,
        "event_time": ["between", [order.reviewed_at, now_datetime()]],
    }, ["actor", "event_time"], as_dict=True, for_update=lock)


def date_error(order, appointment_date=None):
    today = getdate()
    starts_on = getdate(order.start_date) if order.start_date else today
    ends_on = getdate(order.end_date) if order.end_date else None
    day = getdate(appointment_date) if appointment_date else max(today, starts_on)
    if day < today:
        return "不能安排过去的治疗时段。"
    if day < starts_on:
        return f"所选治疗日期早于医嘱生效日期（{starts_on}）。"
    if ends_on and day > ends_on:
        return f"所选治疗日期晚于医嘱结束日期（{ends_on}）。"
    return None


def error(order, lock=False, *, appointment_date=None):
    from rehab.treatment_hold_api import order_stopped

    if order.status == PENDING:
        problem = review_error(order)
        if problem:
            return problem
        if not confirmation(order, lock):
            return "医嘱待签章，请由临床确认医生在医生工作站确认可预约。"
    else:
        problem = (
            state.authorization_error(order)
            or eligibility.execution_schema_error(order)
            or eligibility.execution_time_error(order)
            or eligibility.signature_provider_error(order)
        )
        if problem:
            return problem
    return (date_error(order, appointment_date) or eligibility.admission_error(order, lock=lock)
            or ("医嘱已停止。" if order_stopped(order, lock=lock) else None))


def require(order, lock=False, *, appointment_date=None):
    problem = error(order, lock=lock, appointment_date=appointment_date)
    if problem:
        frappe.throw(problem)


def record(order):
    """Called by the physician workstation with the source order locked."""
    from rehab.charge_access import can
    from rehab.clinical_v8_store import clinical
    from rehab.doctor_workstation import identities
    from rehab.treatment_hold_api import order_stopped
    from rehab.workflow import _event

    actor = frappe.session.user
    if (actor != order.reviewed_by or actor != order.clinical_reviewer
            or not clinical() or not identities(order.company) or not can("Rehab Order", "write", order)):
        frappe.throw("请由本医嘱的临床确认医生本人办理。", frappe.PermissionError)
    problem = review_error(order) or eligibility.admission_error(order, lock=True)
    if problem:
        frappe.throw(problem)
    if order.end_date and timestamp(order.end_date, "医嘱结束日期").date() < now_datetime().date():
        frappe.throw("医嘱已超过有效日期。")
    if order_stopped(order, lock=True):
        frappe.throw("医嘱已停止。")
    if not confirmation(order, lock=True):
        with state.trusted_transition():
            _event(order, EVENT, order.status, "临床确认医生核对本版医嘱后确认可预约。")
    return dict(name=order.name, status=order.status, booking_confirmed=True, message="本版医嘱已确认可预约。")

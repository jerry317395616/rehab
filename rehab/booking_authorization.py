"""Scheduling eligibility for clinically confirmed orders."""
import frappe
from frappe.utils import getdate

from rehab import eligibility, state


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

    return (
        state.authorization_error(order) or eligibility.execution_schema_error(order)
        or eligibility.execution_time_error(order) or date_error(order, appointment_date)
        or eligibility.admission_error(order, lock=lock)
        or ("医嘱已停止。" if order_stopped(order, lock=lock) else None)
    )


def require(order, lock=False, *, appointment_date=None):
    if problem := error(order, lock=lock, appointment_date=appointment_date):
        frappe.throw(problem)

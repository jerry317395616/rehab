"""Private transaction contexts for shared group resources and all-or-nothing changes."""

import json
import math
from datetime import timedelta
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from inspect import signature

import frappe

from rehab.booking_rules import same_group

_context = ContextVar("rehab_booking_context", default={})


def current():
    return _context.get()


@contextmanager
def operation(**values):
    token = _context.set({**current(), **values})
    try:
        yield
    finally:
        _context.reset(token)


def available():
    return bool(
        getattr(frappe.db, "has_column", lambda *args: False)(
            "Rehab Treatment Task", "rehab_group_session"
        )
    )


def group_for(task):
    if task and task.get("rehab_group_session"):
        return frappe.get_doc("Rehab Group Session", task.rehab_group_session)


def reference(exclude=None):
    group = current().get("group")
    if group:
        return dict(
            rehab_group_session=group.name,
            **{
                key: group.get(key)
                for key in (
                    "company",
                    "department",
                    "therapy_type",
                    "assigned_to",
                    "starts_at",
                    "ends_at",
                    "room",
                )
            },
            therapy_team=json.loads(group.plan_json).get("therapy_team"),
        )
    if isinstance(exclude, (tuple, list)) and len(exclude) == 1:
        exclude = exclude[0]
    if isinstance(exclude, str) and available():
        task = frappe.get_doc("Rehab Treatment Task", exclude)
        if task.get("rehab_group_session"):
            return task


def shares(task, other=None):
    other = other or reference()
    if not other or not task.get("rehab_group_session"):
        return False
    if current().get("changing_group"):
        return task.get("rehab_group_session") == other.get("rehab_group_session")
    return same_group(task, other)


def shared_devices(task):
    group = current().get("group") or group_for(task)
    return bool(group and group.equipment_mode == "Shared")


def schedule_fields():
    value = {}
    if current().get("group"):
        value["rehab_group_session"] = current()["group"].name
    if current().get("series"):
        value["rehab_booking_series"] = current()["series"]
    return value


def validate_task(doc, old, action):
    for field in ("rehab_group_session", "rehab_booking_series"):
        if old and doc.get(field) != old.get(field):
            frappe.throw("原团体场次和批量预约来源不能改写。", frappe.PermissionError)
        if not old and doc.get(field) and doc.get(field) != schedule_fields().get(field):
            frappe.throw("场次及批量任务只能通过对应预约入口创建。", frappe.PermissionError)
    if doc.get("rehab_group_session") and action in ("schedule", "reschedule", "transfer"):
        group = current().get("group")
        if not group or group.name != doc.rehab_group_session:
            frappe.throw("团体任务的时间、人员和场地须通过团体场次统一调整。")
        if not same_group(doc, reference()):
            frappe.throw("患者任务的安排与团体场次不一致。")
        plan = json.loads(group.plan_json)
        if sorted(r.therapist for r in doc.get("rehab_collaborators") or []) != sorted(
            plan.get("collaborators") or []
        ):
            frappe.throw("团体患者的协作治疗师须与场次一致。")
        if group.equipment_mode == "Shared" and sorted(
            r.equipment for r in doc.get("rehab_equipments") or []
        ) != sorted(plan.get("equipment_list") or []):
            frappe.throw("共享设备须与团体场次的设备清单一致。")


def individual_change(task, action):
    if (
        task.get("rehab_group_session")
        and action in ("reschedule", "transfer")
        and not current().get("changing_group")
    ):
        frappe.throw("团体任务请进入团体场次统一改约；退出本场可取消本人的预约。")


def slot_scope(fn):
    spec = signature(fn)

    @wraps(fn)
    def wrapped(*args, **kwargs):
        exclude = spec.bind_partial(*args, **kwargs).arguments.get("exclude")
        if not current().get("group") and isinstance(exclude, str) and available():
            group = group_for(frappe.get_doc("Rehab Treatment Task", exclude))
            if group:
                with operation(group=group):
                    return fn(*args, **kwargs)
        return fn(*args, **kwargs)

    return wrapped


def clinical_scope(fn):
    @wraps(fn)
    def wrapped(doc, *args, **kwargs):
        if (
            doc.get("rehab_treatment_task")
            and available()
            and frappe.db.get_value(
                "Rehab Treatment Task", doc.rehab_treatment_task, "rehab_group_session"
            )
        ):
            from rehab.scheduling_api import _read

            task = _read(doc.rehab_treatment_task)
            group = group_for(task)
            if group:
                if any(
                    doc.get(key) != task.get(key)
                    for key in ("patient", "company", "therapy_type", "rehab_order")
                ):
                    frappe.throw("团体患者的治疗记录与原任务不一致。")
                from frappe.utils import get_datetime

                try:
                    start = get_datetime(str(doc.start_date) + " " + str(doc.start_time))
                    duration = float(doc.duration)
                    if not math.isfinite(duration) or duration <= 0:
                        raise ValueError
                    end = start + timedelta(minutes=duration)
                except ValueError, TypeError, OverflowError:
                    frappe.throw("团体治疗记录须填写完整、有效的实际时段。")
                if (
                    task.status != "Accepted"
                    or start < get_datetime(task.starts_at)
                    or end > get_datetime(task.ends_at)
                ):
                    frappe.throw("团体治疗记录须对应已接单的患者任务，并位于该任务排定时段内。")
                with operation(group=group):
                    return fn(doc, *args, **kwargs)
        return fn(doc, *args, **kwargs)

    return wrapped

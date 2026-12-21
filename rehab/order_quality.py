"""Department follow-up of submitted rehabilitation orders, with separately scoped analysis."""

from datetime import timedelta

import frappe
from frappe.utils import get_system_timezone, getdate, now_datetime

from rehab import charge_access as access
from rehab import dispatch_console as dispatch
from rehab import operations_v13_store as store
from rehab import workstation_summary as summary
from rehab.function_access import business_whitelist
from rehab.medical_staff import LEAD_PROFILE_NOTICE, department_lead_scope
from rehab.order_quality_rules import board
from rehab.role_catalog import LEAD
from rehab.state import authorization_error
from rehab.treatment_hold_api import order_stopped
from rehab.treatment_hold_rules import order_encounter


def _scope():
    access.staff()
    if not {LEAD, summary.ADMIN}.intersection(summary._jobs()):
        access.fail("当前岗位无权查看科室医嘱质控。", frappe.PermissionError)
    dispatch.access()
    scope = department_lead_scope()
    if scope == ():
        access.fail(LEAD_PROFILE_NOTICE, frappe.PermissionError)
    return scope


@business_whitelist(methods=["GET"])
def options():
    scope = _scope()

    def choices(doctype, pinned=None):
        access.require(doctype, "read")
        if pinned:
            return [access.checked(doctype, pinned).name]
        rows = access.query(doctype, fields=["name"], order_by="name", limit=5001)
        if len(rows) > 5000:
            access.fail("可选范围过大，请核对当前账号的数据授权。")
        return [row.name for row in rows]

    return access.no_store(
        dict(
            companies=choices("Company", scope[0] if scope else None),
            departments=choices("Medical Department", scope[1] if scope else None),
            projects=choices("Therapy Type"),
            pinned=bool(scope),
        )
    )


def _can_analyze(company, department, records):
    if not summary._operations_enabled():
        return False
    messages = list(frappe.local.message_log or [])
    try:
        summary._operations_scope()
        store.scope("09/01", company, department)
        # With no department filter, a report-specific User Permission can still
        # be narrower than dispatch access. Never compute a mixed-scope total.
        if not department:
            for name in {row["department"] for row in records}:
                store.scope("09/01", company, name)
        return True
    except frappe.PermissionError:
        return False
    finally:
        frappe.local.message_log = messages


def _record(doc, category):
    # Only project the same progress counters as dispatch. Keep notes, patient,
    # encounter, treatment staff and clinical confirmation details off the wire.
    messages = list(frappe.local.message_log or [])
    try:
        progress = dispatch.counts(doc)
    except frappe.PermissionError:
        raise
    except frappe.ValidationError:
        progress = None
    finally:
        frappe.local.message_log = messages
    stop = None
    if order_stopped(doc, include_scheduled=True):
        stop = "Stopped" if order_stopped(doc) else "Scheduled"
    return dict(
        name=doc.name,
        department=doc.clinical_department,
        project=doc.therapy_type,
        patient=doc.patient,
        visit=order_encounter(doc),
        start=getdate(doc.start_date),
        end=getdate(doc.end_date) if doc.end_date else None,
        planned=int(doc.sessions_planned or 0),
        frequency=bool((doc.frequency or "").strip()),
        status=doc.status,
        dispatch=category,
        progress=progress,
        stop=stop,
        confirmation_error=doc.status == "Authorized" and bool(authorization_error(doc)),
    )


@business_whitelist(methods=["GET"])
def get_board(company, department="", project="", days=7):
    scope = _scope()
    company = access.text(company)
    department = access.text(department, empty=True)
    project = access.text(project, empty=True)
    if scope:
        if company != scope[0] or (department and department != scope[1]):
            access.fail("仅可核对本人所属机构和科室的医嘱。", frappe.PermissionError)
        department = scope[1]
    if str(days) not in {"1", "7", "14", "30"}:
        access.fail("请选择今天、近7天、近14天或近30天。")
    now = now_datetime()
    today = now.date()
    start = today - timedelta(days=int(days) - 1)
    try:
        selected = dispatch._classified_orders(
            company=company,
            department=department,
            therapy_type=project,
            quality_window=(str(start), str(today)),
        )
    except dispatch.QualityLimitExceeded:
        return access.no_store({"limit_exceeded": True})
    records = [_record(dispatch.order(name, scope=scope), category) for name, category in selected]
    data = board(records, start, today, analytics=_can_analyze(company, department, records))
    return access.no_store(
        dict(
            company=company,
            department=department,
            project=project,
            start=str(start),
            end=str(today),
            as_of=str(now)[:16],
            timezone=get_system_timezone(),
            **data,
        )
    )

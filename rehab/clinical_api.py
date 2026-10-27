"""Permission-preserving clinical overview and source-reconciled activity counts."""

import frappe
from frappe.utils import add_days, getdate, nowdate

from rehab.permissions import has_app_permission, is_manager

PAGE_SIZE = 20
CARE_SETTINGS = ("Outpatient", "Inpatient", "Bedside")
ORDER_STATUSES = ("Draft", "Pending Review", "Awaiting Signature", "Authorized", "Rejected", "Cancelled")
PATIENT_FIELDS = ["name", "patient_name", "sex", "dob", "status"]
SOURCES = {
    "orders": ("Rehab Order", ["therapy_type", "status", "clinical_department", "care_setting", "start_date", "sessions_planned"]),
    "plans": ("Therapy Plan", ["status", "start_date", "total_sessions", "total_sessions_completed", "practitioner_name"]),
    "assessments": ("Rehab Assessment Task", ["assessment_template", "stage", "status", "due_date", "assigned_to", "total_score", "submitted_at"]),
    "native_assessments": ("Patient Assessment", ["assessment_template", "assessment_datetime", "total_score_obtained", "total_score", "docstatus"]),
    "therapy_sessions": ("Therapy Session", ["therapy_type", "start_date", "start_time", "practitioner", "docstatus"]),
    "clinical_notes": ("Clinical Note", ["posting_date", "clinical_note_type", "practitioner"]),
    "nursing_tasks": ("Nursing Task", ["title", "status", "date", "user"]),
    "clinical_records": ("Rehab Clinical Record", ["treatment_task", "kind", "therapy_type", "status", "recorded_by", "actual_end"]),
    "rehab_nursing": ("Rehab Nursing Task", ["treatment_task", "therapy_type", "status", "assigned_to", "due_at", "completed_at"]),
    "care_courses": ("Rehab Care Course", ["rehab_order", "therapy_type", "status", "session_count", "baseline_completed_count", "activated_at", "closed_at"]),
    "followups": ("Rehab Followup Plan", ["title", "status", "followup_type", "starts_on", "revision", "closed_at"]),
}


def _access():
    if not has_app_permission():
        frappe.throw("您没有康复应用的访问权限。", frappe.PermissionError)


def _readable(doctype):
    return bool(frappe.has_permission(doctype, "read"))


def _text(value, label, maximum=100):
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > maximum:
        frappe.throw(f"{label}格式不正确。", frappe.ValidationError)
    return value.strip()


def _page(value):
    if isinstance(value, bool) or not str(value).isdigit() or not 1 <= int(value) <= 10000:
        frappe.throw("页码须为 1 至 10000 的整数。", frappe.ValidationError)
    return int(value)


def _scope_condition(care_setting, department, order_status):
    if not (care_setting or department or order_status):
        return None
    conditions = []
    patient = frappe.qb.DocType("Patient")
    if _readable("Rehab Order"):
        filters = {}
        if care_setting:
            filters["care_setting"] = care_setting
        if department:
            filters["clinical_department"] = department
        if order_status:
            filters["status"] = order_status
        query = frappe.get_list("Rehab Order", fields=["patient"], filters=filters,
                                order_by=None, limit_page_length=0, run=False)
        conditions.append(patient.name.isin(query))
    if not order_status and _readable("Rehab Assessment Task"):
        filters = {key: value for key, value in (("care_setting", care_setting), ("department", department)) if value}
        query = frappe.get_list("Rehab Assessment Task", fields=["patient"], filters=filters,
                                order_by=None, limit_page_length=0, run=False)
        conditions.append(patient.name.isin(query))
    if not conditions:
        return patient.name.isnull()  # primary keys cannot be null
    result = conditions[0]
    for condition in conditions[1:]:
        result |= condition
    return result


@frappe.whitelist()
def get_patient_list(search="", care_setting="", department="", order_status="", page=1):
    _access()
    page = _page(page)
    search = _text(search, "搜索词")
    care_setting = _text(care_setting, "就诊场景")
    department = _text(department, "科室", 140)
    order_status = _text(order_status, "医嘱状态")
    if care_setting and care_setting not in CARE_SETTINGS:
        frappe.throw("不支持的就诊场景。", frappe.ValidationError)
    if order_status and order_status not in ORDER_STATUSES:
        frappe.throw("不支持的医嘱状态。", frappe.ValidationError)
    or_filters = {key: ["like", f"%{search}%"] for key in ("name", "patient_name")} if search else None
    scope = _scope_condition(care_setting, department, order_status)

    def query(fields, start=0, length=0, order_by=None):
        q = frappe.get_list("Patient", fields=fields, or_filters=or_filters,
                            start=start, limit_page_length=length, order_by=order_by, run=False)
        if scope is not None:
            q = q.where(scope)
        return q.run(as_dict=True)

    rows = query(PATIENT_FIELDS, (page - 1) * PAGE_SIZE, PAGE_SIZE, "patient_name asc, name asc")
    totals = query([{"COUNT": "name", "as": "total"}])
    for row in rows:
        row.update(latest_order_status=None, care_setting=None, department=None)
        if _readable("Rehab Order"):
            orders = frappe.get_list("Rehab Order", filters={"patient": row.name}, fields=[
                "status", "care_setting", "clinical_department"], order_by="modified desc", limit_page_length=1)
            if orders:
                row.update(latest_order_status=orders[0].status, care_setting=orders[0].care_setting,
                           department=orders[0].clinical_department)
        if not row.care_setting and _readable("Rehab Assessment Task"):
            tasks = frappe.get_list("Rehab Assessment Task", filters={"patient": row.name},
                                    fields=["care_setting", "department"], order_by="modified desc", limit_page_length=1)
            if tasks:
                row.update(care_setting=tasks[0].care_setting, department=tasks[0].department)
    total = int(totals[0].total) if totals else 0
    return {"patients": rows, "total": total, "page": page, "page_size": PAGE_SIZE,
            "has_more": page * PAGE_SIZE < total}


def _patient(patient):
    name = _text(patient, "患者", 140)
    if not name:
        frappe.throw("请选择患者。", frappe.ValidationError)
    rows = frappe.get_list("Patient", filters={"name": name}, fields=PATIENT_FIELDS + [
        "mobile", "email", "blood_group", "inpatient_status"], limit_page_length=1)
    if not rows:
        frappe.throw("患者不存在或您没有访问权限。", frappe.PermissionError)
    return rows[0]


def _section(patient, doctype, fields):
    if not _readable(doctype):
        return {"doctype": doctype, "accessible": False, "rows": [], "truncated": False}
    rows = frappe.get_list(doctype, filters={"patient": patient}, fields=["name", "modified"] + fields,
                            order_by="modified desc", limit_page_length=PAGE_SIZE + 1)
    return {"doctype": doctype, "accessible": True, "rows": rows[:PAGE_SIZE], "truncated": len(rows) > PAGE_SIZE}


@frappe.whitelist()
def get_patient_overview(patient):
    _access()
    patient = _patient(patient)
    return {
        "patient": patient,
        "sections": {key: _section(patient.name, *source) for key, source in SOURCES.items()},
        "capabilities": {
            "can_assign_assessment": bool(is_manager() or "Rehab Physician" in frappe.get_roles()),
            "can_create_order": bool(frappe.has_permission("Rehab Order", "create")),
        },
    }


def _count(doctype, filters):
    rows = frappe.get_list(doctype, filters=filters, fields=[{"COUNT": "name", "as": "total"}], order_by=None)
    return int(rows[0].total) if rows else 0


@frappe.whitelist()
def get_activity_summary():
    """Counts always derive from the same permission-filtered records as the lists."""
    _access()
    today = getdate(nowdate())
    first = add_days(today, -6)
    assessment = _readable("Rehab Assessment Task")
    therapy = _readable("Therapy Session")
    counts = {"completed_assessments_today": None, "therapy_sessions_today": None,
              "pending_assessments": None, "overdue_assessments": None}
    pending = {"docstatus": 0, "status": ["in", ["Assigned", "In Progress"]]}
    if assessment:
        counts["pending_assessments"] = _count("Rehab Assessment Task", pending)
        counts["overdue_assessments"] = _count("Rehab Assessment Task", {**pending, "due_date": ["<", today]})
    trend = []
    for index in range(7):
        day = add_days(first, index)
        day_counts = {"date": str(day), "assessments": None, "therapy_sessions": None}
        if assessment:
            day_counts["assessments"] = _count("Rehab Assessment Task", {
                "docstatus": 1, "submitted_at": ["between", [f"{day} 00:00:00", f"{day} 23:59:59.999999"]],
            })
        if therapy:
            day_counts["therapy_sessions"] = _count("Therapy Session", {"docstatus": 1, "start_date": day})
        trend.append(day_counts)
    counts["completed_assessments_today"] = trend[-1]["assessments"]
    counts["therapy_sessions_today"] = trend[-1]["therapy_sessions"]
    ranking = []
    if assessment:
        ranking = frappe.get_list("Rehab Assessment Task", filters={
            "docstatus": 1, "submitted_at": ["between", [f"{first} 00:00:00", f"{today} 23:59:59.999999"]],
        }, fields=["assigned_to", {"COUNT": "name", "as": "completed"}], group_by="assigned_to",
            order_by="completed desc, assigned_to asc", limit_page_length=10)
    from rehab.dashboard_metrics import native_plan_patients, physician_assessments, clinical_review_workload
    return {"date": str(today), "counts": counts, "trend": trend, "ranking": ranking,
            "native_plan_patients": native_plan_patients(), "physician_assessments": physician_assessments(first, today),
            "clinical_review_workload": clinical_review_workload(first, today),
            "availability": {"assessments": assessment, "therapy_sessions": therapy}}

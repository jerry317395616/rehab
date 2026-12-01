"""Permission-preserving clinical overview and source-reconciled activity counts."""
from rehab.function_access import business_whitelist

import frappe
from rehab.read_projection import read_view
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


@business_whitelist()
def get_patient_list(search="", care_setting="", department="", order_status="", page=1):
    from rehab.legacy_overview import listing
    return listing(search, care_setting, department, order_status, page)


@business_whitelist()
def get_patient_overview(patient):
    from rehab.legacy_overview import overview
    return overview(patient)


@business_whitelist()
@read_view
def get_activity_summary():
    """Counts only include source documents currently readable by this account."""
    _access()
    today = getdate(nowdate())
    first = add_days(today, -6)
    from rehab.activity_metrics import assessment_activity, therapy_activity
    assessment = assessment_activity(first, today)
    therapy = therapy_activity(first, today)
    counts = {"completed_assessments_today": None, "therapy_sessions_today": None,
              "pending_assessments": None, "overdue_assessments": None}
    if assessment['available']:
        counts['pending_assessments'] = assessment['pending']
        counts['overdue_assessments'] = assessment['overdue']
    trend = []
    for index in range(7):
        day = add_days(first, index)
        day_counts = {"date": str(day), "assessments": None, "therapy_sessions": None}
        if assessment['available']:
            day_counts['assessments'] = assessment['dates'].get(str(day), 0)
        if therapy['available']:
            day_counts['therapy_sessions'] = therapy['dates'].get(str(day), 0)
        trend.append(day_counts)
    counts["completed_assessments_today"] = trend[-1]["assessments"]
    counts["therapy_sessions_today"] = trend[-1]["therapy_sessions"]
    from rehab.dashboard_metrics import native_plan_patients, clinical_review_workload
    return {"date": str(today), "counts": counts, "trend": trend, "ranking": assessment.get('ranking', []),
            "native_plan_patients": native_plan_patients(),
            "physician_assessments": {"available": assessment['available'], "reason": assessment['reason'], "rows": assessment.get('physician', [])},
            "clinical_review_workload": clinical_review_workload(first, today),
            "availability": {"assessments": assessment['available'], "therapy_sessions": therapy['available']},
            "availability_reasons": {"assessments": assessment['reason'], "therapy_sessions": therapy['reason']}}

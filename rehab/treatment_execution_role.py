"""Authorized staffing requirements carried by a treatment prescription."""
import json

import frappe

from rehab.function_access import assigned_functions
from rehab.role_catalog import TREATMENT_EXECUTION_ROLES

FIELD = "rehab_execution_role"
DEFAULT = TREATMENT_EXECUTION_ROLES[0]
LABELS = {
    DEFAULT: "康复治疗师",
    "Rehab Physician": "兼具康复医师岗位",
    "Rehab Nurse": "兼具康复护理授权",
}


def project_role(therapy_type, lock=False):
    if not therapy_type or not frappe.get_meta("Therapy Type").has_field(FIELD):
        return DEFAULT
    return frappe.db.get_value("Therapy Type", therapy_type, FIELD, for_update=lock) or DEFAULT


def freeze(prescription, role):
    """Absence has always meant ordinary therapist eligibility."""
    if role == DEFAULT:
        prescription.pop("execution_role", None)
    else:
        prescription["execution_role"] = role
    return prescription


def from_order(order):
    return json.loads(order.get("prescription_json") or "{}").get("execution_role") or DEFAULT


def matches(user, role):
    if role == DEFAULT:
        return True  # Ordinary treatment authorization is checked by the caller.
    if role == "Rehab Nurse" and role in assigned_functions(user):
        return True
    return role in TREATMENT_EXECUTION_ROLES and role in frappe.get_roles(user) and bool(
        frappe.db.exists("Role", {"name": role, "disabled": 0})
    )


def require(order, user):
    role = from_order(order)
    if not matches(user, role):
        frappe.throw(f"所选治疗人员不符合医嘱的执行岗位要求（{LABELS.get(role, role)}）。", frappe.PermissionError)

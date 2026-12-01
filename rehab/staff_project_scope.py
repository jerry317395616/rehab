"""The current assignment scope is independent of credentials and shift coverage."""
from rehab.function_access import requires_supervision, business_functions

import json
from contextlib import contextmanager
from contextvars import ContextVar

import frappe
from frappe.utils import get_datetime, now_datetime

from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.care_masters import RetainedDocument

SCOPE = "Rehab Staff Project Scope"
ITEM = "Rehab Staff Project Scope Item"
INTERN = "Rehab Intern"
MODES = ("Exceptions", "Restricted")
_writing = ContextVar("rehab_staff_scope_write", default=None)


def key(company, therapist):
    return digest([company, therapist])


@contextmanager
def managed_write(name):
    token = _writing.set(name)
    try:
        yield
    finally:
        _writing.reset(token)


def is_managed(parent):
    return bool(parent and _writing.get() == parent)


class StaffProjectScope(RetainedDocument):
    def validate(self):
        identity = key(self.company, self.therapist)
        if _writing.get() != identity or self.scope_key != identity or self.name != identity:
            frappe.throw("人员项目范围只能通过受控维护保存。", frappe.PermissionError)
        if self.scope_mode not in MODES or self.mentor == self.therapist:
            frappe.throw("人员范围方式或带教老师无效。")
        projects = [row.therapy_type for row in self.projects]
        if len(projects) != len(set(projects)) or len(projects) > 1000:
            frappe.throw("治疗项目不得重复，每人最多维护 1000 项。")
        from rehab.staff_project_console import guard_pending
        guard_pending(self, self.get_doc_before_save())


def lock_account(therapist):
    frappe.db.sql("SELECT name FROM tabUser WHERE name=%s FOR UPDATE", (therapist,))


def profile(company, therapist, lock=False):
    name = key(company, therapist)
    if not frappe.db.exists("DocType", SCOPE):
        return None
    found = frappe.db.get_value(SCOPE, name, "name", for_update=lock)
    return frappe.get_doc(SCOPE, found, for_update=lock) if found else None


def can_use_account(therapist, company):
    from rehab.medical_staff import therapist_available

    account = frappe.db.get_value("User", therapist, ["enabled", "user_type"], as_dict=True)
    return bool(account and account.enabled and account.user_type == "System User"
                and "Rehab Therapist" in business_functions(therapist) and _visible_link("Company", company, therapist)
                and therapist_available(therapist, company))


def local_rule(scope, therapy_type):
    if not scope:
        return True
    for row in scope.projects:
        if row.therapy_type == therapy_type:
            return bool(row.allowed)
    return scope.scope_mode != "Restricted"


def mentor_has_project(mentor, company, therapy_type, lock=False, department=None):
    now = now_datetime()
    suffix = " FOR UPDATE" if lock else ""
    shifts = frappe.db.sql(
        """SELECT department,starts_at,ends_at FROM `tabRehab Staff Shift`
           WHERE company=%s AND therapist=%s AND therapy_type=%s AND enabled=1
             AND ends_at>=%s AND COALESCE(credential_reference,'')!='' AND COALESCE(verified_by,'')!=''
             AND (%s IS NULL OR department=%s)
           ORDER BY starts_at,name LIMIT 501""" + suffix, (company, mentor, therapy_type, now, department, department), as_dict=True,
    )
    qualifications = frappe.db.sql(
        """SELECT status,valid_from,valid_to,data_json FROM `tabRehab Admin Record`
           WHERE company=%s AND assigned_to=%s AND kind='qualification' AND status IN ('Active','Revoked')
             AND JSON_UNQUOTE(JSON_EXTRACT(data_json,'$.therapy_type'))=%s ORDER BY name""" + suffix,
        (company, mentor, therapy_type), as_dict=True,
    )
    by_department = {}
    for row in qualifications:
        source_department = json.loads(row.data_json).get("department")
        if department and source_department != department:
            continue
        by_department.setdefault(source_department, []).append(row)
        if row.status == "Active" and row.valid_from and row.valid_to and get_datetime(row.valid_from) <= now <= get_datetime(row.valid_to):
            return True
    for shift in shifts:
        entries = by_department.get(shift.department, [])
        if not entries or any(row.status == "Active" and row.valid_from and row.valid_to
                              and get_datetime(row.valid_from) <= max(now, get_datetime(shift.starts_at))
                              and get_datetime(row.valid_to) >= get_datetime(shift.ends_at) for row in entries):
            return True
    return False


def allowed(therapist, company, therapy_type, lock=False):
    if not therapist or not company or not therapy_type:
        return False
    if lock:
        lock_account(therapist)
    scope = profile(company, therapist, lock)
    if not local_rule(scope, therapy_type):
        return False
    mentor = scope.mentor if scope else None
    if not mentor and not requires_supervision(therapist):
        return True
    if not mentor or not can_use_account(mentor, company) or requires_supervision(mentor):
        return False
    teacher = profile(company, mentor, lock)
    return bool((not teacher or not teacher.mentor) and local_rule(teacher, therapy_type)
                and mentor_has_project(mentor, company, therapy_type, lock))


def assert_allowed(therapist, company, therapy_type, lock=False):
    if not allowed(therapist, company, therapy_type, lock):
        frappe.throw("治疗项目超出该人员当前可执行范围，请核对项目对照或带教范围。")

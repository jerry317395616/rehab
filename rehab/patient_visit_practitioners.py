"""Doctor selection scoped to outpatient registration."""
from typing import NamedTuple

import frappe
from frappe.utils.caching import request_cache

from rehab import charge_access as A, medical_staff as staff
from rehab.assessment_api import _visible_link
from rehab.role_catalog import BOOKING


ENCOUNTER = "Patient Encounter"
DISPLAY = ("practitioner_name", "department", "user_id")


class RegistrarScope(NamedTuple):
    profile: str
    company: str
    departments: tuple[str, ...]

    def includes(self, company, department):
        return company == self.company and department in self.departments


@request_cache
def registrar_scope(user):
    if BOOKING not in A.roles() or not staff.ready():
        return None
    profile = staff._own_scope_profile()
    if not profile:
        return None
    person = frappe.get_doc(staff.TYPE, profile)
    company = staff._owned_company(person)
    if not company or not person.department or person.status != "Active" or not staff._employee_active(person):
        return None
    departments = staff._scope("Medical Department", ENCOUNTER) or {person.department}
    return RegistrarScope(profile, company, tuple(sorted(departments)))


def selection_scope(company, patient):
    if not company or not patient or not (A.can(ENCOUNTER, "create") or A.can(ENCOUNTER, "write")):
        return None
    if "practitioner" not in A.fields(ENCOUNTER, ("practitioner",), "write"):
        return None
    scope = registrar_scope(frappe.session.user)
    return scope if scope and scope.company == company else None


def candidate_names(department, *, scoped=None, keyword="", name=None):
    person = frappe.qb.DocType(staff.TYPE)
    criteria = staff.visit_candidates(department)
    if not staff.ready():
        criteria = person.status == "Active"
        if department:
            criteria &= person.department == department
    if scoped:
        employee = frappe.qb.DocType("Employee")
        employees = frappe.qb.from_(employee).select(employee.name).where(employee.company == scoped.company)
        unbound = person.employee.isnull() | (person.employee == "")
        criteria &= person.department.isin(scoped.departments) & (
            person.employee.isin(employees) | (unbound & (person[staff.COMPANY] == scoped.company))
        )
    if name:
        criteria &= person.name == name
    if keyword:
        pattern = A.like(keyword)
        match = person.name.like(pattern) | person.practitioner_name.like(pattern)
        if not scoped:
            match |= person.user_id.like(pattern)
        criteria &= match
    query = staff.DirectoryReadQuery() if scoped else A.ReadQuery()
    return query.get_query(table=staff.TYPE, filters=criteria, fields=["name"], limit=1 if name else 200,
                           order_by="name", ignore_permissions=False, db_query_compat=True).run(pluck=True)


def eligible(doctor, company, patient, department, scope):
    from frappe.permissions import has_controller_permissions, has_permission

    if (department and department != doctor.department) or not staff.doctor_ok(doctor, company):
        return False
    if not A.can(staff.TYPE, "read", doctor):
        if not scope or not scope.includes(company, doctor.department) or staff._owned_company(doctor) != company:
            return False
        # A projection only for the self-link check. The controller sees the actual doctor.
        if not has_controller_permissions(doctor, "read", user=frappe.session.user) or not has_permission(
            staff.TYPE, "read", doc=staff._permission_view(doctor, scope.profile),
            ignore_share_permissions=True, print_logs=False,
        ):
            return False
    if not _visible_link("Medical Department", doctor.department):
        return False
    return all(_visible_link(dt, name, doctor.user_id) for dt, name in (
        ("Patient", patient), ("Company", company), ("Medical Department", doctor.department),
    ) if name)


def readable_doctor_fields():
    return A.can(staff.TYPE, "read") and set(DISPLAY).issubset(A.fields(staff.TYPE, DISPLAY))


def options(company, patient, department, keyword, *, intake_scope=None):
    if not readable_doctor_fields():
        return []
    scope = selection_scope(company, patient) or intake_scope
    names = candidate_names(department, keyword=keyword)
    if scope and (not department or scope.includes(company, department)):
        names = list(dict.fromkeys([*names, *candidate_names(department, scoped=scope, keyword=keyword)]))
    result = []
    for name in names:
        doctor = frappe.get_doc(staff.TYPE, name)
        if eligible(doctor, company, patient, department, scope):
            result.append(dict(value=name, label=doctor.practitioner_name, department=doctor.department))
            if len(result) == 30:
                break
    return result


def selected(name, company, patient, lock=False):
    if not readable_doctor_fields():
        A.fail("缺少接诊医生字段访问权限。", frappe.PermissionError)
    scope = selection_scope(company, patient)
    if candidate_names("", name=name) or (scope and candidate_names("", scoped=scope, name=name)):
        doctor = frappe.get_doc(staff.TYPE, name, for_update=lock)
        if eligible(doctor, company, patient, "", scope):
            return doctor
    A.fail("请选择本机构授权科室内符合接诊条件的启用医生。", frappe.PermissionError)


class RegisteredEncounterQuery(A.ReadQuery):
    def get_doctype_link_fields(self, doctype=None):
        fields = super().get_doctype_link_fields(doctype)
        if (doctype or self.permission_doctype) == ENCOUNTER:
            return [field for field in fields if field.get("fieldname") != "practitioner"]
        return fields


def encounter_names(filters, *, limit, order_by=None):
    names = A.query(ENCOUNTER, fields=["name"], filters=filters, limit=limit, order_by=order_by)
    scope = registrar_scope(frappe.session.user)
    if not scope:
        return names
    doc = frappe.qb.DocType(ENCOUNTER)
    extra = RegisteredEncounterQuery().get_query(
        table=ENCOUNTER, fields=["name"], filters=filters, limit=limit, order_by=order_by,
        ignore_permissions=False, db_query_compat=True,
    ).where((doc.owner == frappe.session.user) & (doc.company == scope.company)
            & doc.medical_department.isin(scope.departments)).run(as_dict=True)
    return list({row.name: row for row in [*names, *extra]}.values())


def registered_scope(doc, *, creating=False):
    if doc.doctype != ENCOUNTER or doc.inpatient_record or doc.emergency_record:
        return None
    if doc.owner != frappe.session.user and not (creating and doc.is_new() and not doc.owner):
        return None
    scope = registrar_scope(frappe.session.user)
    return scope if scope and scope.includes(doc.company, doc.medical_department) else None


def can_access_encounter(doc, right):
    if A.can(ENCOUNTER, right, doc):
        return True
    if right not in ("read", "create", "write") or not A.can(ENCOUNTER, right):
        return False
    scope = registered_scope(doc, creating=right == "create")
    if not scope:
        return False
    from frappe.permissions import has_controller_permissions, has_permission

    permission_view = frappe.get_doc({**doc.as_dict(), "practitioner": scope.profile})
    if doc.is_new():
        permission_view.set("__islocal", 1)
    return has_controller_permissions(doc, right, user=frappe.session.user) and has_permission(
        ENCOUNTER, right, doc=permission_view, ignore_share_permissions=True, print_logs=False,
    )

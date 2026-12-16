"""Scope outpatient rights supplied by the Rehab Physician role."""
import frappe
from frappe.utils.caching import request_cache

from rehab.role_catalog import PHYSICIAN

ENCOUNTER = "Patient Encounter"


@request_cache
def scope(user, right):
    """None means an independent native role already supplies unrestricted access."""
    roles = set(frappe.get_roles(user))
    if user == "Administrator" or PHYSICIAN not in roles:
        return None
    independent = [row for row in frappe.get_meta(ENCOUNTER).permissions
                   if row.role != PHYSICIAN and row.role in roles and not row.permlevel and row.get(right)]
    if any(not row.if_owner for row in independent):
        return None
    doctors = frappe.get_all("Healthcare Practitioner", filters={"user_id": user, "status": "Active"},
                             pluck="name")
    return doctors, bool(independent)


def encounter_query(user=None, **kwargs):
    user = user or frappe.session.user
    limits = scope(user, "read")
    if limits is None:
        return ""
    doctors, owner = limits
    table = "`tabPatient Encounter`"
    conditions = []
    if doctors:
        names = ", ".join(frappe.db.escape(name) for name in doctors)
        conditions.append(f"({table}.practitioner in ({names}) and coalesce({table}.inpatient_record,'')='' "
                          f"and coalesce({table}.emergency_record,'')='')")
    if owner:
        conditions.append(f"{table}.owner={frappe.db.escape(user)}")
    return "(" + " or ".join(conditions) + ")" if conditions else "1=0"


def encounter_permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    user = user or frappe.session.user
    right = ptype or permission_type or "read"
    if right == "submit":
        from rehab.clinical_job_scope import limits as native_limits

        restricted = native_limits(user, ENCOUNTER, "submit")
        if restricted is None:
            return True
        doctors, owner = restricted

        def permitted(row):
            return bool(
                row
                and (
                    (owner and row.owner == user)
                    or (
                        (row.practitioner, row.company) in doctors
                        and not row.inpatient_record
                        and not row.emergency_record
                    )
                )
            )

        if not permitted(doc) or doc.is_new():
            return False
        original = frappe.db.get_value(
            ENCOUNTER,
            doc.name,
            ("owner", "practitioner", "company", "patient", "inpatient_record", "emergency_record"),
            as_dict=True,
        )
        return permitted(original) and (doc.patient, doc.company, doc.practitioner) == (
            original.patient,
            original.company,
            original.practitioner,
        )
    if right not in ("read", "write", "create"):
        return True
    limits = scope(user, right)
    if limits is None:
        return True
    doctors, owner = limits
    def within_scope(row):
        return bool((owner and row.owner == user) or
                    (row.practitioner in doctors and not row.inpatient_record and not row.emergency_record))

    if not within_scope(doc):
        return False
    if right == "write" and not doc.is_new():
        previous = frappe.db.get_value(ENCOUNTER, doc.name,
            ("owner", "practitioner", "inpatient_record", "emergency_record"), as_dict=True)
        return bool(previous and within_scope(previous))
    return True

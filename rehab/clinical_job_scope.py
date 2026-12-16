"""Extra Healthcare permissions explicitly enabled for a rehabilitation site.

Only a physician's own admissions and visit-linked plans enter this projection.
Native permissions, field access and User Permissions are still checked by Frappe.
"""

import frappe

from rehab.role_catalog import PHYSICIAN
from rehab.system_admin_bootstrap import done

ADMISSION = "Inpatient Record"
PLAN = "Therapy Plan"
ENCOUNTER = "Patient Encounter"
MARKER = "rehab.clinical_job_scope.v1"


def limits(user, doctype, right="read"):
    """Keep independently granted native rights, including owner-only access."""
    if user == "Administrator":
        return None
    roles = set(frappe.get_roles(user))
    if PHYSICIAN not in roles:
        return None
    rows = [
        p
        for p in frappe.get_meta(doctype).permissions
        if p.role in roles and not p.permlevel and p.get(right)
    ]
    if not any(p.role == PHYSICIAN for p in rows):
        return None
    others = [r for r in rows if r.role != PHYSICIAN]
    if any(not r.if_owner for r in others):
        return None
    return _staff(user), bool(others)


def _staff(user):
    from rehab.medical_staff import doctor_ok, _owned_company

    doctors = frappe.get_all(
        "Healthcare Practitioner",
        filters={"user_id": user, "status": "Active", "rehab_staff_kind": "Doctor"},
        fields=[
            "name",
            "status",
            "department",
            "user_id",
            "employee",
            "rehab_staff_kind",
            "rehab_staff_company",
        ],
    )
    return {(r.name, company) for r in doctors if (company := _owned_company(r)) and doctor_ok(r)}


def _condition(doctype, user, restricted):
    if restricted is None:
        return ""
    practitioners, owner = restricted
    table = f"`tab{doctype}`"
    doctor = "primary_practitioner" if doctype == ADMISSION else "practitioner"
    conditions = []
    escape = frappe.db.escape
    if owner:
        conditions.append(f"{table}.owner={escape(user)}")
    for name, company in practitioners:
        own = f"{table}.{doctor}={escape(name)} and {table}.company={escape(company)}"
        if doctype == PLAN:
            # A plan name or a matching patient alone cannot establish a clinical link.
            own += f""" and exists (
                select 1 from `tabRehab Order` ro
                where ro.name={table}.rehab_order and ro.patient={table}.patient
                and ro.company={table}.company and (
                    (ro.care_setting='Outpatient' and coalesce(ro.inpatient_record,'')=''
                     and exists (select 1 from `tabPatient Encounter` pe
                         where pe.name=ro.patient_encounter and pe.practitioner={table}.practitioner
                         and pe.patient=ro.patient and pe.company=ro.company
                         and coalesce(pe.inpatient_record,'')='' and coalesce(pe.emergency_record,'')=''))
                    or (ro.care_setting in ('Inpatient','Bedside') and coalesce(ro.patient_encounter,'')=''
                     and exists (select 1 from `tabInpatient Record` ip
                         where ip.name=ro.inpatient_record and ip.primary_practitioner={table}.practitioner
                         and ip.patient=ro.patient and ip.company=ro.company))
                ))"""
        conditions.append(f"({own})")
    return "(" + " or ".join(conditions) + ")" if conditions else "1=0"


def admission_query(user=None, **kwargs):
    user = user or frappe.session.user
    return _condition(ADMISSION, user, limits(user, ADMISSION))


def plan_query(user=None, **kwargs):
    user = user or frappe.session.user
    return _condition(PLAN, user, limits(user, PLAN))


def _can_read(doc, user):
    restricted = limits(user, doc.doctype)
    if restricted is None:
        return True
    if doc.doctype not in (ADMISSION, PLAN) or not doc.name:
        return False
    condition = _condition(doc.doctype, user, restricted)
    return bool(
        frappe.db.sql(
            f"select name from `tab{doc.doctype}` where name=%s and {condition} limit 1", doc.name
        )
    )


def admission_permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    if (ptype or permission_type or "read") not in ("read", "select", "print", "report", "export"):
        return True
    return _can_read(doc, user or frappe.session.user)


def plan_permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    user = user or frappe.session.user
    action = ptype or permission_type or "read"
    if action == "create":
        restricted = limits(user, PLAN, "create")
        if restricted is None:
            return True
        from rehab.patient_course_console import creating_plan

        return bool(
            creating_plan(user, doc)
            and doc.rehab_order
            and (doc.practitioner, doc.company) in restricted[0]
        )
    if action in ("read", "select", "print", "report", "export"):
        return _can_read(doc, user)
    return True


def verify_task_admission(task, order, lock=False):
    """Verify a single owned task without granting the therapist admission-list access."""
    from rehab.role_catalog import THERAPIST
    from rehab.protocol_permissions import fields_allowed
    from rehab.scheduling_api import task_permission

    if (
        task.assigned_to != frappe.session.user
        or task.get("rehab_group_session")
        or not done(MARKER)
    ):
        return False
    if THERAPIST not in frappe.get_roles() or not task_permission(task, "read"):
        return False
    if not fields_allowed(
        "Rehab Order", {"patient", "company", "care_setting", "inpatient_record"}
    ):
        return False
    # Server-only existence check. Do not return admission contents, dates or other records.
    return bool(
        frappe.db.sql(
            """select 1 from `tabRehab Treatment Task` t
           inner join `tabRehab Order` o on o.name=t.rehab_order and o.patient=t.patient and o.company=t.company
           inner join `tabInpatient Record` ip on ip.name=o.inpatient_record and ip.patient=t.patient and ip.company=t.company
           where t.name=%s and t.assigned_to=%s and t.patient=%s and t.company=%s and o.name=%s
             and ip.name=%s and o.care_setting in ('Inpatient','Bedside') and coalesce(o.patient_encounter,'')=''
             and t.docstatus<2 and o.docstatus<2 and ip.docstatus<2 and t.status!='Cancelled'
           limit 1"""
            + (" for update" if lock else ""),
            (
                task.name,
                frappe.session.user,
                task.patient,
                task.company,
                order.name,
                order.inpatient_record,
            ),
        )
    )


def enable():
    """Site administrator opt-in only. Never invoked by install, login or migration."""
    from frappe.permissions import get_rights, setup_custom_perms
    from rehab.system_admin_bootstrap import mark

    if frappe.session.user != "Administrator":
        frappe.throw("仅站点管理员可启用康复临床岗位权限。", frappe.PermissionError)
    if done(MARKER):
        return {"enabled": True, "changed": []}
    for dt, name in ((PLAN, "plan"), (ADMISSION, "admission")):
        for kind, suffix in (
            ("permission_query_conditions", "query"),
            ("has_permission", "permission"),
        ):
            if f"rehab.clinical_job_scope.{name}_{suffix}" not in frappe.get_hooks(kind).get(
                dt, []
            ):
                frappe.throw("请先加载最新康复应用的权限限制。")
    if "rehab.physician_intake.encounter_permission" not in frappe.get_hooks("has_permission").get(
        ENCOUNTER, []
    ):
        frappe.throw("缺少接诊权限限制。")
    changed = []
    for dt, level, rights in (
        (ENCOUNTER, 0, {"submit"}),
        (PLAN, 0, {"read", "create"}),
        (ADMISSION, 0, {"read"}),
        (ADMISSION, 2, {"read"}),
    ):
        setup_custom_perms(dt)
        target = dict(parent=dt, role=PHYSICIAN, permlevel=level, if_owner=0)
        existing = frappe.get_all("Custom DocPerm", filters=target, pluck="name")
        if len(existing) > 1:
            frappe.throw("发现重复的岗位权限，请先核对。")
        if existing:
            row = frappe.get_doc("Custom DocPerm", existing[0])
            if dt == ENCOUNTER and not (row.read and row.write):
                frappe.throw("开单医师缺少门诊接诊基础授权。")
            if all(row.get(k) for k in rights):
                continue
            row.update(dict.fromkeys(rights, 1))
            row.save()
        else:
            if dt == ENCOUNTER:
                frappe.throw("须先配置开单医师门诊接诊岗位。")
            flags = {r: int(r in rights) for r in get_rights(dt)}
            row = frappe.get_doc(
                dict(
                    doctype="Custom DocPerm",
                    parenttype="DocType",
                    parentfield="permissions",
                    **target,
                    **flags,
                )
            )
            row.insert()
        changed.append([dt, level, sorted(rights)])
    mark(MARKER)
    return {"enabled": True, "changed": changed}

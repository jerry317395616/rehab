"""Extra limits for Rehab business records. No extra Desk or native API privileges."""

import json

import frappe
from rehab.role_catalog import JOBS

COMPANY = "rehab_staff_company"

EVENT = "数据权限"
LOG = "Rehab Role Change"
MODES = ("沿用原授权", "仅本人", "本部门", "本部门及下级", "指定部门", "本机构")
DEFAULT = dict(mode=MODES[0], company="", departments=[])
# Department field, self-responsibility fields. A self rule never substitutes a user for a practitioner.
TARGETS = {
    "Patient Encounter": ("medical_department", ("practitioner",)),
    "Inpatient Record": ("medical_department", ("primary_practitioner",)),
    "Rehab Order": (
        "clinical_department",
        ("requested_by", "assigned_therapist", "clinical_reviewer"),
    ),
    "Rehab Assessment Task": ("department", ("assigned_to", "assigned_by")),
    "Rehab Treatment Task": ("department", ("assigned_to", "scheduled_by")),
    "Rehab Team Dispatch Item": ("department", ("assigned_to", "action_by")),
    "Rehab Staff Roster Plan": ("department", ("owner",)),
    "Rehab Staff Roster Slot": ("department", ("therapist",)),
    "Rehab Staff Shift": ("department", ("therapist",)),
    "Rehab Therapy Team": ("department", ("team_lead",)),
    "Rehab Resource": ("department", ("owner",)),
    "Therapy Session": ("linked_order", ("owner",)),
}


def latest(job, lock=False):
    if not frappe.db.table_exists(LOG):
        return "", DEFAULT
    rows = frappe.db.sql(
        "select name,snapshot from `tabRehab Role Change` where job=%s and event=%s order by creation desc,name desc limit 1"
        + (" for update" if lock else ""),
        (job, EVENT),
        as_dict=True,
    )
    if not rows:
        return "", DEFAULT
    return rows[0].name, json.loads(rows[0].snapshot)["after"]


def identity(user):
    employees = frappe.get_all(
        "Employee",
        filters={"user_id": user, "status": "Active"},
        fields=["name", "company", "department"],
        limit=2,
    )
    profiles = frappe.get_all(
        "Healthcare Practitioner",
        filters={"user_id": user, "status": "Active"},
        fields=["name", "department", COMPANY, "employee"],
        limit=2,
    )
    if len(employees) > 1 or len(profiles) > 1:
        return None
    employee = employees[0] if employees else None
    profile = profiles[0] if profiles else None
    if profile and profile.employee and (not employee or profile.employee != employee.name):
        return None
    orgs = set(
        filter(
            None,
            [employee.company if employee else None, profile.get(COMPANY) if profile else None],
        )
    )
    if len(orgs) != 1:
        return None
    return dict(
        company=next(iter(orgs)),
        hr=employee.department if employee else None,
        medical=profile.department if profile else None,
        practitioner=profile.name if profile else None,
    )


def departments(person, settings):
    company = person["company"]
    mode = settings["mode"]
    if mode == "指定部门":
        return set(settings["departments"]) if settings["company"] == company else set()
    values = {person["medical"]} if person["medical"] else set()
    if not person["hr"]:
        return values
    root = frappe.db.get_value(
        "Department",
        {"name": person["hr"], "company": company, "disabled": 0},
        ["name", "lft", "rgt"],
        as_dict=True,
    )
    if not root:
        return values
    names = [root.name]
    if mode == "本部门及下级":
        names = frappe.get_all(
            "Department",
            filters={
                "company": company,
                "disabled": 0,
                "lft": [">=", root.lft],
                "rgt": ["<=", root.rgt],
            },
            pluck="name",
        )
    mapped = (
        frappe.get_all(
            "Rehab Department Mapping",
            filters={"disabled": 0, "company": company, "department": ["in", names]},
            pluck="medical_department",
        )
        if names
        else []
    )
    return values.union(mapped)


def resolve(user, settings, person):
    mode = settings["mode"]
    if mode == MODES[0]:
        return None
    if not person or mode not in MODES:
        return {}
    org = person["company"]
    if mode == "本机构":
        return dict(company=org)
    if mode == "仅本人":
        return dict(company=org, actor=user, practitioner=person["practitioner"])
    choices = departments(person, settings)
    from rehab.medical_departments import enabled

    valid = sorted(
        n for n in choices if n and frappe.db.exists("Medical Department", n) and enabled(n)
    )
    return dict(company=org, departments=valid) if valid else {}


def restrictions(user=None):
    user = user or frappe.session.user
    if user in ("Guest", "Administrator") or user != frappe.session.user:
        return []
    request = getattr(frappe.local, "request", None)
    cmd = (getattr(frappe.local, "form_dict", None) or {}).get("cmd") or ""
    path = getattr(request, "path", "")
    if not (
        path.startswith(("/api/method/rehab.", "/api/v1/method/rehab.", "/api/v2/method/rehab."))
        or str(cmd).startswith("rehab.")
    ):
        return []
    if request is not None:
        cached = getattr(request, "_rehab_scope_rules", None)
        if cached and cached[0] == user:
            return cached[1]
    configured = [latest(j)[1] for j in set(frappe.get_roles(user)).intersection(JOBS)]
    active = [s for s in configured if s["mode"] != MODES[0]]
    person = identity(user) if active else None
    result = [resolve(user, s, person) for s in active]
    if request is not None:
        request._rehab_scope_rules = (user, result)
    return result


def sql_one(dt, rule, table=None):
    if not rule:
        return "1=0"
    table = table or "`tab" + dt + "`"
    field, owners = TARGETS[dt]
    clauses = [f"{table}.company={frappe.db.escape(rule['company'])}"]
    if field == "linked_order":
        clauses.append(
            f"exists(select 1 from `tabRehab Order` rso where rso.name={table}.rehab_order and rso.patient={table}.patient and "
            + sql_one("Rehab Order", rule, "rso")
            + ")"
        )
    elif "departments" in rule:
        names = ", ".join(frappe.db.escape(n) for n in rule["departments"])
        clauses.append(f"{table}.`{field}` in ({names})")
    elif "actor" in rule:
        key = rule["practitioner"] if field == "medical_department" else rule["actor"]
        if not key:
            return "1=0"
        clauses.append(
            "(" + " or ".join(f"{table}.`{k}`={frappe.db.escape(key)}" for k in owners) + ")"
        )
    return "(" + " and ".join(clauses) + ")"


def query(user=None, doctype=None, **kwargs):
    if doctype not in TARGETS:
        return ""
    return " and ".join(sql_one(doctype, r) for r in restrictions(user))


def matches(doc, rules):
    dt = doc.doctype
    field, owners = TARGETS[dt]
    for rule in rules:
        if not rule or doc.get("company") != rule["company"]:
            return False
        if field == "linked_order":
            order = frappe.db.get_value(
                "Rehab Order",
                {"name": doc.get("rehab_order"), "patient": doc.get("patient")},
                [
                    "company",
                    "clinical_department",
                    "requested_by",
                    "assigned_therapist",
                    "clinical_reviewer",
                ],
                as_dict=True,
            )
            if not order:
                return False
            order.doctype = "Rehab Order"
            if not matches(order, [rule]):
                return False
        elif "departments" in rule and doc.get(field) not in rule["departments"]:
            return False
        elif "actor" in rule:
            key = rule["practitioner"] if field == "medical_department" else rule["actor"]
            if not key or not any(doc.get(k) == key for k in owners):
                return False
    return True


def permission(doc, user=None, **kwargs):
    if doc.doctype not in TARGETS:
        return True
    rules = restrictions(user)
    return not rules or matches(doc, rules)


def guard(doc, method=None):
    if doc.doctype not in TARGETS:
        return
    rules = restrictions()
    if not rules:
        return
    old = doc.get_doc_before_save()
    if not matches(doc, rules) or (old and not matches(old, rules)):
        frappe.throw(
            "该记录超出岗位数据范围，请核对本人的机构、科室及责任分配。", frappe.PermissionError
        )

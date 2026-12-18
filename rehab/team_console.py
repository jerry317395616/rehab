"""Therapy team configuration for the same-origin console."""

from rehab.function_access import business_whitelist
from html import unescape
import re
import frappe
from frappe.utils import getdate
from rehab import charge_access as A, team_catalog as T, roster_console as C
from rehab.roster_permissions import roster_department_scope, department_scope, require_department
from rehab.console_menu import require_workstation
from rehab.scheduling_writes import atomic_task_action, controlled_write


def rights(doc=None):
    writable = set(T.FIELDS).issubset(A.fields(T.TEAM, T.FIELDS, "write")) and set(
        T.CHILD
    ).issubset(A.fields(T.MEMBER, T.CHILD, "write", parent=T.TEAM))
    return dict(
        can_create=writable and A.can(T.TEAM, "create"),
        can_write=writable and A.can(T.TEAM, "write", doc),
    )


def options_for(doctype):
    A.require(doctype, "read")
    return [
        dict(value=r.name, label=r.name)
        for r in A.query(doctype, fields=["name"], order_by="name", limit=None)
    ]


def access(write=False):
    require_workstation(("DocType", T.TEAM))
    T.access(write)


def checked(name, right="read", lock=False):
    doc = A.checked(T.TEAM, name, right, lock)
    require_department(doc.company, doc.department)
    return doc


def member_names(doc):
    users = {
        doc.team_lead,
        *[r.therapist for r in doc.members],
        *[r.mentor for r in doc.members],
    } - {None, ""}
    if department_scope() is not None:
        users.intersection_update(C.department_staff(doc.company, doc.department))
    return C.readable_users(users)


@business_whitelist(allow_guest=True, methods=["GET"])
@roster_department_scope
def get_options():
    access()
    return A.no_store(
        dict(
            **rights(),
            **C.organization_choices(),
            site_today=str(getdate()),
            timezone=frappe.get_system_settings("time_zone"),
        )
    )


@business_whitelist(allow_guest=True, methods=["GET"])
@roster_department_scope
def people(company, department, keyword=""):
    access()
    A.checked("Company", company)
    A.checked("Medical Department", department)
    require_department(company, department)
    from rehab.team_mentoring import eligible_teacher

    team = frappe._dict(company=company, department=department)
    return A.no_store(
        [
            dict(**r, formal=eligible_teacher(team, r["value"]))
            for r in C.people_options(company, department, keyword)
        ]
    )


def labels(names):
    if not names or not A.can("User", "read"):
        return {}
    fields = A.fields("User", ["full_name"])
    return {
        r.name: r.get("full_name") or r.name
        for r in A.query(
            "User", fields=["name", *fields], filters={"name": ["in", list(names)]}, limit=None
        )
    }


def present(doc, detail=False):
    names = member_names(doc)
    value = {k: doc.get(k) for k in T.FIELDS if k != "members"}
    hidden = any(
        r.therapist not in names or r.mentor and r.mentor not in names for r in doc.members
    ) or bool(doc.team_lead and doc.team_lead not in names)
    value.update(
        name=doc.name,
        modified=str(doc.modified),
        leader=names.get(doc.team_lead, "无权查看" if doc.team_lead else "未设置"),
        can_edit=rights(doc)["can_write"] and not hidden,
        hidden_links=hidden,
    )
    today = getdate()
    value["member_count"] = sum(
        getdate(r.valid_from) <= today and (not r.valid_to or getdate(r.valid_to) >= today)
        for r in doc.members
    )
    if detail:
        value["members"] = [
            dict(
                name=r.name,
                **{
                    k: (
                        r.get(k)
                        if k not in ("therapist", "mentor") or not r.get(k) or r.get(k) in names
                        else None
                    )
                    for k in T.CHILD
                },
                person=names.get(r.therapist, "无权查看"),
                mentor_label=names.get(r.mentor),
                ended=bool(r.valid_to and getdate(r.valid_to) < today),
            )
            for r in doc.members
        ]
        for row in value["members"]:
            row["valid_from"] = str(row["valid_from"])
            row["valid_to"] = str(row["valid_to"]) if row["valid_to"] else None
        value["formal_users"] = []
        from rehab.team_mentoring import eligible_teacher

        for r in doc.members:
            if (
                r.therapist in names
                and (not r.valid_to or getdate(r.valid_to) >= today)
                and eligible_teacher(doc, r.therapist)
            ):
                value["formal_users"].append(r.therapist)
    if doc.team_lead and doc.team_lead not in names:
        value["team_lead"] = None
    return value


@business_whitelist(allow_guest=True, methods=["GET"])
@roster_department_scope
def get_teams(
    company="", department="", team_lead="", enabled="", keyword="", current=1, page_size=20
):
    access()
    filters = {}
    scope = department_scope()
    if scope is not None:
        if not scope:
            A.fail("请核对本人所属机构与医疗科室。", frappe.PermissionError)
        require_department(company or scope[0], department or scope[1])
        company, department = scope
    for dt, field, value in (
        ("Company", "company", company),
        ("Medical Department", "department", department),
        ("User", "team_lead", team_lead),
    ):
        if value:
            filters[field] = A.checked(dt, value).name
    if enabled != "":
        filters["enabled"] = A.integer(enabled, 0, 1)
    rows = A.query(
        T.TEAM,
        fields=["name"],
        filters=filters,
        order_by="enabled desc,modified desc,name",
        limit=None,
    )
    term = A.text(keyword, 120, empty=True).casefold()
    if term:

        def found(row):
            doc = frappe.get_doc(T.TEAM, row.name)
            names = member_names(doc)
            return any(
                term in x.casefold() for x in [doc.name, doc.team_name, *names, *names.values()]
            )

        rows = [r for r in rows if found(r)]
    size = A.integer(page_size)
    start = (A.integer(current, 1, 1000000) - 1) * size
    return A.no_store(
        dict(
            data=[present(frappe.get_doc(T.TEAM, r.name)) for r in rows[start : start + size]],
            total=len(rows),
            success=True,
        )
    )


@business_whitelist(allow_guest=True, methods=["GET"])
@roster_department_scope
def get_team(name):
    access()
    return A.no_store(present(checked(name), True))


@business_whitelist(allow_guest=True, methods=["GET"])
@roster_department_scope
def get_history(name):
    access()
    checked(name)
    rows = frappe.get_all(
        "Comment",
        filters={"reference_doctype": T.TEAM, "reference_name": name, "comment_type": "Edit"},
        fields=["name", "creation", "owner", "content"],
        order_by="creation desc",
        limit_page_length=100,
    )
    return A.no_store(
        [
            dict(
                name=r.name,
                creation=r.creation,
                actor=r.owner,
                content=unescape(re.sub("<[^>]+>", "", r.content or "")),
            )
            for r in rows
        ]
    )


@business_whitelist(allow_guest=True, methods=["GET"])
@roster_department_scope
def member_projects(name, therapist):
    access()
    doc = checked(name)
    if therapist not in member_names(doc) or not any(r.therapist == therapist for r in doc.members):
        A.fail("请选择本组成员。")
    from rehab.staff_project_console import get_profile

    return get_profile(doc.company, therapist)


def note(value, label, required=False):
    from rehab.assessment_rules import validate_note

    try:
        return validate_note(value or "", label, required=required, maximum=1000)
    except ValueError as error:
        A.fail(str(error))


def prepare(doc, data):
    def person(user):
        if department_scope() is None:
            return A.checked("User", user).name
        if user not in local:
            A.fail("仅可选择本科室的治疗人员。", frappe.PermissionError)
        return user

    require_department(data.get("company"), data.get("department"))
    local = (
        C.department_staff(data["company"], data["department"])
        if department_scope() is not None
        else None
    )
    for dt, field in (("Company", "company"), ("Medical Department", "department")):
        doc.set(field, A.checked(dt, data.get(field)).name)
    doc.team_name = A.text(data.get("team_name"))
    doc.notes = note(data.get("notes"), "备注")
    doc.enabled = A.switch(data.get("enabled"))
    doc.team_lead = person(data["team_lead"]) if data.get("team_lead") else None
    members = data.get("members")
    if not isinstance(members, list) or not 1 <= len(members) <= 100:
        A.fail("治疗组须有 1 至 100 条成员记录。")
    old = {r.name: r for r in doc.members}
    updated, used = [], set()
    for raw in members:
        raw = A.payload(
            raw, ("name", "therapist", "member_role", "mentor", "valid_from", "valid_to")
        )
        name = raw.get("name")
        if name and (name not in old or name in used):
            A.fail("成员记录无效或重复。")
        used.add(name) if name else None
        therapist = person(raw.get("therapist"))
        mentor = person(raw["mentor"]) if raw.get("mentor") else None
        updated.append(
            dict(
                name=name,
                therapist=therapist,
                public_alias=old[name].public_alias
                if name
                else "成员" + frappe.generate_hash(length=8),
                member_role=A.text(raw.get("member_role")),
                mentor=mentor,
                valid_from=A.text(raw.get("valid_from"), 10),
                valid_to=A.text(raw.get("valid_to"), 10, empty=True) or None,
            )
        )
    doc.set("members", updated)
    return doc


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
@roster_department_scope
def save_team(data):
    from rehab.team_changes import process

    return process(data, confirm=True)


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
@roster_department_scope
def preview(data):
    from rehab.team_changes import process

    return process(data, confirm=False)

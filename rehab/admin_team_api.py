"""Authorized department and therapy-team directories for system administration."""
from rehab.function_access import business_whitelist

import json
from collections import defaultdict
from datetime import timedelta

import frappe
from frappe.utils import get_datetime, getdate, now_datetime

from rehab import admin_api as admin
from rehab.admin_policy import RECORD
from rehab.admin_policy import identifier
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import validate_note
from rehab.care_catalog import check_version, rule
from rehab.care_rules import parse_object
from rehab.permissions import is_manager
from rehab.planning_masters import TEAM_MEMBER_ROLES, current
from rehab.planning_rules import day
from rehab.scheduling_writes import atomic_task_action, controlled_write
from rehab.staff_project_scope import profile
from rehab.team_mentoring import is_intern

TEAM = "Rehab Therapy Team"


def access(company=None, write=False):
    from rehab.staff_project_api import access as personnel_access
    personnel_access(company, write=write)


@business_whitelist(methods=["GET"])
def departments():
    access()
    if not frappe.has_permission("Medical Department", "read"):
        return []
    return frappe.get_list("Medical Department", pluck="name", order_by="name asc", page_length=0)


@business_whitelist(methods=["GET"])
def directory(company=None, department=None, team_lead=None):
    access(company)
    if not frappe.has_permission(TEAM, "read"):
        return []
    filters = {key: rule(identifier, value, label) for key, value, label in (
        ("company", company, "机构"), ("department", department, "科室"), ("team_lead", team_lead, "组长"),
    ) if value}
    rows = frappe.get_list(
        TEAM, filters=filters, fields=["name", "team_name", "enabled", "department", "team_lead"],
        order_by="team_name asc, name asc", page_length=501,
    )
    if len(rows) > 500:
        frappe.throw("治疗组超过 500 个，请先选择所属机构。")
    return rows


@business_whitelist(methods=["GET"])
def options():
    access()
    return dict(companies=frappe.get_list("Company", fields=["name as value", "name as label"], limit_page_length=0),
                departments=departments(), can_edit=is_manager() and frappe.has_permission(TEAM, "create"))


@business_whitelist(methods=["GET"])
def people(company, search=""):
    from rehab.staff_project_api import choices
    return choices(company, "staff", search)


def read_edit(name, expected):
    access(write=True)
    team = current(TEAM, rule(identifier, name, "治疗组"), lock=True)
    access(team.company, write=True)
    team.check_permission("write")
    check_version(team, expected)
    return team


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def save_team(values, name=None, expected=None):
    values = rule(parse_object, values, "治疗组")
    company = rule(identifier, values.get("company"), "机构")
    department = rule(identifier, values.get("department"), "科室")
    lead = rule(identifier, values.get("team_lead"), "组长")
    access(company, write=True)
    title = rule(validate_note, values.get("team_name"), "治疗组名称", required=True, maximum=140)
    if name:
        team = read_edit(name, expected)
        if (team.company, team.department) != (company, department):
            frappe.throw("已有治疗组的机构和科室不可改写。")
    else:
        team = frappe.get_doc(dict(doctype=TEAM, company=company, department=department, enabled=1))
        team.append("members", dict(therapist=lead, public_alias="成员01", member_role="Member", valid_from=getdate()))
    team.team_name = title
    team.team_lead = lead
    team.save()
    return dict(name=team.name, version=str(team.modified))


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def change_member(name, expected, action, values=None, member=None):
    if action not in ("add", "edit", "remove"):
        frappe.throw("成员维护操作无效。")
    team = read_edit(name, expected)
    if not team.enabled:
        frappe.throw("请在启用的治疗组中维护成员。")
    row = next((child for child in team.members if child.name == member), None) if action != "add" else None
    if action != "add" and not row:
        frappe.throw("成员记录已变化，请刷新后核对。")
    today = getdate()
    if row and row.valid_to and getdate(row.valid_to) < today:
        frappe.throw("历史成员关系保留供查阅。")
    if action == "remove":
        if row.therapist == team.team_lead and getdate(row.valid_from) <= today:
            frappe.throw("请先指定新的组长。")
        if getdate(row.valid_from) >= today:
            team.remove(row)
        else:
            row.valid_to = today - timedelta(days=1)
    else:
        values = rule(parse_object, values, "成员内容")
        alias = rule(validate_note, values.get("public_alias"), "大屏人员代号", required=True, maximum=40)
        role = values.get("member_role")
        if role not in TEAM_MEMBER_ROLES:
            frappe.throw("成员角色无效。")
        until = rule(day, values["valid_to"]) if values.get("valid_to") else None
        if action == "add":
            therapist = rule(identifier, values.get("therapist"), "治疗师")
            start = rule(day, values.get("valid_from"))
            if start < today:
                frappe.throw("新增成员的生效日期须为今天或以后。")
            if not _visible_link("Medical Department", team.department, therapist):
                admin.deny("该治疗师没有本组科室权限。")
            row = team.append("members", dict(therapist=therapist, valid_from=start))
        row.update(dict(public_alias=alias, member_role=role, valid_to=until))
        if "mentor" in values:
            row.mentor = rule(identifier, values["mentor"], "带教老师") if values["mentor"] else None
    team.save()
    return dict(name=team.name, version=str(team.modified))


@business_whitelist(methods=["GET"])
def detail(name, company=None):
    access(company)
    team = current(TEAM, name)
    access(team.company)
    if company and company != team.company:
        admin.deny("所选治疗组不属于当前机构。")

    accounts = {member.therapist for member in team.members if member.therapist}
    practitioners = {}
    people = {}
    if accounts:
        # The roster already establishes the user's relation to this authorized team.
        people = {
            row.name: row.full_name
            for row in frappe.get_all("User", filters={"name": ["in", sorted(accounts)]},
                                     fields=["name", "full_name"], limit_page_length=0)
        }
        if frappe.has_permission("Healthcare Practitioner", "read"):
            for row in frappe.get_list(
                "Healthcare Practitioner",
                filters={"user_id": ["in", sorted(accounts)], "department": team.department},
                fields=["name", "practitioner_name", "user_id"], order_by="name asc", page_length=0,
            ):
                if row.get("user_id"):
                    practitioners[row.name] = row
    by_user = {}
    for row in practitioners.values():
        by_user.setdefault(row.user_id, row)

    today = getdate()
    members = []
    membership = defaultdict(list)
    person_names = {}
    for member in team.members:
        practitioner = by_user.get(member.therapist)
        person = people.get(member.therapist) or member.public_alias
        if practitioner and practitioner.get("practitioner_name"):
            person = practitioner.practitioner_name
        person_names[member.therapist] = person
        membership[member.therapist].append((member.valid_from, member.valid_to))
        membership_status = "当前成员"
        if member.valid_from and getdate(member.valid_from) > today:
            membership_status = "尚未生效"
        elif member.valid_to and getdate(member.valid_to) < today:
            membership_status = "已结束"
        members.append(dict(
            name=member.name, person=person, therapist=member.therapist, practitioner=practitioner.name if practitioner else None,
            member_role=member.member_role or "Member", is_lead=member.therapist==team.team_lead and membership_status=="当前成员",
            public_alias=member.public_alias, valid_from=member.valid_from,
            valid_to=member.valid_to, status=membership_status, mentor=member.mentor, mentor_name=people.get(member.mentor),
            is_intern=is_intern(member.therapist, profile(team.company, member.therapist)),
        ))

    qualifications = []
    now = now_datetime()
    subjects = accounts | set(practitioners)
    if subjects:
        subject_params = ", ".join(["%s"] * len(subjects))
        # The admin record is intentionally private. Use the same explicit module
        # and institution authorization as its single-record endpoint.
        candidates = frappe.db.sql(
            f"""
            SELECT name, assigned_to, status, valid_from, valid_to, data_json
            FROM `tab{RECORD}`
            WHERE module_code='01' AND kind='qualification' AND company=%s AND department=%s
                AND (assigned_to IN ({subject_params})
                     OR JSON_UNQUOTE(JSON_EXTRACT(data_json, '$.staff')) IN ({subject_params}))
            ORDER BY modified DESC, name ASC
            """,
            (team.company, team.department, *sorted(subjects), *sorted(subjects)),
            as_dict=True,
        )
        for row in candidates:
            data = json.loads(row.data_json or "{}")
            staff = data.get("staff") or row.assigned_to
            practitioner = practitioners.get(staff) or by_user.get(staff)
            account = practitioner.user_id if practitioner else staff
            if account not in accounts:
                continue
            status = row.status
            if status == "Active":
                if row.valid_to and get_datetime(row.valid_to) < now:
                    status = "Expired"
                elif row.valid_from and get_datetime(row.valid_from) > now:
                    status = "Scheduled"
            qualifications.append(dict(
                name=row.name,
                person=(practitioner.get("practitioner_name") if practitioner else None) or people.get(account),
                therapy_type=data.get("therapy_type"),
                evidence_reference=data.get("evidence_reference"),
                valid_from=row.valid_from, valid_to=row.valid_to, status=status, source="人员资质档案",
            ))
    if accounts and frappe.has_permission("Rehab Staff Shift", "read"):
        shifts = frappe.get_list(
            "Rehab Staff Shift",
            filters={"company": team.company, "department": team.department,
                     "therapist": ["in", sorted(accounts)], "verified_by": ["is", "set"],
                     "credential_reference": ["is", "set"]},
            fields=["name", "therapist", "therapy_type", "credential_reference", "starts_at", "ends_at", "enabled"],
            order_by="starts_at desc, name asc", page_length=0,
        )
        latest = {}
        for shift in shifts:
            if not shift.starts_at or not shift.ends_at:
                continue
            start, end = getdate(shift.starts_at), getdate(shift.ends_at)
            if not any(
                (not valid_from or getdate(valid_from) <= start) and (not valid_to or getdate(valid_to) >= end)
                for valid_from, valid_to in membership[shift.therapist]
            ):
                continue
            key = shift.therapist, shift.therapy_type, shift.credential_reference
            status = ("停用" if not shift.enabled else "Expired" if get_datetime(shift.ends_at) < now
                      else "Scheduled" if get_datetime(shift.starts_at) > now else "Active")
            priority = {"Active": 3, "Scheduled": 2, "Expired": 1, "停用": 0}[status]
            if key not in latest or priority > latest[key][0]:
                latest[key] = (priority, dict(
                    name=shift.name, person=person_names[shift.therapist], therapy_type=shift.therapy_type,
                    evidence_reference=shift.credential_reference, valid_from=shift.starts_at,
                    valid_to=shift.ends_at, status=status, source="班次资质核验",
                ))
        qualifications.extend(value for _, value in latest.values())
    return dict(
        team=dict(name=team.name, title=team.team_name, company=team.company, department=team.department,
                  team_lead=team.team_lead, lead_name=person_names.get(team.team_lead), version=str(team.modified),
                  enabled=team.enabled, can_edit=bool(is_manager() and team.has_permission("write"))),
        members=members, qualifications=qualifications,
    )

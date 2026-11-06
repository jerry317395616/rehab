"""Authorized department and therapy-team directories for system administration."""

import json
from collections import defaultdict

import frappe
from frappe.utils import get_datetime, getdate, now_datetime

from rehab import admin_api as admin
from rehab.admin_policy import RECORD
from rehab.planning_masters import current

TEAM = "Rehab Therapy Team"


@frappe.whitelist(methods=["GET"])
def departments():
    admin.authority("01")
    if not frappe.has_permission("Medical Department", "read"):
        return []
    return frappe.get_list("Medical Department", pluck="name", order_by="name asc", page_length=0)


@frappe.whitelist(methods=["GET"])
def directory(company=None):
    admin.authority("01", company=company)
    if not frappe.has_permission(TEAM, "read"):
        return []
    filters = {"company": company} if company else {}
    rows = frappe.get_list(
        TEAM, filters=filters, fields=["name", "team_name", "enabled"],
        order_by="team_name asc, name asc", page_length=501,
    )
    if len(rows) > 500:
        frappe.throw("治疗组超过 500 个，请先选择所属机构。")
    return rows


@frappe.whitelist(methods=["GET"])
def detail(name, company=None):
    admin.authority("01", company=company)
    team = current(TEAM, name)
    authority = admin.authority("01", company=team.company)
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
            name=member.name, person=person, practitioner=practitioner.name if practitioner else None,
            public_alias=member.public_alias, valid_from=member.valid_from,
            valid_to=member.valid_to, status=membership_status,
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
                  enabled=team.enabled, can_edit=bool(authority["admin"] and team.has_permission("write"))),
        members=members, qualifications=qualifications,
    )

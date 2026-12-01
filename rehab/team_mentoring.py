"""Resolve and retain the responsible mentor without substituting for the performer."""
from rehab.function_access import requires_supervision

import frappe
from frappe.utils import getdate

from rehab.assessment_api import _visible_link
from rehab.staff_project_scope import can_use_account, local_rule, mentor_has_project, profile


def is_intern(user, scope=None):
    return requires_supervision(user) or bool(scope and scope.mentor)


def active_member(team, user, start, end):
    return next((
        row for row in team.members
        if row.therapist == user and getdate(row.valid_from) <= start
        and (not row.valid_to or getdate(row.valid_to) >= end)
    ), None)


def eligible_teacher(team, user):
    return bool(can_use_account(user, team.company) and not is_intern(user, profile(team.company, user))
                and _visible_link("Medical Department", team.department, user))


def assigned_teacher(team, student, start, end):
    member = active_member(team, student, start, end)
    teacher = member.get("mentor") if member else None
    mentor = active_member(team, teacher, start, end) if teacher else None
    return teacher if mentor and mentor.member_role == "Mentor" else None


def validate_relationships(team, today):
    for student in team.members:
        teacher = student.get("mentor")
        if not teacher or student.valid_to and getdate(student.valid_to) < today:
            continue
        if not is_intern(student.therapist, profile(team.company, student.therapist)):
            frappe.throw("只有实习成员可以设置组内带教老师。")
        begins = max(today, getdate(student.valid_from))
        mentor = active_member(team, teacher, begins, begins)
        if teacher == student.therapist or not mentor or mentor.member_role != "Mentor" or not eligible_teacher(team, teacher):
            frappe.throw("组内带教老师须为本组有效的正式治疗师，组内角色须为带教老师。")


def booking_mentor(team, user, therapy_type, start, end, lock=False):
    if not is_intern(user, profile(team.company, user, lock)):
        return None, None
    teacher = assigned_teacher(team, user, getdate(start), getdate(end))
    if not teacher or not eligible_teacher(team, teacher):
        return None, "实习治疗师在本组缺少覆盖该时段的有效带教关系，请在治疗组管理中指定带教老师。"
    if not local_rule(profile(team.company, teacher), therapy_type) or not mentor_has_project(
        teacher, team.company, therapy_type, lock, department=team.department
    ):
        return None, "所选带教老师缺少本次治疗项目的有效执行资格。"
    return teacher, None


def for_booking(team, user, therapy_type, start, end, lock=False):
    teacher, error = booking_mentor(team, user, therapy_type, start, end, lock)
    if error:
        frappe.throw(error)
    return teacher


def execution_snapshot(task, actual_start):
    scope = profile(task.company, task.assigned_to, lock=True)
    if not is_intern(task.assigned_to, scope):
        return {}
    if task.get("therapy_team"):
        from rehab.planning_masters import current

        team = current("Rehab Therapy Team", task.therapy_team, lock=True)
        teacher = for_booking(team, task.assigned_to, task.therapy_type, actual_start, task.ends_at, lock=True)
    else:
        # Ungrouped assignments retain the institution's existing project mentor.
        teacher = scope.mentor if scope else None
    if not teacher:
        frappe.throw("实习治疗师须关联有效的带教老师后才能登记执行。")
    return dict(mentor=teacher, mentor_name=frappe.db.get_value("User", teacher, "full_name")
                or "工作人员姓名未登记")

"""Private team management and an intentionally minimal public course projection."""
import json
import frappe
from frappe.utils import now_datetime, get_datetime, today
from rehab.live_rules import COURSE, GRANT, content, canonical, digest
from rehab.discipline_sources import read_project, read_work, team_role, can_manage, deny
from rehab.assistant_sources import access_fields
from rehab.knowledge_permissions import staff
from rehab.permissions import is_manager
from rehab.protocol_api import checked
from rehab.patient_portal_rules import text


def parsed(course):
    value = checked(content, course.content_json)
    if course.content_json != canonical(value) or course.content_digest != digest(value):
        frappe.throw('课程介绍摘要校验失败。')
    if any(str(course.get(k) or '') != str(value[k]) for k in ('project', 'work', 'title', 'starts_at', 'ends_at', 'audience', 'review_due_on')):
        frappe.throw('课程介绍与当前发布字段不一致。')
    return value


def read(name, lock=False):
    name = checked(text, name, '直播课程编号')
    course = frappe.get_doc(COURSE, name, for_update=lock)
    project = read_project(course.project, lock)
    access_fields(COURSE)
    if project.company != course.company:
        deny()
    value = parsed(course)
    if value['work']:
        work, parent = read_work(value['work'])
        if parent.name != project.name or work.kind != 'LiveService':
            deny('直播课程须关联同项目的直播服务任务。')
    return course, project


def editor(course, project):
    return bool(can_manage(project) or (team_role(project) == 'Editor' and course.created_by == frappe.session.user))


def reviewer(project, user=None):
    user = user or frappe.session.user
    return bool(staff(user) and (is_manager(user) or team_role(project, user) in ('Coordinator', 'Reviewer')))


def public_eligible(course):
    """No public access to team, original sources, staff IDs or unpublished text."""
    if course.status not in ('Approved', 'Live', 'Ended') or not course.reviewed_by or not course.reviewed_at:
        return False
    if not course.review_due_on or str(course.review_due_on) < today():
        return False
    parent = frappe.db.get_value('Rehab Discipline Project', course.project, ['company', 'status'], as_dict=True)
    return bool(parent and parent.company == course.company and parent.status in ('Active', 'Closed'))


def may_watch(course):
    if not public_eligible(course):
        return False
    if course.audience == 'Public':
        return True
    user = frappe.session.user
    if user == 'Guest' or not frappe.db.get_value('User', user, 'enabled'):
        return False
    if frappe.db.exists(GRANT, {'course': course.name, 'user': user, 'status': 'Active', 'valid_until': ['>=', today()]}):
        return True
    # Current course-team staff may preview. This does not add viewers to the team.
    try:
        read(course.name)
        return True
    except (frappe.PermissionError, frappe.ValidationError):
        return False


def watch(name, playback=False):
    name = checked(text, name, '直播课程编号')
    course = frappe.get_doc(COURSE, name)
    if not may_watch(course):
        deny('课程尚未发布、已撤回，或当前账号不在有效观看名单中。')
    parsed(course)
    if playback:
        if course.status == 'Live':
            if not course.last_segment_at or (now_datetime() - get_datetime(course.last_segment_at)).total_seconds() > 45:
                frappe.throw('直播信号尚未接通或已中断，请稍后重试。')
        elif course.status != 'Ended' or not course.replay_reviewed_by or not course.replay_reviewed_at:
            deny('直播尚未开始，或回放尚未审核开放。')
    return course

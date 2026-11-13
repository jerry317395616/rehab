"""Native-permission therapy team configuration, without dispatch side effects."""
import frappe
from frappe.utils import getdate
from rehab import charge_access as A
from rehab.assessment_api import _query_for, _visible_link
from rehab.planning_rules import member_at, normalize_members

TEAM = "Rehab Therapy Team"
MEMBER = "Rehab Therapy Team Member"
FIELDS = ("team_name", "display_label", "company", "department", "team_lead", "enabled", "members", "notes")
CHILD = ("therapist", "public_alias", "member_role", "mentor", "valid_from", "valid_to")


def query(user=None):
    user = user or frappe.session.user
    if user == "Guest":
        return "1=0"
    try:
        return "company in (" + _query_for("Company", user) + ") and department in (" + _query_for("Medical Department", user) + ")"
    except frappe.PermissionError:
        return "1=0"


def permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    user = user or frappe.session.user
    if user == "Guest" or (ptype or permission_type or "read") not in ("read", "select", "write", "create"):
        return False
    if not all(_visible_link(dt, doc.get(key), user) for dt, key in (("Company", "company"), ("Medical Department", "department"))):
        return False
    return True  # Frappe also requires native DocPerm; hooks can only restrict it.


def access(write=False):
    A.require(TEAM, "read")
    right = "write" if write else "read"
    if not set(FIELDS).issubset(A.fields(TEAM, FIELDS, right)) or not set(CHILD).issubset(A.fields(MEMBER, CHILD, right, parent=TEAM)):
        A.fail("缺少治疗组或成员字段权限。", frappe.PermissionError)


def validate_master(doc):
    A.require(TEAM, "create" if doc.is_new() else "write", doc)
    for dt, key in (("Company", "company"), ("Medical Department", "department")):
        if not _visible_link(dt, doc.get(key)):
            A.fail("没有所选机构或医疗科室的读取权限。", frappe.PermissionError)
    if doc.docstatus:
        A.fail("治疗组通过启用状态管理，不能直接作废。")
    doc.team_name = A.text(doc.team_name)
    old, today = doc.get_doc_before_save(), getdate()
    if old:
        frappe.db.sql("select name from `tabRehab Therapy Team` where name=%s for update nowait", doc.name)
        if (doc.company, doc.department) != (old.company, old.department):
            A.fail("已有治疗组的机构和科室不能改写，请新建配置保留历史。")
        previous, current = {r.name: r for r in old.members}, {r.name: r for r in doc.members}
        if set(previous) - set(current):
            A.fail("已保存的成员记录须保留，请设置结束日期办理退组。")
        for name, row in previous.items():
            updated = current[name]
            if any(str(row.get(k) or "") != str(updated.get(k) or "") for k in ("therapist", "public_alias", "valid_from")):
                A.fail("已保存成员的人员、开始日期和公开别名不能改写。")
            if row.valid_to and getdate(row.valid_to) < today and any(str(row.get(k) or "") != str(updated.get(k) or "") for k in CHILD):
                A.fail("已结束的成员记录不能改写，请新增成员有效期。")
    try:
        members = normalize_members([r.as_dict() for r in doc.members])
    except ValueError as error:
        A.fail(str(error))
    from rehab.staff_project_scope import can_use_account
    from rehab.team_mentoring import assigned_teacher, eligible_teacher, validate_relationships
    previous_names = {r.name for r in old.members} if old else set()
    for row in doc.members:
        if row.member_role not in ("Member", "Coordinator", "Mentor"):
            A.fail("治疗组成员角色无效。")
        if row.name not in previous_names and getdate(row.valid_from) < today:
            A.fail("新增成员的开始日期不能早于今天。")
        if row.valid_to and getdate(row.valid_to) < today:
            continue
        if not can_use_account(row.therapist, doc.company) or not _visible_link("Medical Department", doc.department, row.therapist):
            A.fail("成员须为有本机构、科室权限的有效康复治疗师。")
        if row.member_role == "Mentor" and not eligible_teacher(doc, row.therapist):
            A.fail("带教老师须为具有本组科室权限的正式治疗师。")
    validate_relationships(doc, today)
    if doc.enabled and (not doc.team_lead or not member_at(members, doc.team_lead, today) or not eligible_teacher(doc, doc.team_lead)):
        A.fail("启用的治疗组须指定当前在组的正式治疗师担任组长。")
    if not old:
        return
    tasks = frappe.db.sql("select assigned_to,starts_at,ends_at from `tabRehab Treatment Task` where therapy_team=%s and status in ('Scheduled','Accepted') order by name for update nowait", doc.name, as_dict=True)
    if tasks and not doc.enabled:
        A.fail("仍有未关闭治疗任务使用此治疗组，请先处理任务再停用。")
    for task in tasks:
        first, last = getdate(task.starts_at), getdate(task.ends_at)
        if not all(member_at(members, task.assigned_to, at) for at in (first, last)):
            A.fail("成员调整会影响已有未关闭任务，请先处理对应任务。")
        teacher = assigned_teacher(old, task.assigned_to, first, last)
        if teacher and teacher != assigned_teacher(doc, task.assigned_to, first, last):
            A.fail("带教调整会影响已有未关闭任务，请先处理对应任务。")
    changed = doc.team_lead != old.team_lead or not doc.enabled or any(
        any(str(r.get(k) or "") != str(next(v for v in doc.members if v.name == r.name).get(k) or "") for k in ("valid_to", "mentor", "member_role")) for r in old.members
    )
    if changed and frappe.db.sql("select name from `tabRehab Team Dispatch Item` where origin_team=%s and status in ('Pending','Returned') order by name for update nowait", doc.name):
        A.fail("治疗组仍有未办结派工记录，请先处理，再调整组长、成员或停用。")

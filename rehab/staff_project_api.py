"""Company-scoped administration for personnel and treatment project relations."""
from rehab.function_access import requires_supervision, business_whitelist

import frappe
from frappe.utils import cint, get_datetime, now_datetime

from rehab import admin_api as admin
from rehab import staff_project_scope as scope
from rehab.admin_policy import identifier
from rehab.assessment_api import _query_for, _visible_link
from rehab.assessment_rules import validate_note
from rehab.care_catalog import rule
from rehab.care_rules import parse_object
from rehab.permissions import is_manager
from rehab.scheduling_writes import atomic_task_action, controlled_write


def access(company=None, write=False):
    actor = frappe.db.get_value("User", frappe.session.user, ["enabled", "user_type"], as_dict=True)
    if not actor or not actor.enabled or actor.user_type != "System User":
        admin.deny()
    if not is_manager():
        admin.authority("01", company=company)
    if write and not is_manager():
        admin.deny("只有康复管理者可以维护项目对照。")
    if company and not _visible_link("Company", company):
        admin.deny("不在当前机构授权范围内。")


@business_whitelist(methods=["GET"])
def options():
    access()
    return dict(
        companies=frappe.get_list("Company", fields=["name as value", "name as label"], order_by="name", limit_page_length=0),
        can_edit=is_manager(),
    )


def search_pattern(search):
    term = rule(validate_note, search, "查询词", maximum=100)
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


@business_whitelist(methods=["GET"])
def choices(company, kind, search="", active_only=0):
    company = rule(identifier, company, "机构")
    access(company)
    pattern = search_pattern(search)
    if kind == "project":
        from rehab.project_availability import FIELD, enabled
        filters = [["Therapy Type", key, "like", pattern] for key in ("name", "therapy_type")] if search.strip() else None
        rows = frappe.get_list("Therapy Type", fields=["name", "therapy_type", "disabled", FIELD], or_filters=filters,
                               order_by="therapy_type,name", limit_page_length=100)
        return [dict(value=row.name, label=row.therapy_type or row.name)
                for row in rows if not cint(active_only) or enabled(row)][:50]
    if kind != "staff":
        frappe.throw("查询类型无效。")
    rows = frappe.db.sql(
        """SELECT DISTINCT u.name,u.full_name FROM tabUser u
           JOIN `tabHas Role` r ON r.parent=u.name AND r.parenttype='User'
           WHERE r.role='Rehab Therapist' AND u.enabled=1 AND u.user_type='System User'
             AND (u.full_name LIKE %s OR u.name LIKE %s)
           ORDER BY u.full_name,u.name LIMIT 501""", (pattern, pattern), as_dict=True,
    )
    return [dict(value=row.name, label=row.full_name or row.name)
            for row in rows if scope.can_use_account(row.name, company)][:50]


@business_whitelist(methods=["GET"])
def directory(company, therapist="", therapy_type="", page=1, page_size=20):
    company = rule(identifier, company, "机构")
    access(company)
    where = ["pairs.therapy_type IN (" + _query_for("Therapy Type", frappe.session.user).replace("%", "%%") + ")"]
    now = now_datetime()
    params = [company, company, now, company, now, now, company]
    if therapist:
        where.append("pairs.therapist=%s")
        params.append(rule(identifier, therapist, "治疗师"))
    if therapy_type:
        where.append("pairs.therapy_type=%s")
        params.append(rule(identifier, therapy_type, "治疗项目"))
    query = f"""
        WITH direct AS (
            SELECT p.therapist, i.therapy_type, 'Scope' AS source
            FROM `tab{scope.SCOPE}` p JOIN `tab{scope.ITEM}` i
              ON i.parent=p.name AND i.parenttype='{scope.SCOPE}' AND i.parentfield='projects'
            WHERE p.company=%s
            UNION
            SELECT therapist,therapy_type,'Shift'
            FROM `tabRehab Staff Shift`
            WHERE company=%s AND enabled=1 AND ends_at>=%s
              AND COALESCE(verified_by,'')!='' AND COALESCE(credential_reference,'')!=''
            UNION
            SELECT assigned_to,JSON_UNQUOTE(JSON_EXTRACT(data_json,'$.therapy_type')),'Qualification'
            FROM `tabRehab Admin Record`
            WHERE company=%s AND kind='qualification' AND status='Active'
              AND valid_from<=%s AND valid_to>=%s
        ), inherited AS (
            SELECT p.therapist,d.therapy_type,'Mentor' AS source
            FROM `tab{scope.SCOPE}` p JOIN direct d ON d.therapist=p.mentor
            WHERE p.company=%s AND d.source IN ('Shift','Qualification')
        ), links AS (
            SELECT * FROM direct UNION SELECT * FROM inherited
        ), pairs AS (
            SELECT therapist,therapy_type,GROUP_CONCAT(DISTINCT source ORDER BY source) AS sources
            FROM links GROUP BY therapist,therapy_type
        )
        SELECT pairs.therapist,pairs.therapy_type,pairs.sources,
               u.full_name AS person,t.therapy_type AS project
        FROM pairs JOIN tabUser u ON u.name=pairs.therapist
        JOIN `tabTherapy Type` t ON t.name=pairs.therapy_type
        WHERE {" AND ".join(where)}
    """
    size = max(1, min(cint(page_size) or 20, 50))
    rows = frappe.db.sql(query + " ORDER BY u.full_name,pairs.therapist,t.therapy_type,pairs.therapy_type LIMIT %s OFFSET %s",
                         (*params, size, (max(1, cint(page)) - 1) * size), as_dict=True)
    total = frappe.db.sql("SELECT COUNT(*) FROM (" + query + ") directory_rows", params)[0][0]
    profiles = {}
    for row in rows:
        if row.therapist not in profiles:
            profiles[row.therapist] = scope.profile(company, row.therapist)
        profile = profiles[row.therapist]
        explicit = next((entry for entry in profile.projects if entry.therapy_type == row.therapy_type), None) if profile else None
        row.update(name=scope.key(row.therapist, row.therapy_type), company=company,
                   status=("Removed" if explicit and not explicit.allowed else
                           "Allowed" if scope.allowed(row.therapist, company, row.therapy_type) else "Restricted"),
                   modified=str(profile.modified) if profile else None, sources=row.sources.split(","))
    return dict(rows=rows, total=total)


def label(doctype, name, field):
    return dict(value=name, label=frappe.db.get_value(doctype, name, field) or name)


@business_whitelist(methods=["GET"])
def detail(company, therapist):
    company = rule(identifier, company, "机构")
    therapist = rule(identifier, therapist, "治疗师")
    access(company)
    doc = scope.profile(company, therapist)
    if not doc and not scope.can_use_account(therapist, company):
        admin.deny("该人员没有当前机构的治疗师关联。")
    projects = [row.therapy_type for row in doc.projects if row.allowed] if doc else []
    if any(not _visible_link("Therapy Type", name) for name in projects):
        admin.deny("当前账号无法读取该人员的完整业务范围。")
    return dict(company=company, therapist=therapist, person=label("User", therapist, "full_name"),
                scope_mode=doc.scope_mode if doc else "Exceptions",
                mentor=doc.mentor if doc else None,
                mentor_choice=label("User", doc.mentor, "full_name") if doc and doc.mentor else None,
                projects=[label("Therapy Type", name, "therapy_type") for name in projects],
                version=str(doc.modified) if doc else None)


def edit(company, therapist, expected):
    company = rule(identifier, company, "机构")
    therapist = rule(identifier, therapist, "治疗师")
    access(company, write=True)
    scope.lock_account(therapist)
    doc = scope.profile(company, therapist, lock=True)
    if (doc and (not expected or get_datetime(expected) != get_datetime(doc.modified))) or (not doc and expected):
        frappe.throw("人员项目范围已变化，请刷新后重试。", frappe.TimestampMismatchError)
    return doc or frappe.get_doc(dict(doctype=scope.SCOPE, scope_key=scope.key(company, therapist),
                                      company=company, therapist=therapist, scope_mode="Exceptions"))


def require_project(project, grant):
    project = rule(identifier, project, "治疗项目")
    if not _visible_link("Therapy Type", project):
        admin.deny("没有所选治疗项目的权限。")
    if grant:
        from rehab.project_availability import require_active
        require_active([project])
    return project


def set_project(doc, project, value):
    row = next((item for item in doc.projects if item.therapy_type == project), None)
    if row:
        row.allowed = value
    else:
        doc.append("projects", dict(therapy_type=project, allowed=value))


def save(doc, note):
    doc.change_reason = rule(validate_note, note, "变更原因", required=True, maximum=1000)
    with scope.managed_write(doc.scope_key):
        doc.save(ignore_permissions=True)


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def change_project(company, therapist, therapy_type, action, note, expected=None):
    if action not in ("allow", "remove"):
        frappe.throw("项目操作无效。")
    doc = edit(company, therapist, expected)
    grant = action == "allow"
    project = require_project(therapy_type, grant)
    if (grant or doc.is_new()) and not scope.can_use_account(doc.therapist, doc.company):
        admin.deny("请选择当前机构启用的康复治疗师。")
    set_project(doc, project, int(grant))
    save(doc, note)
    return dict(version=str(doc.modified), allowed=scope.allowed(doc.therapist, doc.company, project))


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def configure(values, expected=None):
    values = rule(parse_object, values, "业务范围")
    doc = edit(values.get("company"), values.get("therapist"), expected)
    if not scope.can_use_account(doc.therapist, doc.company):
        admin.deny("请选择当前机构启用的康复治疗师。")
    mode = values.get("scope_mode")
    if mode not in scope.MODES:
        frappe.throw("范围方式无效。")
    mentor = rule(identifier, values["mentor"], "带教老师") if values.get("mentor") else None
    if not mentor and requires_supervision(doc.therapist):
        frappe.throw("实习人员须设置同机构的带教老师。")
    if mentor:
        teacher = scope.profile(doc.company, mentor, lock=True)
        if mentor == doc.therapist or not scope.can_use_account(mentor, doc.company) or requires_supervision(mentor) or teacher and teacher.mentor:
            frappe.throw("带教老师须为同机构启用的非实习治疗师。")
    projects = values.get("projects", [])
    if not isinstance(projects, list) or len(projects) > 1000:
        frappe.throw("治疗项目清单无效。")
    previous = {row.therapy_type for row in doc.projects if row.allowed}
    chosen = {require_project(project, project not in previous) for project in projects}
    for project in previous - chosen:
        require_project(project, False)
        set_project(doc, project, 0)
    for project in chosen:
        set_project(doc, project, 1)
    doc.scope_mode = mode
    doc.mentor = mentor
    save(doc, values.get("note"))
    return detail(doc.company, doc.therapist)

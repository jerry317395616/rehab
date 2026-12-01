"""Ant Design workspace for the native, versioned TCM template catalogue."""
from rehab.function_access import business_whitelist

import frappe
from frappe.utils import cint

from rehab import care_catalog as catalog
from rehab.admin_policy import identifier
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import validate_note
from rehab.care_rules import care_operation, parse_object, TYPES
from rehab.permissions import is_manager
from rehab.project_tcm import configured, visible_categories
from rehab.project_availability import FIELD as AVAILABILITY_FIELD, enabled as project_enabled, require_active
from rehab.scheduling_writes import controlled_write
from rehab.screening_api import atomic

TEMPLATE = "Rehab Clinical Template"
STATES = ("Draft", "Published", "Superseded", "Withdrawn", "Discarded")
FIELDS = ("field_key", "field_label", "value_type", "is_required", "unit", "use_bounds",
          "minimum_value", "maximum_value", "choices")
HEADERS = ("name", "template_title", "company", "therapy_type", "category", "status", "revision",
           "previous_template", "modified")


def can_access():
    return bool(is_manager() or catalog.can_review("TCM"))


def require_access(write=False):
    catalog.require_access()
    if not can_access() or write and not is_manager():
        frappe.throw("仅康复管理者和临床审核人员可办理模板业务。", frappe.PermissionError)


def require_project(name):
    if not _visible_link("Therapy Type", name):
        frappe.throw("治疗项目不在授权范围内。", frappe.PermissionError)


def read(name, lock=False):
    doc = frappe.get_doc(TEMPLATE, catalog.rule(identifier, name, "模板"), for_update=lock)
    if doc.kind != "TCM":
        frappe.throw("所选模板不属于中医专项字段模板。")
    doc.check_permission("read")
    catalog.require_company(doc.company)
    require_project(doc.therapy_type)
    return doc


@business_whitelist(methods=["GET"])
def options():
    require_access()
    companies = frappe.get_list("Company", fields=["name as value", "name as label"], limit_page_length=0)
    projects = frappe.get_list("Therapy Type", fields=["name as value", "therapy_type as label", "disabled", AVAILABILITY_FIELD],
                               order_by="therapy_type,name", limit_page_length=0)
    for row in projects:
        row.disabled = not project_enabled(row)
        row.pop(AVAILABILITY_FIELD, None)
    categories = visible_categories()
    return dict(companies=companies, projects=projects,
                categories=[dict(value=row.name, label=row.category_name, company=row.company, disabled=not row.enabled)
                            for row in categories.values()], can_create=is_manager())


@business_whitelist(methods=["GET"])
def directory(company="", therapy_type="", status="", search="", page=1, page_size=20):
    require_access()
    companies = frappe.get_list("Company", pluck="name", limit_page_length=0)
    projects = frappe.get_list("Therapy Type", pluck="name", limit_page_length=0)
    if company:
        catalog.require_company(company)
    if therapy_type:
        require_project(therapy_type)
    if status and status not in STATES:
        frappe.throw("模板状态无效。")
    if not companies or not projects:
        return dict(rows=[], total=0)
    criteria = {"kind": "TCM", "company": company or ["in", companies],
                "therapy_type": therapy_type or ["in", projects], "status": status or ["!=", "Discarded"]}
    term = catalog.rule(validate_note, search or "", "检索词", maximum=100)
    if term:
        criteria["template_title"] = ["like", "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"]
    size = max(1, min(cint(page_size) or 20, 50))
    rows = frappe.get_list(TEMPLATE, filters=criteria, fields=list(HEADERS), order_by="modified desc,name desc",
                          limit_start=(max(1, cint(page)) - 1) * size, limit_page_length=size)
    total = frappe.get_list(TEMPLATE, filters=criteria, fields=[{"COUNT": "name", "as": "total"}], order_by=None)
    cats = visible_categories({row.category for row in rows if row.category})
    for row in rows:
        row.category_name = cats[row.category].category_name if row.category in cats else None
    return dict(rows=rows, total=total[0].total if total else 0)


@business_whitelist(methods=["GET"])
def detail(name):
    require_access()
    doc = read(name)
    draft = doc.status == "Draft"
    can_edit = draft and is_manager() and doc.has_permission("write")
    out = {key: doc.get(key) for key in HEADERS}
    out.update(clinical_reference=doc.clinical_reference, review_note=doc.review_note, reviewed_at=doc.reviewed_at,
               reviewed_by_name=frappe.db.get_value("User", doc.reviewed_by, "full_name") if doc.reviewed_by else None,
               form_fields=[{key: row.get(key) for key in FIELDS} for row in doc.form_fields],
               can_edit=can_edit, can_discard=can_edit,
               can_clone=doc.status in ("Published", "Superseded", "Withdrawn") and is_manager(),
               can_publish=draft and catalog.can_review("TCM"),
               can_withdraw=doc.status in ("Published", "Superseded") and catalog.can_review("TCM"))
    return out


@business_whitelist(methods=["POST"])
@atomic
@controlled_write
def save(values, name=None, expected_modified=None):
    require_access(write=True)
    values = catalog.rule(parse_object, values, "表单内容")
    company = catalog.rule(identifier, values.get("company"), "机构")
    project = catalog.rule(identifier, values.get("therapy_type"), "治疗项目")
    category = catalog.rule(identifier, values.get("category"), "中医分类")
    catalog.require_company(company)
    require_project(project)
    rows = values.get("form_fields")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 100 or any(not isinstance(row, dict) for row in rows):
        frappe.throw("表单须包含 1 至 100 个有效采集字段。")
    if any(row.get("value_type") not in TYPES for row in rows):
        frappe.throw("表单包含不支持的字段类型。")
    frappe.db.sql("SELECT name FROM `tabTherapy Type` WHERE name=%s FOR UPDATE", (project,))
    if name:
        doc = read(name, lock=True)
        doc.check_permission("write")
        catalog.check_version(doc, expected_modified)
        if doc.status != "Draft" or (doc.company, doc.therapy_type) != (company, project):
            frappe.throw("只能编辑原机构与项目下的草稿。")
    else:
        require_active([project], lock=True)
        doc = frappe.get_doc(dict(doctype=TEMPLATE, kind="TCM", company=company, therapy_type=project))
    binding = configured([project], lock=True).get(project, {}).get(company)
    if binding and binding != category:
        frappe.throw("表单分类须与该机构的治疗项目标签一致。")
    visible = visible_categories({category}, {company}).get(category)
    if not visible or not visible.enabled:
        frappe.throw("请选择当前机构启用的中医分类。")
    doc.category = category
    doc.template_title = catalog.rule(validate_note, values.get("template_title"), "表单名称", required=True, maximum=140)
    doc.clinical_reference = catalog.rule(validate_note, values.get("clinical_reference") or "", "院内表单依据", maximum=4000)
    doc.set("form_fields", [{key: row.get(key) for key in FIELDS if key in row} for row in rows])
    doc.save()
    return detail(doc.name)


@business_whitelist(methods=["POST"])
@atomic
@controlled_write
def transition(name, expected_modified, action, note=""):
    require_access()
    doc = read(name)
    if action == "publish":
        catalog.publish_template(doc.name, expected_modified, note)
    elif action == "withdraw":
        catalog.withdraw_template(doc.name, expected_modified, note)
    elif action == "clone":
        require_access(write=True)
        doc = read(name, lock=True)
        catalog.check_version(doc, expected_modified)
        if doc.status not in ("Published", "Superseded", "Withdrawn"):
            frappe.throw("请从已审核版本复制为新草稿。")
        return detail(catalog.clone_template(doc.name)["name"])
    elif action == "discard":
        require_access(write=True)
        doc = read(name, lock=True)
        doc.check_permission("write")
        catalog.check_version(doc, expected_modified)
        if doc.status != "Draft":
            frappe.throw("只能作废未发布草稿。")
        reason = catalog.rule(validate_note, note, "作废原因", required=True, maximum=2000)
        with care_operation("template_status"):
            doc.status = "Discarded"
            doc.review_note = reason
            doc.save()
    else:
        frappe.throw("模板操作无效。")
    return detail(doc.name)

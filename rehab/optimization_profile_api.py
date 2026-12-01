"""Department scheduling rules, with a frozen snapshot for each optimization run."""
from rehab.function_access import business_whitelist

import json
from contextvars import ContextVar

import frappe
from frappe.utils import cint

from rehab import optimization_profile_rules as config_rules
from rehab import staff_project_api, staff_project_scope
from rehab.admin_policy import canonical
from rehab.assessment_api import _query_for, _visible_link
from rehab.assessment_rules import validate_note
from rehab.care_catalog import check_version, rule
from rehab.care_masters import RetainedDocument
from rehab.care_rules import parse_object
from rehab.optimization_rules import identifier
from rehab.permissions import is_manager
from rehab.scheduling_api import _order
from rehab.scheduling_writes import controlled_write

PROFILE = "Rehab Optimization Rule"
ROUTE = "/12/17"
_operation = ContextVar("rehab_optimization_profile", default=None)
HEADERS = ("name", "rule_title", "company", "department", "enabled", "revision", "modified", "status_reason")
RESOURCE_TYPES = {"rooms": "Room", "equipment": "Equipment"}


def deny():
    frappe.throw("当前岗位、机构或科室无权维护智能排程规则。", frappe.PermissionError)


def access(company=None, department=None):
    from rehab.admin_role_api import restricted_menu_paths

    if not is_manager():
        deny()
    paths = restricted_menu_paths()
    if paths is not None and ROUTE not in paths:
        deny()
    if company and not _visible_link("Company", company) or department and not _visible_link("Medical Department", department):
        deny()


class RuleDocument(RetainedDocument):
    def validate(self):
        if _operation.get() != "save" or self.docstatus:
            deny()

    def on_trash(self):
        if _operation.get() != "delete":
            deny()
        if self.enabled or frappe.db.exists("Rehab Scheduling Run", {"optimization_rule": self.name}):
            frappe.throw("已有方案引用的规则须保留。未使用的规则停用后可删除。")


def read(name, lock=False):
    access()
    doc = frappe.get_doc(PROFILE, rule(identifier, name, "排程规则"), for_update=lock)
    access(doc.company, doc.department)
    return doc


def public(doc):
    return {**{key: doc.get(key) for key in HEADERS}, "modified": str(doc.modified)}


def detail_data(doc):
    configuration = json.loads(doc.configuration)
    choices = {"staff": [staff_project_api.label("User", name, "full_name")
                         for name in configuration["staff"]]}
    for key in RESOURCE_TYPES:
        choices[key] = [staff_project_api.label("Rehab Resource", name, "resource_name")
                        for name in configuration[key] if _visible_link("Rehab Resource", name)]
    return dict(public(doc), configuration=configuration, choices=choices)


def validate_resources(config, company, department):
    if any(not staff_project_scope.can_use_account(name, company) for name in config["staff"]):
        frappe.throw("候选人员须为本机构已启用的康复治疗师。")
    for key, kind in RESOURCE_TYPES.items():
        for name in config[key]:
            resource = frappe.db.get_value("Rehab Resource", name, ["company", "department", "resource_type", "enabled"], as_dict=True)
            if (not _visible_link("Rehab Resource", name) or not resource or not resource.enabled
                    or (resource.company, resource.department, resource.resource_type) != (company, department, kind)):
                frappe.throw(f"候选{config_rules.POOLS[key]}须属于该机构和科室，且处于启用状态。")


@business_whitelist(methods=["GET"])
def options():
    access()
    return dict(
        companies=frappe.get_list("Company", fields=["name as value", "name as label"], order_by="name", limit_page_length=0),
        departments=frappe.get_list("Medical Department", fields=["name as value", "name as label"], order_by="name", limit_page_length=0),
    )


@business_whitelist(methods=["GET"])
def choices(company, department, kind, search=""):
    if not company or not department:
        return []
    access(company, department)
    if kind == "staff":
        return staff_project_api.choices(company, "staff", search, active_only=1)
    if kind not in RESOURCE_TYPES:
        frappe.throw("资源类型无效。")
    filters = dict(company=company, department=department, resource_type=RESOURCE_TYPES[kind], enabled=1)
    pattern = staff_project_api.search_pattern(search)
    return frappe.get_list("Rehab Resource", filters=filters, fields=["name as value", "resource_name as label"],
                           or_filters={"name": ["like", pattern], "resource_name": ["like", pattern]},
                           order_by="resource_name,name", limit_page_length=50)


@business_whitelist(methods=["GET"])
def directory(company="", department="", search="", enabled=None, page=1, page_size=20):
    access(company, department)
    where = [f"p.{field} IN (" + _query_for(dt, frappe.session.user).replace("%", "%%") + ")"
             for dt, field in (("Company", "company"), ("Medical Department", "department"))]
    args = []
    for key, value in (("company", company), ("department", department)):
        if value:
            where.append(f"p.{key}=%s")
            args.append(value)
    if search:
        where.append("p.rule_title LIKE %s")
        args.append(staff_project_api.search_pattern(search))
    if enabled not in (None, ""):
        if str(enabled) not in ("0", "1"):
            frappe.throw("启用状态无效。")
        where.append("p.enabled=%s")
        args.append(cint(enabled))
    clause = f"FROM `tab{PROFILE}` p WHERE " + " AND ".join(where)
    size = max(1, min(cint(page_size) or 20, 100))
    offset = (max(1, cint(page)) - 1) * size
    columns = ",".join(f"p.{key}" for key in HEADERS)
    used = "EXISTS (SELECT 1 FROM `tabRehab Scheduling Run` r WHERE r.optimization_rule=p.name)"
    rows = frappe.db.sql(f"SELECT {columns},{used} AS used {clause} ORDER BY p.modified DESC,p.name LIMIT %s OFFSET %s",
                         (*args, size, offset), as_dict=True)
    return dict(rows=[dict(public(row), can_delete=not row.enabled and not row.used) for row in rows],
                total=frappe.db.sql("SELECT COUNT(*) " + clause, args)[0][0])


@business_whitelist(methods=["GET"])
def detail(name):
    return detail_data(read(name))


def store(doc):
    token = _operation.set("save")
    try:
        doc.save(ignore_permissions=True)
    finally:
        _operation.reset(token)
    return detail_data(doc)


@business_whitelist(methods=["POST"])
@controlled_write
def save(values, name=None, expected=None):
    access()
    values = rule(parse_object, values, "排程规则")
    if set(values) - {"rule_title", "company", "department", "configuration"}:
        frappe.throw("规则包含未知字段。")
    company = rule(identifier, values.get("company"), "机构")
    department = rule(identifier, values.get("department"), "科室")
    access(company, department)
    title = rule(validate_note, values.get("rule_title"), "规则名称", required=True, maximum=140)
    config = rule(config_rules.normalize, values.get("configuration"))
    validate_resources(config, company, department)
    if name:
        doc = read(name, lock=True)
        check_version(doc, expected)
        if (doc.company, doc.department) != (company, department):
            frappe.throw("已建规则的机构和科室不能更改。")
    else:
        doc = frappe.get_doc(dict(doctype=PROFILE, company=company, department=department, enabled=0, revision=0))
    configuration = canonical(config)
    if doc.rule_title == title and doc.configuration == configuration:
        return detail_data(doc)
    doc.update(dict(rule_title=title, configuration=configuration, revision=(doc.revision or 0) + 1))
    return store(doc)


@business_whitelist(methods=["POST"])
@controlled_write
def set_enabled(name, expected, enabled, reason):
    doc = read(name, lock=True)
    check_version(doc, expected)
    if str(enabled) not in ("0", "1"):
        frappe.throw("启用状态无效。")
    reason = rule(validate_note, reason, "启停原因", required=True, maximum=500)
    enabled = cint(enabled)
    if doc.enabled == enabled:
        return detail_data(doc)
    if enabled:
        validate_resources(json.loads(doc.configuration), doc.company, doc.department)
    doc.update(dict(enabled=enabled, status_reason=reason, revision=doc.revision + 1))
    return store(doc)


@business_whitelist(methods=["POST"])
@controlled_write
def delete(name, expected):
    doc = read(name, lock=True)
    check_version(doc, expected)
    token = _operation.set("delete")
    try:
        doc.delete(ignore_permissions=True)
    finally:
        _operation.reset(token)
    return {"name": name}


@business_whitelist(methods=["GET"])
def applicable(rehab_order):
    from rehab.optimization_api import planner

    planner()
    order = _order(rehab_order, planning=True)
    fields = ("name", "rule_title", "revision", "modified")
    return [{**row, "modified": str(row.modified)} for row in frappe.get_all(PROFILE,
            filters=dict(company=order.company, department=order.clinical_department, enabled=1),
            fields=list(fields), order_by="rule_title,name", limit_page_length=0)]


def resolve(name, version, requests):
    doc = frappe.get_doc(PROFILE, rule(identifier, name, "排程规则"), for_update=True)
    for request in requests:
        order = _order(request["rehab_order"], planning=True)
        if (doc.company, doc.department) != (order.company, order.clinical_department):
            frappe.throw("所选排程规则不适用于该机构和科室的医嘱。", frappe.PermissionError)
    if not doc.enabled:
        frappe.throw("所选排程规则已停用，请刷新后重新选择。")
    check_version(doc, version)
    return {**public(doc), "configuration": json.loads(doc.configuration)}

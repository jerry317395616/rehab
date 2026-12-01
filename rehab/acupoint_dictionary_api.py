"""Maintenance for the native, organization-scoped acupuncture dictionary."""
from rehab.function_access import business_whitelist

import json

import frappe
from frappe.utils import cint, now_datetime

from rehab import care_catalog as catalog
from rehab.admin_policy import identifier
from rehab.assessment_rules import validate_note
from rehab.care_rules import care_operation, parse_object
from rehab.permissions import is_manager
from rehab.protocol_permissions import fields_allowed
from rehab.scheduling_writes import controlled_write
from rehab.screening_api import atomic

DT = "Rehab Acupoint"
KINDS = ("Meridian", "Body", "Ear")
HEADERS = ("name", "company", "entry_kind", "standard_code", "entry_name", "meridian", "location",
           "meridian_course", "related_zangfu", "clinical_effects", "pinyin", "enabled", "modified", "archived_at")
DETAILS = ("aliases", "source_reference", "source_version", "reviewed_by", "reviewed_at",
           "review_note", "archive_note")


def can_access():
    return bool((is_manager() or catalog.can_review("TCM")) and frappe.has_permission(DT, "read"))


def require_access(write=False):
    catalog.require_access()
    if not can_access() or write and not is_manager():
        frappe.throw("只有康复管理人员和临床审核人员可访问字典维护。", frappe.PermissionError)
    if not fields_allowed(DT, set(HEADERS + DETAILS) - {"name", "modified"}):
        frappe.throw("缺少字典字段读取权限。", frappe.PermissionError)


def read(name, lock=False):
    doc = frappe.get_doc(DT, catalog.rule(identifier, name, "词条"), for_update=lock)
    doc.check_permission("read")
    catalog.require_company(doc.company)
    return doc


def pattern(term):
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def kind_filter(entry_kind):
    if entry_kind not in KINDS:
        frappe.throw("词条分类无效。")
    return entry_kind


@business_whitelist(methods=["GET"])
def options():
    require_access()
    companies = frappe.get_list("Company", fields=["name as value", "name as label"], order_by="name",
                                limit_page_length=0)
    return dict(companies=companies, can_create=is_manager() and frappe.has_permission(DT, "create"))


@business_whitelist(methods=["GET"])
def meridians(company, search=""):
    require_access()
    catalog.require_company(company)
    term = catalog.rule(validate_note, search, "经络检索词", maximum=100)
    alternatives = [[DT, field, "like", pattern(term)] for field in ("standard_code", "entry_name", "pinyin")] if term else None
    rows = frappe.get_list(DT, filters={"company": company, "entry_kind": "Meridian", "archived_at": ["is", "not set"]},
                          or_filters=alternatives, fields=["name", "entry_name", "standard_code"],
                          order_by="standard_code,name", limit_page_length=50)
    return [dict(value=row.name, label=f"{row.entry_name} · {row.standard_code}") for row in rows]


@business_whitelist(methods=["GET"])
def directory(entry_kind, company="", status="", search="", standard_code="", pinyin="", location="",
              clinical_effects="", page=1, page_size=20):
    require_access()
    filters = {"entry_kind": kind_filter(entry_kind)}
    if company:
        catalog.require_company(company)
        filters["company"] = company
    else:
        companies = frappe.get_list("Company", pluck="name", limit_page_length=0)
        if not companies:
            return dict(rows=[], total=0)
        filters["company"] = ["in", companies]
    if status not in ("", "enabled", "inactive", "archived"):
        frappe.throw("词条状态无效。")
    filters["archived_at"] = ["is", "set" if status == "archived" else "not set"]
    if status in ("enabled", "inactive"):
        filters["enabled"] = int(status == "enabled")
    for field, value, label in (("standard_code", standard_code, "编码"), ("pinyin", pinyin, "拼音"),
                                ("location", location, "部位"), ("clinical_effects", clinical_effects, "主治功效")):
        term = catalog.rule(validate_note, value, label, maximum=100)
        if term:
            filters[field] = ["like", pattern(term)]
    term = catalog.rule(validate_note, search, "关键词", maximum=100)
    alternatives = [[DT, field, "like", pattern(term)] for field in
                    ("entry_name", "aliases", "pinyin", "standard_code", "location", "clinical_effects",
                     "meridian_course", "related_zangfu")] if term else None
    size = max(1, min(cint(page_size) or 20, 50))
    rows = frappe.get_list(DT, filters=filters, or_filters=alternatives, fields=list(HEADERS),
                          order_by="standard_code asc,name asc", limit_start=(max(1, cint(page)) - 1) * size,
                          limit_page_length=size)
    total = frappe.get_list(DT, filters=filters, or_filters=alternatives,
                            fields=[{"COUNT": "name", "as": "total"}], order_by=None)
    parent_names = {row.meridian for row in rows if row.meridian}
    if parent_names:
        parents = frappe.get_list(DT, filters={"name": ["in", list(parent_names)], "company": filters["company"]},
                                 fields=["name", "entry_name"], limit_page_length=0)
        names = {parent.name: parent.entry_name for parent in parents}
        for row in rows:
            row.meridian_name = names.get(row.meridian)
    return dict(rows=rows, total=total[0].total if total else 0)


@business_whitelist(methods=["GET"])
def detail(name):
    require_access()
    doc = read(name)
    result = {key: doc.get(key) for key in HEADERS + DETAILS if key != "reviewed_by"}
    if doc.meridian:
        parent = read(doc.meridian)
        result.update(meridian_name=parent.entry_name, meridian_code=parent.standard_code)
    editable = bool(not doc.enabled and not doc.archived_at and is_manager() and doc.has_permission("write"))
    result.update(can_edit=editable, can_delete=editable, can_review=not doc.archived_at and catalog.can_review("TCM"),
                  reviewed_by_name=frappe.db.get_value("User", doc.reviewed_by, "full_name") if doc.reviewed_by else None)
    return result


def content_fields(kind):
    if kind == "Meridian":
        return (("meridian_course", "循行描述", 2000), ("related_zangfu", "所属脏腑", 140))
    return (("location", "对应耳区" if kind == "Ear" else "穴位部位", 1000),
            ("clinical_effects", "主治功效", 2000))


@business_whitelist(methods=["POST"])
@atomic
@controlled_write
def save(values, name=None, expected_modified=None):
    require_access(write=True)
    values = catalog.rule(parse_object, values, "词条内容")
    kind = kind_filter(values.get("entry_kind"))
    company = catalog.rule(identifier, values.get("company"), "所属机构")
    code = catalog.rule(validate_note, values.get("standard_code"), "标准或扩展编码", required=True, maximum=40).upper()
    catalog.require_company(company)
    if name:
        doc = read(name, lock=True)
        catalog.check_version(doc, expected_modified)
        if doc.enabled or doc.archived_at or (doc.company, doc.entry_kind, doc.standard_code) != (company, kind, code):
            frappe.throw("只能修改同一机构、分类和编码下未启用的词条。")
    else:
        doc = frappe.get_doc(dict(doctype=DT, company=company, entry_kind=kind, standard_code=code))
    for field, label, maximum in (("entry_name", "词条名称", 140), ("source_reference", "来源及授权依据", 1000),
                                  ("source_version", "来源版本", 140), *content_fields(kind)):
        doc.set(field, catalog.rule(validate_note, values.get(field), label, required=True, maximum=maximum))
    for field, label, maximum in (("pinyin", "拼音", 140), ("aliases", "别名", 500)):
        doc.set(field, catalog.rule(validate_note, values.get(field) or "", label, maximum=maximum))
    if kind == "Body":
        doc.meridian = catalog.rule(identifier, values["meridian"], "所属经络") if values.get("meridian") else None
    doc.save()
    return detail(doc.name)


def treatment_reference(doc):
    # Record writers hold the same point row lock while creating their snapshot.
    # A locking read sees their committed result even if this request read earlier.
    path = "$." + json.dumps(doc.name)
    return frappe.db.sql(
        """SELECT name FROM `tabRehab Clinical Record`
           WHERE company=%s AND JSON_CONTAINS_PATH(IF(JSON_VALID(point_snapshots),point_snapshots,'{}'),'one',%s)
           LIMIT 1 FOR UPDATE""", (doc.company, path),
    ) or frappe.db.sql(
        """SELECT name FROM `tabRehab Specialty Record`
           WHERE company=%s AND kind='TCMPoints' AND JSON_CONTAINS(IF(JSON_VALID(content_json),content_json,'{}'),%s,'$.points')
           LIMIT 1 FOR UPDATE""", (doc.company, json.dumps({"point": doc.name})),
    )


@business_whitelist(methods=["POST"])
@atomic
@controlled_write
def transition(name, expected_modified, action, note):
    require_access(write=action == "archive")
    doc = read(name, lock=True)
    catalog.check_version(doc, expected_modified)
    if doc.archived_at:
        frappe.throw("该词条已删除。")
    note = catalog.rule(validate_note, note, "操作依据", required=True, maximum=2000)
    if action in ("approve", "disable"):
        if not catalog.can_review("TCM"):
            frappe.throw("只有临床审核人员可启停词条。", frappe.PermissionError)
        if bool(doc.enabled) == (action == "approve"):
            frappe.throw("词条当前状态不允许此操作。")
        if action == "approve":
            for field, label, maximum in content_fields(doc.entry_kind):
                catalog.rule(validate_note, doc.get(field) or "", label, required=True, maximum=maximum)
        catalog.review_dictionary(name, expected_modified, int(action == "approve"), note)
    elif action == "archive":
        doc.check_permission("write")
        if doc.enabled:
            frappe.throw("请先由临床审核人员停用该词条。")
        if doc.entry_kind == "Meridian" and frappe.db.sql(
            """SELECT name FROM `tabRehab Acupoint` WHERE meridian=%s AND archived_at IS NULL LIMIT 1 FOR UPDATE""",
            (doc.name,),
        ):
            frappe.throw("经络已有在用体穴关联，不能删除。")
        if doc.entry_kind != "Meridian" and treatment_reference(doc):
            frappe.throw("穴位已被治疗记录引用，不能删除。")
        with care_operation("dictionary_archive"):
            doc.archived_at = now_datetime()
            doc.archived_by = frappe.session.user
            doc.archive_note = note
            doc.save()
    else:
        frappe.throw("字典操作无效。")
    return detail(doc.name)

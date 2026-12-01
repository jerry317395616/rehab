"""Maintain order templates and the native clinical treatment catalogue."""
from rehab.function_access import business_whitelist

import math
import re
from uuid import uuid4

import frappe
from frappe.utils import cint

from rehab import admin_api as admin
from rehab import project_availability as availability, project_tcm
from rehab.project_equipment import category_options, category_reference, settings_name
from rehab.admin_policy import RECORD, canonical, controlled, identifier

ORDER = "order_item"
THERAPY = "Therapy Type"
SETTINGS = "therapy_item_settings"
COMBINATIONS = "therapy_combinations"
COMBINATION_NAME = "THERAPY-COMBINATIONS"
PAGE_SIZE = 20
TERM = ("Long Term", "Temporary")


def access(catalog, write=False):
    if catalog not in ("order", "therapy"):
        frappe.throw("项目目录无效。")
    actor = admin.authority("03", write=write)
    if not actor["admin"]:
        admin.deny("仅系统目录管理员可访问项目管理。")
    return actor


def template_row(row):
    data = admin.parsed(row.data_json, {})
    return dict(data, name=row.name, label=row.title, enabled=row.status == "Active", version=str(row.modified))


def therapy_row(row, settings=None):
    settings = settings or {}
    return dict(
        name=row.name, label=settings.get("display_label") or row.therapy_type,
        code=row.item_code, duration=cint(row.default_duration),
        description=row.description, enabled=availability.enabled(row), native_disabled=bool(row.disabled),
        billable=bool(row.is_billable),
        item_group=row.item_group, version=str(row.modified), native_rate=row.rate,
        settings=settings,
    )


def expose_tcm(row, categories):
    settings = row["settings"]
    names = settings.get("tcm_categories", {}).values()
    row["settings"] = dict(settings, tcm_categories=[name for name in names if name in categories])
    row["tcm_labels"] = [
        dict(name=name, label=categories[name].category_name, company=categories[name].company,
             enabled=bool(categories[name].enabled))
        for name in row["settings"]["tcm_categories"]
    ]
    return row


THERAPY_FIELDS = ["name", "therapy_type", "item_code", "default_duration", "description",
                  "disabled", availability.FIELD, "is_billable", "item_group", "modified", "rate"]


def settings_rows():
    rows = frappe.get_all(RECORD, filters={"module_code": "03", "kind": SETTINGS, "status": "Active"},
                         fields=["title", "data_json"], limit_page_length=0)
    return {row.title: admin.parsed(row.data_json, {}) for row in rows}


@business_whitelist(methods=["GET"])
def directory(catalog, search="", page=1, category="", reservation="", page_size=PAGE_SIZE, status=""):
    actor = access(catalog)
    search = str(search or "").strip()[:100]
    pattern = "%" + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    size = max(1, min(PAGE_SIZE, cint(page_size) or PAGE_SIZE))
    start = (max(1, cint(page)) - 1) * size
    if catalog == "order":
        where = """WHERE module_code='03' AND kind=%s AND status IN ('Active','Disabled')
                   AND (title LIKE %s OR JSON_UNQUOTE(JSON_EXTRACT(data_json,'$.code')) LIKE %s)"""
        filters = (ORDER, pattern, pattern)
        rows = frappe.db.sql(
            f"""SELECT name, title, data_json, status, modified FROM `tab{RECORD}` {where}
                ORDER BY title ASC, name ASC LIMIT %s OFFSET %s""",
            (*filters, size, start), as_dict=True,
        )
        total = frappe.db.sql(f"SELECT COUNT(*) FROM `tab{RECORD}` {where}", filters)[0][0]
        values = [template_row(row) for row in rows]
        actions = {action: actor["admin"] for action in ("create", "write", "delete")}
    else:
        rows = frappe.get_list(
            THERAPY, fields=THERAPY_FIELDS, order_by="therapy_type asc, name asc", page_length=0,
        ) if frappe.has_permission(THERAPY, "read") else []
        configs = settings_rows()
        categories = sorted({configs.get(row.name, {}).get("category") or "未分类" for row in rows})
        term = search.casefold()
        matches = []
        for row in rows:
            data = configs.get(row.name, {})
            if status and ("enabled" if availability.enabled(row) else "disabled") != status:
                continue
            if category and (data.get("category") or "未分类") != category:
                continue
            if reservation and ("yes" if data.get("reservation_required") is True else
                                "no" if data.get("reservation_required") is False else "unset") != reservation:
                continue
            label = data.get("display_label") or row.therapy_type or ""
            if term in label.casefold() or term in (row.item_code or "").casefold():
                matches.append(therapy_row(row, data))
        values = matches[start:start + size]
        links = {name for row in values for name in row["settings"].get("tcm_categories", {}).values()}
        visible = project_tcm.visible_categories(links)
        values = [expose_tcm(row, visible) for row in values]
        actions = {action: actor["admin"] and bool(frappe.has_permission(THERAPY, action))
                   for action in ("create", "write", "delete")}
        return dict(rows=values, total=len(matches), has_more=len(matches) > start + size,
                    actions=actions, categories=categories)
    return dict(rows=values, total=total, has_more=total > start + size, actions=actions)


@business_whitelist(methods=["GET"])
def options(catalog):
    access(catalog)
    if catalog == "order":
        return []
    return frappe.get_list("Item Group", fields=["name as value", "name as label"],
                           filters={"is_group": 0}, order_by="name asc", page_length=0)


@business_whitelist(methods=["GET"])
def therapy_options():
    access("therapy")
    depts = frappe.get_list("Medical Department", fields=["name as value", "name as label"],
                            order_by="name asc", page_length=0) if frappe.has_permission("Medical Department", "read") else []
    devices = frappe.get_list(
        "Rehab Resource", fields=["name as value", "resource_name as label", "company", "department"],
        filters={"resource_type": "Equipment", "enabled": 1}, order_by="resource_name asc", page_length=0,
    ) if frappe.has_permission("Rehab Resource", "read") else []
    projects = frappe.get_list(THERAPY, fields=["name as value", "therapy_type as label", "default_duration as duration",
                                              "disabled", availability.FIELD], order_by="therapy_type asc", page_length=0
                               ) if frappe.has_permission(THERAPY, "read") else []
    configs = settings_rows()
    for row in projects:
        config = configs.get(row.value, {})
        row.disabled = not availability.enabled(row)
        row.pop(availability.FIELD, None)
        row["category"] = config.get("category") or "未分类"
        row.label = config.get("display_label") or row.label
    return dict(departments=depts, devices=devices, orders=enabled_templates({row.value for row in projects if not row.disabled}),
                projects=projects, equipment_categories=category_options(),
                tcm_categories=[dict(value=row.name, label=row.category_name, company=row.company, disabled=not row.enabled)
                                for row in project_tcm.visible_categories().values()])


def label_value(value, field, limit, required=True):
    if not isinstance(value, str) or len(value.strip()) > limit or required and not value.strip():
        frappe.throw(f"{field}须为有效文本，最多 {limit} 字。")
    return value.strip()


def code_value(value):
    code = str(value or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{1,39}", code):
        frappe.throw("项目编码须为 2 至 40 位字母、数字、下划线或连字符。")
    return code


def integer(value, label, upper):
    if type(value) is not int or not 1 <= value <= upper:
        frappe.throw(f"{label}须为 1 至 {upper} 的整数。")
    return value


def amount(value):
    if value is None:
        return None
    if type(value) not in (int, float) or not 0 <= value <= 99999999 or not math.isfinite(value):
        frappe.throw("目录参考金额须为有效非负金额。")
    if round(value, 2) != value:
        frappe.throw("目录参考金额最多保留两位小数。")
    return value


def check_version(doc, expected_version):
    if str(doc.modified) != expected_version:
        frappe.throw("项目已被修改，请刷新目录后重试。")


def template(name):
    doc = frappe.get_doc(RECORD, identifier(name), for_update=True)
    if doc.kind != ORDER or doc.module_code != "03" or doc.status not in ("Active", "Disabled"):
        frappe.throw("医嘱项目不存在或已删除。")
    return doc


def save_template(value, label, enabled, name, expected_version):
    if name:
        doc = template(name)
        check_version(doc, expected_version)
        previous = admin.parsed(doc.data_json, {})
        if value.get("therapy_type") not in (None, "", previous.get("therapy_type")):
            frappe.throw("历史治疗执行关系不能在医嘱项目中改写。")
        code = previous["code"]
        before = admin.project(doc)
    else:
        if value.get("therapy_type"):
            frappe.throw("医嘱项目已独立维护，请刷新页面后重试。")
        previous = {}
        code = code_value(value.get("code"))
        doc = frappe.get_doc(dict(doctype=RECORD, module_code="03", kind=ORDER, created_by=frappe.session.user))
        before = {}
    term = value.get("order_term") or ""
    if term and term not in TERM:
        frappe.throw("请选择有效的医嘱类型。")
    sessions = value.get("sessions")
    data = dict(previous, code=code, order_term=term,
                sessions=integer(1 if sessions is None else sessions, "默认次数", 10000),
                reference_amount=amount(value.get("reference_amount")),
                description=label_value(value.get("description") or "", "说明", 2000, False))
    doc.update(dict(title=label, status="Active" if enabled else "Disabled", data_json=canonical(data),
                    last_edited_by=frappe.session.user, revision=cint(doc.revision) + 1))
    if name:
        admin.save_doc(doc)
    else:
        with controlled():
            doc.insert(ignore_permissions=True, set_name="ORDER-ITEM-" + code)
    admin.append_event(doc, "修改医嘱项目" if name else "新增医嘱项目", str(uuid4()), before)
    from rehab.charge_install import sync_legacy
    sync_legacy(doc)
    return template_row(doc)


def audit_therapy(action, before, after):
    event = frappe.get_doc(dict(doctype=admin.EVENT, module_code="03", kind="therapy_item", action=action,
                                actor=frappe.session.user, request_id=str(uuid4()),
                                before_json=canonical(before), after_json=canonical(after)))
    admin.save_doc(event)


def choice_rows(data, key, label, flags=()):
    values = data.get(key) or []
    if not isinstance(values, list) or len(values) > 100:
        frappe.throw(f"{label}最多允许 100 行。")
    result = []
    selected = set()
    for row in values:
        if not isinstance(row, dict):
            frappe.throw(f"{label}包含无效行。")
        name = identifier(row.get("name"), label)
        if name in selected:
            frappe.throw(f"{label}存在重复行。")
        selected.add(name)
        attributes = {flag: row.get(flag, False) for flag in flags}
        if any(type(flag) is not bool for flag in attributes.values()):
            frappe.throw(f"{label}选项无效。")
        if key == "orders":
            attributes["quantity"] = integer(row.get("quantity"), "关联医嘱数量", 10000)
        result.append(dict(name=name, **attributes))
    if sum(row.get("default", False) for row in result) > 1:
        frappe.throw(f"{label}只能选择一项作为默认。")
    return result


def treatment_settings(data):
    if not isinstance(data, dict):
        frappe.throw("治疗配置无效。")
    flags = ("assessment", "requires_therapist", "full_participation", "reservation_required", "shared_reservation")
    result = {flag: data.get(flag) for flag in flags}
    if any(type(flag) is not bool for flag in result.values()):
        frappe.throw("请选择治疗项目的完整配置选项。")
    result["category"] = label_value(data.get("category"), "治疗类型", 60)
    result["reference_amount"] = amount(data.get("reference_amount"))
    gap = data.get("gap_minutes")
    result["gap_minutes"] = 0 if gap in (None, 0) else integer(gap, "间隔分钟", 10080)
    result["therapist_count"] = integer(data.get("therapist_count"), "治疗师数量", 50) if result["requires_therapist"] else 0
    result["full_participation"] = result["requires_therapist"] and result["full_participation"]
    result["shared_reservation"] = result["reservation_required"] and result["shared_reservation"]
    result["reservation_limit"] = integer(data.get("reservation_limit"), "同时段预约数量限制", 500) if result["shared_reservation"] else None
    result["departments"] = choice_rows(data, "departments", "执行科室", ("default",))
    result["devices"] = choice_rows(data, "devices", "关联设备", ("default", "ward_occupies"))
    if "equipment_categories" in data:
        categories = data["equipment_categories"]
        if not isinstance(categories, list) or len(categories) > 100:
            frappe.throw("适用设备类型须为列表，最多选择 100 项。")
        result["equipment_categories"] = sorted({category_reference(value) for value in categories})
    result["orders"] = choice_rows(data, "orders", "关联医嘱")
    for row in result["departments"]:
        frappe.get_doc("Medical Department", row["name"]).check_permission("read")
    for row in result["devices"]:
        device = frappe.get_doc("Rehab Resource", row["name"])
        device.check_permission("read")
        if device.resource_type != "Equipment" or not device.enabled:
            frappe.throw("请选择启用的康复设备。")
    for row in sorted(result["orders"], key=lambda value: value["name"]):
        order = frappe.get_doc(RECORD, row["name"], for_update=True)
        if order.module_code != "03" or order.kind != ORDER or order.status != "Active":
            frappe.throw("请选择启用的医嘱项目。")
    return result


def settings_doc(name, lock=False):
    key = settings_name(name)
    return frappe.get_doc(RECORD, key, for_update=lock) if frappe.db.exists(RECORD, key) else None


def save_config(name, key, kind, data, doc=None):
    if not doc:
        doc = frappe.get_doc(dict(doctype=RECORD, module_code="03", kind=kind, title=name,
                                  created_by=frappe.session.user))
    doc.update(dict(status="Active", data_json=canonical(data),
                    last_edited_by=frappe.session.user, revision=cint(doc.revision) + 1))
    if not doc.name:
        with controlled():
            doc.insert(ignore_permissions=True, set_name=key)
    else:
        admin.save_doc(doc)
    return doc


def save_therapy(value, label, enabled, name, expected_version):
    duration = integer(value.get("duration"), "默认治疗时长", 1440)
    description = label_value(value.get("description") or "", "说明", 500, False)
    if name:
        doc = frappe.get_doc(THERAPY, identifier(name), for_update=True)
        doc.check_permission("write")
        check_version(doc, expected_version)
        config = settings_doc(doc.name, lock=True)
        existing = admin.parsed(config.data_json, {}) if config else {}
        before = therapy_row(doc, existing)
        if doc.is_billable and (doc.description or "") != description:
            frappe.throw("计费项目的收费说明请通过已有字典审核流程维护。")
        if availability.enabled(doc) != enabled:
            frappe.throw("请使用项目清单中的停用或恢复操作。")
    else:
        group = frappe.get_doc("Item Group", identifier(value.get("item_group"), "ERP 项目组"))
        group.check_permission("read")
        if group.is_group:
            frappe.throw("请选择末级 ERP 项目组。")
        doc = frappe.get_doc(dict(doctype=THERAPY, therapy_type=label, item_code=code_value(value.get("code")),
                                  item_name=label, item_group=group.name, is_billable=0))
        doc.check_permission("create")
        before, existing, config = {}, {}, None
    settings = treatment_settings(value["settings"]) if "settings" in value else existing
    if "equipment_categories" in existing:
        settings.setdefault("equipment_categories", existing["equipment_categories"])
    prior_tcm = existing.get("tcm_categories", {})
    if "tcm_categories" in value.get("settings", {}):
        settings["tcm_categories"] = project_tcm.validate_changes(value["settings"]["tcm_categories"], prior_tcm, name)
    elif prior_tcm:
        settings["tcm_categories"] = prior_tcm
    if not name and frappe.db.exists(THERAPY, {"therapy_type": label}):
        frappe.throw("治疗项目名称已存在。")
    settings["display_label"] = label
    from rehab.therapy_catalog import apply_legacy_settings, project_settings
    apply_legacy_settings(doc, settings)
    doc.default_duration = duration
    if not doc.is_billable:
        doc.description = description
    doc.save()
    if not name and not enabled:
        doc.db_set(availability.FIELD, 1)
    settings = project_settings(doc, settings)
    # The on_update hook has already refreshed this projection under the same
    # treatment lock; reload it rather than saving an obsolete revision.
    save_config(doc.name, settings_name(doc.name), SETTINGS, settings, settings_doc(doc.name, lock=True))
    after = therapy_row(doc, settings)
    audit_therapy("修改治疗项目" if name else "新增治疗项目", before, after)
    return expose_tcm(after, project_tcm.visible_categories(set(settings.get("tcm_categories", {}).values())))


@business_whitelist(methods=["POST"])
@admin.atomic
@admin.validated
def set_therapy_availability(name, enabled, expected_version, reason):
    access("therapy", write=True)
    if type(enabled) is not bool:
        frappe.throw("请选择明确的启用状态。")
    reason = label_value(reason, "办理原因", 500)
    doc = frappe.get_doc(THERAPY, identifier(name), for_update=True)
    doc.check_permission("write")
    check_version(doc, expected_version)
    config = settings_doc(doc.name, lock=True)
    settings = admin.parsed(config.data_json, {}) if config else {}
    before = therapy_row(doc, settings)
    if enabled and doc.disabled:
        if doc.is_billable:
            frappe.throw("原生计费项目已停用，请先通过收费主数据流程核对。")
        doc.disabled = 0
        doc.save()
    doc.db_set(availability.FIELD, int(not enabled))
    after = therapy_row(doc, settings)
    audit_therapy("恢复治疗项目" if enabled else "停用治疗项目", before, dict(after, reason=reason))
    return expose_tcm(after, project_tcm.visible_categories(set(settings.get("tcm_categories", {}).values())))


@business_whitelist(methods=["POST"])
@admin.atomic
@admin.validated
def save_item(catalog, values, name=None, expected_version=None):
    access(catalog, write=True)
    value = admin.parsed(values, {})
    if not isinstance(value, dict):
        frappe.throw("项目字段无效。")
    label = label_value(value.get("label"), "项目名称", 140 if catalog == "order" else 100)
    enabled = value.get("enabled")
    if type(enabled) is not bool:
        frappe.throw("请选择项目启用状态。")
    if catalog == "order":
        return save_template(value, label, enabled, name, expected_version)
    return save_therapy(value, label, enabled, name, expected_version)


def template_references(therapy_name, statuses=("Active", "Disabled")):
    return frappe.db.sql(
        f"""SELECT name FROM `tab{RECORD}` WHERE module_code='03' AND kind=%s AND status IN %s
            AND JSON_UNQUOTE(JSON_EXTRACT(data_json,'$.therapy_type'))=%s LIMIT 1""",
        (ORDER, statuses, therapy_name),
    )


@business_whitelist(methods=["POST"])
@admin.atomic
@admin.validated
def delete_item(catalog, name, expected_version):
    access(catalog, write=True)
    if catalog == "order":
        doc = template(name)
        check_version(doc, expected_version)
        if any(name == row["name"] for values in settings_rows().values() for row in values.get("orders", [])):
            frappe.throw("该医嘱项目仍在治疗项目的关联清单中，请先解除关联。")
        before = admin.project(doc)
        doc.status = "Revoked"
        doc.last_edited_by = frappe.session.user
        doc.revision = cint(doc.revision) + 1
        admin.save_doc(doc)
        admin.append_event(doc, "删除医嘱项目", str(uuid4()), before)
    else:
        doc = frappe.get_doc(THERAPY, identifier(name), for_update=True)
        doc.check_permission("delete")
        check_version(doc, expected_version)
        if doc.is_billable:
            frappe.throw("计费项目须保留用于历史追溯，请走已有停用审核流程。")
        if template_references(doc.name):
            frappe.throw("该治疗项目仍关联医嘱项目，请先解除关联。")
        group_config = combinations_doc()
        if group_config and any(doc.name in group["projects"] for group in admin.parsed(group_config.data_json, {}).get("groups", [])):
            frappe.throw("该治疗项目仍在同时执行组合中，请先移除。")
        config = settings_doc(doc.name, lock=True)
        before = therapy_row(doc, admin.parsed(config.data_json, {}) if config else None)
        frappe.delete_doc(THERAPY, doc.name)
        if config:
            config.status = "Revoked"
            admin.save_doc(config)
        audit_therapy("删除治疗项目", before, {})
    return {"deleted": True}


@business_whitelist(methods=["POST"])
@admin.atomic
def delete_therapy_items(items):
    access("therapy", write=True)
    items = admin.parsed(items, [])
    if not isinstance(items, list) or not 1 <= len(items) <= PAGE_SIZE or any(
        not isinstance(row, dict) or not isinstance(row.get("name"), str) for row in items
    ):
        frappe.throw("请选择当前页内的治疗项目。")
    for row in sorted(items, key=lambda value: value["name"]):
        delete_item("therapy", row["name"], row.get("version"))
    return dict(deleted=len(items))


def combinations_doc(lock=False):
    return frappe.get_doc(RECORD, COMBINATION_NAME, for_update=lock) if frappe.db.exists(RECORD, COMBINATION_NAME) else None


@business_whitelist(methods=["GET"])
def combinations():
    actor = access("therapy")
    doc = combinations_doc()
    groups = admin.parsed(doc.data_json, {}).get("groups", []) if doc else []
    blocked = availability.unavailable(name for group in groups for name in group["projects"])
    return dict(groups=[dict(group, available=group["enabled"] and not blocked.intersection(group["projects"])) for group in groups],
                version=str(doc.modified) if doc else None, can_edit=actor["admin"])


@business_whitelist(methods=["POST"])
@admin.atomic
@admin.validated
def save_combinations(groups, expected_version=None):
    access("therapy", write=True)
    groups = admin.parsed(groups, [])
    if not isinstance(groups, list) or len(groups) > 50:
        frappe.throw("同时执行组合最多允许 50 组。")
    cleaned = []
    names = set()
    projects = set()
    for group in groups:
        if not isinstance(group, dict) or type(group.get("enabled")) is not bool:
            frappe.throw("同时执行组合格式无效。")
        label = label_value(group.get("label"), "组合名称", 80)
        if label.casefold() in names:
            frappe.throw("同时执行组合名称不能重复。")
        names.add(label.casefold())
        selected = group.get("projects")
        if not isinstance(selected, list) or not 2 <= len(selected) <= 30:
            frappe.throw("每个组合须包含 2 至 30 个治疗项目。")
        selected = [identifier(name, "组合治疗项目") for name in selected]
        if len(selected) != len(set(selected)):
            frappe.throw("组合内治疗项目不能重复。")
        projects.update(selected)
        cleaned.append(dict(label=label, enabled=group["enabled"], projects=selected))
    blocked = set()
    for name in sorted(projects):
        project = frappe.get_doc(THERAPY, name, for_update=True)
        project.check_permission("read")
        if not availability.enabled(project):
            blocked.add(name)
    doc = combinations_doc(lock=True)
    if doc:
        check_version(doc, expected_version)
    elif expected_version:
        frappe.throw("组合配置已更新，请重新加载。")
    previous = {group["label"]: group for group in admin.parsed(doc.data_json, {}).get("groups", [])} if doc else {}
    for group in cleaned:
        old = previous.get(group["label"], {})
        inactive = blocked.intersection(group["projects"])
        if inactive - set(old.get("projects", [])) or inactive and group["enabled"] and not old.get("enabled"):
            frappe.throw("新增项目或恢复组合须使用启用中的治疗项目。")
    before = admin.project(doc) if doc else {}
    doc = save_config("同时执行组合", COMBINATION_NAME, COMBINATIONS, {"groups": cleaned}, doc)
    admin.append_event(doc, "维护同时执行组合", str(uuid4()), before)
    return dict(groups=cleaned, version=str(doc.modified))


def enabled_templates(therapy_names):
    """Return defaults only for the clinical caller's visible, enabled treatment types."""
    if not therapy_names:
        return []
    if frappe.db.exists('DocType','Rehab Order Item'):
        from rehab import charge_access as charge
        if charge.can('Rehab Order Item','read'):
            fields = ['code','item_name','order_term','default_sessions','description']
            if not set(fields).issubset(charge.fields('Rehab Order Item',fields)):
                frappe.throw('缺少医嘱项目默认值字段权限。',frappe.PermissionError)
            from rehab.therapy_catalog import ORDER_TABLE
            mappings = frappe.get_all(ORDER_TABLE, filters={'parenttype': THERAPY, 'parentfield': 'rehab_order_items', 'parent': ['in', sorted(therapy_names)]}, fields=['parent', 'order_item'])
            by_order = {}
            for mapping in mappings:
                by_order.setdefault(mapping.order_item, set()).add(mapping.parent)
            if not by_order:
                return []
            native = charge.query('Rehab Order Item',fields=['name','modified',*fields],filters={'disabled':0,'name':['in',list(by_order)]},limit=None,order_by='item_name,name')
            return [dict(name=row.name,label=row.item_name,order_item=row.name,code=row.code,
                         therapy_types=sorted(by_order[row.name]),
                         therapy_type=next(iter(by_order[row.name])) if len(by_order[row.name]) == 1 else None,
                         order_term=row.order_term,sessions=row.default_sessions,description=row.description,version=str(row.modified)) for row in native]
        return []
    rows = frappe.get_all(RECORD, filters={"module_code": "03", "kind": ORDER, "status": "Active"},
                         fields=["name", "title", "data_json", "status", "modified"],
                         order_by="title asc, name asc", limit_page_length=0)
    values = [template_row(row) for row in rows]
    return [row for row in values if row.get("therapy_type") in therapy_names]

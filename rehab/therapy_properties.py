"""Catalogue properties and native-permission dictionaries, owned by Rehab."""

import re

import frappe
from unidecode import unidecode

from rehab import charge_access as A

TYPE = "Therapy Type"
CATEGORY = "Rehab Therapy Category"
TEMPLATE = "Patient Assessment Template"
CARE = {
    "Outpatient": "rehab_allow_outpatient",
    "Inpatient": "rehab_allow_inpatient",
    "Bedside": "rehab_allow_bedside",
}
FIELDS = (
    "rehab_short_name",
    "rehab_search_code",
    "rehab_category_ref",
    "rehab_project_kind",
    "rehab_assessment_template",
    *CARE.values(),
)
RULES = ("rehab_project_kind", "rehab_assessment_template", *CARE.values())
CATEGORY_FIELDS = ("category_name", "sort_order", "disabled")


def search_code(label):
    separated = re.sub(r"([\u3400-\u9fff\uf900-\ufaff])", r" \1 ", label or "")
    return "".join(word[0] for word in re.findall(r"[A-Za-z0-9]+", unidecode(separated))).upper()[
        :60
    ]


def select_source(doctype, name, field):
    if not (A.can(doctype, "read") or A.can(doctype, "select")):
        A.fail("缺少所选分类或评估模板的读取、选择权限。", frappe.PermissionError)
    A.validate_link(doctype, name, TYPE, field)


def validate(doc, old):
    doc.rehab_short_name = A.text(doc.get("rehab_short_name"), 60, empty=True)
    entered = A.text(doc.get("rehab_search_code"), 60, empty=True).upper()
    if not entered or (
        old
        and doc.rehab_display_label != old.rehab_display_label
        and entered == old.get("rehab_search_code") == search_code(old.rehab_display_label)
    ):
        entered = search_code(doc.rehab_display_label)
    if entered and not re.fullmatch(r"[A-Z0-9_-]+", entered):
        A.fail("拼音码只支持字母、数字、下划线和连字符。")
    doc.rehab_search_code = entered
    # The Link is authoritative. Keep the old text field as a compatibility
    # projection, including writes from the existing administration interface.
    ref = doc.get("rehab_category_ref") or ""
    legacy_changed = old and (doc.rehab_category or "") != (old.rehab_category or "")
    if old and old.get("rehab_category_ref") and not ref and not legacy_changed:
        doc.rehab_category = ""
    if not old and not ref and doc.rehab_category:
        ref = frappe.db.get_value(CATEGORY, {"category_name": doc.rehab_category}, "name")
        if not ref:
            A.fail("请先在治疗分类字典维护此分类，再选择使用。")
    if legacy_changed and ref == (old.get("rehab_category_ref") or ""):
        ref = (
            frappe.db.get_value(CATEGORY, {"category_name": doc.rehab_category}, "name")
            if doc.rehab_category
            else ""
        )
        if doc.rehab_category and not ref:
            A.fail("请先在治疗分类字典维护此分类，再选择使用。")
    if ref:
        new_ref = not old or ref != old.get("rehab_category_ref")
        if new_ref:
            select_source(CATEGORY, ref, "rehab_category_ref")
        category = frappe.db.get_value(CATEGORY, ref, ["category_name", "disabled"], as_dict=True)
        if not category or (new_ref and category.disabled):
            A.fail("请选择有效且启用的治疗分类。")
        doc.rehab_category = category.category_name
    elif doc.rehab_category:
        # A pre-upgrade document can still be loaded; the installer backfills
        # every existing label before exposing the upgraded editor.
        if not old or legacy_changed:
            A.fail("请选择已维护的治疗分类。")
    else:
        doc.rehab_category = ""
    doc.rehab_category_ref = ref or None
    kind = doc.get("rehab_project_kind") or "Treatment"
    if kind not in ("Treatment", "Assessment"):
        A.fail("项目性质须为治疗或评估。")
    doc.rehab_project_kind = kind
    template = doc.get("rehab_assessment_template") or ""
    if template and kind != "Assessment":
        A.fail("只有评估项目可以关联评估模板。")
    if template and (not old or template != old.get("rehab_assessment_template")):
        select_source(TEMPLATE, template, "rehab_assessment_template")
    # Preserve legacy assessment flags without inventing a template. A new or
    # explicitly changed assessment definition must have a real template.
    if (
        kind == "Assessment"
        and not template
        and (
            not old
            or kind != old.get("rehab_project_kind")
            or template != (old.get("rehab_assessment_template") or "")
        )
    ):
        A.fail("评估项目须选择评估模板。")
    doc.rehab_assessment_template = template or None
    for field in CARE.values():
        value = doc.get(field)
        doc.set(field, A.switch(1 if value is None else value))
    if not any(doc.get(field) for field in CARE.values()):
        A.fail("至少选择一种适用场景：门诊、住院治疗区或床旁。")
    doc.rehab_properties_ready = 1


def assert_care_setting(therapy_type, care_setting, lock=False):
    if not therapy_type or care_setting not in CARE:
        return
    doc = frappe.get_doc(TYPE, therapy_type, for_update=lock)
    if doc.get(CARE[care_setting]) == 0:
        A.fail("所选治疗项目不适用于本次医嘱的门诊、住院治疗区或床旁场景。")


def present(doc, value):
    readable = A.fields(TYPE, FIELDS)
    if "rehab_category_ref" in readable and doc.get("rehab_category_ref"):
        if A.can(CATEGORY, "read") and A.query(
            CATEGORY, fields=["name"], filters={"name": doc.rehab_category_ref}, limit=1
        ):
            allowed = A.fields(CATEGORY, ["category_name", "disabled"])
            category = frappe.get_doc(CATEGORY, doc.rehab_category_ref)
            value["category_label"] = category.category_name if "category_name" in allowed else None
            value["category_disabled"] = bool(category.disabled) if "disabled" in allowed else None
    if "rehab_project_kind" in readable and "rehab_assessment_template" in readable:
        value["assessment_setup_required"] = (
            doc.rehab_project_kind == "Assessment" and not doc.rehab_assessment_template
        )
    return value


def rights():
    return {
        "can_select_companies": A.can("Company", "read") or A.can("Company", "select"),
        "can_select_equipment_types": A.can("Rehab Equipment Type", "read")
        or A.can("Rehab Equipment Type", "select"),
        "can_select_departments": A.can("Medical Department", "read")
        or A.can("Medical Department", "select"),
        "can_read_categories": A.can(CATEGORY, "read"),
        "can_create_categories": A.can(CATEGORY, "create"),
        "can_select_categories": A.can(CATEGORY, "read") or A.can(CATEGORY, "select"),
        "can_select_assessment_templates": A.can(TEMPLATE, "read") or A.can(TEMPLATE, "select"),
    }


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_categories(current=1, page_size=20, keyword="", disabled=None):
    A.require(CATEGORY, "read")
    readable = A.fields(CATEGORY, CATEGORY_FIELDS)
    filters = {}
    if disabled not in (None, ""):
        if "disabled" not in readable:
            A.fail("缺少分类状态查看权限。", frappe.PermissionError)
        filters["disabled"] = A.integer(disabled, 0, 1)
    criteria = {"filters": filters}
    if keyword:
        if "category_name" not in readable:
            A.fail("缺少分类名称查看权限。", frappe.PermissionError)
        filters["category_name"] = ["like", A.like(keyword)]
    size = A.integer(page_size)
    rows = A.query(
        CATEGORY,
        fields=["name", "modified", *readable],
        order_by="sort_order,category_name,name",
        offset=(A.integer(current, 1, 1000000) - 1) * size,
        limit=size,
        **criteria,
    )
    for row in rows:
        row["can_edit"] = A.can(CATEGORY, "write", frappe.get_lazy_doc(CATEGORY, row.name))
    count = A.query(
        CATEGORY, fields=[{"COUNT": "name", "as": "total"}], limit=1, order_by=None, **criteria
    )
    return A.no_store(
        dict(
            data=rows,
            total=int(count[0].total),
            success=True,
            read_fields=readable,
            write_fields=A.fields(CATEGORY, CATEGORY_FIELDS, "write"),
            can_create=A.can(CATEGORY, "create"),
        )
    )


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_category(data):
    data = A.payload(data, ("name", "modified", "values"))
    if data.get("name"):
        doc = A.checked(CATEGORY, data["name"], "write", lock=True)
        A.version(doc, data.get("modified"))
    else:
        A.require(CATEGORY, "create")
        doc = frappe.new_doc(CATEGORY)
    values = A.payload(data.get("values"), A.fields(CATEGORY, CATEGORY_FIELDS, "write"))
    if "disabled" in values:
        values["disabled"] = A.switch(values["disabled"])
    doc.update(values)
    doc.save()
    A.audit(doc, "维护治疗分类")
    return A.no_store(dict(name=doc.name, modified=str(doc.modified)))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_order_treatments(order_item, current=1, page_size=20):
    A.checked("Rehab Order Item", order_item)
    A.require(TYPE, "read")
    from rehab.therapy_catalog import get_treatments

    return get_treatments(current=current, page_size=page_size, order_item=order_item)


def sync_category(doc, method=None):
    old = doc.get_doc_before_save()
    if not old or old.category_name == doc.category_name:
        return
    from rehab.therapy_catalog import sync_projection

    # Only the derived compatibility label changes. Native Link identities,
    # treatment versions and all clinical references remain unchanged.
    for name in frappe.get_all(
        TYPE, filters={"rehab_category_ref": doc.name}, pluck="name", order_by="name"
    ):
        target = frappe.get_doc(TYPE, name, for_update=True)
        target.db_set("rehab_category", doc.category_name, update_modified=False)
        sync_projection(target)

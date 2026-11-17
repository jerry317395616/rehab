"""First-class, native-permission order catalogue with a legacy template projection."""

import json

import frappe
from frappe.model.document import Document

from rehab import charge_access as A
from rehab import order_item_charges as C

FIELDS = (
    "code",
    "item_name",
    "order_type",
    "order_category",
    "order_term",
    "default_sessions",
    "description",
    "disabled",
    "charge_items",
)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_options():
    A.staff()
    return A.no_store(
        {
            "can_create": A.can("Rehab Order Item", "create"),
            "read_fields": A.fields("Rehab Order Item", FIELDS),
            "write_fields": A.fields("Rehab Order Item", FIELDS, "write"),
            **C.permissions(),
        }
    )


class RehabOrderItem(Document):
    def validate(self):
        self.code = A.text(self.code, 40)
        self.item_name = A.text(self.item_name)
        self.default_sessions = A.integer(
            1 if self.default_sessions in (None, "") else self.default_sessions, 1, 10000
        )
        if self.order_term not in (None, "", "Long Term", "Temporary"):
            A.fail("请选择长期、临时或未指定的医嘱期限。")
        old = self.get_doc_before_save()
        from rehab.order_classification import validate_item

        validate_item(self, old)
        C.validate(self, old)
        if old and (self.code != old.code or self.source_legacy_id != old.source_legacy_id):
            A.fail("医嘱项目编码和原模板来源创建后保持不变。")
        if old and self.get("legacy_therapy_type") != old.get("legacy_therapy_type"):
            A.fail("历史治疗项目标识只用于兼容，不能直接改写。", frappe.PermissionError)
        if (
            self.is_new()
            and (self.get("legacy_therapy_type") or self.source_legacy_id)
            and not (
                frappe.flags.get("rehab_charge_catalog_migration")
                or frappe.flags.get("rehab_charge_legacy_sync")
            )
        ):
            A.fail("新医嘱项目不能指定历史治疗关系或原模板来源。", frappe.PermissionError)

    def on_update(self):
        if frappe.flags.get("rehab_charge_catalog_migration") or frappe.flags.get(
            "rehab_charge_legacy_sync"
        ):
            return
        from uuid import uuid4

        from rehab.admin_policy import EVENT, RECORD, canonical, controlled

        source = self.source_legacy_id or "ORDER-ITEM-" + self.code
        existing = frappe.db.exists(RECORD, source)
        legacy = frappe.get_doc(RECORD, source) if existing else frappe.new_doc(RECORD)
        if existing and (legacy.kind != "order_item" or legacy.module_code != "03"):
            A.fail("原医嘱项目模板编号冲突。")
        data = json.loads(legacy.data_json or "{}") if existing else {}
        before = dict(title=legacy.title, status=legacy.status, data=dict(data)) if existing else {}
        data.update(
            code=self.code,
            order_type=self.get("order_type") or "",
            order_category=self.get("order_category") or "",
            order_term=self.order_term or "",
            sessions=self.default_sessions,
            description=self.description or "",
        )
        legacy.update(
            dict(
                module_code="03",
                kind="order_item",
                title=self.item_name,
                status="Disabled" if self.disabled else "Active",
                data_json=canonical(data),
                last_edited_by=frappe.session.user,
                revision=(legacy.revision or 0) + 1,
            )
        )
        with controlled():
            if existing:
                legacy.save(ignore_permissions=True)
            else:
                legacy.created_by = frappe.session.user
                legacy.insert(ignore_permissions=True, set_name=source)
            frappe.get_doc(
                dict(
                    doctype=EVENT,
                    record=legacy.name,
                    module_code=legacy.module_code,
                    kind=legacy.kind,
                    action="原生权限医嘱目录同步",
                    actor=frappe.session.user,
                    request_id=str(uuid4()),
                    before_json=canonical(before),
                    after_json=canonical(dict(title=legacy.title, status=legacy.status, data=data)),
                )
            ).insert(ignore_permissions=True)
        if not self.source_legacy_id:
            self.db_set("source_legacy_id", source, update_modified=False)

    def on_trash(self):
        # Legacy template identifiers may be retained in saved clinical drafts.
        if self.source_legacy_id or A.linked(self):
            A.fail("此医嘱项目已有来源或关联，请使用停用操作。")


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_order_items(current=1, page_size=20, keyword="", disabled=None, order_type="", order_category=""):
    A.require("Rehab Order Item", "read")
    readable = A.fields("Rehab Order Item", [f for f in FIELDS if f != "charge_items"])
    filters = {}
    if disabled not in (None, ""):
        filters["disabled"] = A.integer(disabled, 0, 1)
    for field, value in (("order_type", order_type), ("order_category", order_category)):
        if value:
            if field not in readable:
                A.fail("无权按医嘱类型或分类筛选。", frappe.PermissionError)
            filters[field] = ["is", "not set"] if value == "__unset__" else A.text(value)
    criteria = {"filters": filters}
    if keyword:
        criteria["or_filters"] = {
            field: ["like", A.like(keyword)]
            for field in ("name", "item_name")
            if field == "name" or field in readable
        }
    rows = A.query(
        "Rehab Order Item",
        fields=["name", "modified", *readable],
        order_by="modified desc,name",
        offset=(A.integer(current, 1, 1000000) - 1) * A.integer(page_size),
        limit=A.integer(page_size),
        **criteria,
    )
    from rehab.order_classification import present_item_labels

    present_item_labels(rows, readable)
    if "charge_items" in A.fields("Rehab Order Item", FIELDS) and "enabled" in A.fields(
        C.CHILD, ["enabled"], parent="Rehab Order Item"
    ):
        summary = C.counts([row.name for row in rows])
        for row in rows:
            row["charge_count"] = summary[row.name]
    for row in rows:
        doc = frappe.get_lazy_doc("Rehab Order Item", row.name)
        row["can_edit"] = A.can("Rehab Order Item", "write", doc)
    counts = A.query(
        "Rehab Order Item",
        fields=[{"COUNT": "name", "as": "total"}],
        limit=1,
        order_by=None,
        **criteria,
    )
    return A.no_store(
        {
            "data": rows,
            "total": int(counts[0].total) if counts else 0,
            "success": True,
            "read_fields": readable,
            "can_create": A.can("Rehab Order Item", "create"),
        }
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_order_item(name):
    doc = A.checked("Rehab Order Item", name)
    readable = A.fields("Rehab Order Item", FIELDS)
    editable = A.can("Rehab Order Item", "write", doc)
    return A.no_store(
        {
            "item": {
                field: doc.get(field)
                for field in ["name", "modified", *readable]
                if field != "charge_items"
            },
            "charge_items": C.present(doc) if "charge_items" in readable else [],
            "use_direct_charges": bool(doc.use_direct_charges),
            **C.permissions(),
            "can_edit": editable,
            "can_read_treatments": A.can("Therapy Type", "read"),
            "read_fields": readable,
            "write_fields": A.fields("Rehab Order Item", FIELDS, "write") if editable else [],
        }
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_history(name):
    doc = A.checked("Rehab Order Item", name)
    readable = set(A.fields("Rehab Order Item", FIELDS))
    versions = frappe.get_all(
        "Version",
        filters={"ref_doctype": doc.doctype, "docname": doc.name},
        fields=["name", "creation", "owner", "data"],
        order_by="creation desc",
        limit=50,
    )
    result = []
    for version in versions:
        data = json.loads(version.data or "{}")
        changed = {row[0] for row in data.get("changed", [])}
        for kind in ("added", "removed", "row_changed"):
            changed.update(row[0] for row in data.get(kind, []))
        visible = sorted(changed & readable)
        if visible:
            result.append(
                dict(
                    name=version.name,
                    creation=str(version.creation),
                    actor=version.owner,
                    fields=visible,
                )
            )
    return A.no_store({"data": result, "success": True, "total": len(result)})


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_order_item(data):
    data = A.payload(data, {"name", "modified", "values", "confirm_name"})
    if data.get("name"):
        doc = A.checked("Rehab Order Item", data["name"], "write", True)
        A.version(doc, data.get("modified"))
    else:
        A.require("Rehab Order Item", "create")
        doc = frappe.new_doc("Rehab Order Item")
    values = A.payload(data.get("values"), A.fields("Rehab Order Item", FIELDS, "write"))
    if not doc.is_new() and "code" in values and values["code"] != doc.code:
        A.fail("编码创建后保持不变。")
    if "disabled" in values:
        values["disabled"] = A.switch(values["disabled"])
        if (
            not doc.is_new()
            and values["disabled"] != doc.disabled
            and data.get("confirm_name") != doc.name
        ):
            A.fail("变更状态须确认完整医嘱项目编码。")
    if "description" in values:
        values["description"] = A.text(values["description"], 2000, empty=True)
    if "charge_items" in values:
        C.set_rows(doc, values.pop("charge_items"))
    doc.update(values)
    doc.save()
    A.audit(doc, "维护康复医嘱项目")
    return A.no_store({"name": doc.name, "modified": str(doc.modified)})


def validate_selection(order_item, therapy_type=None, company=None):
    """Validate an independent catalogue item; treatment is not a master field."""
    if not order_item:
        return None
    doc = A.checked("Rehab Order Item", order_item)
    if doc.disabled:
        A.fail("医嘱项目已停用。")
    return doc


def validate_legacy_selection(order_item, therapy_type, company=None):
    """Keep the old execution flow scoped to its archived, explicit mapping."""
    doc = validate_selection(order_item)
    if doc:
        assert_legacy_therapy(doc, therapy_type)
    return doc


def assert_legacy_therapy(doc, therapy_type):
    # Compatibility name retained for clinical callers. The active relationship
    # belongs to Therapy Type; the old field is provenance only.
    from rehab.therapy_catalog import assert_mapping
    assert_mapping(doc.name, therapy_type)

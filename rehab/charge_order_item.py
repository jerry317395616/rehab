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
def get_order_items(
    current=1,
    page_size=20,
    keyword="",
    disabled=None,
    order_type="",
    order_category="",
    needs_attention=0,
    price_list="",
    on_date=None,
):
    from rehab.order_item_directory import directory

    return directory(
        FIELDS,
        current,
        page_size,
        keyword,
        disabled,
        order_type,
        order_category,
        needs_attention,
        price_list,
        on_date,
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_order_item(name, price_list="", on_date=None):
    from rehab.order_item_directory import annotate

    doc = A.checked("Rehab Order Item", name)
    readable = A.fields("Rehab Order Item", FIELDS)
    editable = A.can("Rehab Order Item", "write", doc)
    item = {
        field: doc.get(field)
        for field in ["name", "modified", *readable]
        if field != "charge_items"
    }
    item["use_direct_charges"] = bool(doc.use_direct_charges)
    annotate([item], readable, price_list, on_date)
    return A.no_store(
        {
            "item": item,
            "charge_items": C.present(doc) if "charge_items" in readable else [],
            "use_direct_charges": bool(doc.use_direct_charges),
            **C.permissions(),
            "can_edit": editable,
            "can_read_treatments": A.can("Therapy Type", "read"),
            "read_fields": readable,
            "write_fields": A.fields("Rehab Order Item", FIELDS, "write") if editable else [],
        }
    )


def _history_rows(rows, minimum):
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, list) and len(row) >= minimum and isinstance(row[0], str):
                yield row


def _history_changes(raw, readable, charge_fields):
    """Project only recognized, readable field names. Never return raw Version values."""
    try:
        data = json.loads(raw or "{}")
    except ValueError, TypeError:
        return None
    if not isinstance(data, dict):
        return None
    changed = set()
    action = "修改"
    for field, before, after, *_ in _history_rows(data.get("changed"), 3):
        if field not in readable or field == "charge_items":
            continue
        changed.add(field)
        if field == "disabled":
            if before in (0, "0") and after in (1, "1"):
                action = "停用"
            elif before in (1, "1") and after in (0, "0"):
                action = "启用"
    if charge_fields:
        for kind in ("added", "removed"):
            for field, values, *_ in _history_rows(data.get(kind), 2):
                if (
                    field == "charge_items"
                    and isinstance(values, dict)
                    and charge_fields.intersection(values)
                ):
                    changed.add(field)
        for field, _, _, changes, *_ in _history_rows(data.get("row_changed"), 4):
            if field == "charge_items" and any(
                row[0] in charge_fields for row in _history_rows(changes, 3)
            ):
                changed.add(field)
    if changed:
        return {"action": action, "fields": sorted(changed)}


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_history(name):
    doc = A.checked("Rehab Order Item", name)
    readable = set(A.fields("Rehab Order Item", FIELDS))
    charge_fields = (
        set(A.fields(C.CHILD, C.FIELDS, parent="Rehab Order Item"))
        if "charge_items" in readable
        else set()
    )
    if not charge_fields and not readable.difference({"charge_items"}):
        return A.no_store({"data": [], "success": True, "total": 0})
    versions = frappe.get_all(
        "Version",
        filters={"ref_doctype": doc.doctype, "docname": doc.name, "creation": [">=", doc.creation]},
        fields=["name", "creation", "owner", "data"],
        order_by="creation desc, name desc",
        limit=50,
    )
    result = []
    for version in versions:
        visible = _history_changes(version.data, readable, charge_fields)
        if visible:
            result.append(
                dict(
                    name=version.name,
                    creation=str(version.creation),
                    actor=version.owner,
                    **visible,
                )
            )
    # Frappe normally creates no Version on initial insert.
    result.append(
        dict(
            name="created:" + doc.name,
            creation=str(doc.creation),
            actor=doc.owner,
            action="创建",
            fields=[],
        )
    )
    return A.no_store({"data": result, "success": True, "total": len(result)})


def _next_order_code(doc):
    from frappe.model.naming import NamingSeries

    from rehab.admin_policy import RECORD

    series = NamingSeries("YZ-.######")
    while True:
        code = series.generate_next_name(doc)
        if len(code) != len("YZ-000001"):
            A.fail("医嘱项目六位编号已用尽，请联系管理员。")
        # Imported identifiers and legacy-only templates can predate this series.
        # Use current, locking reads after the series lock, not an earlier snapshot.
        if not any(
            frappe.db.get_value(doctype, filters, "name", for_update=True, order_by="name")
            for doctype, filters in (
                ("Rehab Order Item", code),
                ("Rehab Order Item", {"code": code}),
                (RECORD, "ORDER-ITEM-" + code),
            )
        ):
            return code


def _prepare_order_item(data):
    if data.get("name"):
        doc = A.checked("Rehab Order Item", data["name"], "write", True)
        A.version(doc, data.get("modified"))
    else:
        A.require("Rehab Order Item", "create")
        doc = frappe.new_doc("Rehab Order Item")
    values = A.payload(data.get("values"), A.fields("Rehab Order Item", FIELDS, "write")).copy()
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
    return doc


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_order_item(data):
    data = A.payload(data, {"name", "modified", "values", "confirm_name"})
    for attempt in range(3):
        doc = _prepare_order_item(data)
        if not doc.is_new() or doc.code not in (None, ""):
            break
        may_restart = not frappe.db.transaction_writes
        try:
            doc.code = _next_order_code(doc)
            break
        except Exception as exc:
            # Two first-time allocations may race to initialize the Series row.
            # Only restart this clean allocation, never a save or caller's writes.
            if (
                not may_restart
                or attempt == 2
                or not (
                    isinstance(exc, frappe.QueryDeadlockError)
                    or frappe.db.is_primary_key_violation(exc)
                )
            ):
                raise
            frappe.db.rollback()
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

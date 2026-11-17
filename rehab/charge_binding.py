"""Bind a submitted order's charge definition without rewriting historical orders."""

import json

import frappe
from frappe.utils import today

from rehab import charge_access as A
from rehab.charge_scheme import definition, digest
from rehab.order_item_charges import rows as direct_rows

FROZEN = ("rehab_charge_scheme", "rehab_charge_snapshot", "rehab_charge_digest")


def effective(order_item, company, on, require_read=False):
    # Internal uniqueness lookup. Documents/details are disclosed only after
    # the caller's native permission checks, and the query cannot grant access.
    rows = frappe.qb.get_query(
        "Rehab Charge Scheme",
        filters={"order_item": order_item, "company": company, "docstatus": 1, "enabled": 1},
        fields=["name", "valid_from", "valid_upto"],
        ignore_permissions=True,
        for_update=True,
    ).run(as_dict=True)
    rows = [
        row
        for row in rows
        if str(row.valid_from) <= str(on) and (not row.valid_upto or str(row.valid_upto) >= str(on))
    ]
    if len(rows) > 1:
        A.fail("当前医嘱项目存在多个有效收费方案，请核实配置。")
    if not rows:
        return None
    return (
        A.checked("Rehab Charge Scheme", rows[0].name, lock=True)
        if require_read
        else frappe.get_doc("Rehab Charge Scheme", rows[0].name, for_update=True)
    )


def validate_order(doc, method=None):
    old = doc.get_doc_before_save()
    if any(
        str(doc.get(field) or "") != str(old.get(field) or "") if old else bool(doc.get(field))
        for field in FROZEN
    ):
        A.fail("医嘱收费快照只能由提交流程生成，不能直接改写。", frappe.PermissionError)
    if direct_rows(doc, "rehab_charge_items") != (
        direct_rows(old, "rehab_charge_items") if old else []
    ) or [row.name for row in doc.get("rehab_charge_items") or []] != (
        [row.name for row in old.get("rehab_charge_items") or []] if old else []
    ):
        A.fail("医嘱收费冻结明细只能由提交流程生成。", frappe.PermissionError)
    if old and old.status != "Draft" and doc.get("rehab_order_item") != old.get("rehab_order_item"):
        A.fail("已提交医嘱的医嘱项目来源不可更换。")
    if (not old or old.status == "Draft") and doc.status != "Cancelled":
        from rehab.therapy_properties import assert_care_setting
        assert_care_setting(doc.therapy_type, doc.care_setting, lock=True)
        from rehab.charge_order_item import assert_legacy_therapy, validate_legacy_selection

        project = validate_legacy_selection(
            doc.get("rehab_order_item"), doc.therapy_type, doc.company
        )
        from rehab.order_classification import assert_treatment

        assert_treatment(project)
        if not project:
            configured = frappe.db.exists(
                "Rehab Charge Scheme",
                {"therapy_type": doc.therapy_type, "company": doc.company, "docstatus": 1},
            )
            configured = configured or frappe.db.sql(
                """select c.name from `tabRehab Order Item Charge` c
                join `tabRehab Order Item` p on p.name=c.parent
                join `tabRehab Therapy Order Item` m on m.order_item=p.name
                where c.parenttype='Rehab Order Item' and c.parentfield='charge_items'
                and m.parent=%s and m.parenttype='Therapy Type' and m.parentfield='rehab_order_items'
                and p.disabled=0 and p.use_direct_charges=1
                and c.enabled=1 limit 1""",
                (doc.therapy_type,),
            )
            if configured and doc.status == "Pending Review":
                A.fail("此治疗项目已有医嘱项目收费方案，请明确选择康复医嘱项目后提交。")
        if doc.status == "Pending Review" and project:
            frappe.db.get_value("Rehab Order Item", project.name, "name", for_update=True)
            # Reload under the parent lock so a concurrent catalogue edit cannot
            # leave the order with a stale pre-lock charge definition.
            project = frappe.get_doc("Rehab Order Item", project.name, for_update=True)
            assert_legacy_therapy(project, doc.therapy_type)
            if project.disabled:
                A.fail("医嘱项目已变化，请重新核实。")
            if project.use_direct_charges:
                freeze_direct(doc, project)
                return
            plan = effective(project.name, doc.company, today(), require_read=True)
            configured = frappe.db.exists(
                "Rehab Charge Scheme",
                {"order_item": project.name, "company": doc.company, "docstatus": 1},
            )
            if configured and not plan:
                A.fail("此医嘱项目没有当前有效的收费关联方案，请先核实配置。")
            if plan:
                value = {
                    "schema": "rehab-multi-charge-v1",
                    "scheme": plan.name,
                    "definition": definition(plan),
                    "order": doc.name,
                    "patient": doc.patient,
                    "company": doc.company,
                    "therapy_type": doc.therapy_type,
                }
                doc.rehab_charge_scheme = plan.name
                doc.rehab_charge_snapshot = json.dumps(
                    value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                )
                doc.rehab_charge_digest = digest(value)


def snapshot(order):
    raw = order.get("rehab_charge_snapshot")
    if not raw:
        if order.get("rehab_charge_scheme") or order.get("rehab_charge_digest"):
            A.fail("医嘱收费关联快照不完整。")
        return None
    try:
        value = json.loads(raw)
    except ValueError, TypeError:
        A.fail("医嘱收费关联快照无效。")
    if (
        not isinstance(value, dict)
        or value.get("schema") not in ("rehab-multi-charge-v1", "rehab-order-item-charges-v1")
        or digest(value) != order.get("rehab_charge_digest")
    ):
        A.fail("医嘱收费关联快照摘要不一致。")
    if any(
        (value.get(key) or "") != (order.get(field) or "")
        for key, field in (
            ("scheme", "rehab_charge_scheme"),
            ("order", "name"),
            ("patient", "patient"),
            ("company", "company"),
            ("therapy_type", "therapy_type"),
        )
    ):
        A.fail("收费关联快照与实际医嘱来源不一致。")
    plan = value.get("definition")
    if (
        not isinstance(plan, dict)
        or any(
            plan.get(key) != order.get(field)
            for key, field in (
                ("order_item", "rehab_order_item"),
                ("therapy_type", "therapy_type"),
                ("company", "company"),
            )
        )
        or not isinstance(plan.get("lines"), list)
    ):
        A.fail("收费关联快照的方案来源不一致。")
    if value["schema"] == "rehab-order-item-charges-v1" and (
        plan["lines"] != direct_rows(order, "rehab_charge_items")
    ):
        A.fail("医嘱收费冻结明细与快照不一致。")
    return value


def freeze_direct(order, project):
    lines = direct_rows(project)
    value = {
        "schema": "rehab-order-item-charges-v1",
        "scheme": "",
        "definition": {
            "order_item": project.name,
            "therapy_type": order.therapy_type,
            "company": order.company,
            "version": str(project.modified),
            "lines": lines,
        },
        "order": order.name,
        "patient": order.patient,
        "company": order.company,
        "therapy_type": order.therapy_type,
    }
    order.rehab_charge_scheme = None
    order.set(
        "rehab_charge_items",
        [
            {"line_key": line["key"], **{key: val for key, val in line.items() if key != "key"}}
            for line in lines
        ],
    )
    order.rehab_charge_snapshot = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    order.rehab_charge_digest = digest(value)


def mapped_lines(order):
    value = snapshot(order)
    return [row for row in value["definition"]["lines"] if row["enabled"]] if value else None


def assert_current_mapping(company, therapy_type, item_code, on=None):
    """Resolve clinical-item pairs for payer rules without guessing a reverse mapping."""
    on = str(on or today())[:10]
    parents = frappe.get_all(
        "Rehab Charge Scheme",
        filters={"company": company, "therapy_type": therapy_type, "docstatus": 1, "enabled": 1},
        fields=["name", "order_item", "valid_from", "valid_upto"],
    )
    matched = []
    from rehab.therapy_catalog import order_items
    mapped = order_items(therapy_type)
    direct = frappe.get_all(
        "Rehab Order Item",
        filters={
            "name": ["in", mapped],
            "disabled": 0,
            "use_direct_charges": 1,
        },
        pluck="name",
    )
    for name in direct:
        doc = frappe.get_doc("Rehab Order Item", name)
        if any(row.enabled and row.item_code == item_code for row in doc.charge_items):
            A.checked("Rehab Order Item", name)
            matched.append(
                {
                    "doctype": "Rehab Order Item",
                    "name": name,
                    "order_item": name,
                    "content_digest": digest(direct_rows(doc)),
                    "version": str(doc.modified),
                }
            )
    for parent in parents:
        if frappe.db.get_value("Rehab Order Item", parent.order_item, "use_direct_charges"):
            continue
        if str(parent.valid_from) > on or parent.valid_upto and str(parent.valid_upto) < on:
            continue
        doc = frappe.get_doc("Rehab Charge Scheme", parent.name)
        if any(row.enabled and row.item_code == item_code for row in doc.lines):
            A.checked("Rehab Charge Scheme", doc.name)
            A.checked("Rehab Order Item", doc.order_item)
            matched.append(
                {
                    "name": doc.name,
                    "order_item": doc.order_item,
                    "content_digest": doc.content_digest,
                    "version": doc.version,
                }
            )
    if not matched:
        A.fail("收费项目不属于适用机构和治疗项目的有效医嘱收费关联。")
    return matched

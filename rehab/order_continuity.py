"""Continuations use the original order batch, version guard and audit trail."""

import json

import frappe
from frappe.utils import get_datetime, getdate, now_datetime

from rehab import charge_access as A, clinical_v8_store as store
from rehab import order_continuity_rules as rules


def linked_pairs(content):
    from rehab.doctor_workstation import treatment_order_links

    for position, target in treatment_order_links(content).items():
        ref = content["items"][position].get("continuation")
        if ref:
            yield ref, target


def already_continued(order, key, lock):
    # Called under the patient lock on confirmation. An invisible successor
    # must still prevent a second branch, without returning any identifiers.
    rows = frappe.db.sql(
        "select content_json from `tabRehab Clinical Workspace` where kind='OrderDraft' "
        "and patient=%s and company=%s and encounter_key=%s "
        "and status in ('Pending Review','Completed') and content_json like %s"
        + (" for update" if lock else ""),
        (order.patient, order.company, key, "%continuation%"),
        as_dict=True,
    )
    for row in rows:
        for ref, target in linked_pairs(json.loads(row.content_json)):
            if ref["source"] == order.name:
                status = frappe.db.get_value("Rehab Order", target, "status", for_update=lock)
                if status not in ("Cancelled", "Rejected"):
                    return True
    return False


def inspect(patient, key, company, mode, name, modified, lock=False):
    from rehab import clinical_v8_orders as orders

    doc, original_key = orders.native(A.text(name), lock)
    if (
        (doc.patient, doc.company, original_key) != (patient, company, key)
        or doc.requested_by != frappe.session.user
        or not store.doctor()
        or not store.V.P.allowed("Rehab Order", {"rehab_order_item", "care_setting"})
    ):
        store.deny()
    A.version(doc, A.text(modified))
    if doc.status != "Authorized" or doc.order_term != "Long Term" or doc.docstatus == 2:
        A.fail("只能从本人已下达的长期康复医嘱续开或调整。")
    if not doc.end_date or not doc.rehab_order_item:
        A.fail("原医嘱缺少有效期或关联项目，请核对原记录。")
    if already_continued(doc, key, lock):
        A.fail("原医嘱已有后续医嘱，请刷新后核对最新医嘱。")
    # Confirm against a current locking read even after a prior snapshot read.
    stops = frappe.db.sql(
        "select coalesce(scope_starts_at,paused_at) as at_time, paused_by "
        "from `tabRehab Treatment Hold` where patient=%s and company=%s and encounter_key=%s "
        "and rehab_order=%s and status='Stopped' order by scope_starts_at asc limit 1"
        + (" for update" if lock else ""),
        (patient, company, key, doc.name),
        as_dict=True,
    )
    stop = None
    if stops:
        from rehab.treatment_hold_api import clinical_manager

        if not stops[0].at_time or not (
            clinical_manager() or stops[0].paused_by == frappe.session.user
        ):
            A.fail("无法核对停止生效时间，请联系有权限的人员核实。")
        stop = get_datetime(stops[0].at_time)
    first = store.rule(rules.earliest, mode, now_datetime().date(), getdate(doc.end_date), stop)
    source = dict(
        name=doc.name,
        modified=str(doc.modified),
        order_item=doc.rehab_order_item,
        therapy_type=doc.therapy_type,
        care_setting=doc.care_setting,
        sessions=doc.sessions_planned,
        start_date=str(doc.start_date),
        end_date=str(doc.end_date),
        stop_at=str(stop) if stop else None,
        earliest=str(first) if first else None,
        frequency=doc.frequency,
    )
    return doc, source, first


def check(item, patient, key, company, complete, lock):
    ref = item.get("continuation")
    if not isinstance(ref, dict) or set(ref) != {"mode", "source", "modified", "reason"}:
        A.fail("续开或调整缺少来源、版本或临床依据。")
    _, source, first = inspect(
        patient, key, company, ref["mode"], ref["source"], ref["modified"], lock
    )
    store.rule(rules.validate_change, item, source, first, complete)
    return source

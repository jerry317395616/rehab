"""Durable, actor-bound receipts for changes to native rehabilitation charges."""

import json

import frappe
from frappe.utils import get_datetime

from rehab import charge_access as A
from rehab.assessment_rules import digest
from rehab.billing_v11_models import controlled
from rehab.patient_portal_rules import canonical
from rehab.protocol_api import actor_lock

DOCTYPE = "Rehab Billing Workspace Operation"
PREFIX = "execution_charge."


def begin(action, request, payload):
    identifier = A.text(request, 64)
    fingerprint = digest([action, payload])
    actor_lock()
    rows = frappe.db.sql(
        """select action,request_digest,receipt_json,extra_json from `tabRehab Billing Workspace Operation`
           where actor=%s and request_id=%s lock in share mode""",
        (frappe.session.user, identifier), as_dict=True,
    )
    if rows:
        original = rows[0]
        if original.action != PREFIX + action or original.request_digest != fingerprint:
            A.fail("同一操作请求不能更换单据、金额或办理内容。")
        return identifier, fingerprint, (json.loads(original.receipt_json)["result"], json.loads(original.extra_json))
    return identifier, fingerprint, None


def matches(extra, invoice, session):
    return (extra.get("invoice_created") == get_datetime(invoice.creation).isoformat(timespec="microseconds")
            and extra.get("session") == session)


def record(action, identifier, fingerprint, invoice, session, result, reason=""):
    extra = dict(reason=reason, session=session,
                 invoice_created=get_datetime(invoice.creation).isoformat(timespec="microseconds"))
    with controlled():
        frappe.get_doc(dict(
            doctype=DOCTYPE, actor=frappe.session.user, request_id=identifier,
            action=PREFIX + action, request_digest=fingerprint, target=invoice.name,
            refs_json=canonical([dict(kind="source", doctype="Therapy Session", name=session)]),
            receipt_json=canonical(dict(result=result)), extra_json=canonical(extra),
        )).insert(ignore_permissions=True)


def history(invoice, session, visible_documents):
    rows = frappe.get_all(DOCTYPE, filters={"target": invoice.name, "action": ["like", PREFIX + "%"],
                                          "creation": [">=", invoice.creation]},
                          fields=["name", "actor", "action", "creation", "extra_json", "receipt_json"],
                          order_by="creation desc,name desc", limit_page_length=60)
    result = []
    for row in rows:
        extra = json.loads(row.extra_json)
        if not matches(extra, invoice, session):
            continue
        reference = json.loads(row.receipt_json)["result"].get("document")
        result.append(dict(
            id=row.name, actor=frappe.db.get_value("User", row.actor, "full_name") or "已认证办理人",
            action=row.action.removeprefix(PREFIX), at=str(row.creation),
            reason=extra.get("reason") or "", reference=reference if reference in visible_documents else None,
        ))
    return result

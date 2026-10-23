import frappe
from rehab import workflow
from rehab.integrations import integration_status, request_ca_signature
from rehab.permissions import has_app_permission, is_manager


def _require_access():
    if not has_app_permission():
        frappe.throw("您没有康复管理应用的访问权限。", frappe.PermissionError)


@frappe.whitelist()
def get_dashboard():
    _require_access()
    from rehab.clinical_api import get_activity_summary
    # get_list enforces both role/doc visibility and User Permissions.
    counts = {}
    for key, status in (("draft", "Draft"), ("pending_review", "Pending Review"),
                        ("awaiting_signature", "Awaiting Signature"), ("authorized", "Authorized")):
        rows = frappe.get_list("Rehab Order", filters={"status": status},
                               fields=[{"COUNT": "name", "as": "total"}], order_by=None)
        counts[key] = int(rows[0].total) if rows else 0
    orders = frappe.get_list("Rehab Order", fields=[
        "name", "patient", "patient_name", "therapy_type", "status", "clinical_reviewer", "modified"
    ], order_by="modified desc", limit_page_length=30)
    return {
        "counts": counts, "orders": orders, "integrations": integration_status(),
        "capabilities": {"can_create": frappe.has_permission("Rehab Order", "create"), "can_manage": is_manager()},
        "activity": get_activity_summary(),
        "phase": "Patient overview, assessment workflow and order authorization",
    }


@frappe.whitelist(methods=["POST"])
def submit_order(name):
    _require_access()
    return workflow.submit_order(name)


@frappe.whitelist(methods=["POST"])
def review_order(name, decision, comment=""):
    _require_access()
    return workflow.review_order(name, decision, comment)


@frappe.whitelist(methods=["POST"])
def cancel_order(name, reason):
    _require_access()
    return workflow.cancel_order(name, reason)


@frappe.whitelist(methods=["POST"])
def request_signature(name):
    _require_access()
    doc = workflow.locked_order(name)
    if not is_manager() and frappe.session.user not in (doc.requested_by, doc.clinical_reviewer):
        frappe.throw("您没有该医嘱的签章申请权限。", frappe.PermissionError)
    if doc.status != "Awaiting Signature":
        frappe.throw("医嘱须先完成临床确认。")
    return request_ca_signature(doc)


@frappe.whitelist()
def get_order_events(name):
    _require_access()
    doc = frappe.get_doc("Rehab Order", name)
    doc.check_permission("read")
    return frappe.get_all("Rehab Order Event", filters={"rehab_order": name}, fields=[
        "action", "from_status", "to_status", "actor", "event_time", "comment"
    ], order_by="creation asc", limit_page_length=500)


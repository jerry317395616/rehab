import frappe
from rehab.read_projection import read_view
from rehab import workflow
from rehab.integrations import integration_status, request_ca_signature
from rehab.permissions import has_app_permission, is_manager
from rehab.screening_api import atomic


def _require_access():
    if not has_app_permission():
        frappe.throw("您没有康复管理应用的访问权限。", frappe.PermissionError)


@frappe.whitelist()
@read_view
def get_dashboard():
    _require_access()
    from rehab.clinical_api import get_activity_summary
    from rehab.overview_sources import order_overview
    overview = order_overview()
    return {
        **overview, "integrations": integration_status(),
        "capabilities": {"can_create": bool(overview['orders_available'] and frappe.has_permission("Rehab Order", "create")), "can_manage": is_manager()},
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
@atomic
def request_signature(name):
    _require_access()
    doc = workflow.locked_order(name)
    if not is_manager() and frappe.session.user not in (doc.requested_by, doc.clinical_reviewer):
        frappe.throw("您没有该医嘱的签章申请权限。", frappe.PermissionError)
    if doc.status not in ("Awaiting Signature","Authorized"):
        frappe.throw("医嘱须先完成临床确认。")
    return request_ca_signature(doc)


@frappe.whitelist()
def get_order_events(name):
    _require_access()
    from rehab.overview_sources import order_events
    return order_events(name)


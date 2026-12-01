from rehab.function_access import business_whitelist
import frappe
from rehab.read_projection import read_view
from rehab import workflow
from rehab.integrations import integration_status
from rehab.permissions import has_app_permission, is_manager


def _require_access():
    if not has_app_permission():
        frappe.throw("您没有康复管理应用的访问权限。", frappe.PermissionError)


@business_whitelist()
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


@business_whitelist(methods=["POST"])
def submit_order(name):
    _require_access()
    return workflow.submit_order(name)


@business_whitelist(methods=["POST"])
def review_order(name, decision, comment=""):
    _require_access()
    return workflow.review_order(name, decision, comment)


@business_whitelist(methods=["POST"])
def cancel_order(name, reason):
    _require_access()
    return workflow.cancel_order(name, reason)


@business_whitelist()
def get_order_events(name):
    _require_access()
    from rehab.overview_sources import order_events
    return order_events(name)


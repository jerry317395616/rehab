"""Explicit adapter boundary; no signing mock, public callback or arbitrary URL execution."""
import frappe


def integration_status():
    return {"his": {"status": "not_configured"}, "ca": {"status": "not_configured"}}


def require_signature_provider():
    # An authentic adapter and its evidence validation will be implemented after
    # the hospital selects its CA provider. Database flags alone cannot enable it.
    error = signature_provider_error()
    if error:
        frappe.throw(error)


def signature_provider_error():
    """A read-only status boundary shared by execution and printed previews."""
    return "CA 验签服务尚未接入，系统不会放行任何康复治疗或计费。"


def request_ca_signature(order):
    frappe.throw(
        "CA 电子签章尚未接入。临床确认已保留，医嘱将停留在待签章状态，治疗和计费继续锁定。"
        "请在确定 CA 厂商及验签接口后配置正式适配器。"
    )


import frappe
from frappe.utils import getdate
from rehab.state import authorization_error
from rehab.integrations import require_signature_provider


def assert_authorized_order(order_name, patient=None, therapy_type=None, company=None, lock=False):
    if not order_name:
        frappe.throw("必须关联已完成临床确认和 CA 签章验证的康复医嘱。")
    order = frappe.get_doc("Rehab Order", order_name, for_update=lock)
    order.check_permission("read")
    error = authorization_error(order)
    if error:
        frappe.throw(error)
    require_signature_provider()
    for field, expected in (("patient", patient), ("therapy_type", therapy_type), ("company", company)):
        if expected is not None and order.get(field) != expected:
            frappe.throw("治疗或收费记录与康复医嘱的患者、项目或机构不一致。")
    if order.start_date and getdate(order.start_date) > getdate():
        frappe.throw("康复医嘱尚未到生效日期。")
    if order.end_date and getdate(order.end_date) < getdate():
        frappe.throw("康复医嘱已超过有效日期。")
    return order


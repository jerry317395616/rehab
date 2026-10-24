import frappe
from frappe.utils import getdate,now_datetime
from rehab.state import authorization_error
from rehab.integrations import require_signature_provider, signature_provider_error
from rehab.clinical_time_rules import validate_chronology
from rehab.prescription_rules import execution_schema_error


def execution_time_error(order,execution_at=None):
    try:validate_chronology(order,now_datetime(),execution_at)
    except ValueError as error:return str(error)
    return None


def admission_error(order):
    """Internal policy existence check; it never returns hidden admission data."""
    if not order.get("inpatient_record"):
        return None
    current = frappe.db.sql("select ip.name from `tabInpatient Record` ip join `tabPatient` p on p.name=ip.patient "
        "where ip.name=%s and ip.patient=%s and ip.company=%s and ip.docstatus!=2 "
        "and ip.status in ('Admitted','Discharge Scheduled') and p.inpatient_record=ip.name limit 1",
        (order.get("inpatient_record"),order.get("patient"),order.get("company")))
    return None if current else "医嘱关联的住院记录已失效或已变更，请核对当前在院信息。"


def date_error(order):
    if order.get("start_date") and getdate(order.get("start_date")) > getdate():
        return "康复医嘱尚未到生效日期。"
    if order.get("end_date") and getdate(order.get("end_date")) < getdate():
        return "康复医嘱已超过有效日期。"
    return None


def order_readiness(order):
    """Read-only evaluation; printing does not create authorization or signatures."""
    error = authorization_error(order) or execution_schema_error(order) or execution_time_error(order) or date_error(order) or admission_error(order) or signature_provider_error()
    return {"effective":not bool(error),"reason":error or "医嘱当前通过授权校验；执行时仍须重新核验。"}


def assert_authorized_order(order_name, patient=None, therapy_type=None, company=None, lock=False,historical_refund=False):
    if not order_name:
        frappe.throw("必须关联已完成临床确认和 CA 签章验证的康复医嘱。")
    order = frappe.get_doc("Rehab Order", order_name, for_update=lock)
    order.check_permission("read")
    error = authorization_error(order)
    if error:
        frappe.throw(error)
    require_signature_provider()
    if not historical_refund:
        error=execution_schema_error(order)
        if error:frappe.throw(error)
    for field, expected in (("patient", patient), ("therapy_type", therapy_type), ("company", company)):
        if expected is not None and order.get(field) != expected:
            frappe.throw("治疗或收费记录与康复医嘱的患者、项目或机构不一致。")
    # A verified credit note corrects an already submitted historical charge;
    # today's discharge/expiry must not turn that correction into new treatment.
    # CA, signed hash, identity and chronology remain mandatory in both cases.
    error = execution_time_error(order) or (None if historical_refund else (date_error(order) or admission_error(order)))
    if error:
        frappe.throw(error)
    return order


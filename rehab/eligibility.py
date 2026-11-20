import frappe
from frappe.utils import getdate,now_datetime
from rehab.state import authorization_error
from rehab.clinical_time_rules import validate_chronology
from rehab.prescription_rules import execution_schema_error


def execution_time_error(order,execution_at=None):
    try:validate_chronology(order,now_datetime(),execution_at)
    except ValueError as error:return str(error)
    return None


def admission_error(order, lock=False):
    """Internal policy existence check; it never returns hidden admission data."""
    from rehab.discharge_status import authoritative_state
    state=authoritative_state(order,lock=lock)
    if state=='discharged':return '患者本次住院已出院，不能继续执行住院或床旁治疗。'
    if state=='unknown':return '住院或就诊状态待核对，请先核实本次住院关联。'
    return None


def date_error(order):
    if order.get("start_date") and getdate(order.get("start_date")) > getdate():
        return "康复医嘱尚未到生效日期。"
    if order.get("end_date") and getdate(order.get("end_date")) < getdate():
        return "康复医嘱已超过有效日期。"
    return None


def order_readiness(order):
    """Read-only evaluation; printing does not create authorization or signatures."""
    error = authorization_error(order) or execution_schema_error(order) or execution_time_error(order) or date_error(order) or admission_error(order)
    return {"effective":not bool(error),"reason":error or "医嘱当前通过授权校验；执行时仍须重新核验。"}


def assert_authorized_order(order_name, patient=None, therapy_type=None, company=None, lock=False,
                            historical_refund=False, service_at=None):
    if not order_name:
        frappe.throw("必须关联已完成临床确认的康复医嘱。")
    order = frappe.get_doc("Rehab Order", order_name, for_update=lock)
    order.check_permission("read")
    error = authorization_error(order)
    if error:
        frappe.throw(error)
    if not historical_refund:
        error=execution_schema_error(order)
        if error:frappe.throw(error)
    for field, expected in (("patient", patient), ("therapy_type", therapy_type), ("company", company)):
        if expected is not None and order.get(field) != expected:
            frappe.throw("治疗或收费记录与康复医嘱的患者、项目或机构不一致。")
    # A verified credit note corrects an already submitted historical charge;
    # today's discharge/expiry must not turn that correction into new treatment.
    # The confirmed version, identity and chronology are required in both cases.
    if service_at is not None and service_at > now_datetime():
        frappe.throw("实际治疗时间不能晚于当前时间。")
    error = execution_time_error(order, service_at)
    if not error and not historical_refund and service_at is None:
        error = date_error(order) or admission_error(order, lock=True)
    if error:
        frappe.throw(error)
    return order


def billing_service_at(session):
    """A submitted session uses the site-local time at which care took place."""
    from frappe.utils import get_datetime, get_time
    from datetime import datetime

    if not session.get("start_date") or session.get("start_time") is None:
        frappe.throw("收费来源缺少实际治疗日期或时间。")
    return datetime.combine(get_datetime(session.get("start_date")).date(), get_time(session.get("start_time")))


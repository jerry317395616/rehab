"""Server-side authorization boundaries for Marley therapy and ERPNext billing.

Hooks run for every user (including Administrator) and API/import path. Planning
is unrestricted; creating a Therapy Session already creates nursing tasks in
Marley, so even a draft session must pass the clinical authorization boundary.
There is deliberately no test flag, role, zero-price or refund bypass.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

import frappe
from frappe import _


THERAPY_REFERENCES = {"Therapy Session", "Therapy Plan", "Therapy Type", "Therapy Plan Template"}
CLINICAL_REFERENCES = THERAPY_REFERENCES | {"Service Request", "Patient Appointment"}
SESSION_IDENTITY_FIELDS = (
    "rehab_order", "patient", "company", "therapy_type", "therapy_plan", "appointment", "service_request",'rehab_treatment_task'
)


def _fail(message):
    frappe.throw(_(message), title=_("康复医嘱校验未通过"))


def _authorized_order(name, *, patient, therapy_type, company,historical_refund=False, service_at=None):
    # Import here so dependency-free guard tests do not stub the eligibility
    # module, and all runtime decisions use its authoritative CA verification.
    from rehab.eligibility import assert_authorized_order

    return assert_authorized_order(name, patient=patient, therapy_type=therapy_type, company=company,
                                   lock=True, historical_refund=historical_refund, service_at=service_at)


def _require_context(doc):
    if not doc.get("patient") or not doc.get("company"):
        _fail("康复治疗和收费必须明确患者与公司，不能通过删除患者信息绕过医嘱校验。")


def _same_context(source, target):
    _require_context(source)
    _require_context(target)
    if source.get("patient") != target.get("patient") or source.get("company") != target.get("company"):
        _fail("康复单据与来源单据的患者或公司不一致。")


def _number(value):
    try:
        number = Decimal(str(value if value is not None else 0))
    except (InvalidOperation, ValueError):
        _fail("康复数量必须是有效数字。")
    if not number.is_finite():
        _fail("康复数量必须是有限数字。")
    return number


def _read(doctype, name):
    if not name:
        _fail("康复收费引用缺少来源单据。")
    # Do not use cached documents: patient/order bindings must be current.
    return frappe.get_doc(doctype, name, for_update=True)


def _one_therapy(rows):
    types = {row.get("therapy_type") for row in rows or []}
    if len(types) != 1 or not next(iter(types), None):
        _fail("当前阶段仅支持单一治疗项目与一张康复医嘱对应；多项目套餐请拆分后关联医嘱。")
    return next(iter(types))


def _plan_for_session(doc):
    if not doc.get("therapy_plan"):
        return
    plan = _read("Therapy Plan", doc.get("therapy_plan"))
    _same_context(plan, doc)
    if plan.get("docstatus") == 2:
        _fail("已取消的治疗计划不能继续执行。")
    if not plan.get("rehab_order") or plan.get("rehab_order") != doc.get("rehab_order"):
        _fail("治疗记录与治疗计划必须关联同一张康复医嘱。")
    if doc.get("therapy_type") not in {
        row.get("therapy_type") for row in plan.get("therapy_plan_details") or []
    }:
        _fail("治疗记录的项目不在关联治疗计划中。")


def _validate_session_identity(doc):
    name = doc.get("name")
    if not name or not frappe.db.exists("Therapy Session", name):
        return
    previous = _read("Therapy Session", name)
    if any((previous.get(field) or "") != (doc.get(field) or "") for field in SESSION_IDENTITY_FIELDS):
        _fail("已保存治疗记录的医嘱、患者、公司、治疗项目及治疗计划不可更换；请取消后重新创建。")


def validate_therapy_session(doc, method=None):
    """Hook: Therapy Session before_insert, validate and before_submit."""
    _require_context(doc)
    if not doc.get("therapy_type") or not doc.get("rehab_order"):
        _fail("创建或执行治疗记录前，必须关联治疗项目及已完成临床确认的康复医嘱。")
    order = _authorized_order(
        doc.get("rehab_order"), patient=doc.get("patient"),
        therapy_type=doc.get("therapy_type"), company=doc.get("company"),
    )
    from rehab.treatment_hold_api import assert_allowed, assert_replanned, assert_interval
    therapist = frappe.db.get_value('Healthcare Practitioner', doc.get('practitioner'), 'user_id') if doc.get('practitioner') else None
    assert_allowed(order, therapist, doc.get('rehab_treatment_task'))
    if doc.get('rehab_treatment_task'):
        task = frappe.get_doc('Rehab Treatment Task', doc.get('rehab_treatment_task'), for_update=True)
        if task.rehab_order != order.name or task.patient != order.patient or task.company != order.company:
            _fail('治疗记录与关联任务不一致。')
        if not task.department or task.department != order.get("clinical_department"):
            _fail("治疗任务与康复医嘱的医疗科室不一致，请核对分派与预约。")
        if doc.get("department") and doc.department != task.department:
            _fail("治疗记录的医疗科室与关联任务不一致。")
        # Use the department at scheduling time, not the practitioner's current profile.
        doc.department = task.department
        assert_replanned(order, task)
    start = end = None
    if doc.get('start_date') and doc.get('start_time') and doc.get('duration'):
        from datetime import timedelta
        from frappe.utils import get_datetime
        try:
            start = get_datetime(str(doc.get('start_date'))+' '+str(doc.get('start_time')))
            end = start + timedelta(minutes=float(doc.get('duration')))
        except (ValueError, TypeError, OverflowError):
            _fail('治疗记录的实际起止时间无效。')
    assert_interval(order, therapist, doc.get('rehab_treatment_task'), start, end)
    _validate_session_identity(doc)
    _plan_for_session(doc)
    for field, doctype in (("appointment", "Patient Appointment"), ("service_request", "Service Request")):
        if not doc.get(field):
            continue
        source = _read(doctype, doc.get(field))
        _same_context(source, doc)
        source_type = source.get("therapy_type")
        if source.get("template_dt") == "Therapy Type":
            template_type = source.get("template_dn")
            if source_type and source_type != template_type:
                _fail("来源单据的治疗项目存在冲突。")
            source_type = template_type
        if not source_type or source_type != doc.get("therapy_type"):
            _fail("治疗记录的项目与预约或服务请求不一致。")
        if source.get("docstatus") == 2 or source.get("status") == "Cancelled":
            _fail("已取消的预约或服务请求不能继续执行。")
        if source.get("therapy_plan") and source.get("therapy_plan") != doc.get("therapy_plan"):
            _fail("治疗记录与预约的治疗计划不一致。")
    # The order row is already locked above. Every concurrent session insert
    # locks the same row before this count, preventing excess reserved sessions.
    maximum = _number(order.get("sessions_planned"))
    if maximum < 1 or maximum != maximum.to_integral_value():
        _fail("康复医嘱的计划治疗次数无效。")
    filters = {"rehab_order": doc.get("rehab_order"), "docstatus": ["!=", 2]}
    if doc.get("name"):
        filters["name"] = ["!=", doc.get("name")]
    # FOR UPDATE is a current read even under REPEATABLE READ. A plain COUNT
    # could retain a snapshot created before waiting for the order row lock.
    reserved = frappe.qb.get_query(
        "Therapy Session", filters=filters, fields=["name"],
        for_update=True, ignore_permissions=True,
    ).run(as_dict=True)
    if len(reserved) >= maximum:
        _fail("该康复医嘱的治疗次数已用完（包括已保存的待执行记录）。")
    if doc.get("start_date"):
        try:
            session_date = date.fromisoformat(str(doc.get("start_date"))[:10])
            outside_start = order.get("start_date") and session_date < date.fromisoformat(str(order.get("start_date"))[:10])
            outside_end = order.get("end_date") and session_date > date.fromisoformat(str(order.get("end_date"))[:10])
        except ValueError:
            _fail("治疗日期或医嘱有效期格式无效。")
        if outside_start or outside_end:
            _fail("治疗日期不在康复医嘱的有效期内。")
    from rehab.state import STRUCTURED_CONTENT_SCHEMAS
    if order.get('content_schema') in STRUCTURED_CONTENT_SCHEMAS:
        from rehab.prescription_policy import assert_session
        assert_session(doc,order)
    elif doc.get('rehab_treatment_task'):
        _fail('历史医嘱不能写入新版本的受控治疗任务绑定。')


@dataclass(frozen=True)
class TherapyContext:
    therapy_type: str
    item_code: str | None
    order_name: str | None = None


def _type_context(name, order_name=None, *, allow_frozen=False):
    therapy = _read("Therapy Type", name)
    if not therapy.get("item") and not allow_frozen:
        _fail("治疗项目尚未配置有效的收费物料。")
    return TherapyContext(name, therapy.get("item"), order_name)


def _template_context(name, order_name=None):
    template = _read("Therapy Plan Template", name)
    if not template.get("linked_item"):
        _fail("治疗套餐尚未配置有效的收费物料。")
    return TherapyContext(_one_therapy(template.get("therapy_types")), template.get("linked_item"), order_name)


def _plan_context(plan, invoice):
    _same_context(plan, invoice)
    if plan.get("docstatus") != 1:
        _fail("治疗计划必须提交后才能作为收费来源。")
    if not plan.get("rehab_order"):
        _fail("治疗计划尚未关联康复医嘱，不能收费。")
    if not plan.get("therapy_plan_template"):
        _fail("治疗计划未使用收费套餐，请从对应治疗记录生成收费。")
    context = _template_context(plan.get("therapy_plan_template"), plan.get("rehab_order"))
    if _one_therapy(plan.get("therapy_plan_details")) != context.therapy_type:
        _fail("治疗计划与收费套餐中的治疗项目不一致。")
    return context


def _reference_context(row, invoice):
    """Resolve clinical references even if the billed item was substituted."""
    reference_dt, reference_dn = row.get("reference_dt"), row.get("reference_dn")
    if reference_dt not in CLINICAL_REFERENCES:
        return None
    source = _read(reference_dt, reference_dn)
    if reference_dt == "Therapy Type":
        return _type_context(reference_dn)
    if reference_dt == "Therapy Plan Template":
        return _template_context(reference_dn)
    if reference_dt == "Therapy Plan":
        return _plan_context(source, invoice)
    if reference_dt == "Therapy Session":
        _same_context(source, invoice)
        if source.get("docstatus") != 1:
            _fail("治疗记录必须提交后才能作为收费来源。")
        if not source.get("rehab_order"):
            _fail("治疗记录尚未关联康复医嘱，不能收费。")
        _plan_for_session(source)
        # Independent treatment projects can use the order's frozen charge lines.
        return _type_context(source.get("therapy_type"), source.get("rehab_order"), allow_frozen=True)

    # Marley also bills Therapy Type through Service Request / Appointment.
    therapy_type = source.get("therapy_type")
    if source.get("template_dt") == "Therapy Type":
        if therapy_type and therapy_type != source.get("template_dn"):
            _fail("来源单据的治疗项目存在冲突。")
        therapy_type = source.get("template_dn")
    if not therapy_type and source.get("template_dt") != "Therapy Plan Template" and not source.get("therapy_plan"):
        return None  # Ordinary consultations/lab requests are outside this guard.
    _same_context(source, invoice)
    if source.get("docstatus") == 2 or source.get("status") == "Cancelled":
        _fail("已取消的康复预约或服务请求不能收费。")
    if reference_dt == "Service Request" and source.get("docstatus") != 1:
        _fail("康复服务请求必须提交后才能收费。")
    # No reliable signed-order binding exists on an unlinked legacy request.
    # Fail closed until the adapter establishes the Therapy Plan association.
    if not source.get("therapy_plan"):
        _fail("康复预约或服务请求尚未关联带有康复医嘱的治疗计划，请从治疗计划或治疗记录收费。")
    plan = _read("Therapy Plan", source.get("therapy_plan"))
    _same_context(plan, invoice)
    if plan.get("docstatus") == 2 or not plan.get("rehab_order"):
        _fail("康复预约的治疗计划无效或未关联医嘱。")
    if not therapy_type:
        return _plan_context(plan, invoice)
    if therapy_type not in {entry.get("therapy_type") for entry in plan.get("therapy_plan_details") or []}:
        _fail("康复预约的治疗项目与治疗计划不一致。")
    return _type_context(therapy_type, plan.get("rehab_order"))


def _item_mappings(rows, company=None):
    codes = sorted({row.get("item_code") for row in rows if row.get("item_code")})
    mappings = {}
    if not codes:
        return mappings
    for doctype, field in (("Therapy Type", "item"), ("Therapy Plan Template", "linked_item")):
        for record in frappe.get_all(doctype, filters={field: ["in", codes]}, fields=["name", field]):
            mappings.setdefault(record.get(field), []).append((doctype, record.get("name")))
    if frappe.db.table_exists("Rehab Charge Scheme"):
        from rehab.charge_billing import extra_item_codes
        for code in extra_item_codes(codes, company):
            mappings.setdefault(code, []).append(("Rehab Charge Scheme", ""))
    return mappings


def _row_context(row, invoice, mappings):
    context = _reference_context(row, invoice)
    candidates = mappings.get(row.get("item_code"), [])
    if context:
        if not context.item_code or context.item_code != row.get("item_code"):
            if not frappe.db.table_exists("Rehab Charge Scheme"):
                _fail("收费物料与康复来源单据的治疗项目不一致，不能替换物料绕过校验。")
            from rehab.charge_billing import accepts
            if not accepts(row.get("rehab_order") or context.order_name, row):
                _fail("收费物料与康复来源单据的治疗项目不一致，不能替换物料绕过校验。")
        return context
    if not candidates and not row.get("rehab_order"):
        return None
    if row.get("reference_dt") or row.get("reference_dn"):
        _fail("康复收费物料不能引用无关或不完整的来源单据。")
    candidates = [candidate for candidate in candidates if candidate[0] != "Rehab Charge Scheme"]
    if len(candidates) != 1:
        _fail("收费物料对应的康复项目不明确，请提供准确的治疗记录或计划引用。")
    doctype, name = candidates[0]
    return _type_context(name) if doctype == "Therapy Type" else _template_context(name)


def _validate_charge(invoice, row, context,*,historical_refund=False):
    _require_context(invoice)
    order_name = row.get("rehab_order") or context.order_name
    if not order_name:
        _fail("康复收费行必须关联已完成临床确认的康复医嘱。")
    if context.order_name and order_name != context.order_name:
        _fail("收费行与来源单据必须关联同一张康复医嘱。")
    service = {}
    if row.get("reference_dt") == "Therapy Session" and not historical_refund:
        source = _read("Therapy Session", row.reference_dn)
        if source.get("start_date") and source.get("start_time") is not None:
            from rehab.eligibility import billing_service_at

            service["service_at"] = billing_service_at(source)
    order = _authorized_order(
        order_name, patient=invoice.get("patient"), therapy_type=context.therapy_type,
        company=invoice.get("company"),
        historical_refund=historical_refund, **service,
    )
    if not historical_refund:
        from rehab.treatment_hold_api import assert_charge
        assert_charge(order, row)
    # Persist the verified association, including invoices generated by Marley
    # mappers which do not know about this custom field.
    row.rehab_order = order.get("name")
    from rehab.state import STRUCTURED_CONTENT_SCHEMAS
    if order.get('content_schema') in STRUCTURED_CONTENT_SCHEMAS:
        from rehab.prescription_policy import assert_charge
        assert_charge(invoice,row,order)
    return order


def _validate_refund(invoice, row, context, originals):
    original_name = invoice.get("return_against")
    if not original_name:
        _fail("康复退款必须关联原已提交收费单据。")
    if original_name not in originals:
        originals[original_name] = _read("Sales Invoice", original_name)
    original = originals[original_name]
    if original.get("docstatus") != 1 or original.get("is_return"):
        _fail("康复退款只能引用原已提交的正常收费单据。")
    _same_context(original, invoice)
    if original.get("customer") != invoice.get("customer"):
        _fail("康复退款与原收费单据的客户不一致。")
    original_row = next((entry for entry in original.get("items") or [] if entry.get("name") == row.get("sales_invoice_item")), None)
    if not original_row:
        _fail("康复退款必须逐行关联原发票明细。")
    if not original_row.get("rehab_order"):
        _fail("原收费明细缺少可核验的康复医嘱，不允许自动退款。")
    for field in ("item_code", "reference_dt", "reference_dn"):
        if (original_row.get(field) or "") != (row.get(field) or ""):
            _fail("康复退款的治疗项目和来源引用必须与原收费明细一致。")
    if row.get("rehab_order") and row.get("rehab_order") != original_row.get("rehab_order"):
        _fail("康复退款不能更换原收费明细的医嘱。")
    if context.order_name and context.order_name != original_row.get("rehab_order"):
        _fail("原收费来源与医嘱关联已发生变化，需核查后退款。")
    row.rehab_order = original_row.get("rehab_order")
    if _number(row.get("qty")) >= 0 or _number(original_row.get("qty")) <= 0:
        _fail("康复退款数量必须为负数，且原收费数量必须为正数。")
    if abs(_number(row.get("qty"))) > _number(original_row.get("qty")):
        _fail("康复退款数量不能超过原收费明细数量。")
    # ERPNext additionally validates cumulative returns/amounts. Authorization
    # is still required here: is_return is never a clinical execution bypass.
    _validate_charge(original, original_row, context,historical_refund=True)
    _validate_charge(invoice, row, context,historical_refund=True)


def validate_sales_invoice(doc, method=None):
    """Hook: Sales Invoice validate and before_submit; non-therapy rows pass."""
    rows = doc.get("items") or []
    mappings = _item_mappings(rows, doc.get("company"))
    originals = {}
    for row in rows:
        context = _row_context(row, doc, mappings)
        if not context:
            # Detect stripping every therapy marker from a credit-note line.
            # Normal non-therapy refunds retain ERPNext's standard behavior.
            if doc.get("is_return") and doc.get("return_against") and row.get("sales_invoice_item"):
                original_name = doc.get("return_against")
                if original_name not in originals:
                    originals[original_name] = _read("Sales Invoice", original_name)
                original = originals[original_name]
                original_row = next((entry for entry in original.get("items") or [] if entry.get("name") == row.get("sales_invoice_item")), None)
                if original_row and (
                    original_row.get("rehab_order")
                    or _row_context(original_row, original, _item_mappings([original_row]))
                ):
                    _fail("康复退款不能移除原收费明细的治疗项目、医嘱或来源引用。")
            continue
        if doc.get("is_return"):
            _validate_refund(doc, row, context, originals)
        else:
            if _number(row.get("qty")) <= 0:
                _fail("康复收费数量必须为正数；退款请关联原收费单据办理。")
            _validate_charge(doc, row, context)
    if frappe.db.table_exists("Rehab Charge Scheme"):
        from rehab.charge_billing import validate_invoice
        validate_invoice(doc)

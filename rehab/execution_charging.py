"""Read the execution billing queue from submitted sessions and original invoices."""

import frappe
from rehab import execution_charge_scope as collection
from frappe.query_builder.functions import Count
from frappe.utils import getdate
from pypika import Order

from rehab import charge_access as A

SESSION = "Therapy Session"
TASK = "Rehab Treatment Task"
INVOICE = "Sales Invoice"
FLAG = "rehab_charge_on_execution"
SOURCE = ("patient", "company", "therapy_type", "practitioner",
          "rehab_order", "rehab_treatment_task", "start_date", "start_time", "duration")


def invoices(sessions):
    if not sessions:
        return {}
    rows = frappe.db.sql(
        """select distinct i.reference_dn as session, p.name, p.docstatus, p.is_return,
                         p.return_against, p.outstanding_amount
           from `tabSales Invoice Item` i join `tabSales Invoice` p on p.name=i.parent
           where i.reference_dt=%s and i.reference_dn in %s and i.docstatus!=2 and p.docstatus!=2
           order by p.docstatus desc, p.name""",
        (SESSION, tuple(sessions)), as_dict=True,
    )
    if rows:
        visible={r.name for r in A.query(INVOICE,fields=["name"],filters={"name":["in",list({row.name for row in rows})]},limit=None)}
        rows=[r for r in rows if r.name in visible]
    results = {}
    for row in rows:
        if not row.is_return:
            entry = results.setdefault(row.session, dict(state="Invoiced" if row.docstatus else "Draft",
                                                          invoice=row.name, has_return=False))
            if entry["invoice"] != row.name:
                entry["state"] = "Conflict"
    for row in rows:
        value = results.get(row.session)
        if value and row.is_return and row.docstatus == 1 and row.return_against == value["invoice"]:
            value["has_return"] = True
            if row.outstanding_amount is not None and row.outstanding_amount < 0:
                value["has_open_credit"] = True
    return results


def task_matches(task, session):
    return bool(task and task.status == "Completed" and session.docstatus == 1
                and task.get("therapy_session") == session.name and session.get("rehab_treatment_task") == task.name
                and all(task.get(field) == session.get(field)
                        for field in ("patient", "company", "therapy_type", "rehab_order")))


def task_status(task):
    name = task.get("therapy_session")
    if task.status != "Completed" or not name:
        return None
    session = frappe.db.get_value(SESSION, name, ["name", "docstatus", *SOURCE], as_dict=True)
    if not session or not task_matches(task, session):
        return None
    value = invoices([name]).get(name)
    if value:
        return {"state": value["state"], "has_return": value["has_return"]}
    enabled = frappe.db.get_value("Therapy Type", task.therapy_type, FLAG)
    return {"state": "Pending" if enabled else "NotEnabled"}


def assert_reviewable(session, order=None, *, lock=True):
    from rehab.charge_binding import mapped_lines
    from rehab.eligibility import assert_authorized_order, billing_service_at
    from rehab.execution_document_gate import check_invoice_sources
    from rehab.treatment_hold_api import assert_charge

    if not frappe.db.get_value("Therapy Type", session.therapy_type, FLAG):
        A.fail("治疗项目当前未开启执行计费。")
    task = frappe.get_doc(TASK, session.rehab_treatment_task) if session.rehab_treatment_task else None
    if not task_matches(task, session):
        A.fail("请先提交实际治疗记录并完成对应治疗任务。")
    if not session.start_date or session.start_time is None or not session.duration:
        A.fail("实际治疗记录缺少完整的治疗日期、时间或时长。")
    if order is None:
        order = assert_authorized_order(session.rehab_order, patient=session.patient,
                                        therapy_type=session.therapy_type, company=session.company,
                                        service_at=billing_service_at(session))
    if not mapped_lines(order):
        A.fail("该医嘱没有冻结的收费项目，请核对原医嘱关联。")
    if not A.checked("Patient", session.patient).customer:
        A.fail("患者尚未关联收费客户，请先维护患者收费资料。")
    row = frappe._dict(rehab_order=order.name, reference_dt=SESSION, reference_dn=session.name)
    assert_charge(order, row, lock=lock)
    # Evaluate the same document policy used by native invoice submission.
    check_invoice_sources(frappe._dict(docstatus=1, patient=session.patient, company=session.company, items=[row]),
                          lock=lock)


def review_reason(session):
    messages = list(frappe.local.message_log or [])
    try:
        # A queue is only a snapshot. Draft creation and posting recheck under row locks.
        assert_reviewable(session, lock=False)
    except frappe.PermissionError:
        return "当前账号缺少核对本次收费来源的权限。"
    except (frappe.ValidationError, frappe.DoesNotExistError) as error:
        return str(error)
    finally:
        frappe.local.message_log = messages
    return None


def queue_query(view, keyword, from_date, to_date, settlement=None):
    session, task, project, patient, row, invoice = map(frappe.qb.DocType, (
        SESSION, TASK, "Therapy Type", "Patient", "Sales Invoice Item", INVOICE,
    ))
    query = A.ReadQuery().get_query(table=SESSION, fields=["name", "docstatus", *SOURCE], filters={"docstatus": 1},
                                    ignore_permissions=False, db_query_compat=True, order_by=None)
    linked = frappe.qb.from_(task).select(task.name).where(
        (task.status == "Completed") & (task.therapy_session == session.name)
        & (task.patient == session.patient) & (task.company == session.company)
        & (task.therapy_type == session.therapy_type) & (task.rehab_order == session.rehab_order))
    readable_orders = A.ReadQuery().get_query(table="Rehab Order", fields=["name"],
                                             ignore_permissions=False, db_query_compat=True, order_by=None)
    readable_patients = A.ReadQuery().get_query(table="Patient", fields=["name"],
                                               ignore_permissions=False, db_query_compat=True, order_by=None)
    query = query.where(session.rehab_treatment_task.isin(linked) & session.rehab_order.isin(readable_orders)
                        & session.patient.isin(readable_patients))
    charges = frappe.qb.from_(row).inner_join(invoice).on(invoice.name == row.parent).select(row.reference_dn).where(
        (row.reference_dt == SESSION) & (row.reference_dn == session.name)
        & (row.docstatus != 2) & (invoice.docstatus != 2)
        & ((invoice.is_return == 0) | invoice.is_return.isnull()))
    if view == "Pending":
        enabled = frappe.qb.from_(project).select(project.name).where(getattr(project, FLAG) == 1)
        query = query.where(session.therapy_type.isin(enabled) & session.name.notin(charges))
    else:
        allowed = A.ReadQuery().get_query(table=INVOICE, fields=["name"], ignore_permissions=False,
                                          db_query_compat=True, order_by=None)
        charges=charges.where(invoice.name.isin(allowed))
        if settlement:
            credit = frappe.qb.DocType(INVOICE).as_("credit_balance")
            credit_invoices = frappe.qb.from_(credit).select(credit.return_against).where(
                (credit.docstatus == 1) & (credit.is_return == 1)
                & (credit.outstanding_amount < 0) & credit.return_against.notnull())
            has_credit = invoice.name.isin(credit_invoices)
            no_credit = invoice.name.notin(credit_invoices)
            filters = {
                "Draft": invoice.docstatus == 0,
                "Unpaid": (invoice.docstatus == 1) & (invoice.outstanding_amount > 0) & no_credit
                & ((invoice.status != "Partly Paid") | invoice.status.isnull()),
                "PartlyPaid": (invoice.docstatus == 1) & (invoice.outstanding_amount > 0) & no_credit
                & (invoice.status == "Partly Paid"),
                "Settled": (invoice.docstatus == 1) & (invoice.outstanding_amount == 0) & no_credit,
                "RefundDue": (invoice.docstatus == 1) & ((invoice.outstanding_amount < 0)
                             | ((invoice.outstanding_amount == 0) & has_credit)),
                "OffsetDue": (invoice.docstatus == 1) & (invoice.outstanding_amount > 0) & has_credit,
            }
            charges = charges.where(filters[settlement])
        query = query.where(session.name.isin(charges))
    if keyword:
        pattern = A.like(A.text(keyword, 100))
        matches = readable_patients.where(patient.patient_name.like(pattern))
        matching_invoices = A.ReadQuery().get_query(table=INVOICE, fields=["name"], ignore_permissions=False,
                                                     db_query_compat=True, order_by=None)
        matching_invoices = matching_invoices.where(invoice.name.like(pattern))
        charged = frappe.qb.from_(row).select(row.reference_dn).where(
            (row.reference_dt == SESSION) & row.parent.isin(matching_invoices))
        query = query.where(session.name.like(pattern) | session.patient.isin(matches)
                            | session.patient.like(pattern) | session.therapy_type.like(pattern)
                            | session.rehab_order.like(pattern) | session.name.isin(charged))
    if from_date:
        query = query.where(session.start_date >= getdate(from_date))
    if to_date:
        query = query.where(session.start_date <= getdate(to_date))
    return query


def _require_queue(view, settlement):
    for doctype in (INVOICE, SESSION, "Rehab Order", "Patient"):
        A.require(doctype, "read")
    if not set(SOURCE).issubset(A.fields(SESSION, SOURCE)) or not A.fields("Patient", ("patient_name",)):
        A.fail("当前账号缺少治疗记录列表所需字段权限。", frappe.PermissionError)
    if view not in ("Pending", "Billed"):
        A.fail("收费列表类型无效。")
    if settlement and (view != "Billed" or settlement not in ("Draft", "Unpaid", "PartlyPaid", "Settled", "RefundDue", "OffsetDue")
                       or len(A.fields(INVOICE, ("status", "outstanding_amount"))) != 2):
        A.fail("当前结算状态筛选不可用。")


def _queue_total(base):
    return frappe.qb.from_(base.as_("sources")).select(Count("*")).run()[0][0]


def _handoff_total(settlement=None):
    """Only aggregate the same sources, constraints and company filters as the billing list."""
    with collection._collection_scope("rehab.workstation_summary.get_summary"):
        view = "Billed" if settlement else "Pending"
        _require_queue(view, settlement)
        return _queue_total(queue_query(view, "", None, None, settlement))


@collection.collection_endpoint(methods=["GET"])
def get_queue(view="Pending", keyword="", from_date=None, to_date=None, current=1, page_size=20, settlement=None):
    _require_queue(view, settlement)
    current = A.integer(current, 1, 10000)
    size = A.integer(page_size, 1, 50)
    try:
        from_date = getdate(from_date) if from_date else None
        to_date = getdate(to_date) if to_date else None
    except (TypeError, ValueError):
        A.fail("实际治疗日期无效。")
    if from_date and to_date and from_date > to_date:
        A.fail("实际治疗结束日期须晚于或等于起始日期。")
    base = queue_query(view, keyword, from_date, to_date, settlement)
    total = _queue_total(base)
    rows = base.orderby("start_date", "start_time", "name", order=Order.desc).limit(size).offset(
        (current - 1) * size).run(as_dict=True)
    if not rows:
        return A.no_store(dict(data=[], total=total, success=True))
    patients = A.query("Patient", fields=["name", "patient_name"],
                       filters={"name": ["in", sorted({row.patient for row in rows})]}, limit=None)
    patient_names = {row.name: row.patient_name for row in patients}
    practitioners = sorted({row.practitioner for row in rows if row.practitioner})
    personnel = {}
    if practitioners and A.can("Healthcare Practitioner", "read") and A.fields("Healthcare Practitioner", ("practitioner_name",)):
        personnel = {row.name: row.practitioner_name for row in A.query("Healthcare Practitioner",
                     fields=["name", "practitioner_name"], filters={"name": ["in", practitioners]}, limit=None)}
    existing = invoices([row.name for row in rows])
    invoice_names = {row["invoice"] for row in existing.values() if row["state"] != "Conflict"}
    readable = {}
    if invoice_names:
        fields = A.fields(INVOICE, ("outstanding_amount", "status"))
        readable = {row.name: row for row in A.query(INVOICE, fields=["name", *fields],
                    filters={"name": ["in", sorted(invoice_names)]}, limit=None)}
    can_create = A.can(INVOICE, "create")
    result = []
    for row in rows:
        status = existing.get(row.name)
        record = dict(row, patient_name=patient_names.get(row.patient) or row.patient,
                      practitioner_name=personnel.get(row.practitioner) or row.practitioner,
                      start_date=str(row.start_date), start_time=str(row.start_time) if row.start_time is not None else None)
        if status:
            record.update(state=status["state"], can_review=False, has_return=status["has_return"])
            invoice = readable.get(status["invoice"])
            if invoice:
                record["invoice"] = invoice.name
                if status["state"] == "Invoiced" and invoice.get("outstanding_amount") is not None:
                    record["settled"] = invoice.outstanding_amount == 0
                    if status.get("has_open_credit"):
                        record["settled"] = False
                        record["settlement"] = "OffsetDue" if invoice.outstanding_amount > 0 else "RefundDue"
                    elif invoice.outstanding_amount < 0:
                        record["settlement"] = "RefundDue"
                    elif invoice.outstanding_amount == 0:
                        record["settlement"] = "Settled"
                    else:
                        record["settlement"] = "PartlyPaid" if invoice.get("status") == "Partly Paid" else "Unpaid"
                elif status["state"] == "Draft":
                    record["settlement"] = "Draft"
        else:
            reason = review_reason(row)
            record.update(state="Blocked" if reason else "Pending", reason=reason,
                          can_review=can_create and not reason)
        result.append(record)
    return A.no_store(dict(data=result, total=total, success=True))

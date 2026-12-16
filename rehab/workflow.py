from rehab.function_access import company_function, business_functions
import frappe
from frappe.utils import now_datetime
from frappe.realtime import get_user_room
from rehab.permissions import is_manager
from rehab.state import CURRENT_CONTENT_SCHEMA, CONTENT_SCHEMAS, STRUCTURED_CONTENT_SCHEMAS, content_digest, trusted_transition
from rehab.screening_api import atomic


def locked_order(name, permission="read"):
    doc = frappe.get_doc("Rehab Order", name, for_update=True)
    doc.check_permission(permission)
    return doc


def _event(doc, action, previous, comment=""):
    event = frappe.get_doc({
        "doctype": "Rehab Order Event", "rehab_order": doc.name,
        "action": action, "from_status": previous, "to_status": doc.status,
        "actor": frappe.session.user, "event_time": now_datetime(),
        "comment": comment, "order_digest": doc.order_digest,
    })
    event.insert(ignore_permissions=True)


@atomic
def _save_transition(doc, action, previous, comment=""):
    with trusted_transition():
        doc.save(ignore_permissions=True)
        _event(doc, action, previous, comment)
    # The request commits both order and event atomically; never commit here.
    frappe.publish_realtime("rehab_order_changed", {}, room=get_user_room(doc.requested_by), after_commit=True)
    if doc.clinical_reviewer != doc.requested_by:
        frappe.publish_realtime("rehab_order_changed", {}, room=get_user_room(doc.clinical_reviewer), after_commit=True)
    return {"name": doc.name, "status": doc.status}


def _prepare_submit(name, *, physician_issue=False):
    doc = locked_order(name, "write")
    if doc.status != "Draft":
        frappe.throw("只能提交草稿状态的康复医嘱。")
    if not is_manager() and doc.requested_by != frappe.session.user:
        frappe.throw("只有开立人或康复管理员可以提交医嘱。", frappe.PermissionError)
    from rehab.order_review_policy import review_requirement
    requirement = review_requirement(doc.company, dict(kind="Treatment", therapy_type=doc.therapy_type,
        order_item=doc.get("rehab_order_item")), issuer=doc.requested_by, lock=True)
    if requirement["required"]:
        from rehab.medical_staff import doctor_account
        if (physician_issue or not doc.clinical_reviewer or doc.requested_by == doc.clinical_reviewer
                or ("Rehab Clinical Reviewer" not in business_functions(doc.clinical_reviewer) and not company_function("Rehab Clinical Reviewer",doc.company,doc.clinical_reviewer))
                or not doctor_account(doc.clinical_reviewer, doc.company)):
            frappe.throw("本条医嘱须由本机构另一位具备复核权限的医师办理。" + requirement["reason"])
        from rehab.clinical_v8_store import staff
        key = "ip:" + doc.inpatient_record if doc.inpatient_record else "pe:" + doc.patient_encounter if doc.patient_encounter else ""
        if key:
            staff(doc.clinical_reviewer, doc.patient, key, doc.company, professional=True)
    elif not physician_issue and doc.clinical_reviewer != "Administrator" and ("Rehab Clinical Reviewer" not in business_functions(doc.clinical_reviewer) and not company_function("Rehab Clinical Reviewer",doc.company,doc.clinical_reviewer)):
        frappe.throw("指定医生缺少临床复核岗位授权。", frappe.PermissionError)
    doc.flags.review_requirement_reason = requirement["reason"]
    if doc.get("content_schema") not in (None, "", *CONTENT_SCHEMAS):
        frappe.throw("医嘱签署内容版本无效，请联系管理员检查。")
    doc.content_schema = CURRENT_CONTENT_SCHEMA
    from rehab.prescription_rules import canonical,normalize,safety_error,saved_duration
    try:
        value=normalize(doc.get('prescription_json'));error=safety_error(value,now_datetime())
        if error:frappe.throw(error)
        if 'planned_duration' not in value:
            planned = saved_duration(value) or frappe.db.get_value('Therapy Type', doc.therapy_type, 'default_duration')
            if not planned or not value['duration_min'] <= planned <= value['duration_max']:
                planned = value['duration_min']
            value['planned_duration'] = planned
        doc.prescription_json=canonical(value)
    except ValueError as error:frappe.throw(str(error))
    doc.status = "Pending Review"
    doc.submitted_at = now_datetime()
    doc.order_digest = content_digest(doc)
    return doc


def submit_order(name):
    doc = _prepare_submit(name)
    return _save_transition(doc,"Submitted","Draft",doc.flags.review_requirement_reason)


def _prepare_review(name, decision, comment="", *, physician_issue=False):
    doc = locked_order(name, "write")
    if doc.status != "Pending Review":
        frappe.throw("只能确认待临床签收的医嘱。")
    if frappe.session.user != doc.clinical_reviewer:
        frappe.throw("只有医嘱指定的临床医生可以确认或退回。", frappe.PermissionError)
    if physician_issue:
        from rehab.medical_staff import doctor_account
        from rehab.clinical_v8_store import doctor
        if decision != "accept" or doc.requested_by != frappe.session.user or not doctor() or not doctor_account(doc.requested_by, doc.company):
            frappe.throw("本人下达医嘱须具备本机构有效医师身份与开立权限。", frappe.PermissionError)
    elif frappe.session.user != "Administrator" and "Rehab Clinical Reviewer" not in business_functions() and not company_function("Rehab Clinical Reviewer",doc.company):
        frappe.throw("当前账号没有临床签收权限。", frappe.PermissionError)
    if decision not in ("accept", "reject"):
        frappe.throw("无效的临床确认操作。")
    comment = (comment or "").strip()
    if len(comment) > 2000:
        frappe.throw("确认意见不能超过 2000 个字符。")
    if decision == "reject" and not comment:
        frappe.throw("退回医嘱必须填写原因。")
    if doc.order_digest != content_digest(doc):
        frappe.throw("医嘱内容与提交版本不一致，请联系管理员检查。")
    if decision == "accept" and doc.assigned_therapist:
        from rehab.staff_project_scope import assert_allowed
        assert_allowed(doc.assigned_therapist, doc.company, doc.therapy_type, lock=True)
    if decision=='accept' and doc.get('content_schema') in STRUCTURED_CONTENT_SCHEMAS:
        from rehab.prescription_rules import normalize,safety_error
        try:error=safety_error(normalize(doc.prescription_json),now_datetime())
        except ValueError as failure:frappe.throw(str(failure))
        if error:frappe.throw(error)
    doc.status = "Authorized" if decision == "accept" else "Rejected"
    doc.reviewed_by = frappe.session.user
    doc.reviewed_at = now_datetime()
    doc.review_comment = comment
    return doc,comment


def review_order(name,decision,comment=""):
    doc,comment=_prepare_review(name,decision,comment)
    return _save_transition(doc,"Accepted" if decision=='accept' else 'Rejected','Pending Review',comment)


@atomic
def issue_by_physician(name):
    """Both native transitions run in one transaction, including their document hooks."""
    doc = _prepare_submit(name, physician_issue=True)
    _save_transition(doc, "Submitted", "Draft")
    doc, comment = _prepare_review(name, "accept", "开立医师本人确认并下达", physician_issue=True)
    return _save_transition(doc, "Physician Issued", "Pending Review", comment)


def cancel_order(name, reason):
    doc = locked_order(name, "read")
    if not is_manager() and doc.requested_by != frappe.session.user:
        frappe.throw("只有开立人或康复管理员可以撤销医嘱。", frappe.PermissionError)
    if doc.status in ("Rejected", "Cancelled"):
        frappe.throw("该医嘱已关闭。")
    if frappe.db.exists("Rehab Treatment Task", {"rehab_order": name, "status": ["in", ["Scheduled", "Accepted"]]}):
        frappe.throw("该医嘱仍有未关闭治疗任务，请先取消或处理任务后再撤销医嘱。")
    reason = (reason or "").strip()
    if not reason or len(reason) > 2000:
        frappe.throw("请填写 1 至 2000 个字符的撤销原因。")
    if frappe.qb.get_query("Therapy Session", filters={"rehab_order": name, "docstatus": ["!=", 2]},
                           fields=["name"], for_update=True, limit=1, ignore_permissions=True).run(as_dict=True):
        frappe.throw("已有治疗记录，须先处理关联记录；当前阶段不支持执行后撤销医嘱。")
    if frappe.qb.get_query("Sales Invoice Item", filters={"rehab_order": name, "docstatus": ["!=", 2]},
                           fields=["name"], for_update=True, limit=1, ignore_permissions=True).run(as_dict=True):
        frappe.throw("已有收费记录，须先处理关联记录后再撤销医嘱。")
    previous = doc.status
    doc.status = "Cancelled"
    return _save_transition(doc, "Cancelled", previous, reason)


"""Keep visit registration separate from appointment and clinical completion."""
from contextlib import contextmanager
from contextvars import ContextVar
import frappe

_operation = ContextVar("rehab_patient_visit", default=None)
IDENTITY = ("patient", "company", "practitioner", "medical_department", "appointment", "encounter_date", "encounter_time", "inpatient_record", "emergency_record")


@contextmanager
def operation(doc, action):
    token = _operation.set((frappe.session.user, doc, action))
    try:yield
    finally:_operation.reset(token)


def managed(doc, action=None):
    value = _operation.get()
    return bool(value and value[0] == frappe.session.user and value[1] is doc and (action is None or value[2] == action))


def has_rehab_links(name,lock=False):
    for dt in ("Rehab Order", "Rehab Assessment Task"):
        if frappe.db.sql("select name from `tab"+dt+"` where patient_encounter=%s and docstatus!=2 limit 1"+(" for update" if lock else ""),name):return True
    for dt in ("Rehab Patient Episode","Rehab Clinical Workspace","Rehab Physician Note","Rehab Referral"):
        if frappe.db.sql(f"select name from `tab{dt}` where encounter_key=%s limit 1"+(" for update" if lock else ""),"pe:"+name):
            return True
    return False


def started(name, lock=False):
    return bool(frappe.db.sql(
        "select name from `tabRehab Patient Operation` where target=%s and action='patient_visit_start' limit 1"
        + (" for update" if lock else ""), name,
    ))


def protect(doc, method=None):
    old = doc.get_doc_before_save()
    if doc.is_new() and doc.patient:
        frappe.db.sql("select name from tabPatient where name=%s for update",doc.patient)
        if doc.appointment and frappe.db.sql("select name from `tabPatient Encounter` where appointment=%s and docstatus!=2 limit 1 for update",doc.appointment):
            frappe.throw("该预约已有接诊，请核对已有记录。")
    if old and old.get("status") == "Cancelled" and not old.get("docstatus") and frappe.db.exists(
        "Rehab Patient Operation", {"target":doc.name, "action":"patient_visit_queue_withdraw"}
    ):
        frappe.throw("本次门诊已退诊，请重新登记。")
    def comparable(key,value):
        if value and key=="encounter_time":
            from frappe.utils import get_time
            return str(get_time(value))
        return str(value or "")
    if old and any(comparable(k,doc.get(k)) != comparable(k,old.get(k)) for k in IDENTITY):
        if started(doc.name,True) or has_rehab_links(doc.name,True):
            frappe.throw("本次接诊已开始或已关联康复业务，不能改换患者、机构、医生、科室、预约或就诊时间。")
        from rehab.outpatient_queue import current
        if not managed(doc,"queue_redirect") and current(old,True):
            frappe.throw("该门诊已有候诊记录，请在候诊管理中办理调整。")


def protect_cancel(doc, method=None):
    if has_rehab_links(doc.name,True):frappe.throw("本次接诊已关联康复医嘱、评估或诊疗过程，请先核对关联业务，不能直接作废。")


def lock_binding(doc, method=None):
    name = doc.get("patient_encounter")
    if not name:return
    rows = frappe.db.sql("select patient,company,docstatus,status from `tabPatient Encounter` where name=%s for update", name, as_dict=True)
    if not rows or rows[0].docstatus == 2 or rows[0].get("status") == "Cancelled" or (rows[0].patient, rows[0].company) != (doc.patient, doc.company):
        frappe.throw("关联门诊接诊已变化、作废或与患者及机构不一致，请重新核对。")


class VisitEncounterMixin:
    def on_update(self):
        if not (managed(self, "save") or managed(self, "queue_redirect")):return super().on_update()
        # Native on_update closes an appointment even on a draft save.
        # Completion uses the native lifecycle after a separate reviewed action.
        from healthcare.healthcare.doctype.medication_alert_log.medication_alert_log import log_document_alerts
        log_document_alerts(self)

"""Preserve native identity, portal and financial lifecycle during registration."""
from contextlib import contextmanager
from contextvars import ContextVar
import frappe
from rehab.patient_registration_rules import IDENTITY, identity_number

_operation = ContextVar("rehab_registration", default=None)


@contextmanager
def registration(patient=None):
    token = _operation.set((frappe.session.user, patient))
    try:
        yield
    finally:
        _operation.reset(token)


def managed(doc):
    context = _operation.get()
    return bool(context and context[0] == frappe.session.user and (context[1] is doc or context[1] == doc.name))


def validate(doc, method=None):
    old = doc.get_doc_before_save()
    changed = bool(old and any(str(doc.get(k) or "") != str(old.get(k) or "") for k in IDENTITY))
    if changed and not managed(doc):
        frappe.throw("身份资料修改须在患者注册中说明原因并预览确认。", frappe.PermissionError)
    if doc.is_new() or changed:
        doc.uid = identity_number(doc.uid) or None
        if doc.uid:
            # Native Patient.uid is unique. Historical whitespace variants are
            # also checked, without exposing their patient identifiers.
            rows = frappe.db.sql("select name,uid from tabPatient where coalesce(uid,'')!='' and name!=%s", doc.name or "", as_dict=True)
            if any(identity_number(r.uid) == doc.uid for r in rows):
                frappe.throw("证件信息需由授权人员核实，请勿重复建档。")
    if old and changed and frappe.db.get_value("Rehab MPI Identity", {"patient":doc.name}, "status") == "Merged":
        frappe.throw("该档案已关联到患者主索引，请先按身份核对流程办理。")


class RegistrationPatientMixin:
    def after_insert(self):
        if not managed(self):
            return super().after_insert()
        # The native registration-fee state remains authoritative. This entry
        # does not send registration SMS, create login accounts or invoices.
        if frappe.db.get_single_value("Healthcare Settings", "collect_registration_fee"):
            frappe.db.set_value("Patient", self.name, "status", "Disabled")
        self.reload()

    def create_website_user(self):
        if not managed(self):
            return super().create_website_user()

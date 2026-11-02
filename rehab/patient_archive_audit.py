"""Append-only audit of authorized reads of a selected discharged stay."""
from contextlib import contextmanager
from contextvars import ContextVar
import frappe
from frappe.utils import now_datetime

_flag=ContextVar('patient_archive_audit',default=False)

def recording():return _flag.get()

@contextmanager
def _write():
    token=_flag.set(True)
    try:yield
    finally:_flag.reset(token)

def record(person,selected,section):
    if not selected or selected.get('kind')!='Inpatient Record' or selected.get('status')!='Discharged':return
    # Status and identity came from the already authorized encounter lookup.
    if not selected.get('source_access',True):return
    doc=frappe.get_doc(dict(doctype='Rehab Patient Archive Access',patient=person.name,company=selected['company'],
        encounter_key=selected['key'],actor=frappe.session.user,accessed_at=now_datetime(),section=section))
    with _write():doc.insert(ignore_permissions=True)

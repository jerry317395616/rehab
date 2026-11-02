"""Notify open workbenches after a committed native admission change.

The event contains no patient, admission or clinical details. Each client
re-reads its own authorized data; it never changes treatment records.
"""
import frappe


def changed(doc, method=None):
    old=doc.get_doc_before_save()
    fields=('patient','company','status','docstatus','admitted_datetime','discharge_datetime')
    if old and all(str(old.get(key) or '')==str(doc.get(key) or '') for key in fields):return
    frappe.publish_realtime('rehab_admission_changed',{},after_commit=True)

"""Source-authorized booking records; generic writes, sharing and deletion are denied."""

from contextlib import contextmanager
from contextvars import ContextVar

import frappe
from frappe.model.document import Document

_write = ContextVar("rehab_booking_record_write", default=None)


@contextmanager
def writing(doctype):
    token = _write.set(doctype)
    try:
        yield
    finally:
        _write.reset(token)


def save(doc):
    with writing(doc.doctype):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc


class BookingRecord(Document):
    def validate(self):
        if _write.get() != self.doctype or self.docstatus:
            frappe.throw("预约场次及追溯记录只能通过治疗排程维护。", frappe.PermissionError)

    def on_trash(self):
        frappe.throw("预约场次及追溯记录不能删除，请通过取消流程处理。", frappe.PermissionError)

    def before_rename(self, *args, **kwargs):
        self.on_trash()


def no_query(user=None):
    return "1=0"


def no_permission(*args, **kwargs):
    return False


def no_share(doc, method=None):
    if doc.get("share_doctype") in (
        "Rehab Booking Series",
        "Rehab Group Session",
        "Rehab Group Arrival",
        "Rehab Booking Operation",
        "Rehab Booking Wait",
    ):
        frappe.throw("批量预约与团体场次按原始任务权限访问，不能额外分享。", frappe.PermissionError)

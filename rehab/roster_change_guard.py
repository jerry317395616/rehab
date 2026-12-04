"""Exact records authorized by a reviewed roster-detail transaction."""
from contextlib import contextmanager
from contextvars import ContextVar
import frappe

_change = ContextVar("rehab_roster_detail_change", default=None)
SLOT_KEYS = ("name", "plan", "plan_title", "plan_revision", "company", "department", "therapist", "work_date", "starts_at", "ends_at", "work_kind", "projects_json", "generated_for", "enabled", "credential_reference", "audit_json")
SHIFT_KEYS = ("name", "owner", "creation", "therapist", "company", "department", "therapy_type", "starts_at", "ends_at", "credential_reference", "roster_slot", "verified_by")


def signature(doc, keys):
    return {k: str(doc.get(k) or "") for k in keys}


@contextmanager
def changing(rows, shifts, *, project_change=False):
    token = _change.set(dict(user=frappe.session.user, rows={r.name: signature(r, SLOT_KEYS) for r in rows},
                             shifts={r.name: signature(r, SHIFT_KEYS) for r in shifts}, project_change=project_change))
    try:
        yield
    finally:
        _change.reset(token)


def allows_slot(doc):
    context = _change.get()
    return bool(context and context["user"] == frappe.session.user and context["rows"].get(doc.name) == signature(doc, SLOT_KEYS))


def allows_projects(doc):
    context = _change.get()
    return bool(context and context["project_change"] and allows_slot(doc))


def allows_retirement(doc):
    context = _change.get()
    old = doc.get_doc_before_save()
    return bool(context and doc.doctype == "Rehab Staff Shift" and context["user"] == frappe.session.user and old and old.enabled and not doc.enabled
                and context["shifts"].get(doc.name) == signature(doc, SHIFT_KEYS) == signature(old, SHIFT_KEYS))

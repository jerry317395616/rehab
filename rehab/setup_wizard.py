"""Keep native setup administrators separate from dedicated portal identities."""
from contextlib import contextmanager
from contextvars import ContextVar

import frappe

from rehab.kiosk_rules import ROLE as KIOSK_ROLE, STATION
from rehab.patient_portal_rules import ROLE as PATIENT_ROLE


DEDICATED_ROLES = frozenset((PATIENT_ROLE, KIOSK_ROLE))
_SETUP_STAFF = ContextVar('rehab_setup_staff_user', default=False)


@contextmanager
def _setup_staff():
    frappe.only_for('System Manager')
    token = _SETUP_STAFF.set(not frappe.is_setup_complete())
    try:
        yield
    finally:
        _SETUP_STAFF.reset(token)


@frappe.whitelist()
def initialize_system_settings_and_user(system_settings_data, user_data):
    from frappe.desk.page.setup_wizard import setup_wizard as native

    with _setup_staff():
        return native.initialize_system_settings_and_user(system_settings_data, user_data)


@frappe.whitelist()
def setup_complete(args):
    from frappe.desk.page.setup_wizard import setup_wizard as native

    with _setup_staff():
        return native.setup_complete(args)


def prepare_staff_roles(doc, method=None):
    roles = {row.role for row in doc.get('roles', [])}
    if not roles.intersection(DEDICATED_ROLES):
        return

    # Administrator has every role implicitly, but is never a portal identity.
    if doc.name != 'Administrator':
        if not _SETUP_STAFF.get() or doc.user_type != 'System User' or 'System Manager' not in roles:
            return
        previous = doc.get_doc_before_save()
        if previous and DEDICATED_ROLES.intersection(row.role for row in previous.get('roles', [])):
            return
        # Native setup must not convert an existing dedicated identity to staff.
        for doctype, field in ((STATION, 'kiosk_user'), ('Rehab Patient Access', 'portal_user')):
            if frappe.db.table_exists(doctype) and frappe.db.exists(doctype, {field: doc.name}):
                return

    doc.set('roles', [row for row in doc.get('roles', []) if row.role not in DEDICATED_ROLES])

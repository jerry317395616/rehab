"""Prepare only the dedicated V11 QA schema for the released V10 merge."""
from pathlib import Path
import hashlib
import frappe,rehab

SITE='test_rehab_adminv11_20261106'
ROOT=Path('/home/zyd/frappe/operations/rehab-discharge-20261102/admin-v11-candidate')
assert Path(rehab.__file__).resolve().is_relative_to(ROOT)
frappe.init(SITE);frappe.connect();frappe.set_user('Administrator')
try:
    assert frappe.conf.db_name==SITE and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    def permissions():return hashlib.sha256(frappe.as_json(frappe.get_all('Custom DocPerm',fields=['*'],order_by='name')).encode()).hexdigest()
    before=permissions()
    for slug in ('rehab_document_workspace','rehab_document_workspace_event','rehab_document_workspace_operation',
                 'rehab_billing_workspace','rehab_billing_workspace_event','rehab_billing_workspace_operation'):
        frappe.reload_doc('rehab','doctype',slug,force=True)
    from rehab.document_v10_install import install
    install()
    assert before==permissions()
    frappe.db.commit();frappe.clear_cache()
    print('V11_QA_DOCUMENT_AND_BILLING_SCHEMA_READY_PERMISSIONS_UNCHANGED')
finally:
    frappe.db.rollback();frappe.destroy()

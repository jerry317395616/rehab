"""App-owned patient workspace indexes and notification configuration."""
import frappe

NOTICE_TYPE='Rehab Patient Care Notice'


def install():
    dt = 'Rehab Patient Operation'
    if frappe.db.exists('DocType', dt):
        frappe.db.add_unique(dt, ['actor', 'request_id'], 'rehab_patient_request')
        frappe.db.add_index(dt, ['patient', 'action', 'creation'], 'rehab_patient_evidence')
        frappe.db.add_index(dt, ['target', 'action', 'creation'], 'rehab_patient_target')
    if frappe.db.exists('DocType','Notification Type') and not frappe.db.exists('Notification Type',NOTICE_TYPE):
        frappe.get_doc(dict(doctype='Notification Type',type_name=NOTICE_TYPE,enabled=1)).insert(ignore_permissions=True)

import frappe

ROLES=('Rehab System Administrator','Rehab Security Reviewer','Rehab Operations Engineer','Rehab Business Approver')

def setup():
    for name in ROLES:
        if not frappe.db.exists('Role',name):frappe.get_doc(dict(doctype='Role',role_name=name,desk_access=1)).insert(ignore_permissions=True)
    for dt,fields in [('Rehab Admin Record',['module_code','kind','status']),('Rehab Admin Event',['record','creation']),('Rehab Admin Command',['actor','request_id'])]:
        if frappe.db.exists('DocType',dt):frappe.db.add_index(dt,fields,'rehab_admin_lookup')

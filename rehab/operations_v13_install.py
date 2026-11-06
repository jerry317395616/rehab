"""Register optional professional role names without assigning them to users."""
import frappe


def install():
    for role in ('Rehab Operations Analyst', 'Rehab Performance Reviewer', 'Rehab Report Operator',
                 'Rehab Discipline Operator', 'Rehab Equipment Operator', 'Rehab Device Engineer', 'Rehab Device Gateway',
                 'Rehab Report Printer','Rehab Report Exporter','Rehab Report Detail Exporter'):
        if not frappe.db.exists('Role', role):
            frappe.get_doc(dict(doctype='Role', role_name=role, desk_access=1)).insert(ignore_permissions=True)

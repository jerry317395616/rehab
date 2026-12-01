"""Install initial permissions for the two new positions, preserving site overrides."""
import frappe

from rehab.system_admin_bootstrap import done, mark

LEAD = "康复科负责人"
BOOKING = "登记与预约员"
MARKER = "rehab.six_jobs.initial_permissions.v1"


def install():
    install_intake_dictionary()
    if done(MARKER):
        return
    from frappe.permissions import get_rights, setup_custom_perms

    masters = ("Company", "Medical Department", "Therapy Type", "Healthcare Practitioner")
    defaults = {(dt, job): {"read", "select"} for dt in masters for job in (LEAD, BOOKING)}
    for dt in ("Patient", "Patient Encounter"):
        defaults[dt, BOOKING] = {"read", "select", "create", "write"}
        defaults[dt, LEAD] = {"read", "select"}
    for dt in ("Gender", "Country", "Encounter Type", "Inpatient Record"):
        defaults[dt, BOOKING] = {"read", "select"}
    # A site with Custom DocPerm ignores the standard matrix entirely. Copy only
    # the new positions' entries and preserve every pre-existing site rule.
    for row in frappe.get_all("DocPerm", filters={"role":["in",[LEAD, BOOKING]], "permlevel":0, "if_owner":0},
                              fields=["parent","role","read","select","create","write"]):
        if row.parent.startswith("Rehab ") and frappe.db.exists("Custom DocPerm", {"parent":row.parent}):
            defaults[row.parent,row.role] = {r for r in ("read","select","create","write") if row.get(r)}
    for (doctype, job), rights in sorted(defaults.items()):
        if not frappe.db.exists("DocType", doctype):
            continue
        if any(rule.role == job for rule in frappe.get_meta(doctype).permissions):
            continue
        setup_custom_perms(doctype)
        values = {right:int(right in rights) for right in get_rights(doctype)}
        frappe.get_doc(dict(doctype="Custom DocPerm", parent=doctype, parenttype="DocType",
                            parentfield="permissions", role=job, permlevel=0, if_owner=0,
                            **{**values, "mask":0})).insert(ignore_permissions=True)
        frappe.clear_cache(doctype=doctype)
    mark(MARKER)


def install_intake_dictionary():
    marker = "rehab.intake.appointment_type.v1"
    if done(marker):
        return
    from frappe.permissions import get_rights, setup_custom_perms
    doctype = "Appointment Type"
    if not frappe.db.exists("DocType", doctype):
        return
    if not any(row.role == BOOKING for row in frappe.get_meta(doctype).permissions):
        setup_custom_perms(doctype)
        rights = {key: int(key in ("read", "select")) for key in get_rights(doctype)}
        frappe.get_doc(dict(doctype="Custom DocPerm", parent=doctype, parenttype="DocType",
                            parentfield="permissions", role=BOOKING, permlevel=0, if_owner=0,
                            **{**rights, "mask": 0})).insert(ignore_permissions=True)
        frappe.clear_cache(doctype=doctype)
    mark(marker)

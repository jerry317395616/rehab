"""Install initial permissions for the two new positions, preserving site overrides."""
import frappe

from rehab.role_catalog import BOOKING
from rehab.system_admin_bootstrap import done, mark

LEAD = "康复科负责人"
MARKER = "rehab.six_jobs.initial_permissions.v1"


def install():
    install_intake_dictionary()
    install_physician_intake()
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


def install_physician_intake():
    from frappe.permissions import get_rights, setup_custom_perms
    from frappe.core.doctype.doctype.doctype import clear_permissions_cache
    from rehab.role_catalog import PHYSICIAN

    marker = "rehab.physician.outpatient_intake.v1"
    if done(marker):
        return
    grants = {
        "Patient": ("read", "create"),
        "Patient Encounter": ("read", "create", "write"),
        **{dt: ("read",) for dt in ("Gender", "Country", "Appointment Type", "Company",
                                    "Medical Department", "Healthcare Practitioner")},
    }
    for dt, required in grants.items():
        if any(row.role == PHYSICIAN and not row.permlevel and not row.if_owner
               and all(row.get(key) for key in required) for row in frappe.get_meta(dt).permissions):
            continue
        setup_custom_perms(dt)
        scope = dict(parent=dt, role=PHYSICIAN, permlevel=0, if_owner=0)
        name = frappe.db.get_value("Custom DocPerm", scope, "name")
        if name:
            row = frappe.get_doc("Custom DocPerm", name)
            row.update(dict.fromkeys(required, 1))
            row.save(ignore_permissions=True)
        else:
            flags = {right: int(right in required) for right in get_rights(dt)}
            frappe.get_doc(dict(doctype="Custom DocPerm", **scope, **{**flags, "mask": 0})).insert(ignore_permissions=True)
        clear_permissions_cache(dt)
    mark(marker)

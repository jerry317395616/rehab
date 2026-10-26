"""Derived, private transliteration index; patient identifiers and names stay authoritative."""
import frappe

FIELD = 'rehab_name_search'


def search_text(value):
    from unidecode import unidecode
    words = unidecode(value or '').lower().split()
    return ' '.join(words) + '|' + ''.join(words) + '|' + ''.join(w[0] for w in words if w)


def populate(doc, method=None):
    if frappe.get_meta('Patient').has_field(FIELD):
        doc.set(FIELD, search_text(doc.patient_name or ' '.join(filter(None, [doc.first_name, doc.get('last_name')]))))


def update_index(doc, method=None):
    # Frappe may strip an unwritable level-9 value during an ordinary user's
    # save. Update only this server-derived value after the authorized save.
    if frappe.get_meta('Patient').has_field(FIELD):
        value = search_text(doc.patient_name)
        if frappe.db.get_value('Patient', doc.name, FIELD) != value:
            frappe.db.set_value('Patient', doc.name, FIELD, value, update_modified=False)


def configure():
    if not frappe.db.table_exists('Patient'):
        return
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    df = frappe.get_meta('Patient').get_field(FIELD)
    if df and (df.fieldtype != 'Small Text' or not df.read_only or not df.hidden or df.permlevel != 9):
        frappe.throw('Patient.rehab_name_search 与康复私有姓名索引定义冲突，请核对后迁移。')
    if not df:
        create_custom_fields({'Patient': [dict(fieldname=FIELD, label='康复姓名检索索引', fieldtype='Small Text',
            insert_after='patient_name', hidden=1, read_only=1, permlevel=9, no_copy=1)]}, update=False)
    # Write only the derived index. Never save Patient documents or change their
    # modification times, contacts, portal links, clinical fields or roles.
    for row in frappe.get_all('Patient', fields=['name', 'patient_name', FIELD], limit_page_length=0):
        value = search_text(row.patient_name)
        if row.get(FIELD) != value:
            frappe.db.set_value('Patient', row.name, FIELD, value, update_modified=False)

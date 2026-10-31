"""Explicit outpatient order context; never infer an encounter from dates."""
import frappe


def access(doc, user=None):
    user = user or frappe.session.user
    encounter = doc.get('patient_encounter')
    if not encounter:
        return True
    if doc.get('inpatient_record') or doc.get('care_setting') != 'Outpatient':
        return False
    from rehab.assessment_api import _visible_link
    from rehab.protocol_permissions import fields_allowed
    if not fields_allowed('Rehab Order', {'patient_encounter','care_setting','patient','company','inpatient_record'}, user):
        return False
    if not fields_allowed('Patient Encounter', {'patient','company'}, user) or not _visible_link('Patient Encounter', encounter, user):
        return False
    try:
        source = frappe.get_doc('Patient Encounter', encounter)
        return source.docstatus != 2 and source.patient == doc.get('patient') and source.company == doc.get('company')
    except frappe.DoesNotExistError:
        return False


def query(user):
    """Match access() in generic list APIs as well as custom workbenches."""
    if user == 'Administrator':
        return ''
    # During migration the new column may not exist yet. At that point no
    # order can contain an outpatient association, so all rows are unbound.
    if not frappe.db.has_column('Rehab Order','patient_encounter'):
        return ''
    from rehab.assessment_api import _query_for
    from rehab.protocol_permissions import fields_allowed
    table='`tabRehab Order`'; link=f"coalesce({table}.patient_encounter,'')"
    if not fields_allowed('Rehab Order', {'patient_encounter','care_setting','patient','company','inpatient_record'}, user):
        return f"{link}=''"
    try:
        allowed = _query_for('Patient Encounter', user) if fields_allowed('Patient Encounter', {'patient','company'}, user) else None
    except frappe.PermissionError:
        allowed = None
    if not allowed:
        return f"{link}=''"
    return (f"({link}='' or ({table}.care_setting='Outpatient' and coalesce({table}.inpatient_record,'')='' "
            f"and exists (select 1 from `tabPatient Encounter` order_pe where order_pe.name={link} "
            f"and order_pe.name in ({allowed}) and order_pe.patient={table}.patient "
            f"and order_pe.company={table}.company and order_pe.docstatus!=2)))")


def validate_binding(patient, company, care_setting, patient_encounter):
    from rehab.assessment_api import _visible_link
    from rehab.protocol_permissions import fields_allowed
    if care_setting != 'Outpatient':
        frappe.throw('住院或床旁医嘱不能关联门诊接诊。')
    if not fields_allowed('Patient Encounter', {'patient','company'}) or not _visible_link('Patient Encounter',patient_encounter):
        frappe.throw('您没有所选门诊接诊的读取权限。', frappe.PermissionError)
    source=frappe.get_doc('Patient Encounter',patient_encounter)
    if source.patient != patient or source.company != company or source.docstatus == 2:
        frappe.throw('门诊接诊须与医嘱的患者及机构一致，且未作废。')

"""Field-authorized clinical list projection. Missing is never a safe finding."""
import frappe
from frappe.model import get_permitted_fields
from rehab import patient_center_api as P
from rehab.prescription_rules import normalize


def summary(patient, visit):
    result=dict(diagnosis_summary=[],risk_status='来源待核实',risk_key='unavailable')
    if not visit or not visit.get('source_access',True):return result
    dt=visit['kind'];field=frappe.get_meta(dt).get_field('diagnosis')
    if field and P.allowed(dt,{'patient','company','diagnosis'}) and 'diagnosis' in get_permitted_fields(field.options,parenttype=dt,user=frappe.session.user,permission_type='read'):
        doc=P.readable_document(dt,visit['name'])
        if doc and doc.patient==patient and doc.company==visit['company']:
            result['diagnosis_summary']=[r.diagnosis for r in doc.get('diagnosis',[]) if r.get('diagnosis')]
    person=P.patient_doc(patient)
    rows,available=P.rows_for(person,visit,'orders',fields=['prescription_json'],limit=1001,view=True)
    if not available:return result
    if len(rows)>1000:frappe.throw('风险核对来源超过完整核验范围，请进入本次档案核对。')
    recorded=False
    for row in rows:
        if not row.prescription_json:continue
        try:normalize(row.prescription_json);recorded=True
        except (ValueError,TypeError,KeyError):
            return {**result,'risk_status':'风险记录待复核'}
    return {**result,'risk_key':'recorded' if recorded else 'unrecorded','risk_status':'已登记风险核对' if recorded else '尚未登记风险核对'}

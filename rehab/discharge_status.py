"""Read native admission status without fabricating a HIS integration."""
import frappe
from frappe.utils import now_datetime
from rehab.discharge_rules import admission_state

IP_FIELDS={'name','patient','company','status','docstatus','admitted_datetime','discharge_datetime'}
PATIENT_FIELDS={'name','inpatient_record'}


def authoritative_state(order, lock=False):
    """Policy read ignores visibility; locked calls serialize with native updates."""
    care=order.get('care_setting')
    if care=='Outpatient':return admission_state(order,None,None,now_datetime())
    ref=order.get('inpatient_record');patient=order.get('patient')
    if not ref or not patient:return 'unknown'
    # Preserve the scheduler's existing patient-then-resource locking order.
    if lock:frappe.db.sql('select name from tabPatient where name=%s for update',(patient,))
    people=frappe.db.sql('select name,inpatient_record from tabPatient where name=%s'+(' for update' if lock else ''),
                         (patient,),as_dict=True)
    records=frappe.db.sql('select name,patient,company,status,docstatus,admitted_datetime,discharge_datetime '
        'from `tabInpatient Record` where name=%s'+(' for update' if lock else ''),(ref,),as_dict=True)
    return admission_state(order,records[0] if records else None,people[0] if people else None,now_datetime())


def assert_schedulable(order, lock=True):
    state=authoritative_state(order,lock)
    if state=='discharged':frappe.throw('患者本次住院已出院，不能继续安排住院或床旁治疗。')
    if state=='unknown':frappe.throw('住院或就诊状态待核对，不能安排治疗。')
    return state


def visible_states(orders):
    """Project only a safety state for orders the caller has already authorized.

    Source rows are read internally: no admission identifiers, dates, bed or
    details are returned to users who cannot read the native encounter.
    """
    values={name:('outpatient' if doc and doc.get('care_setting')=='Outpatient' and not doc.get('inpatient_record') else 'unknown')
            for name,doc in orders.items()}
    relevant={name:doc for name,doc in orders.items() if doc and doc.get('care_setting') in ('Inpatient','Bedside') and doc.get('inpatient_record')}
    if not relevant:return values
    ids=sorted({doc.inpatient_record for doc in relevant.values()});patients=sorted({doc.patient for doc in relevant.values()})
    admissions=frappe.get_all('Inpatient Record',filters={'name':['in',ids]},fields=sorted(IP_FIELDS),limit_page_length=len(ids)+1)
    people=frappe.get_all('Patient',filters={'name':['in',patients]},fields=sorted(PATIENT_FIELDS),limit_page_length=len(patients)+1)
    admissions={row.name:row for row in admissions}
    people={row.name:row for row in people}
    now=now_datetime()
    for name,doc in relevant.items():
        values[name]=admission_state(doc,admissions.get(doc.inpatient_record),people.get(doc.patient),now)
    return values

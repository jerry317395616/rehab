"""Bidirectional conflict checks; do not create native visits or messages."""
import frappe
from frappe.utils import get_datetime
from rehab.scheduling_writes import retryable_document_event

INACTIVE=('Cancelled','Closed','Checked Out','No Show')


def appointment_period(doc):
    from datetime import timedelta
    if not doc.get('appointment_date'):return None
    start=get_datetime(doc.appointment_date)
    if doc.get('appointment_based_on_check_in') or not doc.get('duration') or float(doc.duration)<=0 or doc.get('appointment_time') in (None,''):
        return start,start+timedelta(days=1)
    start=get_datetime(str(doc.appointment_date)+' '+str(doc.appointment_time))
    return start,start+timedelta(minutes=float(doc.duration))


def practitioner_user(name):return frappe.db.get_value('Healthcare Practitioner',name,'user_id') if name else None


@retryable_document_event
def lock_native_people(doc,method=None):
    old=doc.get_doc_before_save() if not doc.is_new() else None
    patients={d.get('patient') for d in (doc,old) if d and d.get('patient')}
    users={practitioner_user(d.get('practitioner')) for d in (doc,old) if d and d.get('practitioner')}
    users.discard(None)
    for patient in sorted(patients):frappe.db.sql('select name from tabPatient where name=%s for update',(patient,))
    for user in sorted(users):frappe.db.sql('select name from tabUser where name=%s for update',(user,))
    from rehab.service_unit_capacity import lock_units
    lock_units([d.get('service_unit') for d in (doc,old) if d])


@retryable_document_event
def validate_native_appointment(doc,method=None):
    if doc.get('status') in INACTIVE:return
    period=appointment_period(doc)
    if not period:return
    user=practitioner_user(doc.get('practitioner'));start,end=period
    if doc.get('patient') and frappe.db.sql("select name from `tabRehab Treatment Task` where status in ('Scheduled','Accepted','Completed') and starts_at<%s and ends_at>%s and (patient=%s or assigned_to=%s) limit 1 for update nowait",(end,start,doc.patient,user or '')):
        frappe.throw('患者或医务人员在该时段已有康复治疗排程，请先协调时段后再保存原生预约。')
    if doc.get('service_unit'):
        from rehab.service_unit_capacity import mapped_rooms,assert_capacity
        if mapped_rooms(doc.service_unit,True):
            assert_capacity(doc.service_unit,doc.get('company'),[(start,end)],lock=True,exclude_appointment=doc.name)


def appointments(patients,users,start,end,lock=False,limit=20001):
    # Queue/check-in visits without a determined interval occupy their day.
    # No identifiers, titles or patient names from other visits are returned.
    unknown='(a.appointment_based_on_check_in=1 or a.duration is null or a.duration<=0 or a.appointment_time is null)'
    begins=f'(case when {unknown} then timestamp(a.appointment_date) else timestamp(a.appointment_date,a.appointment_time) end)'
    finishes=f'(case when {unknown} then timestampadd(DAY,1,timestamp(a.appointment_date)) else timestampadd(MINUTE,a.duration,timestamp(a.appointment_date,a.appointment_time)) end)'
    clauses=[];params=[]
    for field,values in (('a.patient',patients),('p.user_id',users)):
        values=sorted(set(values))
        if values:clauses.append(field+' in ('+','.join(['%s']*len(values))+')');params.extend(values)
    if not clauses:return []
    if not isinstance(limit,int) or not 1<=limit<=20001:raise ValueError('Invalid calendar row limit')
    return frappe.db.sql('select a.patient,p.user_id,'+begins+' starts_at,'+finishes+" ends_at from `tabPatient Appointment` a left join `tabHealthcare Practitioner` p on p.name=a.practitioner where a.status not in ('Cancelled','Closed','Checked Out','No Show') and ("+' or '.join(clauses)+') and '+begins+'<%s and '+finishes+'>%s limit '+str(limit)+(' for update nowait' if lock else ''),[*params,end,start],as_dict=True)


def assert_no_appointments(patient,user,start,end,lock=False):
    if appointments([patient],[user],start,end,lock,1):
        frappe.throw('患者或治疗师在该时段已有原生预约；未确定时段的排队预约按整日占用，请先协调。')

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


def therapy_sessions(patients,users,start,end,lock=False,limit=20001):
    """Return complete native treatment occupancy or reject unknown earlier intervals."""
    from rehab.patient_history_scope import expanded
    patients=expanded(patients)
    clauses=[];params=[]
    for field,values in (('s.patient',patients),('p.user_id',users)):
        values=sorted({value for value in values if value})
        if values:
            clause=field+' in ('+','.join(['%s']*len(values))+')';params.extend(values)
            from rehab.booking_context import current
            group=current().get('group')
            if field=='p.user_id' and group:
                clause+=" and not exists(select 1 from `tabRehab Treatment Task` gt where gt.name=s.rehab_treatment_task and gt.rehab_group_session=%s)"
                params.append(group.name)
            clauses.append('('+clause+')')
    if not clauses:return []
    if not isinstance(limit,int) or not 1<=limit<=20001:raise ValueError('Invalid calendar row limit')
    begins='timestamp(s.start_date,s.start_time)'
    finishes=f'timestampadd(MICROSECOND,round(s.duration*60000000),{begins})'
    unknown=f"(s.start_date is null or s.start_time is null or s.start_time<'00:00:00' or s.start_time>='24:00:00' or s.duration is null or s.duration<=0 or {begins} is null or {finishes} is null or {finishes}<={begins})"
    day='timestamp(s.start_date)'
    sql=f"select s.patient,p.user_id,{begins} starts_at,{finishes} ends_at,{unknown} invalid from `tabTherapy Session` s "
    sql+="left join `tabHealthcare Practitioner` p on p.name=s.practitioner where s.docstatus!=2 and ("+' or '.join(clauses)+')'
    sql+=f' and (({unknown} and (s.start_date is null or {day} is null or {day}<%s)) or (not {unknown} and {begins}<%s and {finishes}>%s))'
    rows=frappe.db.sql(sql+' limit '+str(limit)+(' for update nowait' if lock else ''),[*params,end,end,start],as_dict=True)
    if any(row.invalid for row in rows):frappe.throw('患者或治疗师有原生治疗记录缺少有效开始时间或时长，无法核对占用；请先核实记录。')
    return rows


@retryable_document_event
def lock_native_people(doc,method=None):
    old=doc.get_doc_before_save() if not doc.is_new() else None
    patients={d.get('patient') for d in (doc,old) if d and d.get('patient')}
    users={practitioner_user(d.get('practitioner')) for d in (doc,old) if d and d.get('practitioner')}
    users.discard(None)
    from rehab.patient_history_scope import cohorts,lock_patients
    for value in cohorts(patients).values():lock_patients(value)
    for user in sorted(users):frappe.db.sql('select name from tabUser where name=%s for update',(user,))
    from rehab.service_unit_capacity import lock_units
    lock_units([d.get('service_unit') for d in (doc,old) if d])


@retryable_document_event
def validate_native_appointment(doc,method=None):
    from rehab.appointment_link import validate_native_change
    bound=validate_native_change(doc,True)
    if doc.get('status') in INACTIVE:return
    period=appointment_period(doc)
    if not period:return
    user=practitioner_user(doc.get('practitioner'));start,end=period
    from rehab.execution_history import occupancy
    if doc.get('patient') and occupancy([doc.patient],[user],[],start,end,True,[bound.name] if bound else (),doc.get('company')):
        frappe.throw('患者或医务人员在该时段已有康复治疗排程，请先协调时段后再保存原生预约。')
    if doc.get('service_unit'):
        from rehab.service_unit_capacity import mapped_rooms,assert_capacity
        if mapped_rooms(doc.service_unit,True):
            assert_capacity(doc.service_unit,doc.get('company'),[(start,end)],lock=True,exclude_task=bound.name if bound else None,exclude_appointment=doc.name)


def appointments(patients,users,start,end,lock=False,limit=20001,exclude_appointment=None):
    # Queue/check-in visits without a determined interval occupy their day.
    # No identifiers, titles or patient names from other visits are returned.
    from rehab.patient_history_scope import expanded
    patients=expanded(patients)
    unknown='(a.appointment_based_on_check_in=1 or a.duration is null or a.duration<=0 or a.appointment_time is null)'
    begins=f'(case when {unknown} then timestamp(a.appointment_date) else timestamp(a.appointment_date,a.appointment_time) end)'
    finishes=f'(case when {unknown} then timestampadd(DAY,1,timestamp(a.appointment_date)) else timestampadd(MINUTE,a.duration,timestamp(a.appointment_date,a.appointment_time)) end)'
    clauses=[];params=[]
    for field,values in (('a.patient',patients),('p.user_id',users)):
        values=sorted(set(values))
        if values:clauses.append(field+' in ('+','.join(['%s']*len(values))+')');params.extend(values)
    if not clauses:return []
    if not isinstance(limit,int) or not 1<=limit<=20001:raise ValueError('Invalid calendar row limit')
    sql='select a.patient,p.user_id,'+begins+' starts_at,'+finishes+" ends_at from `tabPatient Appointment` a left join `tabHealthcare Practitioner` p on p.name=a.practitioner where a.status not in ('Cancelled','Closed','Checked Out','No Show') and ("+' or '.join(clauses)+') and '+begins+'<%s and '+finishes+'>%s'
    values=[*params,end,start]
    if exclude_appointment:sql+=' and a.name!=%s';values.append(exclude_appointment)
    return frappe.db.sql(sql+' limit '+str(limit)+(' for update nowait' if lock else ''),values,as_dict=True)


def assert_no_appointments(patient,user,start,end,lock=False,exclude_appointment=None):
    if appointments([patient],[user],start,end,lock,1,exclude_appointment):
        frappe.throw('患者或治疗师在该时段已有原生预约；未确定时段的排队预约按整日占用，请先协调。')

"""Patient queue membership derived from authorized, encounter-scoped work."""
import frappe
from frappe.utils import getdate, nowdate
from rehab.discharge_status import visible_states
from rehab.inpatient_context import readable_document

ACTIVE_TASKS=['Scheduled','Accepted']


def visible_rows(doctype, filters, fields, mine_fields=()):
    from rehab import patient_center_api as pc
    required={'patient','company',*fields,*filters,*mine_fields}
    if not pc.allowed(doctype,required):return []
    ors={key:frappe.session.user for key in mine_fields} if mine_fields else None
    return pc.visible_rows(doctype,filters,ors,fields=sorted(set(fields)|{'patient','company'}))


def order_sources(rows):
    from rehab import patient_center_api as pc
    required={'patient','company','care_setting','inpatient_record'}
    if not pc.allowed('Rehab Order',required):return {}
    return {name:readable_document('Rehab Order',name) for name in {r.rehab_order for r in rows if r.get('rehab_order')}}


def membership(view,company='',department='',include_details=False):
    if view not in ('current','mine','today','assessment','discharge_pending'):raise ValueError('患者队列无效。')
    common={k:v for k,v in (('company',company),('department',department)) if v}
    day=nowdate();mine=view=='mine';pending=view=='discharge_pending'
    tasks=visible_rows('Rehab Treatment Task',
        {**common,'status':['in',ACTIVE_TASKS] if view!='today' else ['!=','Cancelled'],
         **({'starts_at':['between',[day+' 00:00:00',day+' 23:59:59']]} if view=='today' else {})},
        ['rehab_order'],('assigned_to','scheduled_by') if mine else ()) if view!='assessment' else []
    sourced=list(tasks)
    if view not in ('today','assessment'):
        sourced+=visible_rows('Rehab Nursing Task',{**common,'status':['in',['Assigned','Verified','Mismatch']]},
            ['rehab_order'],('assigned_to','assigned_by') if mine else ())
        sourced+=visible_rows('Rehab Clinical Record',{**common,'status':'Draft'},['rehab_order'],('recorded_by',) if mine else ())
    orders=order_sources(sourced)
    states=visible_states(orders)
    found=set();uncertain=set()
    for row in sourced:
        order=orders.get(row.rehab_order);state=states.get(row.rehab_order,'unknown')
        if not order or order.patient!=row.patient or order.company!=row.company:state='unknown'
        if (state=='discharged') if pending else (state!='discharged'):
            found.add(row.patient)
            if state=='unknown':uncertain.add(row.patient)
    if view not in ('today','discharge_pending','assessment'):
        order_common={('clinical_department' if k=='department' else k):v for k,v in common.items()}
        rows=visible_rows('Rehab Order',{**order_common,'status':['in',['Pending Review','Awaiting Signature','Authorized']]},
            ['care_setting','inpatient_record','end_date'],('requested_by','clinical_reviewer','assigned_therapist') if mine else ())
        states=visible_states({row.name:row for row in rows})
        for row in rows:
            if row.end_date and getdate(row.end_date)<getdate(day):continue
            state=states.get(row.name,'unknown')
            if state!='discharged':
                found.add(row.patient)
                if state=='unknown':uncertain.add(row.patient)
    if view!='today':
        rows=visible_rows('Rehab Assessment Task',{**common,'status':['in',['Assigned','In Progress']],'docstatus':0},
            ['care_setting','inpatient_record','context_schema'],('assigned_to','assigned_by') if mine else ())
        projected={r.name:r for r in rows if r.get('care_setting')=='Outpatient' or r.get('context_schema')=='episode-time-v1'}
        states=visible_states(projected)
        for row in rows:
            state=states.get(row.name,'unknown')
            if (state=='discharged') if pending else (state!='discharged'):
                found.add(row.patient)
                if state=='unknown':uncertain.add(row.patient)
    return (found,uncertain) if include_details else found


def today_therapy_counts(patients):
    """Exclude confirmed discharged admissions; unknown remains visible."""
    from rehab import patient_center_api as pc
    required={'patient','company','rehab_order','starts_at','status'}
    if not pc.allowed('Rehab Treatment Task',required):return None
    day=nowdate()
    rows=pc.visible_rows('Rehab Treatment Task',{'patient':['in',patients],
        'starts_at':['between',[day+' 00:00:00',day+' 23:59:59']],'status':['!=','Cancelled']},
        fields=['patient','company','rehab_order'])
    orders=order_sources(rows);states=visible_states(orders);counts={}
    for row in rows:
        order=orders.get(row.rehab_order)
        state=states.get(row.rehab_order,'unknown') if order and order.patient==row.patient and order.company==row.company else 'unknown'
        if state!='discharged':counts[row.patient]=counts.get(row.patient,0)+1
    return counts


def current_counts(patients):
    """Keep counters scoped to visible work outside confirmed discharged stays."""
    from rehab import patient_center_api as pc
    result={'therapy':today_therapy_counts(patients)}
    specs=(('review','Rehab Order',{'status':'Pending Review'},['care_setting','inpatient_record']),
           ('signature','Rehab Order',{'status':'Awaiting Signature'},['care_setting','inpatient_record']),
           ('assessment','Rehab Assessment Task',{'status':['in',['Assigned','In Progress']],'docstatus':0},['care_setting','inpatient_record','context_schema']),
           ('nursing','Rehab Nursing Task',{'status':['in',['Assigned','Mismatch']]},['rehab_order']))
    for key,doctype,filters,fields in specs:
        required={'patient','company',*fields,*filters}
        if not pc.allowed(doctype,required):result[key]=None;continue
        rows=pc.visible_rows(doctype,{**filters,'patient':['in',patients]},fields=['patient','company',*fields])
        if doctype=='Rehab Nursing Task':
            orders=order_sources(rows);states=visible_states(orders)
            def state(r):
                order=orders.get(r.rehab_order)
                return states.get(r.rehab_order,'unknown') if order and order.patient==r.patient and order.company==r.company else 'unknown'
        else:
            eligible={r.name:r for r in rows if doctype!='Rehab Assessment Task' or r.get('care_setting')=='Outpatient' or r.get('context_schema')=='episode-time-v1'}
            states=visible_states(eligible)
            def state(r):return states.get(r.name,'unknown')
        counts={}
        for row in rows:
            if state(row)!='discharged':counts[row.patient]=counts.get(row.patient,0)+1
        result[key]=counts
    return result

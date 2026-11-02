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


def unresolved_orders(rows):
    """An order completed or explicitly stopped is no longer pending work."""
    from rehab.treatment_hold_rules import order_encounter
    if not rows:return set()
    names=[r.name for r in rows];by_name={r.name:r for r in rows}
    stops=frappe.get_all('Rehab Treatment Hold',filters={'rehab_order':['in',names],'status':'Stopped'},
        fields=['patient','company','encounter_key','rehab_order','treatment_task','therapist'],limit_page_length=20001)
    if len(stops)>20000:frappe.throw('医嘱停止记录过多，请缩小查询范围。')
    stopped={s.rehab_order for s in stops if (o:=by_name.get(s.rehab_order)) and s.patient==o.patient and
             s.company==o.company and s.encounter_key==order_encounter(o) and not s.treatment_task and not s.therapist}
    completed=frappe.db.sql("select rehab_order,count(*) as n from `tabRehab Treatment Task` "
        "where rehab_order in %s and status='Completed' group by rehab_order",(tuple(names),),as_dict=True)
    counts={r.rehab_order:r.n for r in completed};result=set()
    for row in rows:
        if row.name in stopped:continue
        try:planned=int(row.get('sessions_planned') or 0)
        except (ValueError,TypeError):planned=0
        if planned>0 and counts.get(row.name,0)>=planned:continue
        result.add(row.name)
    return result


def membership(view,company='',department='',include_details=False,care_setting='',include_matches=False,therapist='',therapy_type=''):
    if view not in ('current','mine','today','assessment','discharge_pending'):raise ValueError('患者队列无效。')
    if care_setting not in ('','Inpatient','Outpatient','Bedside'):raise ValueError('就诊类型无效。')
    def matches(doc,state):
        if not care_setting:return True
        expected='outpatient' if care_setting=='Outpatient' else ('discharged' if view=='discharge_pending' else 'inpatient')
        return bool(doc and doc.get('care_setting')==care_setting and state==expected)
    common={k:v for k,v in (('company',company),('department',department)) if v}
    day=nowdate();mine=view=='mine';pending=view=='discharge_pending'
    treatment_filters={**({'therapy_type':therapy_type} if therapy_type else {}),**({'assigned_to':therapist} if therapist else {})}
    tasks=visible_rows('Rehab Treatment Task',
        {**common,**treatment_filters,'status':['in',ACTIVE_TASKS] if view!='today' else ['!=','Cancelled'],
         **({'starts_at':['between',[day+' 00:00:00',day+' 23:59:59']]} if view=='today' else {})},
        ['rehab_order'],('assigned_to','scheduled_by') if mine else ()) if view!='assessment' else []
    sourced=list(tasks)
    if view not in ('today','assessment') and not therapist:
        sourced+=visible_rows('Rehab Nursing Task',{**common,**({'therapy_type':therapy_type} if therapy_type else {}),'status':['in',['Assigned','Verified','Mismatch']]},
            ['rehab_order'],('assigned_to','assigned_by') if mine else ())
        sourced+=visible_rows('Rehab Clinical Record',{**common,**({'therapy_type':therapy_type} if therapy_type else {}),'status':'Draft'},['rehab_order'],('recorded_by',) if mine else ())
    orders=order_sources(sourced)
    states=visible_states(orders)
    found=set();uncertain=set();encounters={}
    def add(patient,doc,state):
        found.add(patient)
        if state=='unknown':uncertain.add(patient)
        if include_matches:
            kind=care_setting or (doc.get('care_setting') if doc else None)
            field,prefix=('patient_encounter','pe:') if kind=='Outpatient' else ('inpatient_record','ip:')
            key=prefix+doc.get(field) if doc and kind in ('Outpatient','Inpatient','Bedside') and doc.get(field) else '__unverified__'
            encounters.setdefault(patient,set()).add(key)
    for row in sourced:
        order=orders.get(row.rehab_order);state=states.get(row.rehab_order,'unknown')
        if not order or order.patient!=row.patient or order.company!=row.company:state='unknown'
        if ((state=='discharged') if pending else (state!='discharged')) and matches(order,state):
            add(row.patient,order,state)
    if view not in ('today','assessment'):
        order_common={('clinical_department' if k=='department' else k):v for k,v in common.items()}
        rows=visible_rows('Rehab Order',{**order_common,**({'therapy_type':therapy_type} if therapy_type else {}),**({'assigned_therapist':therapist} if therapist else {}),'status':['in',['Draft','Pending Review','Awaiting Signature','Authorized']]},
            ['care_setting','inpatient_record','patient_encounter','end_date','sessions_planned'],('requested_by','clinical_reviewer','assigned_therapist') if mine else ())
        states=visible_states({row.name:row for row in rows})
        unresolved=unresolved_orders(rows)
        for row in rows:
            if row.name not in unresolved:continue
            if not pending and row.end_date and getdate(row.end_date)<getdate(day):continue
            state=states.get(row.name,'unknown')
            if ((state=='discharged') if pending else (state!='discharged')) and matches(row,state):
                add(row.patient,row,state)
    if view!='today' and not therapist and not therapy_type:
        fields=['care_setting','inpatient_record','context_schema']+(['patient_encounter'] if care_setting=='Outpatient' else [])
        rows=visible_rows('Rehab Assessment Task',{**common,'status':['in',['Assigned','In Progress']],'docstatus':0},
            fields,('assigned_to','assigned_by') if mine else ())
        projected={r.name:r for r in rows if r.get('care_setting')=='Outpatient' or r.get('context_schema')=='episode-time-v1'}
        states=visible_states(projected)
        for row in rows:
            state=states.get(row.name,'unknown')
            if ((state=='discharged') if pending else (state!='discharged')) and matches(row,state):
                add(row.patient,row,state)
    if include_matches:return found,uncertain,{patient:sorted(values) for patient,values in encounters.items()}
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
    specs=(('review','Rehab Order',{'status':'Pending Review'},['care_setting','inpatient_record','patient_encounter','sessions_planned']),
           ('signature','Rehab Order',{'status':'Awaiting Signature'},['care_setting','inpatient_record','patient_encounter','sessions_planned']),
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
        unresolved=unresolved_orders(rows) if doctype=='Rehab Order' else None
        counts={}
        for row in rows:
            if unresolved is not None and row.name not in unresolved:continue
            if state(row)!='discharged':counts[row.patient]=counts.get(row.patient,0)+1
        result[key]=counts
    return result

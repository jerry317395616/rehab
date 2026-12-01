"""Permission-scoped outpatient, admission and rehabilitation activity statistics.

The report is an operational view of currently readable sources, not a HIS
census, billing record, clinical authorization, or a historical snapshot.
"""
from rehab.function_access import business_whitelist
from datetime import timedelta,datetime,time
import hashlib,json
import frappe
from frappe.utils import getdate,get_datetime,get_time,now_datetime,nowdate,get_system_timezone
from rehab import patient_center_api as pc
from rehab.assessment_api import _visible_link
from rehab.inpatient_context import readable_document
from rehab.outpatient_day_rules import CARE_SETTINGS,distinct_patient_count,care_setting as normalize_care
from rehab.schedule_workbench_api import care_context

METRICS=('appointments','appointments_cancelled','appointments_no_show','encounters','encounter_patients',
         'admissions','inpatients','scheduled_patients','scheduled_tasks','completed_patients','completed_services','unreconciled_services')


def _available(dt,fields):
    return pc.allowed(dt,set(fields))


def _rows(dt,fields,filters):
    return pc.visible_rows(dt,filters=filters,fields=sorted(set(fields)-{'name'}),order='name asc')


def _source(kind,r,date,department=None,care=None,**extra):
    return dict(doctype=kind,name=r.name,patient=r.patient,date=str(date or ''),company=r.company,
                department=department or '',care_setting=care or '',**extra)


def _digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,default=str,separators=(',',':')).encode()).hexdigest()


def _request(company,starts_on,ends_on,department='',patient='',therapist='',therapy_type='',care_setting=''):
    pc.access()
    if not company or not _visible_link('Company',company):frappe.throw('请选择当前账号可读取的机构。',frappe.PermissionError)
    for value,dt in ((department,'Medical Department'),(patient,'Patient'),(therapist,'User'),(therapy_type,'Therapy Type')):
        if value and not _visible_link(dt,value):frappe.throw('筛选条件不在授权范围内。',frappe.PermissionError)
    try:
        start,end=getdate(starts_on),getdate(ends_on)
        if not starts_on or not ends_on or start>end or (end-start).days>365:raise ValueError()
    except (TypeError,ValueError,OverflowError):frappe.throw('请选择不超过366天的有效日期范围。')
    if care_setting not in ('',*CARE_SETTINGS,'Unknown'):frappe.throw('无效的就诊类型。')
    return dict(company=company,starts_on=str(start),ends_on=str(end),department=department or '',patient=patient or '',
                therapist=therapist or '',therapy_type=therapy_type or '',care_setting=care_setting or '')


def _collect(q):
    start=get_datetime(q['starts_on']);end=get_datetime(q['ends_on'])+timedelta(days=1)
    now=now_datetime();today=getdate(nowdate());last=getdate(q['ends_on'])
    as_of=min(now,datetime.combine(last,time.max))
    source={key:[] for key in METRICS};state={key:'available' for key in METRICS};notes=[]
    def unavailable(keys,reason):
        for key in keys:state[key]=reason
    common={'company':q['company']}
    if q['patient']:common['patient']=q['patient']
    specialized=bool(q['therapist'] or q['therapy_type'])
    outpatient_scope=q['care_setting'] in ('','Outpatient')
    inpatient_scope=q['care_setting'] in ('','Inpatient')

    ap_fields={'name','patient','company','status','docstatus','appointment_date','inpatient_record','emergency_record','department'}
    ap_keys=('appointments','appointments_cancelled','appointments_no_show')
    if specialized or not outpatient_scope:unavailable(ap_keys,'该筛选条件不适用于原生门诊预约')
    elif not _available('Patient Appointment',ap_fields):unavailable(ap_keys,'无权读取门诊预约来源')
    else:
        f={**common,'appointment_date':['between',[q['starts_on'],q['ends_on']]]}
        if q['department']:f['department']=q['department']
        for r in _rows('Patient Appointment',ap_fields,f):
            if r.get('inpatient_record') or r.get('emergency_record'):continue
            item=_source('Patient Appointment',r,r.appointment_date,r.department,'Outpatient',status=r.status or 'Unknown')
            key='appointments_cancelled' if int(r.docstatus or 0)==2 or r.status=='Cancelled' else 'appointments_no_show' if r.status=='No Show' else 'appointments'
            if key=='appointments' and r.status not in ('Scheduled','Open','Confirmed','Checked In','Checked Out','Closed'):continue
            source[key].append(item)

    enc_fields={'name','patient','company','status','docstatus','encounter_date','inpatient_record','emergency_record','medical_department'}
    enc_keys=('encounters','encounter_patients')
    if specialized or not outpatient_scope:unavailable(enc_keys,'该筛选条件不适用于原生门诊接诊')
    elif not _available('Patient Encounter',enc_fields):unavailable(enc_keys,'无权读取门诊接诊来源')
    else:
        # Future-dated records are not represented as a completed clinical encounter.
        cap=min(last,today)
        if getdate(q['starts_on'])<=cap:
            f={**common,'encounter_date':['between',[q['starts_on'],str(cap)]],'docstatus':['!=',2]}
            if q['department']:f['medical_department']=q['department']
            for r in _rows('Patient Encounter',enc_fields,f):
                if r.get('inpatient_record') or r.get('emergency_record') or r.status=='Cancelled':continue
                if r.status not in ('Open','Ordered','Completed'):continue
                source['encounters'].append(_source('Patient Encounter',r,r.encounter_date,r.medical_department,'Outpatient',status=r.status))
        source['encounter_patients']=list(source['encounters'])

    ip_fields={'name','patient','company','status','docstatus','admitted_datetime','discharge_datetime','medical_department'}
    ip_keys=('admissions','inpatients')
    if specialized or not inpatient_scope:unavailable(ip_keys,'该筛选条件不适用于原生住院记录')
    elif not _available('Inpatient Record',ip_fields):unavailable(ip_keys,'无权读取实际入出院时间')
    elif start>now:unavailable(ip_keys,'所选开始时间尚未发生')
    else:
        f={**common,'admitted_datetime':['<',str(min(end,now+timedelta(microseconds=1)))],'docstatus':['!=',2]}
        if q['department']:f['medical_department']=q['department']
        uncertain=0
        for r in _rows('Inpatient Record',ip_fields,f):
            if not r.admitted_datetime or r.status in ('Admission Scheduled','Cancelled'):continue
            admitted=get_datetime(r.admitted_datetime);discharged=get_datetime(r.discharge_datetime) if r.discharge_datetime else None
            if discharged and discharged<admitted:uncertain+=1;continue
            item=_source('Inpatient Record',r,admitted,r.medical_department,'Inpatient',status=r.status)
            if start<=admitted<min(end,now+timedelta(microseconds=1)):source['admissions'].append(item)
            if admitted<=as_of:
                if not discharged and r.status=='Discharged':uncertain+=1
                elif not discharged or discharged>as_of:source['inpatients'].append(item)
        if uncertain:notes.append(f'{uncertain} 条住院记录的入出院时间待核对，相关记录未纳入无法确认的统计。')

    task_fields={'name','patient','company','department','therapy_type','assigned_to','starts_at','ends_at','status','rehab_order','therapy_session'}
    task_keys=('scheduled_patients','scheduled_tasks')
    tasks_available=_available('Rehab Treatment Task',task_fields)
    if not tasks_available:unavailable(task_keys,'无权读取治疗排程来源')
    else:
        f={**common,'starts_at':['<',str(end)],'ends_at':['>',str(start)]}
        if q['department']:f['department']=q['department']
        if q['therapist']:f['assigned_to']=q['therapist']
        if q['therapy_type']:f['therapy_type']=q['therapy_type']
        for r in _rows('Rehab Treatment Task',task_fields,f):
            context=care_context(r);care=context['care_setting']
            if q['care_setting'] and care!=q['care_setting']:continue
            item=_source('Rehab Treatment Task',r,r.starts_at,r.department,care,status=r.status,therapy_type=r.therapy_type,therapist=r.assigned_to)
            if r.status!='Cancelled':source['scheduled_tasks'].append(item)
        source['scheduled_patients']=list(source['scheduled_tasks'])

    sess_fields={'name','patient','company','rehab_order','rehab_treatment_task','therapy_type','docstatus','start_date','start_time','duration'}
    actual_keys=('completed_patients','completed_services','unreconciled_services')
    if not tasks_available or not _available('Therapy Session',sess_fields):unavailable(actual_keys,'无权读取治疗任务或实际治疗来源')
    else:
        cap=min(last,today)
        if getdate(q['starts_on'])<=cap:
            f={**common,'start_date':['between',[q['starts_on'],str(cap)]],'docstatus':1}
            if q['therapy_type']:f['therapy_type']=q['therapy_type']
            sibling_counts={};orders={}
            order_fields={'patient','company','therapy_type','care_setting'}
            order_visible=_available('Rehab Order',order_fields)
            for r in _rows('Therapy Session',sess_fields,f):
                t=readable_document('Rehab Treatment Task',r.rehab_treatment_task) if r.rehab_treatment_task else None
                if not t and (q['department'] or q['therapist'] or q['care_setting']):
                    notes.append('部分已授权治疗来源缺少可核对的任务，无法按当前筛选归属；未纳入筛选结果。')
                    continue
                if t and q['department'] and t.get('department')!=q['department']:continue
                if t and q['therapist'] and t.get('assigned_to')!=q['therapist']:continue
                if t and order_visible and t.rehab_order not in orders:
                    orders[t.rehab_order]=readable_document('Rehab Order',t.rehab_order)
                order=orders.get(t.rehab_order) if t and order_visible else None
                ctx=care_context(t,order) if t and order else {'care_setting':'Unknown'};care=ctx['care_setting']
                if q['care_setting'] and care!=q['care_setting']:continue
                item=_source('Therapy Session',r,r.start_date,t.get('department') if t else None,care,
                    therapy_type=r.therapy_type,therapist=t.get('assigned_to') if t else None,status='Submitted')
                try:
                    valid=bool(t and order and care!='Unknown' and order.get('patient')==r.patient and order.get('company')==r.company
                        and order.get('therapy_type')==r.therapy_type and t.patient==r.patient and t.company==r.company and t.rehab_order==r.rehab_order
                        and t.therapy_type==r.therapy_type and t.status=='Completed' and t.therapy_session==r.name
                        and r.start_date and r.start_time is not None and int(r.duration or 0)>0)
                    if valid:
                        if t.name not in sibling_counts:
                            sibling_counts[t.name]=len(_rows('Therapy Session',sess_fields,{'rehab_treatment_task':t.name,'docstatus':1}))
                        valid=sibling_counts[t.name]==1
                    if valid:
                        actual=datetime.combine(getdate(r.start_date),get_time(r.start_time))
                        valid=bool(get_datetime(t.starts_at)<=actual and actual+timedelta(minutes=int(r.duration))<=get_datetime(t.ends_at) and actual+timedelta(minutes=int(r.duration))<=now)
                except (TypeError,ValueError,OverflowError):valid=False
                source['completed_services' if valid else 'unreconciled_services'].append(item)
        source['completed_patients']=list(source['completed_services'])
    return source,state,notes,str(as_of)


def _result(q):
    source,state,notes,as_of=_collect(q)
    counts={}
    for key in METRICS:
        counts[key]=None if state[key]!='available' else distinct_patient_count(source[key]) if key in ('encounter_patients','scheduled_patients','completed_patients','inpatients') else len(source[key])
    frozen=_digest(dict(query=q,source=source,state=state,as_of=as_of[:10]))
    return dict(query=q,counts=counts,availability=state,notes=notes,as_of=as_of,timezone=get_system_timezone(),source_digest=frozen),source


@business_whitelist(methods=['POST'])
def get_report(company,starts_on,ends_on,department='',patient='',therapist='',therapy_type='',care_setting=''):
    q=_request(company,starts_on,ends_on,department,patient,therapist,therapy_type,care_setting)
    result,_=_result(q)
    return result


@business_whitelist(methods=['POST'])
def get_details(company,starts_on,ends_on,metric,source_digest,page=1,department='',patient='',therapist='',therapy_type='',care_setting=''):
    q=_request(company,starts_on,ends_on,department,patient,therapist,therapy_type,care_setting)
    if metric not in METRICS:frappe.throw('统计指标无效。')
    try:page=int(page)
    except (ValueError,TypeError):frappe.throw('页码无效。')
    if not 1<=page<=10000:frappe.throw('页码无效。')
    result,source=_result(q)
    if result['source_digest']!=source_digest:frappe.throw('统计来源已变化，请刷新报表后再查看明细。')
    if result['availability'][metric]!='available':frappe.throw(result['availability'][metric],frappe.PermissionError)
    rows=source[metric];part=rows[(page-1)*20:page*20];names={}
    for item in part:
        patient=item['patient']
        if patient not in names:
            person=readable_document('Patient',patient);names[patient]=person.get('patient_name') if person else None
        item['patient_name']=names[patient]
    return dict(rows=part,page=page,total_sources=len(rows),has_more=page*20<len(rows),metric=metric,
        note='明细按来源记录展示，患者数按患者编号去重。')

@business_whitelist()
def get_today_encounters(date=None,scope='visible',company='',department='',patient='',search='',page=1):
    """Same-day native outpatient encounters with an explicit visible rehab source."""
    from rehab import scheduling_api as S
    from rehab.schedule_workbench_api import access,day_value,text
    access();day=day_value(date or nowdate())
    if scope not in ('visible','mine'):frappe.throw('患者范围无效。')
    for value,dt in ((company,'Company'),(department,'Medical Department'),(patient,'Patient')):
        if value and not _visible_link(dt,value):frappe.throw('筛选条件不在授权范围内。',frappe.PermissionError)
    try:page=int(page)
    except (TypeError,ValueError):frappe.throw('页码无效。')
    if not 1<=page<=10000:frappe.throw('页码无效。')
    fields={'patient','company','encounter_date','encounter_time','status','docstatus','inpatient_record','emergency_record','medical_department'}
    if not _available('Patient Encounter',fields):
        return dict(available=False,reason='当前账号无权读取原生门诊接诊；已分派治疗任务仍可在排程中查看。',rows=[],total=None,page=page,has_more=False)
    if getdate(day)>getdate(nowdate()):
        return dict(available=True,rows=[],total=0,page=page,has_more=False,source_note='未来日期尚无可计入的实际接诊记录。')
    f={'encounter_date':day,'docstatus':['!=',2]}
    if company:f['company']=company
    if department:f['medical_department']=department
    if patient:f['patient']=patient
    candidates=_rows('Patient Encounter',fields,f)
    candidates=[r for r in candidates if not r.inpatient_record and not r.emergency_record and r.status in ('Open','Ordered','Completed')]
    if not candidates:return dict(available=True,rows=[],total=0,page=page,has_more=False,source_note='仅显示与可见康复医嘱、评估或治疗服务申请明确关联的门诊接诊。')
    byname={r.name:r for r in candidates};matches={};searchable={}
    order_fields={'patient','company','patient_encounter','care_setting','status','assigned_therapist','requested_by','clinical_reviewer','therapy_type'}
    if _available('Rehab Order',order_fields):
        for o in _rows('Rehab Order',order_fields,{'patient_encounter':['in',list(byname)]}):
            e=byname.get(o.patient_encounter)
            if not e or (o.patient,o.company,o.care_setting)!=(e.patient,e.company,'Outpatient'):continue
            if scope=='mine' and frappe.session.user not in (o.assigned_therapist,o.requested_by,o.clinical_reviewer):continue
            matches.setdefault(e.name,set()).add('康复医嘱');searchable.setdefault(e.name,[]).append(o.therapy_type)
    assessment_fields={'patient','company','patient_encounter','care_setting','context_schema','assigned_to','assigned_by','assessment_template'}
    if _available('Rehab Assessment Task',assessment_fields):
        for a in _rows('Rehab Assessment Task',assessment_fields,{'patient_encounter':['in',list(byname)]}):
            e=byname.get(a.patient_encounter)
            if not e or (a.patient,a.company,a.care_setting,a.context_schema)!=(e.patient,e.company,'Outpatient','episode-time-v1'):continue
            if scope=='mine' and frappe.session.user not in (a.assigned_to,a.assigned_by):continue
            matches.setdefault(e.name,set()).add('康复评估');searchable.setdefault(e.name,[]).append(a.assessment_template)
    # Native service requests count only when both the encounter reference and
    # a Therapy Type target are explicit. A generic referral is not enough to
    # infer that it belongs to rehabilitation.
    referral_fields={'patient','company','source_doc','order_group','order_reference_doctype','order_reference_name',
                     'template_dt','template_dn','source','docstatus','owner'}
    referral_available=_available('Service Request',referral_fields)
    if referral_available:
        found={}
        for relation,kind in (('order_group','source_doc'),('order_reference_name','order_reference_doctype')):
            for request in _rows('Service Request',referral_fields,{kind:'Patient Encounter',relation:['in',list(byname)],'docstatus':['!=',2],'template_dt':'Therapy Type'}):
                found[request.name]=request
        for request in found.values():
            references=[request.order_group if request.source_doc=='Patient Encounter' else None,
                        request.order_reference_name if request.order_reference_doctype=='Patient Encounter' else None]
            if not request.template_dn or not _visible_link('Therapy Type',request.template_dn):continue
            if scope=='mine' and request.owner!=frappe.session.user:continue
            for name in references:
                e=byname.get(name)
                if e and (request.patient,request.company)==(e.patient,e.company):
                    matches.setdefault(e.name,set()).add('治疗转介申请' if request.source in ('Referral','External Referral') else '治疗服务申请')
                    searchable.setdefault(e.name,[]).append(request.template_dn)
    if not _available('Rehab Order',order_fields) and not _available('Rehab Assessment Task',assessment_fields) and not referral_available:
        return dict(available=False,reason='当前账号无权核对康复来源，无法判断接诊是否属于康复业务。',rows=[],total=None,page=page,has_more=False)
    search=text(search,'检索词',100).casefold();result=[]
    for r in candidates:
        if r.name not in matches:continue
        person=readable_document('Patient',r.patient)
        if not person:continue
        name=person.get('patient_name') or ''
        if search and not any(search in str(x or '').casefold() for x in (name,r.patient,r.name,person.get('rehab_name_search'),*searchable.get(r.name,[]))):continue
        result.append(dict(name=r.name,patient=r.patient,patient_name=name,company=r.company,department=r.medical_department,
                           encounter_date=str(r.encounter_date),encounter_time=str(r.encounter_time or ''),status=r.status,sources=sorted(matches[r.name])))
    result.sort(key=lambda x:(x['encounter_time'],x['name']))
    return dict(available=True,rows=result[(page-1)*20:page*20],total=len(result),page=page,has_more=page*20<len(result),
        source_note='仅显示与可见康复医嘱、评估或治疗服务申请明确关联的门诊接诊；并不代表当天已排治疗或完成治疗。')

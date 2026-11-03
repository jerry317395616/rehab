"""Document v3 patient list. Read sources through existing row/field guards."""
import json
import re
import frappe
from frappe.utils import getdate, nowdate, now_datetime, get_system_timezone
from rehab import patient_center_api as pc
from rehab.assessment_api import _visible_link
from rehab.screening_api import atomic

PREFERENCE='rehab_patient_list_v3_views'
MODES={'current','outpatient','bedside','history','discharge_pending'}
FIELDS={'search','company','department','team','care_setting','status','entered_from','entered_to','discharged_from','discharged_to','sort_by','date','checkin','followup_status'}

def filters(value=None):
    value=frappe.parse_json(value) if isinstance(value,str) else value or {}
    if not isinstance(value,dict) or set(value)-FIELDS:frappe.throw('患者筛选条件无效。')
    result={k:pc._text(v,k,140) for k,v in value.items()}
    result.setdefault('sort_by','department_entered')
    if result['sort_by'] not in ('name','bed','admitted_at','department_entered'):frappe.throw('患者排序方式无效。')
    if result.get('care_setting','') not in ('','Inpatient','Outpatient','Bedside'):frappe.throw('就诊类型无效。')
    if result.get('status','') not in ('','current','paused','ended'):frappe.throw('疗程状态无效。')
    if result.get('date'):result['date']=str(getdate(result['date']))
    if result.get('checkin','') not in ('','Checked In','Not Checked In'):frappe.throw('签到筛选无效。')
    if result.get('followup_status','') not in ('','Draft','Active','Closed','None'):frappe.throw('随访筛选无效。')
    for start,end in (('entered_from','entered_to'),('discharged_from','discharged_to')):
        for key in (start,end):
            if result.get(key):result[key]=str(getdate(result[key]))
        if result.get(start) and result.get(end) and result[start]>result[end]:frappe.throw('起始日期不得晚于结束日期。')
    for key,dt in (('company','Company'),('department','Medical Department'),('team','Rehab Therapy Team')):
        if result.get(key) and not _visible_link(dt,result[key]):frappe.throw('筛选对象不存在或未获授权。',frappe.PermissionError)
    return result

def teams_for(patients,team=''):
    if not patients or not pc.allowed('Rehab Treatment Task',{'patient','company','therapy_team','rehab_order','status'}):
        if team:frappe.throw('当前账号不能按责任治疗组筛选。',frappe.PermissionError)
        return {}
    rows=pc.visible_rows('Rehab Treatment Task',{'patient':['in',patients],'status':['!=','Cancelled'],**({'therapy_team':team} if team else {})},fields=['patient','company','therapy_team','rehab_order'])
    result={}
    for task in rows:
        if not task.therapy_team or not _visible_link('Rehab Therapy Team',task.therapy_team):continue
        if not pc.allowed('Rehab Therapy Team',{'team_name'}):continue
        if not pc.allowed('Rehab Order',{'patient','company','inpatient_record','patient_encounter','care_setting'}):continue
        order=pc.readable_document('Rehab Order',task.rehab_order)
        if not order or order.patient!=task.patient or order.company!=task.company:continue
        from rehab.treatment_hold_rules import order_encounter
        key=order_encounter(order)
        label=frappe.get_doc('Rehab Therapy Team',task.therapy_team).get('team_name')
        result.setdefault((task.patient,key),{})[task.therapy_team]=label or task.therapy_team
    return result

def visit_row(row,mode):
    person=pc.patient_doc(row['name'])
    key=(row.get('history_encounter') or {}).get('key') or row.get('care_encounter')
    options,selected=pc.encounter_context(person,key or 'all')
    return selected if selected and selected.get('source_access',True) else None

def outpatient_patients(v):
    """Native same-day outpatient visits/appointments, including unscheduled care.

    Inpatient and emergency encounters and cancelled sources are excluded. An
    appointment alone never becomes an invented clinical encounter.
    """
    day=v.get('date') or nowdate();common={k:v[k] for k in ('company',) if v.get(k)};by_patient={}
    for dt,date_field,department_field,required,statuses in (
        ('Patient Encounter','encounter_date','medical_department',{'encounter_date','medical_department','inpatient_record','emergency_record','status','docstatus'},{'Open','Ordered','Completed'}),
        ('Patient Appointment','appointment_date','department',{'appointment_date','department','inpatient_record','emergency_record','status','docstatus'},{'Scheduled','Open','Confirmed','Checked In','Checked Out','Closed'})):
        if not pc.allowed(dt,{'patient','company',*required}):continue
        if dt=='Patient Encounter' and day>nowdate():continue
        query={**common,date_field:day,'docstatus':['!=',2]}
        if v.get('department'):query[department_field]=v['department']
        for row in pc.visible_rows(dt,query,fields=sorted({'patient','company',*required})):
            if row.inpatient_record or row.emergency_record or row.status not in statuses:continue
            by_patient.setdefault(row.patient,[]).append((dt,row))
    rows=[]
    for patient,sources in by_patient.items():
        person=pc.patient_doc(patient);person.apply_fieldlevel_read_permissions();search=v.get('search','').casefold()
        if search and not any(search in str(person.get(k) or '').casefold() for k in ('name','patient_name','rehab_name_search')):continue
        visits=[r for dt,r in sources if dt=='Patient Encounter'];appointments=[r for dt,r in sources if dt=='Patient Appointment']
        checked=any(r.status in ('Checked In','Checked Out') for r in appointments)
        if v.get('checkin') and (checked!=(v['checkin']=='Checked In')):continue
        key='pe:'+visits[0].name if len(visits)==1 else None
        rows.append(dict(name=patient,patient_name=person.get('patient_name'),age=pc.age(person.get('dob')),sex=person.get('sex'),tasks={},care_encounter=key,care_needs_selection=not key,history_encounter=None,encounter_unverified=not key,appointment_status='已签到' if checked else '未签到' if appointments else '无预约签到记录'))
    return rows

def history_patients(v):
    required=pc.IP_FIELDS|{'docstatus'}
    if not pc.allowed('Inpatient Record',required):frappe.throw('历史查询需要住院记录及入出院时间读取权限。',frappe.PermissionError)
    query={'status':'Discharged','docstatus':['!=',2]}
    if v.get('company'):query['company']=v['company']
    if v.get('department'):query['medical_department']=v['department']
    result=[]
    for visit in pc.visible_rows('Inpatient Record',query,fields=sorted(required),order='discharge_datetime desc,name'):
        if not visit.admitted_datetime or not visit.discharge_datetime:continue
        from frappe.utils import get_datetime
        start,end=get_datetime(visit.admitted_datetime),get_datetime(visit.discharge_datetime)
        if end<start or end>now_datetime():continue
        if v.get('discharged_from') and str(end)[:10]<v['discharged_from']:continue
        if v.get('discharged_to') and str(end)[:10]>v['discharged_to']:continue
        if visit.medical_department and not _visible_link('Medical Department',visit.medical_department):continue
        person=pc.patient_doc(visit.patient);person.apply_fieldlevel_read_permissions();search=v.get('search','').casefold()
        if search and not any(search in str(person.get(k) or '').casefold() for k in ('name','patient_name','rehab_name_search')):continue
        result.append(dict(name=person.name,patient_name=person.get('patient_name'),age=pc.age(person.get('dob')),sex=person.get('sex'),tasks={},history_encounter={'key':'ip:'+visit.name},encounter_unverified=False))
    return result

def task_details(row,day):
    fields={'patient','company','rehab_order','therapy_type','starts_at','ends_at','status'}
    if not row.get('encounter_key') or not pc.allowed('Rehab Treatment Task',fields):return None
    result=[]
    from rehab.treatment_hold_rules import order_encounter
    for task in pc.visible_rows('Rehab Treatment Task',{'patient':row['name'],'status':['!=','Cancelled'],'starts_at':['between',[day+' 00:00:00',day+' 23:59:59']]},fields=sorted(fields),order='starts_at,name'):
        required={'patient','company','care_setting','inpatient_record','patient_encounter','status','signature_verified'}
        if not pc.allowed('Rehab Order',required):continue
        order=pc.readable_document('Rehab Order',task.rehab_order)
        if not order or order.patient!=row['name'] or order.company!=task.company or order_encounter(order)!=row['encounter_key']:continue
        result.append(dict(name=task.name,therapy_type=task.therapy_type,starts_at=str(task.starts_at),ends_at=str(task.ends_at),status=task.status,order_status='已确认' if order.status=='Authorized' and order.signature_verified else '待确认'))
    return result

@frappe.whitelist(methods=['POST'])
def get_list(mode='current',values=None,page=1):
    pc.access()
    if mode not in MODES:frappe.throw('患者视图无效。')
    v=filters(values);page=pc._page(page)
    view='history' if mode=='history' else 'discharge_pending' if mode=='discharge_pending' else v.get('status') or 'current'
    care='Outpatient' if mode=='outpatient' else 'Bedside' if mode=='bedside' else v.get('care_setting','')
    if mode in ('outpatient','history'):source={'patients':outpatient_patients(v) if mode=='outpatient' else history_patients(v)}
    else:source=pc._queue(search=v.get('search',''),view=view,company=v.get('company',''),department=v.get('department',''),
        care_setting=care if view in ('current','discharge_pending') else '',sort_by='name',page_size=pc.MAX_CANDIDATES)
    team_rows=teams_for([r['name'] for r in source['patients']],v.get('team',''));rows=[]
    from rehab.patient_department_api import latest
    for item in source['patients']:
        row=dict(item);visit=visit_row(row,mode);key=visit['key'] if visit else None
        if care and (view in ('paused','ended')):
            # The paused/ended list is patient-wide; never guess a matching visit.
            frappe.throw('暂停或结束视图暂不支持叠加就诊类型，请清空该条件。')
        team=team_rows.get((row['name'],key),{})
        if v.get('team') and v['team'] not in team:continue
        entry=latest(frappe._dict(name=row['name']),visit) if visit and visit.get('department') else None
        at=str(entry.entered_at) if entry else ''
        if v.get('entered_from') and (not at or at[:10]<v['entered_from']):continue
        if v.get('entered_to') and (not at or at[:10]>v['entered_to']):continue
        row.update(encounter=visit,encounter_key=key,row_key=row['name']+'::'+(key or 'unselected'),team_names=list(team.values()),entered_at=at)
        rows.append(row)
    # Missing values remain last. Same-value ties use patient ID, never an
    # incidental database order. Time fields are real source times, not inferred.
    rows.sort(key=lambda r:r['name'])
    key=v['sort_by']
    if key in ('department_entered','admitted_at'):
        stamp=lambda r:r['entered_at'] if key=='department_entered' else (r['encounter'] or {}).get('starts_at','')
        known=[r for r in rows if stamp(r)];missing=[r for r in rows if not stamp(r)]
        known.sort(key=stamp,reverse=True);rows=known+missing
    elif key=='bed':
        def natural(x):return tuple((1,int(s)) if s.isdigit() else (0,s.casefold()) for s in re.split(r'(\d+)',str(x or '')))
        def bed(r):return ((r['encounter'] or {}).get('bed') or {}).get('bed_name','')
        rows.sort(key=lambda r:(not bool(bed(r)),natural((r['encounter'] or {}).get('department')),natural(bed(r))))
    else:rows.sort(key=lambda r:(str(r['patient_name']).casefold(),r['name']))
    page_rows=rows[(page-1)*20:page*20]
    for row in page_rows:
        row['today_tasks']=task_details(row,v.get('date') or nowdate()) if mode in ('outpatient','bedside','discharge_pending') else None
        row['episodes']=[];row['followup_status']=None
        if mode=='history' and row['encounter_key']:
            from rehab.patient_episode_api import list_episodes
            row['episodes']=list_episodes(row['name'],row['encounter_key'])['episodes']
            if pc.allowed('Rehab Followup Plan',{'patient','company','inpatient_record','status'}):
                plans=pc.visible_rows('Rehab Followup Plan',{'patient':row['name'],'inpatient_record':row['encounter']['name']},fields=['status'])
                row['followup_status']=[p.status for p in plans]
    # Counts share exactly the current authorized search scope, not global totals.
    metrics=dict(total=len({r['name'] for r in rows}),inpatient=len({r['name'] for r in rows if r['encounter'] and r['encounter']['kind']=='Inpatient Record'}),outpatient=len({r['name'] for r in rows if r['encounter'] and r['encounter']['kind']=='Patient Encounter'}))
    return dict(rows=page_rows,metrics=metrics,total=len(rows),page=page,page_size=20,has_more=page*20<len(rows),
        mode=mode,filters=v,date=nowdate(),as_of=str(now_datetime()),timezone=get_system_timezone(),count_basis='当前筛选及岗位授权范围；按患者去重，未核实就诊不计入住院或门诊分类。')

@frappe.whitelist(methods=['POST'])
def get_views():
    pc.access();from frappe.defaults import get_user_default
    raw=get_user_default(PREFERENCE,user=frappe.session.user)
    try:data=json.loads(raw or '{}')
    except (ValueError,TypeError):data={}
    return data if isinstance(data,dict) else {}

@frappe.whitelist(methods=['POST'])
def save_view(name,values,mode='current'):
    pc.access();name=pc._text(name,'视图名称',60)
    if not name or mode not in MODES:frappe.throw('请填写有效视图名称及类型。')
    value=filters(values);views=get_views()
    if name not in views and len(views)>=12:frappe.throw('每人最多保存12个患者视图。')
    views[name]=dict(mode=mode,filters=value)
    from frappe.defaults import set_user_default
    set_user_default(PREFERENCE,json.dumps(views,ensure_ascii=False),user=frappe.session.user)
    return views

@frappe.whitelist(methods=['POST'])
def followup_handoff(patient,encounter):
    pc.access();person=pc.patient_doc(patient);_,visit=pc.encounter_context(person,encounter)
    if not visit or visit['kind']!='Inpatient Record':frappe.throw('请选择明确的出院就诊。')
    from rehab import followup_api as followup
    followup.access();source=followup.episode(visit['name'])
    if not followup.can_plan():frappe.throw('当前岗位不能制定随访计划。',frappe.PermissionError)
    plans=[]
    for name in frappe.get_list(followup.PLAN,filters={'inpatient_record':visit['name'],'status':['in',['Draft','Active']]},pluck='name',limit_page_length=101):
        doc=followup.read(followup.PLAN,name)
        plans.append(dict(name=doc.name,title=doc.title,status=doc.status))
    if len(plans)>100:frappe.throw('该出院就诊计划过多，请到随访管理核对。')
    return dict(source=source,plans=plans,contact_notice='联系依据、授权及有效期须在随访计划中核对；进入页面不代表已获准联系。')


@frappe.whitelist(methods=['POST'])
@atomic
def request_access(reason,search='',request_id=None):
    pc.access();reason=pc._text(reason,'申请原因',2000);search=pc._text(search,'检索条件',140)
    if not reason:frappe.throw('请填写申请原因。')
    from rehab.protocol_api import request_key
    from rehab.assessment_rules import digest
    from rehab.access_requests import creating
    key=request_key('patient-access',request_id);sig=digest([frappe.session.user,reason,search])
    previous=frappe.db.get_value('Rehab Access Request',{'request_key':key},['name','request_digest','requested_by'],as_dict=True)
    if previous:
        if previous.requested_by!=frappe.session.user or previous.request_digest!=sig:frappe.throw('请求编号已用于不同申请。')
        return dict(name=previous.name,status='Pending',access_granted=False,reused=True)
    doc=frappe.get_doc(dict(doctype='Rehab Access Request',requested_by=frappe.session.user,reason=reason,search_text=search,status='Pending',requested_at=now_datetime(),request_key=key,request_digest=sig))
    token=creating.set(True)
    try:doc.insert(ignore_permissions=True)
    finally:creating.reset(token)
    return dict(name=doc.name,status='Pending',access_granted=False,reused=False)

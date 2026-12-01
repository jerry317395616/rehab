"""Document v3 patient list. Read sources through existing row/field guards."""
from rehab.function_access import business_whitelist
import json
import re
import frappe
from frappe.utils import getdate, nowdate, now_datetime, get_system_timezone
from rehab import patient_center_api as pc
from rehab.assessment_api import _visible_link
from rehab.screening_api import atomic
from rehab import patient_list_columns as columns

PREFERENCE='rehab_patient_list_v3_views'
ACTIVE_PREFERENCE='rehab_patient_list_v3_columns'
MODES={'current','outpatient','bedside','history','discharge_pending'}
FIELDS={'search','company','department','team','care_setting','status','entered_from','entered_to','discharged_from','discharged_to','sort_by','date','checkin','followup_status','ward','risk'}

def filters(value=None,validate_scope=True):
    value=frappe.parse_json(value) if isinstance(value,str) else value or {}
    if not isinstance(value,dict) or set(value)-FIELDS:frappe.throw('患者筛选条件无效。')
    result={k:pc._text(v,k,140) for k,v in value.items()}
    result.setdefault('sort_by','name')
    if result['sort_by'] not in ('name','bed','admitted_at','department_entered','appointment_time'):frappe.throw('患者排序方式无效。')
    if result.get('care_setting','') not in ('','Inpatient','Outpatient','Bedside'):frappe.throw('就诊类型无效。')
    if result.get('status','') not in ('','current','paused','ended'):frappe.throw('疗程状态无效。')
    if result.get('risk','') not in ('','recorded','unrecorded'):frappe.throw('风险记录筛选无效。')
    if result.get('date'):result['date']=str(getdate(result['date']))
    if result.get('checkin','') not in ('','Checked In','Not Checked In'):frappe.throw('签到筛选无效。')
    if result.get('followup_status','') not in ('','Draft','Active','Closed','Terminated','None'):frappe.throw('随访筛选无效。')
    for start,end in (('entered_from','entered_to'),('discharged_from','discharged_to')):
        for key in (start,end):
            if result.get(key):result[key]=str(getdate(result[key]))
        if result.get(start) and result.get(end) and result[start]>result[end]:frappe.throw('起始日期不得晚于结束日期。')
    for key,dt in (('company','Company'),('department','Medical Department'),('team','Rehab Therapy Team')):
        if validate_scope and result.get(key) and not _visible_link(dt,result[key]):frappe.throw('筛选对象不存在或未获授权。',frappe.PermissionError)
    return result

def teams_for(patients,team=''):
    required={'patient','company','therapy_team','rehab_order','status','assigned_to'}
    if not pc.allowed('Rehab Treatment Task',required) or not pc.allowed('Rehab Therapy Team',{'team_name'}):
        if team:frappe.throw('当前账号不能按责任治疗组筛选。',frappe.PermissionError)
        return []
    if not patients:return []
    optional={'native_appointment'} if pc.allowed('Rehab Treatment Task',{'native_appointment'}) else set()
    rows=pc.visible_rows('Rehab Treatment Task',{'patient':['in',sorted(set(patients))],'status':['!=','Cancelled'],**({'therapy_team':team} if team else {})},fields=sorted(required|optional))
    result=[]
    for task in rows:
        if not task.therapy_team or not _visible_link('Rehab Therapy Team',task.therapy_team):continue
        if not pc.allowed('Rehab Therapy Team',{'team_name'}):continue
        if not pc.allowed('Rehab Order',{'patient','company','inpatient_record','patient_encounter','care_setting'}):continue
        order=pc.readable_document('Rehab Order',task.rehab_order)
        if not order or order.patient!=task.patient or order.company!=task.company:continue
        from rehab.treatment_hold_rules import order_encounter
        key=order_encounter(order)
        label=frappe.get_doc('Rehab Therapy Team',task.therapy_team).get('team_name')
        result.append(dict(patient=task.patient,key=key,order=order.name,task=task.name,
            therapist=task.assigned_to,team=task.therapy_team,label=label or task.therapy_team,appointment=task.get('native_appointment')))
    return result

def row_teams(row,key,sources):
    result={}
    for source in sources:
        if source['patient']!=row['name'] or source['key']!=key:continue
        if row.get('outpatient_source') and not key and source.get('appointment')!=row['outpatient_source']['appointment']:continue
        if row.get('list_status')=='ended' and source['order'] not in row.get('_episode_orders',[]):continue
        if row.get('list_status')=='paused' and not any(
            (not scope['order'] or scope['order']==source['order']) and
            (not scope['task'] or scope['task']==source['task']) and
            (not scope['therapist'] or scope['therapist']==source['therapist'])
            for scope in row.get('_pause_scopes',[])):continue
        result[source['team']]=source['label']
    return result

def visit_row(row,mode):
    person=pc.patient_doc(row['name'])
    key=(row.get('history_encounter') or {}).get('key') or row.get('care_encounter')
    if row.get('outpatient_source') and key and not pc.allowed('Patient Encounter',{'patient','company','medical_department','encounter_date','practitioner'}):
        row['encounter_reference']=dict(key=key,name=key[3:],kind='Patient Encounter',source_access=False)
        return None
    options,selected=pc.encounter_context(person,key or 'all')
    row['encounter_reference']={**{k:selected.get(k) for k in ('key','name','kind')},'source_access':selected.get('source_access',True)} if selected else None
    return selected if selected and selected.get('source_access',True) else None

def outpatient_patients(v):
    from rehab.patient_list_outpatient import patients
    return patients(v)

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
        if search and search not in visit.name.casefold() and not any(search in str(person.get(k) or '').casefold() for k in ('name','patient_name','rehab_name_search')):continue
        result.append(dict(name=person.name,patient_name=person.get('patient_name'),age=pc.age(person.get('dob')),sex=person.get('sex'),tasks={},history_encounter={'key':'ip:'+visit.name},encounter_unverified=False))
    return result

def task_details(row,day):
    fields={'patient','company','rehab_order','therapy_type','starts_at','ends_at','status'}
    appointment_only=bool(row.get('outpatient_source') and not row.get('encounter_key'))
    if not (row.get('encounter_key') or appointment_only) or not pc.allowed('Rehab Treatment Task',fields):return None
    if appointment_only and not pc.allowed('Rehab Treatment Task',{'native_appointment'}):return None
    query={'patient':row['name'],'status':['!=','Cancelled'],'starts_at':['between',[day+' 00:00:00',day+' 23:59:59']]}
    if appointment_only:
        from rehab.patient_schedule_context import task_filters
        source=row['outpatient_source'];query.update(company=source['company'],**task_filters(dict(
            patient=row['name'],company=source['company'],encounter_key='',appointment=source['appointment'])))
    result=[]
    from rehab.treatment_hold_rules import order_encounter
    for task in pc.visible_rows('Rehab Treatment Task',query,fields=sorted(fields),order='starts_at,name'):
        required={'patient','company','care_setting','inpatient_record','patient_encounter','status','signature_verified'}
        if not pc.allowed('Rehab Order',required):continue
        order=pc.readable_document('Rehab Order',task.rehab_order)
        if not order or order.patient!=row['name'] or order.company!=task.company or (not appointment_only and order_encounter(order)!=row['encounter_key']):continue
        if appointment_only and (order.care_setting!='Outpatient' or order.inpatient_record):continue
        result.append(dict(name=task.name,therapy_type=task.therapy_type,starts_at=str(task.starts_at),ends_at=str(task.ends_at),status=task.status,order_status='已确认' if order.status=='Authorized' and order.signature_verified else '待确认'))
    return result

@business_whitelist(methods=['POST'])
def get_list(mode='current',values=None,page=1):
    pc.access()
    if mode not in MODES:frappe.throw('患者视图无效。')
    v=filters(values);page=pc._page(page);schema=column_schema(mode)
    v['sort_by']=sort_value(v['sort_by'],schema)
    view='history' if mode=='history' else 'discharge_pending' if mode=='discharge_pending' else v.get('status') or 'current'
    care='Outpatient' if mode=='outpatient' else 'Bedside' if mode=='bedside' else v.get('care_setting','')
    if mode=='bedside' and v.get('care_setting') not in ('',None,'Bedside'):frappe.throw('床旁视图请使用床旁就诊类型。')
    if mode in ('outpatient','history'):source={'patients':outpatient_patients(v) if mode=='outpatient' else history_patients(v)}
    elif view in ('paused','ended'):
        from rehab.patient_list_sources import status_rows
        source={'patients':status_rows({**v,'care_setting':care},view)}
    else:source=pc._queue(search=v.get('search',''),view=view,company=v.get('company',''),department=v.get('department',''),
        care_setting=care if view in ('current','discharge_pending') else '',sort_by='name',page_size=pc.MAX_CANDIDATES)
    team_rows=teams_for([r['name'] for r in source['patients']],v.get('team',''));rows=[]
    from rehab.patient_department_api import latest
    for item in source['patients']:
        row=dict(item);visit=visit_row(row,mode);key=(visit or row.get('encounter_reference') or {}).get('key')
        team=row_teams(row,key,team_rows)
        if v.get('team') and v['team'] not in team:continue
        entry=latest(frappe._dict(name=row['name']),visit) if visit and visit.get('department') else None
        at=str(entry.entered_at) if entry else ''
        if v.get('entered_from') and (not at or at[:10]<v['entered_from']):continue
        if v.get('entered_to') and (not at or at[:10]>v['entered_to']):continue
        row.update(encounter=visit,encounter_key=key,row_key=row['name']+'::'+(key or (row.get('outpatient_source') or {}).get('source_key') or 'unselected')+('::'+row['episode_name'] if row.get('episode_name') else ''),team_names=list(team.values()),entered_at=at)
        if v.get('ward') and v['ward'].casefold() not in str((visit or {}).get('bed') or {}).casefold():continue
        if v.get('risk'):
            from rehab.patient_list_clinical import summary
            clinical=summary(row['name'],visit)
            if clinical['risk_key']=='unavailable':frappe.throw('当前岗位不能完整读取风险核对来源，不能按缺失记录筛选。',frappe.PermissionError)
            if clinical['risk_key']!=v['risk']:continue
        row.pop('_episode_orders',None);row.pop('_pause_scopes',None)
        rows.append(row)
    if mode=='history':
        from rehab.patient_list_sources import followup_statuses
        statuses=followup_statuses(rows)
        if v.get('followup_status') and statuses is None:frappe.throw('当前账号不能按随访状态筛选。',frappe.PermissionError)
        for row in rows:
            visit=row.get('encounter');row['followup_status']=statuses.get((row['name'],visit['company'],visit['name']),[]) if statuses is not None and visit else None
        if v.get('followup_status'):
            wanted=v['followup_status'];rows=[r for r in rows if (not r['followup_status'] if wanted=='None' else wanted in (r['followup_status'] or []))]
    # Missing values remain last. Same-value ties use patient ID, never an
    # incidental database order. Time fields are real source times, not inferred.
    rows.sort(key=lambda r:(r['name'],r['row_key']))
    key=v['sort_by']
    if key=='appointment_time':
        rows.sort(key=lambda r:(not bool((r.get('appointment_slot') or {}).get('starts_at')),(r.get('appointment_slot') or {}).get('starts_at') or ''))
    elif key in ('department_entered','admitted_at'):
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
        from rehab.patient_list_sources import work_indicators
        row.update(work_indicators(row))
        row['today_tasks']=task_details(row,v.get('date') or nowdate()) if mode in ('outpatient','bedside','discharge_pending') else None
        row['episodes']=[]
        if mode!='history':row['followup_status']=None
        if mode=='history' and row['encounter_key']:
            from rehab.patient_episode_api import list_episodes
            row['episodes']=list_episodes(row['name'],row['encounter_key'])['episodes']
    # Counts share exactly the current authorized search scope, not global totals.
    metrics=dict(total=len({r['name'] for r in rows}),inpatient=len({r['name'] for r in rows if r['encounter'] and r['encounter']['kind']=='Inpatient Record'}),outpatient=len({r['name'] for r in rows if r['encounter'] and r['encounter']['kind']=='Patient Encounter'}))
    return dict(rows=page_rows,metrics=metrics,total=len(rows),page=page,page_size=20,has_more=page*20<len(rows),
        mode=mode,filters=v,date=v.get('date') or nowdate(),as_of=str(now_datetime()),timezone=get_system_timezone(),outpatient_summary=dict(patients=len({r['name'] for r in rows}),encounters=len({r['encounter_key'] for r in rows if r['encounter_key']}),appointments=len({r['outpatient_source']['appointment'] for r in rows if r.get('outpatient_source') and r['outpatient_source']['appointment']})) if mode=='outpatient' else None,column_schema=schema,count_basis='当前筛选及岗位授权范围；按患者去重，未核实就诊不计入住院或门诊分类。')

@business_whitelist(methods=['POST'])
def get_views():
    pc.access()
    result={};schemas={}
    for name,value in _load_default(PREFERENCE).items():
        if not isinstance(name,str) or not name or len(name)>60 or not isinstance(value,dict):continue
        mode=value.get('mode')
        if mode not in MODES:continue
        try:
            saved_filters=filters(value.get('filters'),validate_scope=False)
            if mode not in schemas:schemas[mode]=column_schema(mode)
            schema=schemas[mode]
            saved_columns=columns.normalize(value.get('columns'),schema,strict=False)
            saved_filters['sort_by']=sort_value(saved_filters['sort_by'],schema,strict=False)
        except (ValueError,TypeError,frappe.ValidationError):continue
        result[name]=dict(mode=mode,filters=saved_filters,columns=saved_columns)
    return result

@business_whitelist(methods=['POST'])
@atomic
def save_view(name,values,mode='current',column_ids=None):
    pc.access();name=pc._text(name,'视图名称',60)
    if not name or mode not in MODES:frappe.throw('请填写有效视图名称及类型。')
    from rehab.protocol_api import actor_lock
    actor_lock()
    value=filters(values);value['sort_by']=sort_value(value['sort_by'],column_schema(mode));views=get_views()
    if name not in views and len(views)>=12:frappe.throw('每人最多保存12个患者视图。')
    selected=_column_value(column_ids,mode)
    views[name]=dict(mode=mode,filters=value,columns=selected)
    _save_default(PREFERENCE,views)
    active=_load_default(ACTIVE_PREFERENCE);active[mode]=dict(columns=selected,sort_by=value['sort_by'])
    _save_default(ACTIVE_PREFERENCE,active)
    return views


def column_schema(mode):
    if not pc.allowed('Patient',{'patient_name'}):frappe.throw('未获授权读取患者姓名。',frappe.PermissionError)
    ip=pc.allowed('Inpatient Record',pc.IP_FIELDS)
    pe=pc.allowed('Patient Encounter',{'patient','company','medical_department','encounter_date','practitioner'})
    team=pc.allowed('Rehab Therapy Team',{'team_name'}) and pc.allowed('Rehab Treatment Task',{'patient','company','therapy_team','rehab_order','status','assigned_to'})
    task=pc.allowed('Rehab Treatment Task',{'patient','company','rehab_order','therapy_type','starts_at','ends_at','status'})
    appointment=pc.allowed('Patient Appointment',{'patient','company','appointment_date','status'})
    decisions={'sex':pc.fields_allowed('Patient',{'sex'}),'age':pc.fields_allowed('Patient',{'dob'}),
        'department':ip or pe,'bed':ip and pc.allowed('Healthcare Service Unit',{'healthcare_service_unit_name'}),
        'admitted_at':ip,'entered_at':ip or pe,'team':team,
        'discharged_at':ip,'episodes':ip or pe,
        'followup_status':pc.allowed('Rehab Followup Plan',{'patient','company','inpatient_record','status'}),
        'slots':task or pc.allowed('Patient Appointment',{'patient','company','appointment_date','status','appointment_time','duration','appointment_based_on_check_in'}),'project':pc.allowed('Rehab Treatment Task',{'therapy_type'}) or pc.allowed('Patient Appointment',{'appointment_type'}),
        'checkin':appointment,'tasks':task,
        'last_assessment':pc.allowed('Rehab Assessment Task',{'patient',*pc.SPECS['assessments'][3],'inpatient_record','patient_encounter'}),
        'pending_tasks':pc.allowed('Rehab Treatment Task',{'patient',*pc.SPECS['treatments'][3]}),
        'order_status':pc.allowed('Rehab Order',{'status','signature_verified'}) and task,
        'setting':ip or pe or pc.allowed('Rehab Order',{'care_setting'}),'course_status':True}
    try:return columns.schema(mode,lambda key:bool(decisions.get(key)))
    except ValueError as error:frappe.throw(str(error))


def _column_value(value,mode,strict=True):
    if isinstance(value,str):value=frappe.parse_json(value)
    try:return columns.normalize(value,column_schema(mode),strict=strict)
    except ValueError as error:frappe.throw(str(error))


def sort_options(schema):
    keys={x['key'] for x in schema}
    result=[dict(value='appointment_time',label='预约时段 从早到晚')] if 'slots' in keys else []
    for key,column,label in (('department_entered','entered_at','实际入科时间 从近到远'),
            ('bed','bed','科室 → 床号'),('admitted_at','admitted_at','实际入院时间 从近到远'),
            ('name','patient','患者姓名')):
        if column in keys:result.append(dict(value=key,label=label))
    return result


def sort_value(value,schema,strict=True):
    allowed=sort_options(schema)
    if value in {x['value'] for x in allowed}:return value
    if strict:frappe.throw('当前岗位没有该排序字段的读取权限。',frappe.PermissionError)
    return allowed[0]['value']


def _load_default(key):
    from frappe.defaults import get_user_default
    raw=get_user_default(key,user=frappe.session.user)
    try:value=json.loads(raw or '{}')
    except (ValueError,TypeError):value={}
    return value if isinstance(value,dict) else {}


def _save_default(key,value):
    from frappe.defaults import set_user_default
    raw=json.dumps(value,ensure_ascii=False,separators=(',',':'))
    if len(raw.encode('utf-8'))>64000:frappe.throw('个人视图内容过多，请精简筛选条件。')
    set_user_default(key,raw,user=frappe.session.user)


@business_whitelist(methods=['POST'])
def get_preferences(mode='current'):
    pc.access()
    if mode not in MODES:frappe.throw('患者视图无效。')
    schema=column_schema(mode);saved=_load_default(ACTIVE_PREFERENCE).get(mode,{})
    if not isinstance(saved,dict):saved={}
    try:selected=columns.normalize(saved.get('columns'),schema,strict=False)
    except ValueError:selected=columns.normalize(None,schema)
    sort_by=sort_value(saved.get('sort_by'),schema,strict=False)
    return dict(mode=mode,schema=schema,columns=selected,sort_by=sort_by,sort_options=sort_options(schema),views=get_views())


@business_whitelist(methods=['POST'])
@atomic
def delete_view(name):
    pc.access();name=pc._text(name,'视图名称',60)
    from rehab.protocol_api import actor_lock
    actor_lock();saved=_load_default(PREFERENCE);saved.pop(name,None);_save_default(PREFERENCE,saved)
    return get_views()


@business_whitelist(methods=['POST'])
@atomic
def reset_columns(mode='current',sort_by=None):
    pc.access()
    if mode not in MODES:frappe.throw('患者视图无效。')
    from rehab.protocol_api import actor_lock
    actor_lock();active=_load_default(ACTIVE_PREFERENCE);old=active.get(mode,{})
    previous_sort=old.get('sort_by','department_entered') if isinstance(old,dict) else 'department_entered'
    selected_sort=sort_value(filters({'sort_by':sort_by or previous_sort})['sort_by'],column_schema(mode),strict=False)
    active[mode]=dict(columns=_column_value(None,mode),sort_by=selected_sort)
    _save_default(ACTIVE_PREFERENCE,active)
    return get_preferences(mode)


@business_whitelist(methods=['POST'])
@atomic
def activate_view(name):
    pc.access();name=pc._text(name,'视图名称',60)
    from rehab.protocol_api import actor_lock
    actor_lock();saved=get_views().get(name)
    if not saved:frappe.throw('个人视图不存在，请重新选择。')
    value=filters(saved['filters'])
    active=_load_default(ACTIVE_PREFERENCE)
    active[saved['mode']]=dict(columns=saved['columns'],sort_by=value['sort_by'])
    _save_default(ACTIVE_PREFERENCE,active)
    return dict(**saved,name=name)

@business_whitelist(methods=['POST'])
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


@business_whitelist(methods=['POST'])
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


@business_whitelist(methods=['POST'])
def get_schedule_context(patient,encounter_key='',appointment='',date=None):
    pc.access()
    from rehab.schedule_workbench_api import access
    access()
    from rehab.patient_schedule_context import resolve,task_filters
    result=resolve(patient,encounter_key,appointment,date)
    if not result:frappe.throw('请选择明确的就诊或预约。')
    task_filters(result)
    return result

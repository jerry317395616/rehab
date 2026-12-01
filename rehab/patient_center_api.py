"""Read-only patient workbench, preserving each source's row and field permissions."""
from rehab.function_access import business_whitelist, business_functions
from datetime import date
import re
import frappe
from frappe.utils import getdate, get_datetime, now_datetime, nowdate, get_system_timezone
from rehab.permissions import has_app_permission, ROLES, is_manager
from rehab.protocol_permissions import fields_allowed
from rehab.inpatient_context import readable_document, current_admission
from rehab.clinical_api import _text, _page
from rehab.assessment_api import _visible_link

PAGE_SIZE = 20
MAX_CANDIDATES = 3000
# Sources without an encounter link remain explicitly patient-wide. Never infer
# a clinical episode from overlapping dates or silently bind historical records.
SPECS = {
 'orders': ('Rehab Order', '康复医嘱', 'inpatient_record', ['therapy_type','status','clinical_department','care_setting','start_date','end_date','sessions_planned','requested_by','clinical_reviewer','signature_verified','inpatient_record','docstatus']),
 'plans': ('Therapy Plan', '治疗计划', 'rehab_order', ['status','start_date','total_sessions','total_sessions_completed','practitioner_name','rehab_order']),
 'assessments': ('Rehab Assessment Task', '康复评估', None, ['assessment_template','template_name_snapshot','stage','status','due_date','assigned_to','assigned_by','assigned_role','total_score','submitted_at','docstatus']),
 'native_assessments': ('Patient Assessment', '其他评估记录', None, ['assessment_template','assessment_datetime','total_score_obtained','total_score','docstatus']),
 'treatments': ('Rehab Treatment Task', '治疗任务', 'rehab_order', ['therapy_type','status','starts_at','ends_at','assigned_to','room','equipment','rehab_order']),
 'sessions': ('Therapy Session', '治疗执行记录', 'rehab_order', ['therapy_type','start_date','start_time','practitioner','docstatus','rehab_order']),
 'nursing': ('Rehab Nursing Task', '康复护理任务', 'rehab_order', ['treatment_task','therapy_type','status','assigned_to','assigned_by','due_at','completed_at','rehab_order']),
 'native_nursing': ('Nursing Task', '其他护理记录', None, ['title','status','date','user']),
 'clinical_records': ('Rehab Clinical Record', '中医与护理执行记录', None, ['treatment_task','kind','therapy_type','status','recorded_by','actual_end']),
 'courses': ('Rehab Care Course', '疗程与节点评估', 'rehab_order', ['rehab_order','therapy_type','status','session_count','baseline_completed_count','activated_at','closed_at']),
 'followups': ('Rehab Followup Plan', '康复随访', 'inpatient_record', ['title','status','followup_type','starts_on','revision','closed_at','assigned_to','inpatient_record']),
 'notes': ('Clinical Note', '临床文书', None, ['posting_date','clinical_note_type','practitioner']),
}
IP_FIELDS = {'patient','company','medical_department','status','admitted_datetime','discharge_datetime','primary_practitioner'}


def access():
    if not has_app_permission() or not (is_manager() or ROLES.intersection(business_functions())):
        frappe.throw('您没有患者中心的访问权限。', frappe.PermissionError)


def allowed(dt, fields):
    return bool(frappe.db.table_exists(dt) and frappe.has_permission(dt,'read') and fields_allowed(dt,set(fields)))


def patient_doc(name):
    name=_text(name,'患者',140)
    if not allowed('Patient',{'patient_name'}):frappe.throw('未获授权读取患者姓名。',frappe.PermissionError)
    doc=readable_document('Patient',name) if name else None
    if not doc:frappe.throw('患者不存在或您没有访问权限。',frappe.PermissionError)
    return doc


def age(dob):
    if not dob:return None
    birth=getdate(dob);day=getdate(nowdate())
    return day.year-birth.year-((day.month,day.day)<(birth.month,birth.day)) if birth<=day else None


def literal(value):return '%'+value.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'


def visible_rows(dt, filters=None, or_filters=None, fields=None, order='modified desc, name desc'):
    """Apply both list and document permission to a bounded candidate set.

    get_list applies query permissions but cannot enforce every has_permission hook.
    Never calculate a patient list or count from unchecked candidate records.
    """
    rows=frappe.get_list(dt,filters=filters or {},or_filters=or_filters,
        fields=['name',*(fields or [])],order_by=order,limit_page_length=MAX_CANDIDATES+1)
    if len(rows)>MAX_CANDIDATES:
        frappe.throw('候选记录超过安全核验上限，请缩小筛选范围后重试。')
    result=[]
    for row in rows:
        doc=frappe.get_doc(dt,row.name)
        if not doc.has_permission('read'):continue
        patient=doc.get('patient') if doc.meta.has_field('patient') else None
        company=doc.get('company') if doc.meta.has_field('company') else None
        if patient and not _visible_link('Patient',patient):continue
        if company and not _visible_link('Company',company):continue
        result.append(row)
    return result


def source_patients(dt, filters=None, or_filters=None):
    required={'patient',*(filters or {}),*(or_filters or {})}
    if not allowed(dt,required):return set()
    return {r.patient for r in visible_rows(dt,filters,or_filters,['patient']) if r.patient}


def discharged_admissions(company='',department='',date_from='',date_to=''):
    """Only actual, readable discharges; never infer a stay from patient status."""
    required=IP_FIELDS|{'docstatus'}
    if not allowed('Inpatient Record',required):
        frappe.throw('历史患者查询需要住院记录及入出院时间的读取权限。',frappe.PermissionError)
    first=getdate(date_from) if date_from else None;last=getdate(date_to) if date_to else None
    if first and last and (first>last or (last-first).days>3660):frappe.throw('出院日期范围无效或超过 3660 天。')
    filters={'status':'Discharged','docstatus':['!=',2]}
    if company:filters['company']=company
    if department:filters['medical_department']=department
    if first and last:filters['discharge_datetime']=['between',[str(first)+' 00:00:00',str(last)+' 23:59:59.999999']]
    elif first:filters['discharge_datetime']=['>=',str(first)+' 00:00:00']
    elif last:filters['discharge_datetime']=['<=',str(last)+' 23:59:59.999999']
    rows=visible_rows('Inpatient Record',filters,fields=sorted(IP_FIELDS|{'docstatus'}),order='discharge_datetime desc, name desc')
    latest={};now=now_datetime()
    for row in rows:
        if not row.admitted_datetime or not row.discharge_datetime:continue
        admitted=get_datetime(row.admitted_datetime);discharged=get_datetime(row.discharge_datetime)
        if discharged<admitted or discharged>now:continue
        if row.medical_department and not _visible_link('Medical Department',row.medical_department):continue
        latest.setdefault(row.patient,dict(key='ip:'+row.name,discharged_at=str(discharged)))
    return latest


def queue_scope(view, company, department, ended_from='', ended_to='', ended_reason='', ended_therapist=''):
    me=frappe.session.user;day=nowdate();common={k:v for k,v in (('company',company),('department',department)) if v}
    order_common={('clinical_department' if k=='department' else k):v for k,v in common.items()}
    if view in ('current','mine','today','assessment','discharge_pending'):
        from rehab.discharge_queue import membership
        return membership(view,company,department)
    if view in ('paused','ended'):
        from rehab import patient_episode_api as episodes
        from rehab import treatment_hold_api as holds
        dt = 'Rehab Treatment Hold' if view=='paused' else 'Rehab Patient Episode'
        filters={'status':'Active' if view=='paused' else 'Closed'}
        if company:filters['company']=company
        names=frappe.get_all(dt,filters=filters,pluck='name',limit_page_length=MAX_CANDIDATES+1)
        if len(names)>MAX_CANDIDATES:frappe.throw('记录过多，请缩小机构范围后查询。')
        patients=set()
        for name in names:
            messages=list(getattr(frappe.local,'message_log',[]) or [])
            try:
                if view=='ended':
                    doc,person,selected=episodes.read_episode(name)
                    day=getdate(doc.closed_at)
                    if ended_from and day<getdate(ended_from):continue
                    if ended_to and day>getdate(ended_to):continue
                    if ended_reason and ended_reason.casefold() not in (doc.close_reason or '').casefold():continue
                    if ended_therapist:
                        links=frappe.get_all('Rehab Patient Episode Link',filters={'episode':doc.name,'section':'orders','status':'Active'},pluck='name',limit_page_length=1001)
                        if len(links)>1000:frappe.throw('关联记录过多，请联系管理员核对。')
                        orders=[]
                        for linkname in links:
                            link,_,current=episodes.read_link(linkname,doc,allow_stale=True)
                            if current:orders.append(link.source_name)
                        if not orders or not allowed('Rehab Treatment Task',{'rehab_order','assigned_to','status'}):continue
                        # Completed tasks freeze the assigned account and their
                        # submitted session must match that practitioner.
                        assigned=visible_rows('Rehab Treatment Task',{'rehab_order':['in',orders],'assigned_to':ended_therapist,'status':'Completed'},fields=['rehab_order','assigned_to'])
                        if not assigned:continue
                else:
                    doc=frappe.get_doc(dt,name)
                    person,selected=holds._visit(doc.patient,doc.encounter_key)
                    if doc.company!=selected['company'] or not holds._can_show(doc):continue
                if department and selected.get('department')!=department:continue
                patients.add(person.name)
            except (frappe.PermissionError,frappe.ValidationError,frappe.DoesNotExistError):
                continue
            finally:frappe.local.message_log=messages
        return patients
    if view=='mine':
        sources=[('Rehab Order',order_common,{'requested_by':me,'clinical_reviewer':me,'assigned_therapist':me}),
            ('Rehab Assessment Task',common,{'assigned_to':me,'assigned_by':me}),
            ('Rehab Treatment Task',common,{'assigned_to':me,'scheduled_by':me}),
            ('Rehab Nursing Task',common,{'assigned_to':me,'assigned_by':me}),
            ('Rehab Followup Plan',common,{'assigned_to':me,'created_by':me})]
    elif view=='today':sources=[('Rehab Treatment Task',{**common,'starts_at':['between',[day+' 00:00:00',day+' 23:59:59']],'status':['!=','Cancelled']},None)]
    elif view=='assessment':sources=[('Rehab Assessment Task',{**common,'status':['in',['Assigned','In Progress']],'docstatus':0},None)]
    elif view=='inpatient':sources=[('Inpatient Record',{**{('medical_department' if k=='department' else k):v for k,v in common.items()},'status':['in',['Admitted','Discharge Scheduled']],'docstatus':['!=',2]},None)]
    elif view=='followup':sources=[('Rehab Followup Plan',{**common,'status':'Active'},None)]
    elif company or department:sources=[('Rehab Order',order_common,None),('Rehab Assessment Task',common,None),('Inpatient Record',{('medical_department' if k=='department' else k):v for k,v in common.items()},None)]
    else:return None
    patients=set()
    for dt,filters,ors in sources:patients.update(source_patients(dt,filters,ors))
    return patients


def grouped_counts(dt, patients, filters):
    if not allowed(dt,{'patient',*filters}):return None
    result={}
    for row in visible_rows(dt,{**filters,'patient':['in',patients]},fields=['patient']):
        result[row.patient]=result.get(row.patient,0)+1
    return result


@business_whitelist()
def get_queue(search='',view='all',company='',department='',page=1,ended_from='',ended_to='',ended_reason='',ended_therapist='',discharged_from='',discharged_to='',care_setting='',sort_by='name',therapist='',therapy_type=''):
    return _queue(**locals())


def _queue(search='',view='all',company='',department='',page=1,ended_from='',ended_to='',ended_reason='',ended_therapist='',discharged_from='',discharged_to='',care_setting='',sort_by='name',therapist='',therapy_type='',page_size=PAGE_SIZE):
    access();page=_page(page);search=_text(search,'检索词');company=_text(company,'机构',140);department=_text(department,'科室',140)
    therapist=_text(therapist,'在治治疗师',140);therapy_type=_text(therapy_type,'治疗项目',140)
    sort_by=sort_by or 'name'
    ended_reason=_text(ended_reason,'结束原因',140);ended_therapist=_text(ended_therapist,'治疗师',140)
    if ended_from and ended_to and getdate(ended_from)>getdate(ended_to):frappe.throw('结束日期起点不能晚于终点。')
    if view not in ('all','current','mine','today','discharge_pending','history','assessment','inpatient','followup','paused','ended'):frappe.throw('患者队列无效。')
    if care_setting not in ('','Inpatient','Outpatient','Bedside'):frappe.throw('就诊类型无效。')
    if sort_by not in ('name','bed','admitted_at','department_entered'):frappe.throw('患者排序方式无效。')
    if (care_setting or therapist or therapy_type) and view not in ('current','mine','today','assessment','discharge_pending'):frappe.throw('当前队列不支持按在治类型、治疗师或治疗项目筛选。')
    if not allowed('Patient',{'patient_name'}):frappe.throw('未获授权读取患者姓名。',frappe.PermissionError)
    fields=['name','patient_name']+[f for f in ('sex','dob','inpatient_record') if fields_allowed('Patient',{f})]
    uncertain=set();care_matches={}
    history={}
    if view=='history':
        history=discharged_admissions(company,department,discharged_from,discharged_to);scope=set(history)
    elif view in ('current','mine','today','assessment','discharge_pending'):
        from rehab.discharge_queue import membership
        scope,uncertain,care_matches=membership(view,company,department,include_details=True,care_setting=care_setting,include_matches=True,therapist=therapist,therapy_type=therapy_type)
    else:
        scope=queue_scope(view,company,department,ended_from,ended_to,ended_reason,ended_therapist)
    visit_search=set()
    if search:
        from rehab.patient_visit_search import patients as search_visits
        visit_search=search_visits(search,company,department,view in ('current','mine','today','assessment'))
    def query(cols,start=0,length=0,order=None):
        q=frappe.get_list('Patient',fields=cols,start=start,limit_page_length=length,order_by=order,run=False)
        if scope is not None:
            p=frappe.qb.DocType('Patient');q=q.where(p.name.isin(list(scope) or ['__no_visible_patient__']))
        if search:
            p=frappe.qb.DocType('Patient');condition=p.name.like(literal(search))|p.patient_name.like(literal(search))
            if visit_search:condition|=p.name.isin(sorted(visit_search))
            if frappe.get_meta('Patient').has_field('rehab_name_search') and fields_allowed('Patient',{'rehab_name_search'}):condition|=p.rehab_name_search.like(literal(search.lower().replace(' ','')))
            q=q.where(condition)
        return q.run(as_dict=True)
    candidates=query(fields,0,MAX_CANDIDATES+1,'patient_name asc, name asc')
    if len(candidates)>MAX_CANDIDATES:frappe.throw('患者候选超过安全核验上限，请缩小筛选范围后重试。')
    visible=[r for r in candidates if frappe.get_doc('Patient',r.name).has_permission('read')]
    if sort_by!='name':
        if not fields_allowed('Patient',{'inpatient_record'}) or not allowed('Inpatient Record',IP_FIELDS):
            frappe.throw('排序需要当前住院资料读取权限。',frappe.PermissionError)
        ids={r.get('inpatient_record') for r in visible if r.get('inpatient_record')}
        admissions={r.name:r for r in visible_rows('Inpatient Record',{'name':['in',list(ids)]},fields=sorted(IP_FIELDS))} if ids else {}
        keys={}
        def natural(value):
            return tuple((1,int(x)) if x.isdigit() else (0,x.casefold()) for x in re.split(r'(\d+)',str(value or '')))
        for r in visible:
            admission=admissions.get(r.get('inpatient_record'))
            valid=bool(admission and admission.patient==r.name and admission.status in ('Admitted','Discharge Scheduled'))
            if sort_by=='department_entered':
                # Never infer a patient's visit when visible work spans multiple or unlinked visits.
                matches=care_matches.get(r.name,[])
                if len(matches)!=1 or matches[0]=='__unverified__':continue
                _,selected=encounter_context(frappe.get_doc('Patient',r.name),matches[0])
                if not selected or not selected.get('source_access',True) or not selected.get('department'):continue
                from rehab.patient_department_api import latest
                entry=latest(frappe._dict(name=r.name),selected)
                if entry and entry.entered_at:keys[r.name]=str(entry.entered_at)
            elif valid and sort_by=='admitted_at':
                if admission.admitted_datetime:keys[r.name]=str(admission.admitted_datetime)
            elif valid:
                bed=current_admission(r.name,admission.company,admission.name)
                if bed['state']=='current' and bed.get('bed_name'):
                    keys[r.name]=(natural(admission.medical_department),natural(bed['bed_name']))
        visible.sort(key=lambda r:(r.name not in keys,keys.get(r.name,'' if sort_by!='bed' else ()),str(r.patient_name or '').casefold(),r.name))
    total=len(visible);rows=visible[(page-1)*page_size:page*page_size]
    names=[r.name for r in rows];day=nowdate()
    if names and view in ('current','mine','today','assessment'):
        from rehab.discharge_queue import current_counts
        counts=current_counts(names)
    elif names:
        counts={key:grouped_counts(dt,names,filters) for key,dt,filters in (
            ('assessment','Rehab Assessment Task',{'status':['in',['Assigned','In Progress']],'docstatus':0}),
            ('review','Rehab Order',{'status':'Pending Review'}),('signature','Rehab Order',{'status':'Awaiting Signature'}),
            ('therapy','Rehab Treatment Task',{'starts_at':['between',[day+' 00:00:00',day+' 23:59:59']],'status':['!=','Cancelled']}),
            ('nursing','Rehab Nursing Task',{'status':['in',['Assigned','Mismatch']]}))}
    else:counts={}
    for row in rows:
        row['age']=age(row.pop('dob',None));row['tasks']={key:(values.get(row.name,0) if values is not None else None) for key,values in counts.items()}
        row['encounter_unverified']=row.name in uncertain
        row['history_encounter']=history.get(row.name)
        matches=care_matches.get(row.name,[])
        available_keys=set()
        if len(matches)==1:
            options,_=encounter_context(frappe.get_doc('Patient',row.name),'all')
            available_keys={item['key'] for item in options}
        row['care_encounter']=matches[0] if len(matches)==1 and matches[0] in available_keys else None
        row['care_needs_selection']=bool(view in ('current','mine','today','assessment','discharge_pending') and not row['care_encounter'])
        row['admission']=None
        if row.get('inpatient_record') and allowed('Inpatient Record',IP_FIELDS):
            records=visible_rows('Inpatient Record',{'name':row.inpatient_record,'patient':row.name},fields=['company','medical_department','status'])
            if records:
                record=records[0];bed=current_admission(row.name,record.company,record.name)
                row['admission']=dict(name=record.name,department=record.medical_department,status=record.status,bed=bed.get('bed_name') if bed['state']=='current' else None)
        row.pop('inpatient_record',None)
    return dict(patients=rows,total=total,page=page,page_size=page_size,has_more=page*page_size<total,date=day)


def encounter_context(person, selection='current'):
    # V10 lists repeatedly inspect the same visit through native source readers.
    # Cache only within their explicit read-only, same-actor snapshot, never a
    # write command or a later request. Callers receive independent dictionaries.
    from copy import deepcopy
    cache=getattr(frappe.local,'document_v10_queue_cache',None)
    active=bool(cache and cache.get('actor')==frappe.session.user)
    key=(person.name,selection)
    values=cache.setdefault('encounters',{}) if active else None
    if values is not None and key in values:return deepcopy(values[key])
    value=_encounter_context(person,selection)
    if values is not None:values[key]=deepcopy(value)
    return value

def _encounter_context(person, selection='current'):
    options=[];current=person.get('inpatient_record') if fields_allowed('Patient',{'inpatient_record'}) else None;selected=None
    if allowed('Inpatient Record',IP_FIELDS):
        for r in visible_rows('Inpatient Record',{'patient':person.name,'docstatus':['!=',2]},fields=sorted(IP_FIELDS-{'patient'}),order='admitted_datetime desc,creation desc'):
            options.append(dict(key='ip:'+r.name,name=r.name,kind='Inpatient Record',company=r.company,department=r.medical_department,status=r.status,
                starts_at=str(r.admitted_datetime or ''),ends_at=str(r.discharge_datetime or ''),primary_practitioner=r.primary_practitioner,label='系统住院记录 · '+r.name))
    pe_fields={'patient','company','medical_department','encounter_date','practitioner'}
    if allowed('Patient Encounter',pe_fields):
        for r in visible_rows('Patient Encounter',{'patient':person.name,'docstatus':['!=',2]},fields=['company','medical_department','encounter_date','practitioner'],order='encounter_date desc,creation desc'):
            options.append(dict(key='pe:'+r.name,name=r.name,kind='Patient Encounter',company=r.company,department=r.medical_department,starts_at=str(r.encounter_date),primary_practitioner=r.practitioner,label='门诊接诊 · '+r.name))
    # Staff assigned to an order may lack permission for the native encounter.
    # Project only the encounter identifier and company already present on
    # their visible order; never project the encounter's clinical contents.
    order_fields={'patient','company','patient_encounter'}
    if allowed('Rehab Order',order_fields):
        known={r['key'] for r in options}
        for r in visible_rows('Rehab Order',{'patient':person.name,'patient_encounter':['is','set']},fields=['company','patient_encounter']):
            if not r.patient_encounter:continue
            key='pe:'+r.patient_encounter
            if key not in known:
                options.append(dict(key=key,name=r.patient_encounter,kind='Patient Encounter',company=r.company,
                    department=None,starts_at='',primary_practitioner=None,source_access=False,label='医嘱关联门诊 · '+r.patient_encounter))
                known.add(key)
    # Assessment assignees receive only identifiers already on a visible task.
    task_fields={'patient','company','inpatient_record','patient_encounter','care_setting'}
    if allowed('Rehab Assessment Task',task_fields):
        known={r['key'] for r in options}
        for r in visible_rows('Rehab Assessment Task',{'patient':person.name},fields=['company','inpatient_record','patient_encounter']):
            for field,prefix,kind,label in (('inpatient_record','ip:','Inpatient Record','评估关联住院'),('patient_encounter','pe:','Patient Encounter','评估关联门诊')):
                name=r.get(field)
                if not name or prefix+name in known:continue
                options.append(dict(key=prefix+name,name=name,kind=kind,company=r.company,department=None,status=None,
                    starts_at='',ends_at='',primary_practitioner=None,source_access=False,label=label+' · '+name))
                known.add(prefix+name)
    if selection=='current':
        selected=next((r for r in options if r['kind']=='Inpatient Record' and r['name']==current and r['status'] in ('Admitted','Discharge Scheduled')),None)
    elif selection!='all':
        selected=next((r for r in options if r['key']==selection),None)
        if not selected:frappe.throw('就诊记录不存在或不在当前患者的授权范围内。',frappe.PermissionError)
    if selected:
        selected=dict(selected)
        if selected['kind']=='Inpatient Record' and selected.get('source_access',True):selected['bed']=current_admission(person.name,selected['company'],selected['name'])
        else:selected['bed']=None
        practitioner=selected.pop('primary_practitioner',None)
        selected['practitioner_name']=None
        if practitioner and allowed('Healthcare Practitioner',{'practitioner_name'}):
            values=visible_rows('Healthcare Practitioner',{'name':practitioner},fields=['practitioner_name'])
            if values:selected['practitioner_name']=values[0].practitioner_name
    return options,selected


def section_scope(person,selected,key):
    dt,title,binding,fields=SPECS[key];required=set(fields)|{'patient'}
    available=allowed(dt,required)
    filters={'patient':person.name};scope='patient'
    if selected and binding and selected['kind']=='Inpatient Record':
        if binding=='inpatient_record':filters[binding]=selected['name'];scope='encounter'
        elif allowed('Rehab Order',{'patient','inpatient_record'}):
            orders=[r.name for r in visible_rows('Rehab Order',{'patient':person.name,'inpatient_record':selected['name']})]
            filters['rehab_order']=['in',orders or ['__no_visible_episode_orders__']];scope='encounter'
        else:available=False
    return dict(doctype=dt,title=title,accessible=available,scope=scope,scope_label='本次住院' if scope=='encounter' else '患者全部记录（未按本次就诊归属）',filters=filters,fields=fields)


def view_section_scope(person,selected,key):
    # Do not change section_scope: archived case notes store its historical scope.
    spec=section_scope(person,selected,key)
    if selected and selected['kind']=='Inpatient Record' and key=='clinical_records':
        if not allowed('Rehab Order',{'patient','inpatient_record'}) or not allowed(spec['doctype'],{'patient','rehab_order'}):
            return {**spec,'accessible':False}
        orders=[r.name for r in visible_rows('Rehab Order',{'patient':person.name,'inpatient_record':selected['name']})]
        return {**spec,'filters':{**spec['filters'],'rehab_order':['in',orders or ['__no_visible_episode_orders__']]},'scope':'encounter','scope_label':'本次住院明确关联的记录（包含床旁）'}
    if selected and key=='assessments':
        if not allowed('Rehab Assessment Task',{'inpatient_record','patient_encounter'}):
            return {**spec,'accessible':False}
        if selected['kind']=='Inpatient Record':
            criteria={'inpatient_record':selected['name'],'patient_encounter':['is','not set']}
            label='本次住院明确关联的评估（包含床旁）'
        else:
            criteria={'patient_encounter':selected['name'],'inpatient_record':['is','not set']}
            label='本次门诊明确关联的评估'
        return {**spec,'filters':{**spec['filters'],**criteria},'scope':'encounter','scope_label':label}
    if selected and selected['kind']=='Patient Encounter' and key in ('orders','plans','treatments','sessions','nursing','courses','clinical_records'):
        if not allowed('Rehab Order',{'patient','company','patient_encounter','inpatient_record'}):
            return {**spec,'accessible':False}
        criteria={'patient':person.name,'company':selected['company'],'patient_encounter':selected['name'],'inpatient_record':['is','not set']}
        if key=='orders':
            filters={**spec['filters'],**criteria}
        else:
            if not allowed(spec['doctype'],{'patient','rehab_order'}):return {**spec,'accessible':False}
            orders=[r.name for r in visible_rows('Rehab Order',criteria,fields=['patient_encounter'])]
            filters={**spec['filters'],'rehab_order':['in',orders or ['__no_visible_episode_orders__']]}
        return {**spec,'filters':filters,'scope':'encounter','scope_label':'本次门诊明确关联的记录'}
    return spec


def episode_scope(person,key,episode):
    spec=section_scope(person,None,key)
    sources=episode['sources']
    if key in ('orders','assessments','followups'):
        filters={**spec['filters'],'name':['in',sources[key] or ['__no_visible_episode_sources__']]}
    elif key in ('plans','treatments','sessions','nursing','courses','clinical_records'):
        if not allowed(spec['doctype'],{'patient','rehab_order'}):return {**spec,'accessible':False,'reason':'permission'}
        filters={**spec['filters'],'rehab_order':['in',sources['orders'] or ['__no_visible_episode_orders__']]}
    else:
        return {**spec,'accessible':False,'scope':'episode','scope_label':'本次康复过程','reason':'unlinked_type'}
    return {**spec,'filters':filters,'scope':'episode','scope_label':'本次康复过程的明确关联','reason':None}


def episode_context(person,selection,episode):
    options,selected=encounter_context(person,selection)
    if not episode:return options,selected,None
    from rehab.patient_episode_api import selected_sources
    value=selected_sources(episode,person.name,selection)
    return options,value['selected'],value


def rows_for(person,selected,key,filters=None,fields=None,limit=20,start=0,order='modified desc, name desc',view=False,episode=None):
    spec=episode_scope(person,key,episode) if episode else (view_section_scope if view else section_scope)(person,selected,key);cols=fields or spec['fields']
    if not spec['accessible'] or not allowed(spec['doctype'],set(cols)|set(filters or {})):return [],False
    values=visible_rows(spec['doctype'],{**spec['filters'],**(filters or {})},fields=['modified',*cols],order=order)
    return values[start:start+limit],True


def count_for(person,selected,key,filters,view=False,episode=None):
    spec=episode_scope(person,key,episode) if episode else (view_section_scope if view else section_scope)(person,selected,key)
    if not spec['accessible'] or not allowed(spec['doctype'],set(filters)):return None
    return len(visible_rows(spec['doctype'],{**spec['filters'],**filters}))


def resource_labels(rows):
    names={r.get(k) for r in rows for k in ('room','equipment') if r.get(k)};labels={}
    if names and allowed('Rehab Resource',{'resource_name'}):
        labels={r.name:r.resource_name for r in visible_rows('Rehab Resource',{'name':['in',list(names)]},fields=['resource_name'])}
    for r in rows:
        for k in ('room','equipment'):
            if k in r:r[k+'_label']=labels.get(r[k])


@business_whitelist(methods=['POST'])
def get_records(patient,section,encounter='current',page=1,episode=None):
    access();person=patient_doc(patient);page=_page(page)
    if section not in SPECS:frappe.throw('业务板块无效。')
    _,selected,episode=episode_context(person,_text(encounter,'就诊',160),episode)
    spec=episode_scope(person,section,episode) if episode else view_section_scope(person,selected,section)
    rows,available=rows_for(person,selected,section,limit=PAGE_SIZE+1,start=(page-1)*PAGE_SIZE,view=True,episode=episode)
    resource_labels(rows)
    if selected:
        from rehab.patient_archive_audit import record
        record(person,selected,'records:'+section)
    return dict(doctype=spec['doctype'],title=spec['title'],accessible=available,scope=spec['scope'],scope_label=spec['scope_label'],reason=spec.get('reason'),rows=rows[:PAGE_SIZE],page=page,has_more=len(rows)>PAGE_SIZE)


@business_whitelist()
def get_profile(patient):
    """Project only individually permitted fields from the native patient record."""
    access();person=patient_doc(patient);meta=frappe.get_meta('Patient')
    groups=(('identity',('patient_name','sex','dob','blood_group','status')),
            ('contact',('mobile','phone','email')),
            ('clinical',('allergies','medical_history','surgical_history','medication')))
    values={}
    for group,fields in groups:
        values[group]={}
        for field in fields:
            if meta.has_field(field) and fields_allowed('Patient',{field}):
                value=person.get(field)
                values[group][field]=str(value) if value is not None else None
    return dict(groups=values,can_edit=bool(person.has_permission('write')))


def timeline_cases(person,selected,episode=None):
    # Case-note event histories have participant and source-version checks of
    # their own. Use those checks instead of exposing event snapshots directly.
    from rehab import case_note_api as cases
    filters={'patient':person.name}
    if episode:filters['name']=['in',episode['sources']['cases'] or ['__no_visible_episode_cases__']]
    elif selected:filters['encounter_key']=selected['key']
    names=frappe.get_all(cases.NOTE,filters=filters,pluck='name',order_by='modified desc,name desc',limit_page_length=501)
    if len(names)>500:frappe.throw('病例记录较多，请选择具体就诊范围后查看时间线。')
    items=[]
    for name in names:
        messages=list(getattr(frappe.local,'message_log',[]) or [])
        try:
            doc,_,_,_=cases.read(name)
            history=cases.get_history(name)
        except frappe.PermissionError:
            frappe.local.message_log=messages
            continue
        for event in history['rows']:
            if len(items)>=MAX_CANDIDATES:frappe.throw('诊疗事件较多，请选择具体就诊范围。')
            items.append(dict(kind='cases',name=doc.name,action=event['action'],at=str(event['event_time']),
                actor=event['actor'],scope='episode' if episode else 'patient' if doc.encounter_key=='all' else 'encounter',
                title='病例沟通' if doc.kind=='Discussion' else '康复小结',
                event_id=doc.name+':'+str(event['revision'])+':'+event['action']+':'+str(event['event_time'])))
    return items


@business_whitelist(methods=['POST'])
def get_timeline(patient,encounter='current',page=1,episode=None):
    """Read actual, authorized transition events; never infer an event from modified."""
    access();person=patient_doc(patient);page=_page(page)
    _,selected,episode=episode_context(person,_text(encounter,'就诊',160),episode)
    definitions=(('orders','Rehab Order Event','rehab_order'),
                 ('treatments','Rehab Treatment Event','treatment_task'),
                 ('nursing','Rehab Nursing Event','nursing_task'),
                 ('followups','Rehab Followup Event','followup_plan'))
    items=[];unavailable=[]
    for key,doctype,link in definitions:
        source,source_ok=rows_for(person,selected,key,limit=MAX_CANDIDATES+1,view=True,episode=episode)
        fields={link,'action','actor','event_time'}
        if not source_ok or not allowed(doctype,fields):
            unavailable.append(SPECS[key][1]);continue
        by_name={row.name:row for row in source}
        if not by_name:continue
        events=visible_rows(doctype,{link:['in',list(by_name)]},fields=sorted(fields),order='event_time desc, name desc')
        for event in events:
            row=by_name[event[link]]
            items.append(dict(kind=key,name=row.name,action=event.action,at=str(event.event_time or ''),
                actor=event.actor,scope='episode' if episode else view_section_scope(person,selected,key)['scope'],
                title=row.get('therapy_type') or row.get('title') or SPECS[key][1],
                treatment_task=row.get('treatment_task'),event_id=event.name))
    assessments,available=rows_for(person,selected,'assessments',{'status':'Completed','docstatus':1},limit=MAX_CANDIDATES+1,view=True,episode=episode)
    if not available:unavailable.append('康复评估')
    else:
        for row in assessments:
            if row.get('submitted_at'):
                items.append(dict(kind='assessments',name=row.name,action='AssessmentSubmitted',at=str(row.submitted_at),
                    actor=row.get('assigned_to'),scope='episode' if episode else view_section_scope(person,selected,'assessments')['scope'],
                    title=row.get('template_name_snapshot') or row.get('assessment_template') or '康复评估',event_id=row.name))
    items.extend(timeline_cases(person,selected,episode))
    if episode:
        from rehab.patient_episode_api import get_history
        history=get_history(episode['episode']['name'])
        for index,event in enumerate(history['rows']):
            items.append(dict(kind='episodes',name=episode['episode']['name'],action=event['action'],at=event['event_time'],
                actor=event['actor'],scope='episode',title='康复诊疗过程',event_id=episode['episode']['name']+':'+str(index)))
    if len(items)>MAX_CANDIDATES:frappe.throw('诊疗事件较多，请选择具体就诊范围。')
    items.sort(key=lambda row:(row['at'],row['kind'],row['event_id']),reverse=True)
    if selected:
        from rehab.patient_archive_audit import record
        record(person,selected,'timeline')
    return dict(rows=items[(page-1)*PAGE_SIZE:page*PAGE_SIZE],page=page,has_more=len(items)>page*PAGE_SIZE,
        unavailable=unavailable,scope='本次康复过程的明确关联' if episode else '所选就诊及标注为患者级的记录' if selected else '患者全部记录')


@business_whitelist(methods=['POST'])
def get_workspace(patient,encounter='current',episode=None):
    access();person=patient_doc(patient);options,selected,episode=episode_context(person,_text(encounter,'就诊',160),episode)
    day=nowdate();date_range=['between',[day+' 00:00:00',day+' 23:59:59']]
    metrics=dict(assessment=count_for(person,selected,'assessments',{'status':['in',['Assigned','In Progress']],'docstatus':0},view=True,episode=episode),
        review=count_for(person,selected,'orders',{'status':'Pending Review'},view=True,episode=episode),
        therapy=count_for(person,selected,'treatments',{'starts_at':date_range,'status':['!=','Cancelled']},view=True,episode=episode),
        therapy_completed=count_for(person,selected,'treatments',{'starts_at':date_range,'status':'Completed'},view=True,episode=episode),
        nursing=count_for(person,selected,'nursing',{'status':['in',['Assigned','Mismatch']]},view=True,episode=episode))
    todo=[];source_truncated=False
    for key,filters,at_field in (
        ('assessments',{'status':['in',['Assigned','In Progress']],'docstatus':0,'due_date':['<=',day]},'due_date'),
        ('orders',{'status':['in',['Pending Review','Awaiting Signature']]},None),
        ('treatments',{'starts_at':date_range,'status':['!=','Cancelled']},'starts_at'),
        ('nursing',{'status':['in',['Assigned','Mismatch','Verified']],'due_at':['<=',day+' 23:59:59']},'due_at')):
        rows,available=rows_for(person,selected,key,filters,limit=101,view=True,episode=episode)
        source_truncated = source_truncated or len(rows)>100
        for row in rows[:100]:
            item=dict(name=row.name,kind=key,at=str(row.get(at_field) or '') if at_field else '',status=row.status,
                title=row.get('therapy_type') or row.get('template_name_snapshot') or row.get('assessment_template') or '康复医嘱',
                assigned_to=row.get('assigned_to') or row.get('clinical_reviewer'),treatment_task=row.get('treatment_task'),scope='episode' if episode else view_section_scope(person,selected,key)['scope'])
            item['action_label']='查看评估' if key=='assessments' else '查看医嘱' if key=='orders' else '查看任务' if key=='treatments' else '查看护理'
            if key=='assessments' and row.assigned_to==frappe.session.user:item['action_label']='填写评估'
            if key=='orders' and row.status=='Pending Review' and row.clinical_reviewer==frappe.session.user and 'Rehab Clinical Reviewer' in business_functions():item['action_label']='审核医嘱'
            if key=='treatments' and row.status in ('Scheduled','Accepted'):
                item['execution_state']='执行条件待核验'
                if allowed('Rehab Order',{'status','signature_verified'}):
                    source=visible_rows('Rehab Order',{'name':row.rehab_order,'patient':person.name},fields=['status','signature_verified'])
                    if source:
                        s=source[0];item['execution_state']='待临床确认' if s.status=='Pending Review' else '待核对原确认' if s.status=='Awaiting Signature' else '执行前需重新核验'
            todo.append(item)
    todo.sort(key=lambda r:(0 if r['kind']=='orders' and r['status']=='Pending Review' else 1,r['at'] or day,r['name']))
    recent=[]
    for key in ('orders','assessments','treatments','nursing','followups'):
        rows,_=rows_for(person,selected,key,limit=4,view=True,episode=episode)
        recent.extend(dict(kind=key,name=r.name,at=str(r.modified),status=r.status,title=r.get('therapy_type') or r.get('title') or r.get('template_name_snapshot') or r.get('assessment_template') or SPECS[key][1],assigned_to=r.get('assigned_to') or r.get('requested_by'),scope='episode' if episode else view_section_scope(person,selected,key)['scope']) for r in rows)
    recent.sort(key=lambda r:r['at'],reverse=True)
    assessment_fields=None
    if episode and allowed('Rehab Assessment Task',{'conclusion','recommendations'}):
        assessment_fields=[*SPECS['assessments'][3],'conclusion','recommendations']
    assessments,_=rows_for(person,selected if episode else None,'assessments',{'docstatus':1,'status':'Completed'},fields=assessment_fields,limit=1,order='submitted_at desc, name desc',episode=episode)
    summary=None
    if episode:
        from rehab.patient_episode_api import clinical_overview
        summary=clinical_overview(episode)
    allergy=person.get('allergies') if fields_allowed('Patient',{'allergies'}) and frappe.get_meta('Patient').has_field('allergies') else None
    allergy=dict(state='recorded',text=str(allergy)) if isinstance(allergy,str) and allergy.strip() else dict(state='unverified',text='待核实')
    live_visit=not selected or selected['kind']!='Inpatient Record' or selected.get('status') in ('Admitted','Discharge Scheduled')
    if selected:
        from rehab.patient_archive_audit import record
        record(person,selected,'workspace')
    return dict(patient=dict(name=person.name,patient_name=person.patient_name,sex=person.get('sex') if fields_allowed('Patient',{'sex'}) else None,age=age(person.get('dob')) if fields_allowed('Patient',{'dob'}) else None),
        encounters=options,encounter=selected,encounter_key=selected['key'] if selected else 'all',episode=episode['episode'] if episode else None,metrics=metrics,todo=todo[:100],todo_truncated=source_truncated or len(todo)>100,
        recent=recent[:6],latest_assessment=assessments[0] if assessments else None,latest_assessment_scope='episode' if episode else 'patient',care_summary=summary,allergy=allergy,date=day,timezone=get_system_timezone(),
        capabilities=dict(can_create_order=bool(frappe.has_permission('Rehab Order','create') and live_visit and (not selected or selected.get('source_access',True))),
            can_assign_assessment=bool((is_manager() or 'Rehab Physician' in business_functions()) and live_visit)))

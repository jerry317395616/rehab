"""Read-only schedule views and previews; existing locked write APIs remain authoritative."""
from collections import defaultdict, Counter
from datetime import timedelta
import frappe
from frappe.utils import getdate, get_datetime, now_datetime, nowdate, get_system_timezone
from rehab import scheduling_api as S
from rehab.assessment_api import _visible_link
from rehab.protocol_permissions import fields_allowed
from rehab.inpatient_context import readable_document
from rehab.schedule_view_rules import lanes, merged_minutes, reservation_count, minute
from rehab.outpatient_day_rules import CARE_SETTINGS,care_setting as normalized_care,scheduled_patients
from rehab.team_lead_scope import planning_read

TASK_FIELDS = {'patient','patient_name','company','department','therapy_type','assigned_to','starts_at','ends_at','room','equipment','status','rehab_order','modified'}
ORDER_FIELDS = {'patient','patient_name','company','clinical_department','therapy_type','sessions_planned','start_date','end_date','status','modified'}
GROUPS = {'assigned_to','therapy_team','room','equipment','patient','therapy_type','area'}
MAX_TASKS = 2000


def allowed(dt, fields):
    return bool(frappe.has_permission(dt,'read') and fields_allowed(dt,set(fields)))


def access():
    S._access()
    if not allowed(S.TASK,TASK_FIELDS) or not allowed('Patient',{'patient_name'}):
        S._deny('未获授权读取治疗排程或患者身份所需字段。')


def text(value, label, maximum=140):
    return S._rule(S.validate_note,value or '',label,maximum=maximum)


def day_value(value):
    if not isinstance(value,str) or len(value)!=10:frappe.throw('请选择有效的治疗日期。')
    try:return str(getdate(value))
    except (ValueError,TypeError):frappe.throw('治疗日期无效。')


def common(company='',department='',patient='',area=''):
    result={}
    for key,value,dt in (('company',company,'Company'),('department',department,'Medical Department'),('patient',patient,'Patient'),('area',area,'Rehab Treatment Area')):
        if value:
            value=text(value,key)
            if not _visible_link(dt,value):S._deny('当前机构、科室、患者或区域超出读取范围。')
            if key=='area' and not allowed(S.TASK,{'area'}):S._deny('没有治疗区域字段读取权限。')
            result[key]=value
    return result


def search_query(dt,fields,filters,search='',**kwargs):
    q=frappe.get_list(dt,fields=fields,filters=filters,run=False,**kwargs)
    if search:
        from rehab.patient_center_api import literal
        p,t=frappe.qb.DocType('Patient'),frappe.qb.DocType(dt)
        pq=frappe.get_list('Patient',fields=['name'],run=False,limit_page_length=0,order_by=None)
        condition=p.name.like(literal(search))|p.patient_name.like(literal(search))
        if frappe.get_meta('Patient').has_field('rehab_name_search'):condition|=p.rehab_name_search.like(literal(search.lower().replace(' ','')))
        match=t.patient.isin(pq.where(condition))|t.name.like(literal(search))|t.therapy_type.like(literal(search))
        if dt==S.TASK:match|=t.rehab_order.like(literal(search))
        q=q.where(match)
    return q.run(as_dict=True)


def resource_directory(filters,names=None):
    fields={'resource_name','resource_type','enabled','company','department','area'}
    if not allowed('Rehab Resource',fields):return {}
    f={k:v for k,v in filters.items() if k in ('company','department','area')}
    if names is not None:
        names=sorted(set(x for x in names if x))
        if not names:return {}
        f['name']=['in',names]
    rows=frappe.get_list('Rehab Resource',filters=f,fields=['name',*sorted(fields)],limit_page_length=501)
    if len(rows)>500:frappe.throw('资源超过500项，请限定机构、科室或区域。')
    return {r.name:r for r in rows}


def read_order(name):
    from rehab.state import CONTENT_FIELDS,PROTECTED_FIELDS
    required=set(CONTENT_FIELDS)|set(PROTECTED_FIELDS)|{'content_schema','order_digest'}
    if not allowed('Rehab Order',required):return None
    return readable_document('Rehab Order',name)


def care_context(task,order=None):
    """Project only the care context of a readable, matching order."""
    required={'patient','company','care_setting'}
    if not allowed('Rehab Order',required):return dict(care_setting='Unknown',patient_encounter=None)
    if order is None:order=readable_document('Rehab Order',task.get('rehab_order'))
    if not order or order.get('patient')!=task.get('patient') or order.get('company')!=task.get('company'):
        return dict(care_setting='Unknown',patient_encounter=None)
    care=normalized_care(order.get('care_setting'))
    encounter=order.get('patient_encounter') if care=='Outpatient' and allowed('Rehab Order',{'patient_encounter'}) else None
    return dict(care_setting=care,patient_encounter=encounter)


def execution(order,status=None):
    if status in S.CLOSED:return dict(state='closed',label='已闭环',reason='历史任务状态；不据此判断当前执行条件。',order_ready=False)
    if not order:return dict(state='unknown',label='执行条件待核验',reason='当前权限不足以完整核对医嘱来源。',order_ready=False)
    from rehab.eligibility import order_readiness
    value=order_readiness(order)
    if order.status=='Pending Review':label='待临床确认'
    elif order.status=='Awaiting Signature' or not order.get('signature_verified'):label='待CA签章'
    elif not value['effective']:label='执行条件未通过'
    else:label='医嘱条件通过'
    return dict(state='ready' if value['effective'] else 'blocked',label=label,reason=value['reason'],order_ready=value['effective'],
                scope_note='仅医嘱条件；接单及完成时继续核验护理、设备、资质及疗程。')


def task_execution(order, task, hold_rows=None, admission_state=None):
    value=execution(order,task.status)
    if order and task.status in S.ACTIVE:
        if admission_state=='discharged':
            return dict(state='blocked',label='已出院待处理',reason='本次住院已出院；请核对原预约、任务和资源。',order_ready=False)
        if admission_state=='unknown':
            return dict(state='blocked',label='住院状态待核对',reason='本次就诊或住院关联不完整，不能继续排程或治疗。',order_ready=False)
        from rehab.treatment_hold_api import active_for,replan_required
        holds=active_for(order,task.assigned_to,task.name,rows=hold_rows,starts_at=task.starts_at,ends_at=task.ends_at)
        if holds:
            label='治疗已结束' if any(h.status=='Stopped' for h in holds) else '治疗已暂停'
            return dict(state='blocked',label=label,reason='此任务受暂停或停止执行记录影响，请核对后处理。',order_ready=False,
                        scope_note='暂停期间保留原排程；恢复后仍需核对医嘱、签章及资源。')
        if replan_required(order,task,rows=hold_rows):
            return dict(state='blocked',label='待重新安排',reason='暂停跨越原定治疗时间，请先改期或按实际情况处理任务。',order_ready=False)
    return value


def board_holds(tasks):
    """One bounded policy read for the authorized board, without exposing rows."""
    if not tasks:return {}
    patients=list({t.patient for t in tasks});companies=list({t.company for t in tasks})
    rows=frappe.get_all('Rehab Treatment Hold',filters={'patient':['in',patients], 'company':['in',companies],
        'status':['in',['Active','Resumed','Stopped']]}, fields=['name','patient','company','encounter_key','rehab_order',
        'treatment_task','therapist','status','paused_at','resumed_at','therapy_type','scope_starts_at','scope_ends_at'],limit_page_length=20001)
    if len(rows)>20000:frappe.throw('暂停历史过多，请缩小患者或机构范围。')
    result={}
    for row in rows:result.setdefault((row.patient,row.company),[]).append(row)
    return result


def order_execution(order):
    value=execution(order)
    if order:
        from rehab.treatment_hold_api import active_for
        holds=active_for(order,'__unassigned__','__new_task__')
        if holds:
            label='治疗已结束' if any(h.status=='Stopped' for h in holds) else '治疗已暂停'
            return dict(state='blocked',label=label,reason='此医嘱所在范围暂停或停止执行，须先核对。',order_ready=False)
    return value


@frappe.whitelist()
@planning_read
def get_board(date=None,scope='visible',group_by='assigned_to',status='',search='',company='',department='',patient='',area='',plan='',include_beds=0,care_setting='',admission_view='current',encounter_key='',appointment=''):
    access();day=day_value(date or nowdate());filters=common(company,department,patient,area);search=text(search,'检索词',100)
    from rehab.patient_schedule_context import resolve,task_filters
    context=resolve(patient,encounter_key,appointment,day)
    if context:
        if company and company!=context['company']:S._deny('所选机构与就诊来源不一致。')
        filters.update(company=context['company'],**task_filters(context))
    if scope not in ('visible','mine'):frappe.throw('调度范围无效。')
    if admission_view not in ('current','discharged','all'):frappe.throw('出院范围无效。')
    if care_setting not in ('',*CARE_SETTINGS,'Unknown'):frappe.throw('就诊类型无效。')
    if group_by not in GROUPS or not allowed(S.TASK,{group_by}):frappe.throw('资源视图不可用。')
    if status and status not in (*S.ACTIVE,*S.CLOSED):frappe.throw('治疗任务状态无效。')
    if include_beds not in (0,1,'0','1'):frappe.throw('床位展示选项无效。')
    include_beds=include_beds in (1,'1')
    start=get_datetime(day);end=start+timedelta(days=1)
    filters.update(starts_at=['<',str(end)],ends_at=['>',str(start)])
    if plan:
        from rehab.optimizer_workbench_api import read_run
        import json
        source=read_run(plan);names=json.loads(source.task_names or '[]')
        if not isinstance(names,list) or len(names)>100:frappe.throw('方案关联任务格式无效。')
        filters['name']=['in',names or ['__no_plan_tasks__']]
    if scope=='mine':filters['assigned_to']=frappe.session.user
    optional=[f for f in ('area','therapy_team','accepted_by','native_appointment') if allowed(S.TASK,{f})]
    # Always load the complete authorized day; counters never describe a page fragment.
    tasks=search_query(S.TASK,['name',*sorted(TASK_FIELDS),*optional],filters,search,order_by='starts_at asc,name asc',limit_page_length=MAX_TASKS+1)
    if len(tasks)>MAX_TASKS:frappe.throw('当天可见任务超过2000项，请限定机构、科室、区域或患者。')
    # List predicates are necessary but document hooks may impose extra limits.
    tasks=[r for r in tasks if frappe.get_doc(S.TASK,r.name).has_permission('read')]
    from rehab.tcm_board import classifications
    tcm=classifications(tasks)
    include_empty=group_by in ('room','equipment') and scope=='visible' and not patient and not search
    resource_names=None if include_empty else [t.get(k) for t in tasks for k in ('room','equipment')]
    resources=resource_directory(filters,resource_names);orders={name:read_order(name) for name in {t.rehab_order for t in tasks}};people={};appointments={};hold_cache=board_holds(tasks)
    from rehab.discharge_status import visible_states
    from rehab.discharge_rules import in_schedule_view
    admission_states=visible_states(orders)
    from rehab.appointment_link import can_choose,event_matches
    can_appointments=bool('native_appointment' in optional and can_choose())
    from rehab.roster_absence import calendar, effective_shifts
    hr_calendar=calendar(((task.company,task.assigned_to) for task in tasks if task.status in S.ACTIVE),start,end)
    replan={task.name for task in tasks if task.status in S.ACTIVE and get_datetime(task.ends_at)>now_datetime() and any(
        source['start']<get_datetime(task.ends_at) and source['end']>get_datetime(task.starts_at)
        for source in hr_calendar.get((task.company,task.assigned_to),()))}
    if replan:
        from rehab.execution_rules import RUN
        replan.difference_update(frappe.get_all(RUN, filters={'treatment_task':['in',sorted(replan)]}, pluck='treatment_task'))
    for task in tasks:
        task['tcm']=tcm.get((task.company,task.therapy_type),{'state':'unknown','reason':'无法核对项目分类。'})
        task['admission_state']=admission_states.get(task.rehab_order,'unknown')
        task['execution']=task_execution(orders[task.rehab_order],task,hold_cache.get((task.patient,task.company),[]),task.admission_state)
        task.update(care_context(task,orders[task.rehab_order]))
        task['appointment_status']=None
        if task.get('native_appointment') and can_appointments:
            key=task.native_appointment
            if key not in appointments:appointments[key]=readable_document('Patient Appointment',key)
            ap=appointments[key]
            if ap and ap.get('patient')==task.patient and ap.get('company')==task.company and event_matches(task,ap):
                task['appointment_status']=ap.get('status')
        for key in ('room','equipment'):task[key+'_label']=resources[task[key]].resource_name if task.get(key) in resources else ('资源名称不可读取' if task.get(key) else None)
        if task.patient not in people:
            p=readable_document('Patient',task.patient);people[task.patient]=p.patient_name if p else '患者身份不可读取'
        task['patient_name']=people[task.patient]
        task['start_minute']=minute(task.starts_at,day);task['end_minute']=minute(task.ends_at,day)
        task['hr_replan']=task.name in replan
        task['needs_review']=task.status in S.ACTIVE and (get_datetime(task.ends_at)<now_datetime() or task['hr_replan'])
    discharged_pending=sum(1 for r in tasks if r.admission_state=='discharged' and r.status in S.ACTIVE and (not care_setting or r.get('care_setting')==care_setting))
    tasks=[r for r in tasks if in_schedule_view(r.admission_state,r.status,admission_view) and (not care_setting or r.get('care_setting')==care_setting)]
    all_counts=Counter(r.status for r in tasks)
    patient_counts=scheduled_patients(tasks)
    visible=[r for r in tasks if not status or r.status==status]
    if include_beds:
        from rehab.inpatient_context import current_admission
        beds={}
        for task in visible:
            order=orders.get(task.rehab_order)
            if not order or order.patient!=task.patient or order.company!=task.company:
                task['bed_context']=dict(state='unavailable',message='医嘱来源待核对。')
            elif order.care_setting in ('Inpatient','Bedside'):
                key=(task.patient,task.company,order.get('inpatient_record') or '')
                if key not in beds:
                    source=current_admission(task.patient,task.company,order.get('inpatient_record'))
                    beds[key]={k:source.get(k) for k in ('state','bed_name','message','occupancy_checked_at')}
                task['bed_context']=beds[key]
            else:
                task['bed_context']=None
    rowmap={};shift_rows=[];shift_fields={'therapist','company','department','therapy_type','starts_at','ends_at','enabled','verified_by','credential_reference'}
    shifts_available=allowed('Rehab Staff Shift',shift_fields)
    if group_by=='assigned_to' and shifts_available:
        sf={k:v for k,v in filters.items() if k in ('company','department')}
        sf.update(enabled=1,starts_at=['<',str(end)],ends_at=['>',str(start)],verified_by=['is','set'],credential_reference=['!=',''])
        if scope=='mine':sf['therapist']=frappe.session.user
        shift_rows=frappe.get_list('Rehab Staff Shift',filters=sf,fields=['company','therapist','starts_at','ends_at'],limit_page_length=5001)
        if len(shift_rows)>5000:frappe.throw('班次超过5000项，请缩小范围。')
        sources=calendar(((shift.company,shift.therapist) for shift in shift_rows),start,end)
        for shift in shift_rows:
            key=shift.therapist
            row=rowmap.setdefault(key,dict(key=key,therapist=key,label=None,tasks=[],shifts=[],disabled=False))
            for item in sources.get((shift.company,key),()):
                left=max(item['start'],get_datetime(shift.starts_at))
                right=min(item['end'],get_datetime(shift.ends_at))
                if left<right:
                    segment=dict(start_minute=minute(left,day),end_minute=minute(right,day),label='人事缺勤')
                    unavailable=row.setdefault('unavailable',[])
                    if segment not in unavailable:unavailable.append(segment)
        for shift in effective_shifts(shift_rows,start,end,sources):
            rowmap[shift.therapist]['shifts'].append(dict(starts_at=str(shift.starts_at),ends_at=str(shift.ends_at),
                start_minute=minute(shift.starts_at,day),end_minute=minute(shift.ends_at,day)))
    if group_by in ('room','equipment') and scope=='visible' and not patient and not search:
        for r in resources.values():
            if r.resource_type==('Room' if group_by=='room' else 'Equipment'):
                rowmap[r.name]=dict(key=r.name,label=r.resource_name,tasks=[],shifts=[],disabled=not r.enabled)
    for task in visible:
        key=task.get(group_by) or '__unassigned__'
        if key not in rowmap:
            label=task['patient_name'] if group_by=='patient' else task.get(group_by+'_label') if group_by in ('room','equipment') else task.get(group_by)
            if group_by in ('area','therapy_team') and task.get(group_by):
                dt,field=('Rehab Treatment Area','area_name') if group_by=='area' else ('Rehab Therapy Team','team_name')
                source=readable_document(dt,task[group_by]);label=source.get(field) if source else '名称不可读取'
            rowmap[key]=dict(key=key,label=label or '未指定',tasks=[],shifts=[],disabled=False,**({'therapist':key} if group_by=='assigned_to' else {}))
        rowmap[key]['tasks'].append(task)
    if (patient or search or status or care_setting or admission_view=='discharged') and group_by=='assigned_to':rowmap={k:r for k,r in rowmap.items() if r['tasks']}
    hold_fields={'resource','status','starts_at','until_at','released_at'}
    holds_available=group_by=='equipment' and bool(rowmap) and allowed('Rehab Equipment Hold',hold_fields)
    if holds_available:
        from rehab.equipment_availability import hold_end
        holds=frappe.get_list('Rehab Equipment Hold',filters={'resource':['in',list(rowmap)],'status':['!=','Cancelled'],'starts_at':['<',str(end)]},fields=sorted(hold_fields),limit_page_length=2001)
        if len(holds)>2000:frappe.throw('设备停用区间过多，请缩小资源范围。')
        for hold in holds:
            finish=hold_end(hold) or end
            if finish<=start:continue
            rowmap[hold.resource].setdefault('unavailable',[]).append(dict(start_minute=minute(hold.starts_at,day),end_minute=minute(finish,day),label='已登记设备停用'))
    for row in rowmap.values():
        positions,count=lanes(row['tasks']);row['lanes']=count
        for task in row['tasks']:task['lane']=positions[task.name]
        row['occupied_minutes']=merged_minutes([r for r in row['tasks'] if r.status in ('Scheduled','Accepted','Completed')],day)
        row['shift_minutes']=merged_minutes(row['shifts'],day) if group_by=='assigned_to' and shifts_available else None
    if len(rowmap)>150:frappe.throw('资源行超过150行，请限定机构、科室或区域。')
    rows=sorted(rowmap.values(),key=lambda r:(str(r.get('label') or r['key'])))
    bounds=[m for r in rows for t in [*r['tasks'],*r['shifts'],*r.get('unavailable',[])] for m in (t['start_minute'],t['end_minute'])]
    left=min([480,*bounds]);right=max([1080,*bounds]);left=max(0,int(left//60)*60);right=min(1440,int((right+59)//60)*60)
    return dict(source_context=context,date=day,timezone=get_system_timezone(),now=str(now_datetime()),scope=scope,group_by=group_by,rows=rows,tasks=visible,
        total=len(tasks),displayed=len(visible),counts={k:all_counts.get(k,0) for k in ('Scheduled','Accepted','Completed','Not Completed','Cancelled')},
        patient_counts=patient_counts,care_setting=care_setting,review_count=sum(r['needs_review'] for r in tasks),start_minute=left,end_minute=right,can_plan=S._planner(),can_manage_resources=S.is_manager(),
        empty_slot_note=('方案 '+plan+' · ' if plan else '')+'空白格未作可预约判定；出院待处理任务仍占用原资源，保存时继续核验全部占用。',shifts_available=shifts_available,holds_available=holds_available,
        admission_view=admission_view,discharged_pending=discharged_pending)


def capacity(order):
    tf={'rehab_order','status','therapy_session'};sf={'rehab_order','rehab_treatment_task','docstatus'}
    if not allowed(S.TASK,tf) or not allowed('Therapy Session',sf):return dict(planned=order.sessions_planned,used=None,remaining=None,verified=False,reason='当前来源读取范围不足，剩余次数须核验。')
    tasks=frappe.get_list(S.TASK,filters={'rehab_order':order.name,'status':['in',['Scheduled','Accepted','Completed']]},fields=['name','status','therapy_session'],limit_page_length=20001)
    sessions=frappe.get_list('Therapy Session',filters={'rehab_order':order.name,'docstatus':['!=',2]},fields=['name','docstatus','rehab_treatment_task'],limit_page_length=20001)
    # Compare internally, disclose neither hidden counts nor identifiers.
    full_t=frappe.db.count(S.TASK,{'rehab_order':order.name,'status':['in',['Scheduled','Accepted','Completed']]})
    full_s=frappe.db.count('Therapy Session',{'rehab_order':order.name,'docstatus':['!=',2]})
    if len(tasks)!=full_t or len(sessions)!=full_s or max(len(tasks),len(sessions))>20000:return dict(planned=order.sessions_planned,used=None,remaining=None,verified=False,reason='来源范围不完整，剩余次数须核验。')
    try:return dict(**reservation_count(tasks,sessions,order.sessions_planned),verified=True,reason='')
    except ValueError as e:return dict(planned=order.sessions_planned,used=None,remaining=None,verified=False,reason=str(e))


@frappe.whitelist()
@planning_read
def get_orders(date=None,search='',company='',department='',patient='',page=1,care_setting='',encounter_key='',appointment=''):
    access()
    from rehab.team_lead_scope import leads_group, pending_order_names
    scoped_lead=not S._planner()
    if scoped_lead and ('Rehab Therapist' not in frappe.get_roles() or not leads_group(frappe.session.user)):
        S._deny('仅排程人员和当前治疗组长可读取待排医嘱池。')
    if care_setting not in ('',*CARE_SETTINGS,'Unknown'):frappe.throw('就诊类型无效。')
    if not allowed('Rehab Order',ORDER_FIELDS):S._deny('待排医嘱字段不可读取。')
    page=S._rule(S.integer,page,'页码')
    if not 1<=page<=10000:frappe.throw('页码无效。')
    day=day_value(date or nowdate());f=common(company,department,patient);f={('clinical_department' if k=='department' else k):v for k,v in f.items()}
    from rehab.patient_schedule_context import resolve,order_names
    context=resolve(patient,encounter_key,appointment,day)
    if context:
        if company and company!=context['company']:S._deny('所选机构与就诊来源不一致。')
        f.update(company=context['company'],name=['in',order_names(context) or ['__no_visible_visit_orders__']])
    if scoped_lead:
        scoped=pending_order_names(frappe.session.user,f.get('company'),department,patient)
        if f.get('name'):
            scoped.intersection_update(f['name'][1])
        f['name']=['in',sorted(scoped) or ['__no_team_orders__']]
    f.update(status=['in',['Pending Review','Awaiting Signature','Authorized']],start_date=['<=',day])
    if care_setting and care_setting!='Unknown':
        if not allowed('Rehab Order',{'care_setting'}):S._deny('未获授权读取医嘱的就诊类型。')
        f['care_setting']=care_setting
    candidates=search_query('Rehab Order',['name',*sorted(ORDER_FIELDS)],f,text(search,'检索词',100),order_by='start_date asc,name asc',limit_page_length=501)
    if len(candidates)>500:frappe.throw('候选医嘱超过500张，请缩小患者、机构或科室范围。')
    rows=[]
    source_orders={row.name:read_order(row.name) for row in candidates}
    from rehab.team_dispatch import open_statuses
    pending_dispatch=open_statuses(source_orders)
    from rehab.discharge_status import visible_states
    states=visible_states(source_orders)
    for row in candidates:
        if not readable_document('Rehab Order',row.name):continue
        if row.end_date and str(row.end_date)<day:continue
        row['admission_state']=states.get(row.name,'unknown')
        if row.admission_state=='discharged':continue
        row.update(care_context(dict(patient=row.patient,company=row.company,rehab_order=row.name)))
        if care_setting and row['care_setting']!=care_setting:continue
        row['capacity']=capacity(row)
        if row['capacity']['remaining']==0:continue
        row['execution']=order_execution(source_orders[row.name])
        row['dispatch_status']=pending_dispatch.get(row.name)
        if row.admission_state=='unknown':row['execution']=dict(state='blocked',label='住院状态待核对',reason='医嘱就诊关联待核对。',order_ready=False)
        rows.append(row)
    return dict(orders=rows[(page-1)*20:page*20],total=len(rows),page=page,has_more=page*20<len(rows),scope_note='当前日期有效且有剩余计划次数的候选医嘱，不代表患者当天已有预约；未核验的剩余次数明确标记。')


@frappe.whitelist()
def get_discharge_pending(scope='visible',search='',company='',department='',patient='',area='',page=1):
    """Authorized unresolved tasks across dates; no automatic task changes."""
    access();filters=common(company,department,patient,area);search=text(search,'检索词',100)
    if scope not in ('visible','mine'):frappe.throw('调度范围无效。')
    page=S._rule(S.integer,page,'页码')
    if not 1<=page<=10000:frappe.throw('页码无效。')
    if scope=='mine':filters['assigned_to']=frappe.session.user
    filters['status']=['in',list(S.ACTIVE)]
    tasks=search_query(S.TASK,['name',*sorted(TASK_FIELDS)],filters,search,order_by='starts_at asc,name asc',limit_page_length=MAX_TASKS+1)
    if len(tasks)>MAX_TASKS:frappe.throw('待处理候选超过2000项，请缩小患者、机构或科室范围。')
    tasks=[row for row in tasks if frappe.get_doc(S.TASK,row.name).has_permission('read')]
    orders={name:read_order(name) for name in {row.rehab_order for row in tasks}}
    from rehab.discharge_status import visible_states
    states=visible_states(orders)
    rows=[]
    for row in tasks:
        order=orders.get(row.rehab_order)
        if not order or order.patient!=row.patient or order.company!=row.company or states.get(row.rehab_order)!='discharged':continue
        row.update(care_context(row,order));row['admission_state']='discharged';rows.append(row)
    return dict(rows=rows[(page-1)*20:page*20],total=len(rows),page=page,has_more=page*20<len(rows),
                scope_note='仅显示当前账号可见的未关闭任务；原预约和资源保留，须逐项核对后处理。')


@frappe.whitelist()
@planning_read
def get_context(name):
    access();doc=S._read(name);linked=bool(doc.get('native_appointment'));doc.apply_fieldlevel_read_permissions();values=doc.as_dict();task={k:values[k] for k in S.DETAIL if k in values}
    directory=resource_directory({'company':doc.company,'department':doc.department},[doc.get('room'),doc.get('equipment')])
    for key in ('room','equipment'):task[key+'_label']=directory[task[key]].resource_name if task.get(key) in directory else ('资源名称不可读取' if task.get(key) else None)
    order=read_order(doc.rehab_order)
    from rehab.discharge_status import visible_states
    task['admission_state']=visible_states({doc.rehab_order:order}).get(doc.rehab_order,'unknown')
    task['execution']=task_execution(order,doc,admission_state=task['admission_state'])
    from rehab.tcm_board import classifications
    task['tcm']=classifications([doc]).get((doc.company,doc.therapy_type),{'state':'unknown','reason':'无法核对项目分类。'})
    rule=None;issue=''
    if order:
        messages=list(frappe.local.message_log or [])
        try:
            from rehab.prescription_policy import rules
            rule=rules(order)
        except frappe.ValidationError as e:issue=str(e)
        finally:frappe.local.message_log=messages
    task['prescription']=rule;task['rule_issue']=issue;task['current_admission']=S._admission_context(doc.rehab_order)
    person=readable_document('Patient',doc.patient)
    from rehab.patient_center_api import age
    identity=dict(patient=doc.patient,patient_name=person.patient_name if person else task.get('patient_name'),sex=person.get('sex') if person else None,age=age(person.get('dob')) if person else None,
        inpatient_record=order.get('inpatient_record') if order else None,care_setting=order.get('care_setting') if order else None)
    own=doc.assigned_to==frappe.session.user and 'Rehab Therapist' in frappe.get_roles();active=doc.status in S.ACTIVE
    can_replan=task['admission_state'] in ('outpatient','inpatient')
    capabilities=dict(can_accept=own and doc.status=='Scheduled' and task['execution']['order_ready'],can_complete=own and doc.status=='Accepted' and task['execution']['order_ready'] and get_datetime(doc.ends_at)<=now_datetime(),
        can_not_complete=own and active,can_reschedule=active and can_replan and not linked and S._planner(),can_transfer=active and can_replan and not linked and (own or S._planner()),can_cancel=active and S._planner())
    if linked:task['appointment_coordination_required']=True
    events=frappe.get_list(S.EVENT,filters={'treatment_task':doc.name},fields=['action','actor','event_time','from_status','to_status','reason'],order_by='creation desc',limit_page_length=100)
    from rehab.assignment_api import context as assignment_context
    return dict(task=task,identity=identity,capabilities=capabilities,events=events,timezone=get_system_timezone(),now=str(now_datetime()),
                assignment=assignment_context(order) if order and S._planner() else None)


@frappe.whitelist()
def get_planning_options(rehab_order):
    access()
    order=read_order(rehab_order)
    if not order:S._deny('医嘱内容或执行规则字段不可完整读取，不能安排治疗。')
    data=S.get_planning_options(rehab_order);data['execution']=order_execution(order)
    from rehab.discharge_status import visible_states
    state=visible_states({rehab_order:order}).get(rehab_order,'unknown');data['admission_state']=state
    if state in ('discharged','unknown'):
        data['execution']=dict(state='blocked',label='已出院待处理' if state=='discharged' else '住院状态待核对',
            reason='本次住院已出院，不能安排治疗。' if state=='discharged' else '本次就诊关联不完整，不能安排治疗。',order_ready=False)
    from rehab.appointment_link import can_choose,columns_exist
    data['can_link_native_appointment']=bool(columns_exist() and can_choose())
    data['capacity']=capacity(S._order(rehab_order,planning=True));duration=data['planned_duration']
    if duration is None and allowed('Therapy Type',{'default_duration'}):duration=frappe.db.get_value('Therapy Type',data['order']['therapy_type'],'default_duration')
    rule=data.get('prescription')
    if not duration or not 5<=duration<=720 or rule and not rule['duration_min']<=duration<=rule['duration_max']:duration=None
    data['default_duration']=duration
    return data


@frappe.whitelist()
def get_clock():
    access()
    return dict(date=nowdate(),now=str(now_datetime()),timezone=get_system_timezone())


def planning_context(rehab_order,assigned_to,task_name=None,expected_modified=None):
    access()
    if not S._planner():S._deny()
    if not read_order(rehab_order):S._deny('医嘱内容或执行规则字段不可完整读取，不能预览排程。')
    order=S._order(rehab_order,planning=True)
    if task_name:
        task=S._read(task_name)
        if task.rehab_order!=order.name or task.assigned_to!=assigned_to or task.status not in S.ACTIVE:frappe.throw('调整预览须使用同一医嘱、执行人及未关闭任务。')
        if not expected_modified or str(get_datetime(task.modified))!=str(get_datetime(expected_modified)):frappe.throw('任务已更新，请重新读取后再预览。',frappe.TimestampMismatchError)
    return order


@frappe.whitelist()
def preview_slot(rehab_order,assigned_to,starts_at,ends_at,room,equipment=None,therapy_team=None,task_name=None,expected_modified=None,native_appointment=None):
    from rehab.optimization_api import public_diagnostics
    from rehab.optimization_conflicts import entry
    from rehab.schedule_conflict_details import FrequencyConflict,SlotConflict

    order=planning_context(rehab_order,assigned_to,task_name,expected_modified);messages=list(frappe.local.message_log or [])
    try:
        if task_name and native_appointment:frappe.throw('现有任务不能重新绑定预约。')
        S._slot(order,assigned_to,starts_at,ends_at,room,equipment,exclude=task_name,lock=False,
                therapy_team=therapy_team,native_appointment=native_appointment,conflict_details=True)
        return dict(valid=True,reason='当前时段通过排程预览；保存时将锁定并重新核验。',reservation_created=False)
    except SlotConflict as error:
        return dict(valid=False,reason=str(error),diagnostics=public_diagnostics(error.conflicts),reservation_created=False)
    except FrequencyConflict as error:
        return dict(valid=False,reason=str(error),diagnostics=public_diagnostics(
            [entry(order.name,'Frequency',order.name,str(error))]),reservation_created=False)
    except frappe.ValidationError as e:return dict(valid=False,reason=str(e),reservation_created=False)
    finally:frappe.local.message_log=messages


@frappe.whitelist()
def suggest_slots(rehab_order,assigned_to,starts_at,ends_at,duration,room,equipment=None,therapy_team=None,task_name=None,expected_modified=None,step=15,native_appointment=None):
    order=planning_context(rehab_order,assigned_to,task_name,expected_modified);duration=S._rule(S.integer,duration,'治疗时长');step=S._rule(S.integer,step,'时段步长')
    if task_name and native_appointment:frappe.throw('现有任务不能重新绑定预约。')
    if step not in (5,10,15,30,60):frappe.throw('时段步长无效。')
    start,end=S._rule(S.interval,starts_at,ends_at);candidates=S._rule(lambda:list(S.candidates(start,end,duration,step)))
    slots=[];messages=list(frappe.local.message_log or [])
    for left,right in candidates:
        if left<now_datetime().replace(second=0,microsecond=0):continue
        try:S._slot(order,assigned_to,left,right,room,equipment,exclude=task_name,lock=False,therapy_team=therapy_team,native_appointment=native_appointment)
        except frappe.ValidationError:continue
        finally:frappe.local.message_log=messages
        slots.append(dict(starts_at=str(left),ends_at=str(right)))
        if len(slots)==8:break
    return dict(slots=slots,reservation_created=False,step_minutes=step,scope_note='建议不占资源，保存时重新检查。')

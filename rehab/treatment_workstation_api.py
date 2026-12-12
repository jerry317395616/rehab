"""Treatment task workspace; controlled scheduling APIs retain every write gate."""
from rehab.function_access import business_whitelist, business_functions
import frappe
from frappe.utils import get_datetime, now_datetime, nowdate, get_system_timezone
from rehab import patient_center_api as pc, scheduling_api as scheduling
from rehab import schedule_workbench_api as board
from rehab.assessment_api import _visible_link
from rehab.screening_api import atomic
from rehab.treatment_workstation_rules import TABS, state, tab_matches, task_context_matches


def access(*, booking_task=None):
    if booking_task is None:
        pc.access()
    else:
        from rehab.schedule_change_api import booking_operator, can_read
        if not (booking_operator() and can_read(booking_task) and scheduling.task_permission(booking_task, "read")):
            scheduling._deny()
    board.access()
    if not pc.allowed(scheduling.TASK, set(scheduling.FIELDS)):
        frappe.throw('未获授权读取治疗任务所需字段。', frappe.PermissionError)


def text(value, label, maximum=140):
    return pc._text(value or '', label, maximum)


def staff_name(user):
    return frappe.db.get_value('User',user,'full_name') or '工作人员姓名未登记'


def episode_orders(patient, encounter, episode):
    if not episode:return None
    if not patient or not encounter:frappe.throw('疗程筛选须携带明确的患者与就诊。')
    from rehab.patient_episode_api import selected_sources
    return selected_sources(episode,patient,encounter)['sources']['orders']


def care_order(task):
    required={'patient','company','care_setting','inpatient_record','patient_encounter'}
    if not pc.allowed('Rehab Order',required):return None
    doc=pc.readable_document('Rehab Order',task.rehab_order)
    if not doc or doc.patient!=task.patient or doc.company!=task.company:return None
    return doc


def visit_identity(task, order):
    from rehab.treatment_hold_rules import order_encounter
    key=order_encounter(order) if order else None
    selected=None
    if key:
        messages=list(getattr(frappe.local,'message_log',[]) or [])
        try:_,selected=pc.encounter_context(pc.patient_doc(task.patient),key)
        except (frappe.PermissionError,frappe.ValidationError):selected=None
        finally:frappe.local.message_log=messages
    return dict(key=key,name=key[3:] if key else None,
        department=selected.get('department') if selected and selected.get('source_access',True) else None,
        bed=(selected.get('bed') or {}).get('bed_name') if selected and selected.get('source_access',True) else None,
        bed_notice=(selected.get('bed') or {}).get('message') if selected else '就诊位置未获授权或待核对。')


def linked_episodes(order, patient, encounter, *, booking_task=None):
    """Only explicit, readable and still-current links are projected."""
    if not order or not encounter:return []
    from rehab import patient_episode_api as episodes
    names=frappe.get_all(episodes.LINK,filters={'source_name':order,'section':'orders','status':'Active'},
        pluck='name',limit_page_length=episodes.MAX+1)
    if len(names)>episodes.MAX:frappe.throw('疗程关联过多，请联系管理员核对。')
    result=[]
    for name in names:
        messages=list(getattr(frappe.local,'message_log',[]) or [])
        try:
            link,parent,current=episodes.read_link(name,allow_stale=True,booking_task=booking_task)
            if current and parent.patient==patient and parent.encounter_key==encounter:
                result.append(dict(name=parent.name,title=parent.title,status=parent.status))
        except (frappe.PermissionError,frappe.ValidationError,frappe.DoesNotExistError):continue
        finally:frappe.local.message_log=messages
    return result


@business_whitelist(methods=['POST'])
def get_tasks(date=None,tab='',therapy_type='',scope='',patient='',encounter_key='',episode='',care_setting='',page=1,page_size=20):
    access();day=board.day_value(date or nowdate());page=pc._page(page)
    if str(page_size) not in ('20','50','100'):frappe.throw('请选择有效的每页任务数。')
    page_size=int(page_size)
    if tab not in TABS or care_setting not in ('','Bedside'):frappe.throw('治疗任务视图无效。')
    roles=set(business_functions());scope=scope or ('mine' if 'Rehab Therapist' in roles else 'visible')
    if scope not in ('mine','visible'):frappe.throw('任务责任范围无效。')
    patient=text(patient,'患者');encounter_key=text(encounter_key,'就诊',145);episode=text(episode,'疗程')
    therapy_type=text(therapy_type,'治疗项目')
    if therapy_type and not _visible_link('Therapy Type',therapy_type):frappe.throw('治疗项目不可读取。',frappe.PermissionError)
    from rehab.patient_schedule_context import resolve,task_filters
    context=resolve(patient,encounter_key,date=day) if encounter_key else None
    if patient and not _visible_link('Patient',patient):frappe.throw('患者不可读取。',frappe.PermissionError)
    query={'starts_at':['between',[day+' 00:00:00',day+' 23:59:59']]}
    if patient:query['patient']=patient
    if scope=='mine':query['assigned_to']=frappe.session.user
    if therapy_type:query['therapy_type']=therapy_type
    if context:query.update(task_filters(context),company=context['company'])
    selected_orders=episode_orders(patient,encounter_key,episode)
    if selected_orders is not None:query['rehab_order']=['in',selected_orders or ['__no_episode_orders__']]
    tasks=pc.visible_rows(scheduling.TASK,query,fields=list(scheduling.FIELDS),order='starts_at,name')
    sources={r.rehab_order:board.read_order(r.rehab_order) for r in tasks}
    from rehab.discharge_status import visible_states
    admissions=visible_states(sources);holds=board.board_holds(tasks)
    from rehab.tcm_board import classifications
    tcm=classifications(tasks);people={};names={};rows=[]
    from rehab.execution_rules import RUN
    runs={r.treatment_task:r for r in frappe.get_all(RUN,filters={'treatment_task':['in',[t.name for t in tasks]]},
        fields=['name','treatment_task','patient','company','rehab_order','status','actual_start','actual_end'],limit_page_length=len(tasks))} if tasks else {}
    for task in tasks:
        order=care_order(task)
        if care_setting and (not order or order.care_setting!=care_setting):continue
        if task.patient not in people:
            person=pc.patient_doc(task.patient);person.apply_fieldlevel_read_permissions();people[task.patient]=person.get('patient_name')
        if task.assigned_to not in names:names[task.assigned_to]=staff_name(task.assigned_to)
        run=runs.get(task.name) if order else None
        if run and any(run.get(k)!=task.get(k) for k in ('patient','company','rehab_order')):frappe.throw('执行与任务来源不一致，请核对。')
        key,label=state(task.status,run.status if run else None);ready=board.task_execution(sources[task.rehab_order],task,
            holds.get((task.patient,task.company),[]),admissions.get(task.rehab_order,'unknown'))
        own=bool(task.assigned_to==frappe.session.user and 'Rehab Therapist' in roles)
        rows.append(dict(name=task.name,patient=task.patient,patient_name=people[task.patient],
            starts_at=str(task.starts_at),ends_at=str(task.ends_at),therapy_type=task.therapy_type,
            rehab_order=task.rehab_order,assigned_to=task.assigned_to,assigned_to_name=names[task.assigned_to],
            team=task.get('team_label'),state=key,state_label=label,status=task.status,actual_execution=run,
            care_setting=order.care_setting if order else None,modified=str(task.modified),execution=ready,
            tcm=tcm.get((task.company,task.therapy_type),{'state':'unknown'}),own=own,
            can_claim=own and task.status=='Scheduled' and bool(ready.get('order_ready')),
            claim_notice='仅当前责任治疗师可领取。' if not own else ready.get('reason') or ''))
    totals={key:sum(tab_matches(r['status'],key,(r['actual_execution'] or {}).get('status')) for r in rows) for key in TABS}
    matching=[r for r in rows if tab_matches(r['status'],tab,(r['actual_execution'] or {}).get('status'))]
    start=(page-1)*page_size
    return dict(rows=matching[start:start+page_size],total=len(matching),counts=totals,page=page,page_size=page_size,has_more=start+page_size<len(matching),
        date=day,now=str(now_datetime()),timezone=get_system_timezone(),scope=scope,
        current_user_name=staff_name(frappe.session.user),can_execute='Rehab Therapist' in roles,
        source_context=context,episode=episode or None,
        note='任务领取与实际开始分别记录；接单不代表已经治疗。任务状态不自动证明签署、归档或费用完成。')


@business_whitelist(methods=['POST'])
def get_task(name,patient='',encounter_key='',episode='',bedside=0):
    access();doc=scheduling._read(name);order=care_order(doc)
    if patient and doc.patient!=patient:frappe.throw('任务与所选患者不一致。',frappe.PermissionError)
    from rehab.treatment_hold_rules import order_encounter
    actual=order_encounter(order) if order else None
    from rehab.execution_api import by_task
    run=by_task(doc) if order else None
    if run and (any(run.get(k)!=doc.get(k) for k in ('patient','company','rehab_order')) or (episode and episode!=run.episode)):
        frappe.throw('本次执行与所选任务或疗程不一致。',frappe.PermissionError)
    if run:actual=run.encounter_key
    if encounter_key and actual!=encounter_key:frappe.throw('任务不属于所选就诊。',frappe.PermissionError)
    selected_orders=[doc.rehab_order] if run and episode==run.episode else episode_orders(patient or doc.patient,encounter_key or actual,episode)
    if selected_orders is not None and doc.rehab_order not in selected_orders:frappe.throw('任务未明确关联所选疗程。',frappe.PermissionError)
    if bedside not in (0,1,'0','1'):frappe.throw('床旁视图参数无效。')
    if bedside in (1,'1') and not task_context_matches(doc,order,patient or doc.patient,encounter_key or actual or '',selected_orders):
        frappe.throw('请核对明确属于本次住院的床旁治疗任务。',frappe.PermissionError)
    value=board.get_context(doc.name);value['visit']=visit_identity(doc,order)
    value['episodes']=linked_episodes(doc.rehab_order,doc.patient,actual)
    value['episode']=run.episode if run else episode or (value['episodes'][0]['name'] if len(value['episodes'])==1 else None)
    if run:value['visit']['key']=run.encounter_key;value['visit']['name']=run.encounter_key[3:]
    value['responsible_name']=staff_name(doc.assigned_to);value['current_user_name']=staff_name(frappe.session.user)
    # Receipt is an existing, locked scheduling action. Display the exact
    # preflight error but do not persist a claim or infer that treatment began.
    qualification=dict(available=False,passed=False,reason='当前岗位仅可查看任务。')
    if doc.assigned_to==frappe.session.user and 'Rehab Therapist' in business_functions():
        messages=list(getattr(frappe.local,'message_log',[]) or [])
        try:
            if not order:frappe.throw('医嘱来源不可完整读取。')
            scheduling._therapist(doc.assigned_to,order)
            qualification=dict(available=True,passed=True,reason='当前资质与排班核验通过；领取时重新核验。')
        except (frappe.ValidationError,frappe.PermissionError) as error:
            qualification=dict(available=True,passed=False,reason=str(error))
        finally:frappe.local.message_log=messages
    value['qualification']=qualification
    value['capabilities']['can_accept']=bool(value['capabilities']['can_accept'] and qualification['passed'])
    value['preflight_notice']='本页读取任务、医嘱及位置来源，进入页面不代表已完成现场身份或风险核验；签到不能替代治疗前二次核对。'
    return value


@business_whitelist(methods=['POST'])
@atomic
def claim(name,expected_modified,note='',patient='',encounter_key='',episode=''):
    access();note=text(note,'领取交接说明',2000)
    # Recheck caller-provided context before the locked original write API.
    get_task(name,patient,encounter_key,episode)
    result=scheduling.change_task(name,'accept',expected_modified,reason=note)
    return dict(task=result['task'],billing_created=False,treatment_started=False)


@business_whitelist(methods=['POST'])
def bedside_entry(patient,encounter_key,date=None,episode='',task=''):
    access()
    from rehab.patient_episode_rules import context
    try:reference=context(encounter_key)
    except ValueError:frappe.throw('请选择明确的本次住院。')
    if reference['kind']!='Inpatient Record':frappe.throw('床旁入口须关联明确的本次住院。')
    data=get_tasks(date=date,patient=patient,encounter_key=encounter_key,episode=episode,care_setting='Bedside',scope='visible')
    if task:
        chosen=get_task(task,patient,encounter_key,episode,bedside=1)
        if str(chosen['task']['starts_at'])[:10]!=data['date']:frappe.throw('任务不属于所选床旁日期，请重新查询。')
    return dict(patient=patient,encounter_key=encounter_key,episode=episode or None,date=data['date'],
        task=task or (data['rows'][0]['name'] if data['total']==1 else None),total=data['total'])

"""Order-scoped courses, mandatory milestones and immutable observation records."""
from rehab.function_access import business_whitelist, business_functions
import json
import frappe
from frappe.utils import get_datetime,get_system_timezone,now_datetime,sanitize_html
from rehab.assessment_api import _assignee,_can_assign,_query_for,_visible_link
from rehab.assessment_rules import digest,validate_note
from rehab.care_catalog import can_review,check_version,require_access,requires_tcm_record,rule
from rehab.care_rules import care_operation
from rehab.course_rules import (NODE_FIELDS,ROLES,VITALS,default_nodes,evaluation_digest,json_value,
    node_definition,normalize_nodes,normalize_observations)
from rehab.scheduling_writes import controlled_write
from rehab.state import content_digest

COURSE='Rehab Care Course';EVALUATION='Rehab Course Evaluation';EVENT='Rehab Course Event'
IDENTITY=('rehab_order','patient','patient_name','company','department','therapy_type','care_setting','created_by')
COURSE_FIELDS=('name',*IDENTITY,'status','baseline_completed_count','session_count','continuation_reason','clinical_reference',
    'activated_by','activated_at','review_note','current_task','closed_by','closed_at','close_reason','modified')
EVALUATION_FIELDS=('name','care_course','node_key','patient','company','recorded_by','status','observed_at','assessment_task',
    'clinical_summary','adverse_event','adverse_notes','submitted_at','cancel_reason','cancelled_by','cancelled_at','modified','signature_status')


def course_query(user=None):
    user=user or frappe.session.user
    if user=='Guest':return '1=0'
    try:
        return f'`tab{COURSE}`.rehab_order in ({_query_for("Rehab Order",user)}) and `tab{COURSE}`.patient in ({_query_for("Patient",user)}) and `tab{COURSE}`.company in ({_query_for("Company",user)})'
    except frappe.PermissionError:return '1=0'


def course_permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    user=user or frappe.session.user;action=ptype or permission_type or 'read'
    return bool(user!='Guest' and action in ('read','select','print','report') and
        all(_visible_link(dt,doc.get(key),user) for dt,key in (('Rehab Order','rehab_order'),('Patient','patient'),('Company','company'))))


def child_query(doctype,user=None):
    try:return f'`tab{doctype}`.care_course in ({_query_for(COURSE,user or frappe.session.user)})'
    except frappe.PermissionError:return '1=0'
def evaluation_query(user=None):return child_query(EVALUATION,user)
def event_query(user=None):return child_query(EVENT,user)
def child_permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    user=user or frappe.session.user
    return (ptype or permission_type or 'read') in ('read','select','print','report') and _visible_link(COURSE,doc.get('care_course'),user)


def _read(name):
    require_access()
    if not isinstance(name,str) or not name or len(name)>140:frappe.throw('疗程编号无效。')
    doc=frappe.get_doc(COURSE,name);doc.check_permission('read')
    if not course_permission(doc,'read'):frappe.throw('无权查看该疗程。',frappe.PermissionError)
    return doc


def _locked(name,expected_modified=None):
    original=_read(name)
    from rehab.scheduling_api import _order,_lock_people
    order=_order(original.rehab_order,lock=True);_lock_people(original.patient,[r.assigned_to for r in original.nodes])
    doc=frappe.get_doc(COURSE,name,for_update=True)
    if expected_modified is not None:check_version(doc,expected_modified)
    return doc,order


def _total_completed(order,lock=False):
    if not lock:return frappe.db.count('Rehab Treatment Task',{'rehab_order':order,'status':'Completed'})
    return len(frappe.db.sql("select name from `tabRehab Treatment Task` where rehab_order=%s and status='Completed' for update",(order,)))


def progress(doc,lock=False):
    rows=frappe.db.sql('select t.name,r.actual_end from `tabRehab Treatment Task` t join `tabRehab Clinical Record` r '
        "on r.treatment_task=t.name and r.kind='TCM' and r.status='Submitted' and r.docstatus=1 "
        "where r.care_course=%s and t.status='Completed' order by r.actual_end,t.name"+(' for update' if lock else ''),(doc.name,),as_dict=True)
    if len({r.name for r in rows})!=len(rows):frappe.throw('疗程执行关联不唯一，请核对记录。')
    return {'completed':len(rows),'remaining':max(0,doc.session_count-len(rows)),
        'last_end':max((get_datetime(r.actual_end) for r in rows),default=None)}


def _node(doc,key):
    row=next((row for row in doc.nodes if row.node_key==key),None)
    if not row:frappe.throw('该评估节点不属于当前疗程。')
    return row


def _completed_evaluations(doc,lock=False):
    rows=(frappe.db.sql(f"select name,node_key,submitted_at,observed_at from `tab{EVALUATION}` where care_course=%s and status='Submitted' and docstatus=1 for update",(doc.name,),as_dict=True)
        if lock else frappe.get_all(EVALUATION,filters={'care_course':doc.name,'status':'Submitted','docstatus':1},
            fields=['name','node_key','submitted_at','observed_at'],limit_page_length=30))
    if len({r.node_key for r in rows})!=len(rows):frappe.throw('同一节点存在重复归档，请核对记录。')
    return {r.node_key:r for r in rows}


def _snapshot(doc):return {key:doc.get(key) for key in ('status','current_task','activated_by','activated_at','closed_by','closed_at','close_reason')}


def _event(doc,action,before=None,reason='',evaluation=None):
    with care_operation('course_event'):
        frappe.get_doc({'doctype':EVENT,'care_course':doc.name,'action':action,'actor':frappe.session.user,'event_time':now_datetime(),
            'reason':reason,'evaluation':evaluation,'before_snapshot':json.dumps(before or {},ensure_ascii=False,default=str),
            'after_snapshot':json.dumps(_snapshot(doc),ensure_ascii=False,default=str)}).insert(ignore_permissions=True)


def _save(doc,action,before=None,reason='',evaluation=None):
    with care_operation(action):doc.save(ignore_permissions=True)
    _event(doc,action,before,reason,evaluation)


def _policy(doc):
    return {'schema':'rehab-care-course-v1','rehab_order':doc.rehab_order,'order_digest':doc.order_digest,
        'baseline_completed_count':doc.baseline_completed_count,'session_count':doc.session_count,
        'activated_by':doc.activated_by,'activated_at':str(doc.activated_at or ''),'review_note':doc.review_note or '',
        'continuation_reason':doc.continuation_reason or '', 'clinical_reference':doc.clinical_reference,
        'nodes':[node_definition(row) for row in doc.nodes]}


def _check_policy(doc,order):
    if not doc.policy_snapshot or digest(json.loads(doc.policy_snapshot))!=doc.policy_digest or json.loads(doc.policy_snapshot)!=_policy(doc):
        frappe.throw('疗程节点策略摘要校验失败。')
    if doc.order_digest!=order.order_digest or order.order_digest!=content_digest(order):frappe.throw('疗程关联医嘱内容已变更，不能继续执行。')


def _eligible(order,nodes):
    for row in nodes:
        _assignee(row['assigned_to'],row['assigned_role'],order.patient,order.company)
        if not _visible_link('Rehab Order',order.name,row['assigned_to']):
            frappe.throw('节点执行人须已具有该医嘱的业务读取权限；疗程派工不扩大患者或医嘱权限。',frappe.PermissionError)
        template=row.get('assessment_template')
        if template and not _visible_link('Patient Assessment Template',template):frappe.throw('无权使用节点量表。',frappe.PermissionError)


def _draft_plan(doc,order,nodes,clinical_reference,continuation_reason):
    if order.status not in ('Pending Review','Awaiting Signature','Authorized') or order.order_digest!=content_digest(order):
        frappe.throw('请先提交并冻结康复医嘱内容，再建立疗程。')
    if not requires_tcm_record(order.company,order.therapy_type):frappe.throw('该项目尚未纳入已发布的中医专项记录管理。')
    baseline=_total_completed(order.name,lock=True);remaining=order.sessions_planned-baseline
    if remaining<1:frappe.throw('医嘱计划次数已完成，不能再建立待执行疗程。')
    values=rule(normalize_nodes,nodes,remaining);_eligible(order,values)
    doc.baseline_completed_count=baseline;doc.session_count=remaining;doc.order_digest=order.order_digest
    doc.clinical_reference=sanitize_html(rule(validate_note,clinical_reference or '', '疗程节点设置依据',maximum=4000))
    doc.continuation_reason=sanitize_html(rule(validate_note,continuation_reason or '', '接续疗程说明',required=baseline>0,maximum=2000))
    doc.set('nodes',[])
    for row in values:doc.append('nodes',{**row,'required_vitals':json.dumps(row['required_vitals'],ensure_ascii=False)})


@business_whitelist()
def get_options(rehab_order):
    require_access()
    from rehab.scheduling_api import _order
    order=_order(rehab_order);assignees=[]
    if _can_assign():
        for user in frappe.get_all('User',filters={'enabled':1,'user_type':'System User'},fields=['name','full_name'],limit_page_length=5000):
            roles=set(business_functions(user.name))
            if not roles.intersection(ROLES) or not all(_visible_link(dt,name,user.name) for dt,name in
                (('Patient',order.patient),('Company',order.company),('Rehab Order',order.name))):continue
            assignees.extend({'name':user.name,'full_name':user.full_name,'role':role} for role in ROLES if role in roles)
    remaining=order.sessions_planned-_total_completed(order.name)
    default=next((r for r in assignees if r['name']==frappe.session.user),assignees[0] if assignees else {})
    return {'assignees':assignees,'templates':frappe.get_list('Patient Assessment Template',fields=['name'],limit_page_length=500),
        'vitals':[{'key':k,'label':v[0],'unit':v[1]} for k,v in VITALS.items()],
        'default_nodes':default_nodes(remaining,default.get('name',''),default.get('role','Rehab Physician')) if remaining>0 else [],
        'remaining_sessions':max(0,remaining),'baseline_completed':_total_completed(order.name),'can_plan':_can_assign(),
        'is_tcm_project':requires_tcm_record(order.company,order.therapy_type),
        'server_time':str(now_datetime()),'timezone':get_system_timezone()}


def _result(doc):
    counts=progress(doc);evaluations=_completed_evaluations(doc)
    meta=frappe.get_list(EVALUATION,filters={'care_course':doc.name},fields=['name','node_key','status','observed_at','submitted_at','recorded_by'],
        order_by='creation asc',limit_page_length=100)
    doc.apply_fieldlevel_read_permissions()
    return {'course':{k:doc.get(k) for k in COURSE_FIELDS},'nodes':[node_definition(row) for row in doc.nodes],
        'progress':counts,'evaluations':meta,'capabilities':{'can_edit':doc.status=='Draft' and _can_assign(),
        'can_activate':doc.status=='Draft' and can_review('TCM'),'can_close':doc.status=='Active' and can_review('TCM')},
        'node_states':{r.node_key:{'complete':r.node_key in evaluations,'ready':doc.status=='Active' and
            counts['completed']==(r.session_number if r.stage=='Final' else r.session_number-1),
            'can_evaluate':doc.status=='Active' and r.node_key not in evaluations and r.assigned_to==frappe.session.user and r.assigned_role in business_functions()}
            for r in doc.nodes}}


@business_whitelist()
def get_context(rehab_order):
    require_access()
    from rehab.scheduling_api import _order
    order=_order(rehab_order)
    names=frappe.get_list(COURSE,filters={'rehab_order':order.name},fields=['name'],order_by='creation desc',limit_page_length=50)
    return {'order':{key:order.get(key) for key in ('name','patient','patient_name','company','therapy_type','sessions_planned','status')},
        'courses':[_result(_read(row.name)) for row in names],'can_plan':_can_assign(),
        'ca_connected':False,'basis':'节点评估是院内记录，不替代真实 CA 签章，也不产生治疗或收费。'}


@business_whitelist(methods=['POST'])
@controlled_write
def create_course(rehab_order,nodes,clinical_reference='',continuation_reason='',request_id=None):
    require_access()
    if not _can_assign():frappe.throw('仅康复医生或管理者可建立疗程。',frappe.PermissionError)
    from rehab.scheduling_api import _order,_lock_people
    order=_order(rehab_order,lock=True);_lock_people(order.patient,[])
    request=rule(validate_note,request_id or '', '建立疗程请求编号',required=True,maximum=140)
    nodes=rule(json_value,nodes,list,'疗程节点')
    key=digest([frappe.session.user,order.name,request]);payload=digest([nodes,clinical_reference,continuation_reason])
    matches=frappe.db.sql(f'select name,request_payload_digest from `tab{COURSE}` where request_key=%s for update',(key,),as_dict=True)
    old=matches[0] if matches else None
    if old:
        if old.request_payload_digest!=payload:frappe.throw('相同请求编号的疗程内容不一致。')
        return {**_result(_read(old.name)),'reused':True}
    if frappe.db.sql(f"select name from `tab{COURSE}` where rehab_order=%s and status in ('Draft','Active') for update",(order.name,)):frappe.throw('该医嘱已有草稿或活动疗程，请先处理现有疗程。')
    doc=frappe.get_doc({'doctype':COURSE,'rehab_order':order.name,'patient':order.patient,'patient_name':order.patient_name,
        'company':order.company,'department':order.clinical_department,'therapy_type':order.therapy_type,'care_setting':order.care_setting,
        'status':'Draft','created_by':frappe.session.user,'request_key':key,'request_payload_digest':payload})
    _draft_plan(doc,order,nodes,clinical_reference,continuation_reason)
    with care_operation('course_create'):doc.insert(ignore_permissions=True)
    _event(doc,'course_create');return {**_result(doc),'reused':False}


@business_whitelist(methods=['POST'])
@controlled_write
def save_course(name,expected_modified,nodes,clinical_reference='',continuation_reason=''):
    require_access()
    if not _can_assign():frappe.throw('仅康复医生或管理者可编辑疗程草稿。',frappe.PermissionError)
    doc,order=_locked(name,expected_modified)
    if doc.status!='Draft':frappe.throw('已启用的疗程节点不能改写。')
    before=_snapshot(doc);_draft_plan(doc,order,nodes,clinical_reference,continuation_reason)
    _save(doc,'course_draft',before);return _result(doc)


@business_whitelist(methods=['POST'])
@controlled_write
def activate_course(name,expected_modified,review_note):
    require_access()
    if not can_review('TCM'):frappe.throw('疗程启用须由院内临床审核角色确认。',frappe.PermissionError)
    doc,order=_locked(name,expected_modified)
    if doc.status!='Draft':frappe.throw('只能启用疗程草稿。')
    if not (doc.clinical_reference or '').strip():frappe.throw('请先填写疗程节点设置依据。')
    if doc.baseline_completed_count!=_total_completed(order.name,lock=True):frappe.throw('草稿期间已有治疗完成，请重新保存并核对接续节点。')
    if order.status not in ('Pending Review','Awaiting Signature','Authorized') or doc.order_digest!=content_digest(order):frappe.throw('医嘱内容或状态已变更，不能启用此疗程。')
    # No historical or partly executed record is silently adopted into a new course.
    if frappe.db.sql("select r.name from `tabRehab Clinical Record` r join `tabRehab Treatment Task` t on t.name=r.treatment_task "
        "where r.rehab_order=%s and r.kind='TCM' and r.status in ('Draft','Submitted') and t.status!='Completed' limit 1 for update",(order.name,)):
        frappe.throw('存在尚未闭合的旧专项记录，请先按原流程处理；接续疗程不会补写历史节点。')
    _eligible(order,[node_definition(row) for row in doc.nodes])
    before=_snapshot(doc);doc.status='Active';doc.activated_by=frappe.session.user;doc.activated_at=now_datetime()
    doc.review_note=rule(validate_note,review_note,'疗程审核说明',required=True,maximum=2000)
    doc.policy_snapshot=json.dumps(_policy(doc),ensure_ascii=False,sort_keys=True);doc.policy_digest=digest(_policy(doc))
    _save(doc,'course_activate',before,doc.review_note);return _result(doc)


def _active(order,lock=True):
    rows=frappe.db.sql(f"select name from `tab{COURSE}` where rehab_order=%s and status='Active' limit 2"+(' for update' if lock else ''),(order,),as_dict=True)
    if len(rows)!=1:frappe.throw('该中医医嘱须先由医师建立并启用一个疗程，确认必需评估节点后再执行。')
    return frappe.get_doc(COURSE,rows[0].name,for_update=lock)


def assert_task_gate(task,actual_start=None,reserve=False,record=None):
    if not requires_tcm_record(task.company,task.therapy_type):return None
    # Retain pre-upgrade clinical facts and unsigned legacy drafts; never backfill
    # their signed payload or claim that missing historical milestones existed.
    if record is not None and not record.get('record_schema'):return None
    from rehab.scheduling_api import _order
    order=_order(task.rehab_order,lock=True);doc=_active(order.name);_check_policy(doc,order)
    if record is not None and (record.get('care_course')!=doc.name):frappe.throw('执行记录与当前疗程不一致。')
    if doc.current_task and doc.current_task!=task.name:frappe.throw('本疗程尚有一项执行记录未闭合，请先完成或按原因处理前一治疗任务。')
    counts=progress(doc,lock=True);index=counts['completed']+1
    if index>doc.session_count:frappe.throw('本疗程计划次数已完成。')
    if record is not None and record.get('course_session_index')!=index:frappe.throw('执行记录的疗程次序已改变，请核对。')
    completed=_completed_evaluations(doc,lock=True)
    required=[row for row in doc.nodes if row.stage!='Final' and row.session_number<=index]
    for node in required:
        result=completed.get(node.node_key)
        if not result:frappe.throw(f'请先完成必需疗程节点：{node.node_label}。')
        evaluation=frappe.get_doc(EVALUATION,result.name,for_update=True)
        if evaluation.content_digest!=evaluation_digest(evaluation):frappe.throw('已归档节点评估摘要校验失败。')
        if actual_start and get_datetime(actual_start)<get_datetime(evaluation.submitted_at):
            frappe.throw('实际开始时间早于必需节点评估的确认时间，不能以事后补录代替操作前评估。')
    if actual_start and counts['last_end'] and get_datetime(actual_start)<counts['last_end']:frappe.throw('本次执行早于前次已完成治疗结束时间，请核对疗程次序。')
    if reserve and not doc.current_task:
        before=_snapshot(doc);doc.current_task=task.name;_save(doc,'course_hold',before,'保留本次实际执行位置')
    return {'course':doc.name,'session_index':index}


def release_task(task):
    rows=frappe.db.sql(f"select name from `tab{COURSE}` where current_task=%s and status='Active' for update",(task.name,),as_dict=True)
    for row in rows:
        doc=frappe.get_doc(COURSE,row.name,for_update=True);before=_snapshot(doc);doc.current_task=None
        _save(doc,'course_release',before,'治疗任务已闭合：'+task.status)


def release_cancelled_record(record):
    if not record.get('care_course') or record.kind!='TCM':return
    doc=frappe.get_doc(COURSE,record.care_course,for_update=True)
    if doc.current_task==record.treatment_task:
        before=_snapshot(doc);doc.current_task=None;_save(doc,'course_release',before,'执行草稿已取消，保留原记录及原因')


def _evaluation(name):
    require_access();doc=frappe.get_doc(EVALUATION,name);doc.check_permission('read');_read(doc.care_course)
    return doc


def _evaluation_result(doc):
    course=_read(doc.care_course);node=_node(course,doc.node_key);doc.apply_fieldlevel_read_permissions()
    return {'evaluation':{k:doc.get(k) for k in EVALUATION_FIELDS},'node':json.loads(doc.node_snapshot),
        'observations':json.loads(doc.observations_json),'assessment':json.loads(doc.assessment_snapshot or '{}'),
        'can_edit':course.status=='Active' and doc.status=='Draft' and doc.recorded_by==frappe.session.user and node.assigned_role in business_functions()}


@business_whitelist()
def get_evaluation(name):return _evaluation_result(_evaluation(name))


def _node_access(doc,node):
    if doc.status!='Active':frappe.throw('该疗程当前不能填写节点评估。')
    if node.assigned_to!=frappe.session.user or node.assigned_role not in business_functions():frappe.throw('仅节点指定的相应角色执行人可以评估。',frappe.PermissionError)
    counts=progress(doc,lock=True);expected=node.session_number if node.stage=='Final' else node.session_number-1
    if counts['completed']!=expected:frappe.throw('尚未到达该评估节点，或已越过其执行位置，请核对疗程进度。')
    return counts


@business_whitelist(methods=['POST'])
@controlled_write
def create_evaluation(care_course,node_key):
    doc,order=_locked(care_course);node=_node(doc,node_key);_node_access(doc,node);_check_policy(doc,order)
    found=frappe.db.sql(f'select name from `tab{EVALUATION}` where record_key=%s for update',(digest([doc.name,node.node_key]),),as_dict=True)
    old=found[0].name if found else None
    if old:return {**_evaluation_result(_evaluation(old)),'reused':True}
    value=frappe.get_doc({'doctype':EVALUATION,'care_course':doc.name,'node_key':node.node_key,'patient':doc.patient,'company':doc.company,
        'recorded_by':frappe.session.user,'status':'Draft','record_key':digest([doc.name,node.node_key]),
        'node_snapshot':json.dumps(node_definition(node),ensure_ascii=False,sort_keys=True),
        'observations_json':json.dumps(normalize_observations({},node_definition(node)),ensure_ascii=False,sort_keys=True),
        'assessment_snapshot':'{}','signature_status':'Not Connected'})
    with care_operation('evaluation_create'):value.insert(ignore_permissions=True)
    _event(doc,'evaluation_create',evaluation=value.name);return {**_evaluation_result(value),'reused':False}


def _assessment(node,name,course,earliest,complete):
    if not name:
        if complete and node.assessment_template:frappe.throw('该节点须关联已归档的指定量表评估。')
        return {}
    from rehab.assessment_api import _read_task
    task=_read_task(name,lock=True)
    from rehab.clinical_v8_reports import assert_usable
    assert_usable(task)
    from rehab.protocol_permissions import fields_allowed
    if not fields_allowed('Rehab Assessment Task',{'inpatient_record','patient_encounter','assessed_at'}):
        frappe.throw('缺少评估就诊关联或实际时间的读取权限，不能核对节点来源。',frappe.PermissionError)
    if task.patient!=course.patient or task.company!=course.company or task.stage!=node.stage:
        frappe.throw('所选量表的患者、机构或初中末阶段与节点不一致。')
    if node.assessment_template and task.assessment_template!=node.assessment_template:frappe.throw('所选量表不符合该节点的必需量表设置。')
    if task.status!='Completed' or task.docstatus!=1 or not task.submitted_at or get_datetime(task.submitted_at)<earliest:
        frappe.throw('须使用到达本节点后已提交归档的量表评估。')
    if task.get('inpatient_record'):
        if not fields_allowed('Rehab Order',{'inpatient_record'}):frappe.throw('缺少医嘱住院关联读取权限。',frappe.PermissionError)
        if frappe.db.get_value('Rehab Order',course.rehab_order,'inpatient_record')!=task.inpatient_record:
            frappe.throw('量表评估与疗程医嘱须关联同一次住院。')
    if task.get('assessed_at') and get_datetime(task.assessed_at)<earliest:
        frappe.throw('量表实际评估时间早于本节点，不能仅以较晚的归档时间作为节点评估。')
    return {key:task.get(key) for key in ('name','assessment_template','template_digest','stage','total_score','scale_min','scale_max','conclusion','recommendations','submitted_by','submitted_at')}


@business_whitelist(methods=['POST'])
@controlled_write
def save_evaluation(name,expected_modified,observations,observed_at=None,clinical_summary='',adverse_event=None,adverse_notes='',assessment_task=None,submit=0):
    original=_evaluation(name);course,order=_locked(original.care_course);node=_node(course,original.node_key)
    counts=_node_access(course,node);_check_policy(course,order)
    doc=frappe.get_doc(EVALUATION,name,for_update=True);check_version(doc,expected_modified)
    if doc.status!='Draft' or doc.docstatus or doc.recorded_by!=frappe.session.user:frappe.throw('该评估记录已冻结或不属于当前执行人。',frappe.PermissionError)
    if submit not in (0,1,'0','1',False,True):frappe.throw('评估提交选项无效。')
    complete=submit in (1,'1',True);values=rule(normalize_observations,observations,node_definition(node),complete=complete)
    observed=rule(get_datetime,observed_at) if observed_at else None
    earliest=counts['last_end'] or get_datetime(course.activated_at)
    if complete and not observed:frappe.throw('提交前须填写本次实际观察时间。')
    if observed and (observed.tzinfo is not None or observed<earliest or observed>now_datetime()):frappe.throw('观察时间须为站点本地时间，不早于本节点开始且不晚于当前时间。')
    summary=sanitize_html(rule(validate_note,clinical_summary or '', '节点评估与疗效结论',required=complete,maximum=4000))
    if adverse_event not in (None,'','No','Yes') or (complete and adverse_event not in ('No','Yes')):frappe.throw('请明确记录节点是否发现不良事件。')
    notes=sanitize_html(rule(validate_note,adverse_notes or '', '不良事件与处置',required=complete and adverse_event=='Yes',maximum=4000))
    assessment=_assessment(node,assessment_task,course,earliest,complete)
    doc.observations_json=json.dumps(values,ensure_ascii=False,sort_keys=True);doc.observed_at=observed
    doc.clinical_summary=summary;doc.adverse_event=adverse_event or None;doc.adverse_notes=notes
    doc.assessment_task=assessment_task or None;doc.assessment_snapshot=json.dumps(assessment,ensure_ascii=False,sort_keys=True,default=str)
    with care_operation('evaluation_submit' if complete else 'evaluation_save'):
        if complete:
            doc.status='Submitted';doc.submitted_at=now_datetime();doc.content_digest=evaluation_digest(doc)
            doc.flags.ignore_permissions=True;doc.submit()
        else:doc.save(ignore_permissions=True)
    _event(course,'evaluation_submit' if complete else 'evaluation_save',evaluation=doc.name)
    return _evaluation_result(doc)


@business_whitelist(methods=['POST'])
@controlled_write
def cancel_evaluation(name,expected_modified,reason):
    original=_evaluation(name);course,order=_locked(original.care_course)
    if original.recorded_by!=frappe.session.user and not _can_assign():frappe.throw('仅记录人、康复医生或管理者可取消未提交评估。',frappe.PermissionError)
    doc=frappe.get_doc(EVALUATION,name,for_update=True);check_version(doc,expected_modified)
    if doc.status!='Draft' or doc.docstatus:frappe.throw('仅未提交节点评估可以取消。')
    doc.cancel_reason=rule(validate_note,reason,'取消原因',required=True,maximum=2000)
    doc.cancelled_by=frappe.session.user;doc.cancelled_at=now_datetime();doc.status='Cancelled';doc.record_key=None
    with care_operation('evaluation_cancel'):doc.save(ignore_permissions=True)
    _event(course,'evaluation_cancel',reason=doc.cancel_reason,evaluation=doc.name);return _evaluation_result(doc)


@business_whitelist(methods=['POST'])
@controlled_write
def close_course(name,expected_modified,action,reason=''):
    require_access()
    if not can_review('TCM'):frappe.throw('疗程完成或终止须由临床审核角色确认。',frappe.PermissionError)
    doc,order=_locked(name,expected_modified)
    if action not in ('complete','terminate') or doc.status not in ('Draft','Active'):frappe.throw('该疗程当前不可执行所选关闭操作。')
    if doc.current_task:frappe.throw('本疗程仍有未闭合的实际执行任务，请先处理。')
    if frappe.db.sql(f"select name from `tab{EVALUATION}` where care_course=%s and status='Draft' for update",(doc.name,)):frappe.throw('仍有节点评估草稿，请先提交或按原因取消。')
    reason=rule(validate_note,reason,'疗程总结或终止原因',required=True,maximum=4000)
    if action=='complete':
        if doc.status!='Active':frappe.throw('疗程草稿不能标记已完成。')
        _check_policy(doc,order);counts=progress(doc,lock=True);completed=_completed_evaluations(doc,lock=True)
        if counts['completed']!=doc.session_count:frappe.throw('计划治疗次数尚未全部完成，不能完成疗程。')
        for node in doc.nodes:
            row=completed.get(node.node_key)
            if not row:frappe.throw('必需节点评估缺失，不能完成疗程：'+node.node_label)
            item=frappe.get_doc(EVALUATION,row.name,for_update=True)
            if item.content_digest!=evaluation_digest(item):frappe.throw('已归档节点评估摘要校验失败。')
    before=_snapshot(doc);doc.status='Completed' if action=='complete' else 'Terminated'
    doc.closed_by=frappe.session.user;doc.closed_at=now_datetime();doc.close_reason=sanitize_html(reason)
    _save(doc,'course_complete' if action=='complete' else 'course_terminate',before,reason);return _result(doc)


@business_whitelist()
def get_events(care_course):
    doc=_read(care_course)
    return {'events':frappe.get_list(EVENT,filters={'care_course':doc.name},fields=['action','actor','event_time','reason','evaluation'],
        order_by='creation asc',limit_page_length=500)}


@business_whitelist()
def get_comparison(care_course):
    doc=_read(care_course);completed=_completed_evaluations(doc);points=[]
    for node in doc.nodes:
        row=completed.get(node.node_key)
        if not row:continue
        item=_evaluation(row.name)
        if item.content_digest!=evaluation_digest(item):frappe.throw('节点评估摘要校验失败。')
        result=_evaluation_result(item);pain=result['observations'].get('pain')
        points.append({'node_label':node.node_label,'stage':node.stage,'evaluation':item.name,'observed_at':item.observed_at,
            'assessment':{key: result.get('assessment', {}).get(key) for key in ('name','template_digest')},
            'pain':pain,'vitals':result['observations']['vitals'],'clinical_summary':item.clinical_summary,'adverse_event':item.adverse_event})
    return {'points':points,'vitals':[{'key':k,'label':v[0],'unit':v[1]} for k,v in VITALS.items()],
        'basis':'按同一疗程节点展示实际记录。不同疼痛方法不换算，也不自动判定疗效。'}

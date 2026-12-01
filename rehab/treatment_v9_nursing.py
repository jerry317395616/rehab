"""Nursing responsibilities, observations and actual recipient handover evidence."""
from rehab.function_access import business_whitelist
import json
from datetime import timedelta
from html import escape

import frappe
from frappe.utils import now_datetime, nowdate, get_datetime

from rehab import treatment_v9_store as S
from rehab import nursing_api as N
from rehab import nursing_workbench_api as W
from rehab import scheduling_api as T
from rehab.assessment_rules import digest
from rehab.patient_portal_rules import canonical
from rehab.protocol_permissions import fields_allowed
from rehab.treatment_v9_nursing_rules import observation, handover_step, unique_workload

ACTIONS = {'nursing_check', 'nursing_observation_save', 'nursing_observation_submit', 'nursing_handover',
           'nursing_handover_accept', 'nursing_handover_review', 'nursing_handover_recheck', 'nursing_print',
           'nursing_observation_delete','nursing_assign','nursing_replace','nursing_close',
           'nursing_record_create','nursing_record_save','nursing_record_submit','nursing_record_cancel','nursing_sheet_print','nursing_sheet_void'}


def _person(user):
    return frappe.db.get_value('User', user, 'full_name') or '姓名未登记'


def _own(doc):
    if doc.assigned_to != frappe.session.user or 'Rehab Nurse' not in S.roles():
        S.deny('仅本次指定护士本人可登记护理观察和发起交接。')


def _scope(name, lock=False):
    doc = W.nursing_source(name)
    if lock:
        frappe.db.sql('select name from tabPatient where name=%s for update', (doc.patient,))
        doc = frappe.get_doc(N.TASK, doc.name, for_update=True)
    parent, order = W.sources(doc)
    from rehab.treatment_hold_rules import order_encounter
    encounter = order_encounter(order)
    S.context(doc.patient, encounter)
    return doc, parent, order, encounter


def read_handoff_source(doc):
    """Single-record recipient access; does not grant general nursing/task access."""
    if doc.kind != 'NursingHandoff' or doc.source_doctype != N.TASK:
        S.deny()
    actor = frappe.session.user
    if actor not in (doc.author, doc.responsible, doc.reviewer) and not S.manager():
        S.deny('仅当前明确的交接责任人可读取此病例交接。')
    if not S.can_write() or not frappe.db.get_value('User', actor, 'enabled'):
        S.deny()
    if actor == doc.responsible and not S.clinical():
        S.deny('当前接收人的临床专业岗位已撤回。')
    required = {N.TASK: set(N.PUBLIC), T.TASK: {'name','patient','company','rehab_order','therapy_type','assigned_to','starts_at','ends_at','status','room'},
                'Rehab Order': {'patient','company','therapy_type','status','inpatient_record','patient_encounter','modified'},
                'Patient': {'patient_name'}}
    if not all(fields_allowed(dt, keys) for dt, keys in required.items()):
        S.deny('交接来源必要字段权限不完整。')
    nursing = frappe.get_doc(N.TASK, doc.source_name)
    parent = frappe.get_doc(T.TASK, nursing.treatment_task)
    # An explicitly named recipient may read this bound handoff even when not
    # the original order reviewer. General order and nursing permissions remain
    # unchanged; field rights, current patient/visit scope and all bindings are
    # checked here before returning the limited handoff projection.
    order = frappe.get_doc('Rehab Order', nursing.rehab_order)
    from rehab.treatment_hold_rules import order_encounter
    encounter = order_encounter(order)
    if (nursing.patient,nursing.company,encounter) != (doc.patient,doc.company,doc.encounter_key):
        S.deny('交接不属于当前患者、机构或就诊。')
    if any(nursing.get(k) != parent.get(k) or nursing.get(k) != order.get(k) for k in ('patient','company')) or parent.rehab_order != order.name or nursing.rehab_order != order.name or nursing.therapy_type != parent.therapy_type or parent.therapy_type != order.therapy_type:
        S.deny('护理来源关联已不一致。')
    S.context(doc.patient, encounter)
    value = json.loads(doc.content_json)
    if value.get('task') != nursing.name:
        S.deny('交接内容与绑定护理任务不一致。')
    if value.get('observation'):
        original = frappe.get_doc(S.RECORD, value['observation'])
        if original.kind != 'NursingObservation' or original.source_doctype != N.TASK or original.source_name != nursing.name or original.patient != doc.patient or original.company != doc.company or original.encounter_key != doc.encounter_key or original.status != 'Completed' or digest(json.loads(original.content_json)) != original.content_digest:
            S.deny('原护理观察来源未完成核验。')
    return nursing, order, encounter


def _handoff_value(doc):
    read_handoff_source(doc)
    actor = frappe.session.user
    value = S.public(doc)
    value.update(can_accept=doc.status == 'Pending' and actor == doc.responsible,
                 can_review=doc.status == 'Accepted' and actor == doc.responsible and actor != doc.author and S.clinical(),
                 can_recheck=doc.status == 'Reviewed' and actor == doc.author and 'Rehab Nurse' in S.roles(),
                 events=S.history(doc))
    return value


def _task_handoffs(name):
    return S.records(['NursingHandoff'], {'source_doctype': N.TASK, 'source_name': name}, limit=2000)['rows']


def _episode_orders(filters):
    episode = filters.get('patient_episode') or filters.get('episode')
    if not episode:
        encounter=filters.get('encounter')
        if not encounter or encounter=='current':return None
        if not filters.get('patient'):frappe.throw('按就诊查看护理须明确患者。')
        visit=S.context(filters['patient'],encounter)
        query={'patient':filters['patient'],'company':visit.company,
               'inpatient_record' if encounter.startswith('ip:') else 'patient_encounter':encounter[3:]}
        names=frappe.get_list('Rehab Order',filters=query,pluck='name',limit_page_length=2001)
        if len(names)>2000:frappe.throw('本次就诊医嘱过多，请按疗程查询。')
        return set(names)
    if not filters.get('patient') or not filters.get('encounter'):
        frappe.throw('按疗程查看护理须同时明确患者及本次就诊。')
    from rehab.patient_episode_api import selected_sources
    return set(selected_sources(episode,filters['patient'],filters['encounter'])['sources']['orders'])


def _list_private(kinds, filters, page):
    query = {k: filters[k] for k in ('patient','company','encounter') if filters.get(k)}
    values = S.records(kinds, query, limit=2000)['rows']
    start = filters.get('starts_on') or filters.get('date') or nowdate()
    end = filters.get('ends_on') or start
    if get_datetime(end) < get_datetime(start) or (get_datetime(end)-get_datetime(start)).days > 30:
        frappe.throw('护理查询须选择不超过31天的日期范围。')
    selected = []
    episode_orders = _episode_orders(filters)
    for row in values:
        if filters.get('department') and frappe.db.get_value(N.TASK,row['source_name'],'department')!=filters['department']:
            continue
        if filters.get('status') and row['status']!=filters['status']:
            continue
        if row['kind']=='NursingObservation' and row['status']=='Cancelled' and not filters.get('status'):
            continue
        if episode_orders is not None and frappe.db.get_value(N.TASK,row['source_name'],'rehab_order') not in episode_orders:
            continue
        at = row['content'].get('observed_at') or row['content'].get('occurred_at') or row['creation']
        if not start <= str(at)[:10] <= end:
            continue
        if filters.get('scope', 'mine') == 'mine' and frappe.session.user not in (row.get('author'),row.get('responsible'),row.get('reviewer')):
            continue
        if filters.get('search') and filters['search'].casefold() not in ' '.join(str(row.get(k) or '') for k in ('patient','patient_name','name','title')).casefold():
            continue
        if row['kind'] == 'NursingHandoff':
            row = _handoff_value(S.read(row['name']))
        row['nursing_task'] = row['source_name']
        selected.append(row)
    return dict(rows=selected[(page-1)*20:page*20], total=len(selected), page=page, has_more=page*20<len(selected))


def queue(filters, page):
    view = filters.get('view', 'all')
    if view in ('observations','handovers'):
        return _list_private(['NursingObservation' if view == 'observations' else 'NursingHandoff'], filters, page)
    if view == 'workload':
        return workload(filters)
    args = {k: v for k, v in filters.items() if k in ('date','scope','search','company','department','patient','therapy_type','assigned_to','care_setting','treatment_status')}
    if not args.get('scope') and S.manager():args['scope']='visible'
    args['date'] = filters.get('starts_on') or args.get('date') or nowdate()
    args['end_date'] = filters.get('ends_on') or args['date']
    args['view'] = view
    episode_orders = _episode_orders(filters)
    if episode_orders is None:
        value = W.get_queue(**args, page=page)
    else:
        rows=[]
        for index in range(1,101):
            part=W.get_queue(**args,page=index)
            rows.extend(r for r in part['tasks'] if r.rehab_order in episode_orders)
            if not part['has_more']:
                break
        else:frappe.throw('护理来源过多，请缩小查询范围。')
        value=dict(part,tasks=rows[(page-1)*20:page*20],total=len(rows),matched=len(rows),page=page,has_more=page*20<len(rows))
    for row in value['tasks']:
        row['assigned_name'] = _person(row.assigned_to)
    return dict(value, rows=value['tasks'],total=value.get('matched',value['total']))


def detail(name):
    messages = list(getattr(frappe.local, 'message_log', []) or [])
    try:
        task, parent, order, encounter = _scope(name)
        value = W.get_workspace(name)
        for record in value.get('records',[]):record['recorded_by_name']=_person(record.get('recorded_by'))
        value['events'] = W.get_events(name)['events']
        for row in value['events']:
            row['actor_name'] = _person(row['actor'])
        values = S.records(['NursingObservation'], {'source_doctype':N.TASK,'source_name':name}, limit=2000)
        value['observations'] = values['rows']
        value['assessments'] = _assessments(task.patient, encounter)
        value['workload'] = workload({'task':name,'starts_on':str(task.due_at)[:10]})
    except frappe.PermissionError:
        # An explicitly named physician recipient may read only this handover's bound source.
        frappe.local.message_log = messages
        candidates = _task_handoffs(name)
        if not candidates:
            raise
        handoff = S.read(candidates[0]['name'])
        task, order, encounter = read_handoff_source(handoff)
        parent = frappe.get_doc(T.TASK, task.treatment_task)
        value = dict(nursing={k:task.get(k) for k in N.PUBLIC}, task={k:parent.get(k) for k in
            ('name','patient','company','rehab_order','therapy_type','assigned_to','starts_at','ends_at','status','room')},
            order={k:order.get(k) for k in ('name','patient','company','therapy_type','status','modified')},
            identity=dict(patient=task.patient,patient_name=S.V.P.patient_doc(task.patient).patient_name),
            capabilities=dict(can_verify=False), events=[], observations=[], assessments=[],
            workload=dict(rows=[],summary=[],basis='本入口仅显示当前责任交接，不授予其他护理数据查询权限。'),
            his_connected=False)
    value['nursing']['assigned_name'] = _person(task.assigned_to)
    value['nursing']['checked_by_name'] = _person(task.checked_by) if task.checked_by else None
    value['handovers'] = [_handoff_value(S.read(row['name'])) for row in _task_handoffs(name)]
    value['encounter_key'] = encounter
    value['can_observe'] = task.assigned_to == frappe.session.user and 'Rehab Nurse' in S.roles()
    return value


def _assessments(patient, encounter):
    from rehab.clinical_v8_assessment import queue as assessment_queue, detail as assessment_detail
    if 'Rehab Nurse' not in S.roles():
        return []
    rows = []
    for page in range(1,101):
        part = assessment_queue({'patient':patient,'encounter':encounter,'view':'pending'}, page)
        for row in part['rows']:
            result = assessment_detail(row['name'])
            if result.get('editable_items'):
                rows.append(row)
        if not part.get('has_more'):
            return rows
    frappe.throw('协同评估过多，请按患者疗程查询。')


def workload(filters):
    args = {k:v for k,v in filters.items() if k in ('scope','company','department','patient','therapy_type','care_setting','search','assigned_to')}
    args.update(date=filters.get('starts_on') or filters.get('date') or nowdate(),end_date=filters.get('ends_on') or filters.get('starts_on') or filters.get('date') or nowdate(),view='all')
    if filters.get('task'):
        task = W.nursing_source(filters['task'])
        tasks = [task]
    else:
        # One bounded native projection, rather than rescanning every source
        # once for each twenty-row page. This helper is not an HTTP endpoint.
        tasks = W._queue(**args,all_rows=True)['tasks']
    result = []
    episode_orders = _episode_orders(filters)
    def append(kind,label,name,actor,at):
        if at and str(args['date']) <= str(at)[:10] <= str(args['end_date']):
            result.append(dict(kind=kind,label=label,name=name,actor_name=_person(actor),occurred_at=str(at),category=label))
    tasks=[W.nursing_source(source.name) for source in tasks if episode_orders is None or source.rehab_order in episode_orders]
    names=[task.name for task in tasks]
    observations=frappe.get_all(S.RECORD,filters={'kind':'NursingObservation','source_doctype':N.TASK,'source_name':['in',names or ['__none__']],'status':'Completed'},pluck='name',limit_page_length=2001)
    if len(observations)>2000:frappe.throw('护理观察来源过多，请缩小范围。')
    clinical=frappe.get_list('Rehab Clinical Record',filters={'nursing_task':['in',names or ['__none__']],'kind':'Nursing','status':'Submitted','docstatus':1},fields=['name','recorded_by','actual_end'],limit_page_length=2001)
    if len(clinical)>2000:frappe.throw('护理执行来源过多，请缩小范围。')
    parents={task.treatment_task for task in tasks}
    runs=frappe.get_all('Rehab Treatment Execution',filters={'treatment_task':['in',list(parents) or ['__none__']]},pluck='treatment_task',limit_page_length=2001)
    if len(runs)>2000:frappe.throw('治疗执行来源过多，请缩小范围。')
    for task in tasks:
        if task.checked_by and task.checked_at:
            append('Check','护理核对',task.name,task.checked_by,task.checked_at)
    for name in observations:
        # Every private observation retains its original per-source authority.
        row=S.V.quietly(lambda:S.read(name,kind='NursingObservation'))
        if row:append('Observation','护理观察',row.name,row.author,json.loads(row.content_json)['observed_at'])
    for row in clinical:append('NursingExecution','护理执行',row.name,row.recorded_by,row.actual_end)
    for name in set(runs):
        from rehab.execution_api import _read
        parent, order, run = _read(name)
        if run and run.status == 'Ended':
            append('TreatmentExecution','治疗师执行（独立）',run.name,run.actor,run.actual_end)
    result = unique_workload(result)
    labels = [('Check','护理核对'),('Observation','护理观察'),('NursingExecution','护理执行'),('TreatmentExecution','治疗师执行（独立）')]
    return dict(rows=result,summary=[dict(kind=k,label=l,count=sum(r['kind']==k for r in result)) for k,l in labels],
                basis='按实际责任人与唯一源记录分别统计，护理核对和观察不累计为治疗次数。')


def _print_data(data):
    task, parent, order, encounter = _scope(data.get('task'))
    if not S.can_write():
        S.deny('仅本次实际护理人员或授权临床管理人员可生成护理核对单。')
    from rehab.care_print import get_label
    label = get_label(parent.name)
    copies = data.get('copies',1)
    if isinstance(copies,bool) or not isinstance(copies,int) or not 1 <= copies <= 10:
        frappe.throw('每次打印份数须在 1 至 10 之间。')
    if data.get('mask') not in ('code_only','full'):
        frappe.throw('请选择明确的身份展示范围。')
    purpose = S.rule(S.text,data.get('purpose'),'打印用途',True,1000)
    reprint = S.rule(S.text,data.get('reprint_reason') or '','重打原因',False,2000)
    previous = frappe.db.exists(S.RECORD,{'kind':'Output','source_doctype':N.TASK,'source_name':task.name})
    if previous and not reprint:
        frappe.throw('已生成过护理条码，请填写本次重打原因。')
    basis = dict(task=task.name,task_modified=str(task.modified),parent=parent.name,parent_modified=str(parent.modified),
        order=order.name,order_modified=str(order.modified),order_digest=order.order_digest,encounter=encounter,
        copies=copies,mask=data['mask'],purpose=purpose,reprint_reason=reprint)
    return task,order,encounter,label,basis


def preview(action,data):
    if action != 'nursing_print':
        frappe.throw('护理预览操作无效。')
    task,order,encounter,label,basis = _print_data(data)
    return dict(token=digest(basis),task=task.name,encounter=encounter,order=order.name,order_status=order.status,
                copies=basis['copies'],mask=basis['mask'],historical=order.status not in ('Awaiting Signature','Authorized'),
                message='条码只编码护理任务与本次医嘱版本的引用；打印不代表核对、执行或收费完成。')


def command(action,data,request):
    if action=='nursing_sheet_print':
        from rehab.nursing_sheet import command as sheet_command
        return sheet_command(data)
    if action=='nursing_sheet_void':
        from rehab.nursing_sheet import void
        return void(data)
    if action in ('nursing_assign','nursing_replace'):
        if not N.can_assign():S.deny('仅当前康复医师或管理者可维护护理派工。')
        parent,_=T._locked_task(data.get('treatment_task'),data.get('parent_modified'))
        if action=='nursing_replace':
            old,_,_,_= _scope(data.get('nursing_task'),True)
            if old.treatment_task!=parent.name:S.deny('原护理任务与所选预约不一致。')
            if old.assigned_to==data.get('assigned_to'):frappe.throw('请明确选择另一位护理责任人。')
            N.close_task(old.name,data.get('expected_modified'),'cancel',S.rule(S.text,data.get('reason'),'改派原因',True,2000))
        result=N.assign(parent.name,data.get('assigned_to'),data.get('requires_execution'),request_id=request)
        name=result['task']['name'];_,_,_,encounter=_scope(name)
        return dict(result,name=name),[dict(kind='nursing',name=name)],dict(patient=parent.patient,encounter=encounter)
    if action=='nursing_close':
        task,_,_,encounter=_scope(data.get('task'),True)
        value=N.close_task(task.name,data.get('expected_modified'),data.get('mode'),data.get('reason'))
        return dict(value,name=task.name),[dict(kind='nursing',name=task.name)],dict(patient=task.patient,encounter=encounter)
    if action.startswith('nursing_record_'):
        task,_,_,encounter=_scope(data.get('task'),True)
        if action!='nursing_record_cancel' or not S.manager():_own(task)
        if action=='nursing_record_create':value=W.create_record(task.name)
        else:
            args=dict(nursing_task=task.name,name=data.get('name'),expected_modified=data.get('expected_modified'))
            if action=='nursing_record_cancel':value=W.cancel_record(**args,reason=data.get('reason'))
            else:
                args.update({key:data.get(key) for key in ('answers','outcome','adverse_event','adverse_notes','actual_start','actual_end')})
                value=(W.submit_record if action=='nursing_record_submit' else W.save_record)(**args)
        record=value['record'];return dict(value,name=record['name']),[dict(kind='record_source',name=record['name'])],dict(patient=task.patient,encounter=encounter)
    if action=='nursing_observation_delete':
        doc=S.read(data.get('name'),True,'NursingObservation');task,_,_,encounter=_scope(doc.source_name,True);_own(task)
        S.version(doc,data.get('expected_modified'))
        if doc.author!=frappe.session.user or doc.status!='Draft':S.deny('仅原护士本人可删除尚未提交的观察草稿。')
        reason=S.rule(S.text,data.get('reason'),'删除草稿原因',True,2000)
        value=json.loads(doc.content_json);value.update(deleted_at=str(now_datetime()),deleted_by=frappe.session.user,delete_reason=reason)
        doc.content_json=canonical(value);doc.content_digest=digest(value);doc.status='Cancelled';S.save(doc,'Nursing Observation Draft Deleted',reason)
        return dict(S.public(doc),deleted=True),S.refs_for(doc),dict(patient=task.patient,encounter=encounter)
    if action == 'nursing_check':
        task,_,_,encounter = _scope(data.get('nursing_task'),True)
        _own(task)
        result = W.verify(task.name,data.get('expected_modified'),data.get('identity_checked'),data.get('project_checked'),data.get('frequency_checked'),data.get('note') or '')
        return dict(result,name=task.name,clinical_execution_changed=False),[dict(kind='nursing',name=task.name)],dict(patient=task.patient,encounter=encounter)
    if action in ('nursing_observation_save','nursing_observation_submit'):
        task,parent,order,encounter = _scope(data.get('task'),True)
        _own(task)
        complete = action.endswith('_submit')
        value = S.rule(observation,data,now_datetime(),complete)
        if complete and task.status in ('Cancelled','Not Completed'):
            if not task.closed_at or get_datetime(value['observed_at'])>get_datetime(task.closed_at):
                frappe.throw('护理任务已关闭，只能补录关闭前实际发生的观察事实。')
            if not value['late_reason']:frappe.throw('关闭后补录须说明原观察依据与补录原因。')
        if value.get('observed_at'):
            visit=S.context(task.patient,encounter)
            if visit.doctype=='Inpatient Record' and visit.status=='Discharged':
                if not visit.discharge_datetime or get_datetime(value['observed_at'])>get_datetime(visit.discharge_datetime):
                    frappe.throw('本次住院已出院，只能补充出院前实际发生的护理事实；出院后请使用随访记录。')
                if complete and not value['late_reason']:
                    frappe.throw('出院后补录须填写原实际观察依据与补录原因。')
        value['task'] = task.name
        if data.get('name'):
            doc = S.read(data['name'],True,'NursingObservation')
            S.version(doc,data.get('expected_modified'))
            if doc.author != frappe.session.user or doc.source_name != task.name or doc.status != 'Draft':
                S.deny('仅原护士本人可继续本次护理草稿。')
            doc.content_json = canonical(value)
            doc.content_digest = digest(value)
            if complete:
                doc.status = 'Completed'
                doc.submitted_at = now_datetime()
            S.save(doc,'Nursing Observation Submitted' if complete else 'Nursing Observation Saved')
        else:
            doc = S.create('NursingObservation','治疗前后护理观察',value,task.company,task.patient,encounter,
                           source_doctype=N.TASK,source_name=task.name,responsible=task.assigned_to,status='Completed' if complete else 'Draft')
        return dict(S.public(doc),clinical_execution_changed=False),S.refs_for(doc),dict(patient=task.patient,encounter=encounter)
    if action == 'nursing_handover':
        task,parent,order,encounter = _scope(data.get('task'),True)
        _own(task)
        recipient = S.staff(data.get('recipient'),task.patient,encounter,task.company,professional=True)
        if recipient == frappe.session.user:
            frappe.throw('请指定另一位临床专业人员接收风险交接。')
        facts = S.rule(S.text,data.get('facts'),'具体异常事实与来源',True,8000)
        handling = S.rule(S.text,data.get('handling'),'已采取措施与待交接事项',True,8000)
        at = S.rule(observation,dict(observed_at=data.get('occurred_at'),phase='During',facts=facts,late_reason=data.get('late_reason') or '交接记录保留原事实发生与当前交接时间',vitals={}),now_datetime(),True)['observed_at']
        evidence = data.get('observation') or ''
        if evidence:
            original = S.read(evidence,kind='NursingObservation')
            if original.status != 'Completed' or original.source_name != task.name:
                frappe.throw('请关联本护理任务已提交的观察事实。')
        value = dict(task=task.name,observation=evidence,occurred_at=at,facts=facts,handling=handling,
                     submitted_at=str(now_datetime()),events=[],native_refs=[])
        doc = S.create('NursingHandoff','护理风险交接',value,task.company,task.patient,encounter,
                       source_doctype=N.TASK,source_name=task.name,responsible=recipient,status='Pending')
        result = _handoff_value(doc)
        result['notification'] = S.V.notify_user(recipient,'护理风险交接待本人接收','/rehab/04/05?task='+task.name,S.RECORD,doc.name)
        return result,S.refs_for(doc),dict(patient=task.patient,encounter=encounter)
    if action in ('nursing_handover_accept','nursing_handover_review','nursing_handover_recheck'):
        doc = S.read(data.get('name'),True,'NursingHandoff')
        task,order,encounter = read_handoff_source(doc)
        if data.get('task') and data['task'] != task.name:
            S.deny('交接与所选护理任务不一致。')
        S.version(doc,data.get('expected_modified'))
        if data.get('acknowledged') not in (True,1,'1'):
            frappe.throw('须本人核对来源并确认本次实际办理。')
        note = S.rule(S.text,data.get('note'),'本人实际处理事实与说明',True,8000)
        step = action.rsplit('_',1)[1]
        doc.status = S.rule(handover_step,doc.status,step,doc.author,doc.responsible,frappe.session.user,S.clinical(),'Rehab Nurse' in S.roles())
        value = json.loads(doc.content_json)
        value['events'].append(dict(action=step,actor=frappe.session.user,actor_name=_person(frappe.session.user),
                                    event_time=str(now_datetime()),note=note))
        doc.content_json=canonical(value)
        doc.content_digest=digest(value)
        S.save(doc,'Nursing Handoff '+step,note)
        return _handoff_value(doc),S.refs_for(doc),dict(patient=task.patient,encounter=encounter)
    if action == 'nursing_print':
        task,order,encounter,label,basis = _print_data(data)
        if data.get('token') != digest(basis):
            frappe.throw('护理任务或医嘱版本已变化，请重新预览。',frappe.TimestampMismatchError)
        doc = S.create('Output','护理条码打印',dict(mode='nursing_print',basis=basis,format='html',native_refs=[]),task.company,task.patient,encounter,
                       source_doctype=N.TASK,source_name=task.name,status='Draft')
        print_rights(doc)
        import barcode
        from barcode.writer import SVGWriter
        code = 'RHB-NURSE:'+doc.name
        svg = barcode.get('code128',code,writer=SVGWriter()).render({'write_text':False}).decode('utf-8')
        person = S.V.P.patient_doc(task.patient)
        identity = person.patient_name+' · '+task.patient if basis['mask']=='full' else task.patient
        rows = [('患者',identity),('本次就诊',encounter),('护理任务',task.name),('康复医嘱',order.name),
                ('医嘱版本',str(order.modified)),('医嘱状态',order.status),('项目',task.therapy_type),
                ('核对责任人',_person(task.assigned_to)),('核对状态',task.status),('计划时间',str(task.due_at))]
        table=''.join('<tr><th>'+escape(k)+'</th><td>'+escape(str(v or ''))+'</td></tr>' for k,v in rows)
        body='<html><meta charset="utf-8"><style>body{font-family:sans-serif}table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:8px}section{page-break-after:always}svg{max-width:500px}</style><body>'
        body+=''.join('<section><h1>护理条码核对单</h1>'+svg+'<p>'+escape(code)+'</p><table>'+table+'</table><p>当前记录状态按实际来源显示。此单不代替患者身份核验、医嘱授权、治疗执行或收费。</p></section>' for _ in range(basis['copies']))+'</body></html>'
        from rehab.treatment_v9_records import prepare_output
        return prepare_output(doc,body,'html')
    frappe.throw('护理操作无效。')


def print_rights(doc):
    if doc.kind != 'Output' or doc.source_doctype != N.TASK:
        S.deny('当前输出不是护理条码单据。')
    task,parent,order,encounter = _scope(doc.source_name)
    person = S.V.P.patient_doc(task.patient)
    person.check_permission('print')
    from rehab.care_print import get_label
    get_label(parent.name)  # Rechecks order print and all included native fields.
    basis = json.loads(doc.content_json).get('basis') or {}
    if (doc.patient,doc.company,doc.encounter_key,basis.get('task'),basis.get('parent'),basis.get('order'),basis.get('encounter')) != (task.patient,task.company,encounter,task.name,parent.name,order.name,encounter):
        S.deny('打印文件原来源绑定不一致。')
    if not fields_allowed('Patient', {'patient_name'}):
        S.deny('患者打印字段权限不完整。')
    if basis.get('order_digest') != order.order_digest or basis.get('order_modified') != str(order.modified):
        frappe.throw('此文件保留的是历史医嘱版本，请重新预览当前来源后生成，并注明重打原因。')
    return True


@business_whitelist(methods=['POST'])
def resolve_print(code):
    if not isinstance(code,str) or not code.startswith('RHB-NURSE:'):
        frappe.throw('请扫描有效护理条码。')
    S.access()
    doc = frappe.get_doc(S.RECORD,S.V.ident(code.split(':',1)[1]))
    content=json.loads(doc.content_json)
    if doc.kind!='Output' or doc.source_doctype != N.TASK or content.get('mode')!='nursing_print' or digest(content)!=doc.content_digest:
        S.deny()
    task,parent,order,encounter = _scope(doc.source_name)
    if (doc.patient,doc.company,doc.encounter_key)!=(task.patient,task.company,encounter):S.deny()
    basis = content['basis']
    current = str(order.modified) == basis['order_modified'] and order.order_digest == basis['order_digest'] and encounter == basis['encounter']
    return dict(nursing_task=task.name,current=current,order_status=order.status,
                message='当前医嘱版本一致，仍须现场核对。' if current else '历史条码，原医嘱已变化；不可作为当前核对依据。')

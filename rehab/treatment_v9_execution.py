"""Therapist workstation uses original identity, risk, execution and document gates."""
import inspect,json
import frappe
from frappe.utils import nowdate,now_datetime,get_datetime
from rehab import treatment_v9_store as S
from rehab import treatment_workstation_api as W,execution_api as E,onsite_api as O,execution_draft_api as D
from rehab.protocol_api import version
from rehab.assessment_rules import digest
from rehab.treatment_v9_rules import text,actual_period,quantity

ACTIONS={'execution_claim','execution_identity','execution_risk','execution_start','execution_observe',
         'execution_finish','execution_draft_save','execution_patient_confirm','execution_supplement','execution_signature_request'}

def invoke(fn,data,request=None,**extra):
    values=dict(data,**extra);parameters=inspect.signature(fn).parameters
    if 'request_id' in parameters:values['request_id']=request
    return fn(**{k:v for k,v in values.items() if k in parameters})

def all_tasks(filters):
    # Filter the complete authorized day before pagination; never silently lose a row.
    result=[];last={}
    args={k:filters[k] for k in ('date','scope','patient') if filters.get(k)}
    if 'scope' not in args and S.manager():args['scope']='visible'
    args.update(date=args.get('date') or nowdate(),tab='',encounter_key=filters.get('encounter') or filters.get('encounter_key') or '',episode=filters.get('patient_episode') or filters.get('episode') or '')
    for page in range(1,102):
        last=W.get_tasks(**args,page=page,page_size=100);result.extend(last['rows'])
        if not last['has_more']:break
    else:frappe.throw('任务过多，请按患者或项目缩小范围。')
    return result,last

def queue(filters,page):
    rows,meta=all_tasks(filters);view=filters.get('view') or filters.get('tab') or ('visible' if S.manager() else 'mine')
    if view=='mine':rows=[r for r in rows if r['assigned_to']==frappe.session.user]
    elif view in ('pending','scheduled'):rows=[r for r in rows if r['status']=='Scheduled']
    elif view in ('accepted','ready'):rows=[r for r in rows if r['status']=='Accepted' and not r['actual_execution']]
    elif view in ('running','in_progress'):rows=[r for r in rows if (r['actual_execution'] or {}).get('status')=='Running']
    elif view in ('ended','signing'):rows=[r for r in rows if (r['actual_execution'] or {}).get('status')=='Ended']
    elif view in ('closed','completed'):rows=[r for r in rows if r['status'] in ('Completed','Not Completed','Cancelled')]
    elif view=='unfinished':rows=[r for r in rows if r['status'] in ('Not Completed','Cancelled') or (r['actual_execution'] or {}).get('status')=='Interrupted']
    elif view=='bedside':rows=[r for r in rows if r['care_setting']=='Bedside']
    elif view not in ('all','visible'):frappe.throw('治疗工作站视图无效。')
    if filters.get('care_setting'):rows=[r for r in rows if r['care_setting']==filters['care_setting']]
    term=S.rule(text,filters.get('search',''),'检索词',False,100).casefold()
    if term:rows=[r for r in rows if term in ' '.join(str(r.get(k) or '') for k in ('name','patient','patient_name','rehab_order')).casefold()]
    labels={}
    for row in rows:
        values=labels.setdefault(row['therapy_type'],set())
        if row['tcm'].get('category_name'):values.add(row['tcm']['category_name'])
    projects=[dict(value=project,label=' · '.join([project,*sorted(values)])) for project,values in sorted(labels.items())]
    therapy_type=filters.get('therapy_type')
    if therapy_type:rows=[row for row in rows if row['therapy_type']==therapy_type]
    return dict(rows=rows[(page-1)*20:page*20],total=len(rows),page=page,has_more=page*20<len(rows),
                counts=meta.get('counts'),now=meta.get('now'),timezone=meta.get('timezone'),can_execute=meta.get('can_execute'),projects=projects)

def detail(name,episode=''):
    value=W.get_task(name,episode=episode);task=S.scheduling._read(name)
    value['order']=S.order_header(S.scheduling._order(task.rehab_order))
    value['task']['assigned_to_name']=value['responsible_name']
    value['run']=E.get_execution(name)
    episode=value.get('episode')
    value['onsite']=O.get_state(name,episode) if episode else dict(can_verify=False,clinical_ready=False,reason='请明确选择本次任务关联的康复疗程。',history=[])
    run=value['run']['execution'];value['documents']=None
    if run and run['status']=='Ended':
        from rehab.execution_document_api import get_state
        value['documents']=S.V.quietly(lambda:get_state(name))
    value['supplements']=S.records(['LateEntry','PatientConfirmation'],{'source_doctype':'Rehab Treatment Task','source_name':name},limit=100)['rows']
    value['can_supplement']=bool(not run and task.assigned_to==frappe.session.user and 'Rehab Therapist' in S.roles())
    from rehab.treatment_v9_fees import current
    value['fee_intent']=current(name)
    from rehab.specialty_v14_store import task_evidence
    value['specialty_records']=task_evidence(name)
    return value

def preview(action,data):
    if action=='onsite':return O.get_state(data['name'],data['episode'])
    if action=='execution':return E.get_execution(data['name'])
    if action=='signature':
        from rehab.execution_document_api import get_state
        return get_state(data['name'])
    if action=='supplement':return supplement_values(data,False)[1]
    if action=='request':return invoke(D.query_request,data)
    frappe.throw('治疗预览操作无效。')

def supplement_values(data,locked=True):
    task,order,key=S.source('Rehab Treatment Task',data['name'])
    if locked:task,order=S.scheduling._locked_task(task.name,data['expected_modified'])
    if task.assigned_to!=frappe.session.user or 'Rehab Therapist' not in S.roles():S.deny('仅本任务原责任治疗师可提交本人补录事实。')
    existing=E.by_task(task,locked)
    if existing:return task,dict(existing_execution=E.public(existing),duplicate=True,encounter=key)
    if frappe.db.exists('Rehab Clinical Record',{'treatment_task':task.name,'status':['in',['Draft','Submitted']]}) or frappe.db.exists('Therapy Session',{'rehab_treatment_task':task.name,'docstatus':['!=',2]}):frappe.throw('本任务已有原执行记录，请打开原记录申请补记，不能重复新增执行。')
    episode=data.get('episode') or ''
    S.context(task.patient,key,episode)
    if not episode:frappe.throw('补录须明确原康复疗程。')
    from rehab.patient_episode_api import selected_sources
    if task.rehab_order not in selected_sources(episode,task.patient,key)['sources']['orders']:frappe.throw('原医嘱未明确关联该疗程。')
    start,end=S.rule(actual_period,data.get('actual_start'),data.get('actual_end'),now_datetime())
    amount,unit=S.rule(quantity,data.get('amount'),data.get('unit'))
    value=dict(actual_start=str(start),actual_end=str(end),amount=amount,unit=unit,
               result=S.rule(text,data.get('result'),'实际结果',True,8000),reaction=S.rule(text,data.get('reaction'),'患者反应',True,4000),
               entry_reason=S.rule(text,data.get('entry_reason'),'补录具体原因',True,4000),recorded_at=str(now_datetime()),
               actual_actor=frappe.session.user,online_identity_verified=False,online_risk_verified=False,signature_verified=False,
               native_task_modified=str(task.modified),order_digest=order.get('order_digest'),episode=episode,encounter=key)
    from rehab.treatment_v9_records import clinical_stamp
    value['source_stamp']=clinical_stamp(task)
    S.staff(data.get('reviewer'),task.patient,key,task.company,professional=True)
    if data['reviewer']==frappe.session.user:frappe.throw('请指定另一位专业医师复核本次补录。')
    return task,value

def command(action,data,request):
    name=data.get('name') or data.get('task');data=dict(data,name=name)
    if action=='execution_supplement':
        task,value=supplement_values(data)
        if value.get('duplicate'):return dict(name=task.name,**value),[dict(kind='task',name=task.name)],{}
        pending=S.records(['LateEntry'],{'source_name':task.name,'source_doctype':'Rehab Treatment Task'},limit=100)['rows']
        if any(r['status'] not in ('Cancelled','Rejected','Returned') for r in pending):frappe.throw('原任务已有补录待办，请打开原补录继续办理。')
        latest=max(pending,key=lambda r:r['revision']) if pending else None
        if latest and latest['author']!=frappe.session.user:S.deny('补录重新提交须由原作者本人办理。')
        doc=S.create('LateEntry','跨日执行补录',value,task.company,task.patient,value['encounter'],value['episode'],
                     'Rehab Treatment Task',task.name,responsible=frappe.session.user,reviewer=data['reviewer'],previous=latest['name'] if latest else None,status='Pending Review')
        doc.submitted_at=now_datetime();S.save(doc,'Supplement Submitted')
        result=S.public(doc);result['notification']=S.notify(doc,doc.reviewer,'执行补录待专业复核')
        return result,S.refs_for(doc),dict(patient=doc.patient,encounter=doc.encounter_key)
    task,_,key=S.source('Rehab Treatment Task',name)
    if action=='execution_claim':result=invoke(W.claim,data)
    elif action=='execution_identity':result=invoke(O.verify_identity,data,request)
    elif action=='execution_risk':result=invoke(O.confirm_risk,data,request)
    elif action=='execution_start':result=invoke(E.start,data,request)
    elif action=='execution_observe':result=invoke(E.observe,data,request)
    elif action=='execution_draft_save':result=invoke(D.save_draft,data,request)
    elif action=='execution_finish':
        raw={k:data.get(k) for k in ('amount','unit','result','reaction')}
        raw.update(time_mode=data.get('time_mode','Now'),actual_end=data.get('actual_end',''),entry_reason=data.get('entry_reason',''))
        if data.get('medical_template'):raw['medical_template']=data['medical_template']
        prepared=D.prepare_finish(name,data['expected_modified'],'End',raw,request,data.get('draft_revision',''))
        if not prepared.get('prepared'):frappe.throw('请补齐执行记录：'+json.dumps(prepared.get('validation_errors',{}),ensure_ascii=False))
        result=invoke(E.finish,dict(data,draft_revision=prepared['draft']['name'],interrupted=0),request)
        from rehab.treatment_v9_fees import register
        result['fee_intent']=register(name)
    elif action=='execution_patient_confirm':
        _,_,run=E._read(name,True);E._own(task,run)
        if run.status!='Ended':frappe.throw('请先保存本次真实结束事实。')
        status=data.get('status') or data.get('decision')
        status={'unable':'Unable','requested':'Requested'}.get(status,status)
        if status not in ('Unable','Requested'):S.deny('患者本人确认须由患者本人办理，工作人员不能代签或代确认。')
        reason=S.rule(text,data.get('reason') or data.get('note'),'患者无法确认原因' if status=='Unable' else '确认安排说明',True,4000)
        doc=S.create('PatientConfirmation','患者确认情况',dict(execution=run.name,execution_digest=digest(S.plain(E.public(run))),reason=reason,
            captured_by=frappe.session.user,recorded_at=str(now_datetime()),patient_signature=False),task.company,task.patient,key,run.episode,'Rehab Treatment Task',name,status=status)
        return S.public(doc),S.refs_for(doc),dict(patient=task.patient,encounter=key)
    elif action=='execution_signature_request':
        _,_,run=E._read(name,True);E._own(task,run)
        if run.status!='Ended':frappe.throw('本次执行尚未登记结束。')
        from rehab.integrations import signature_provider
        service=signature_provider(task.company)
        if service:
            from rehab.execution_document_api import get_state
            state=get_state(name);document=state.get('document') or {};verified=bool(state.get('can_result'))
            result=dict(name=name,status=('Demo Verified' if service.scope=='Demonstration' else 'Verified') if verified else 'Pending Signature',
                verified=verified,blocked=not verified,scope=service.scope,clinical_CA=bool(verified and service.scope=='Clinical'),
                document=document.get('name'),provider_request=None,message=state['reason'] if document else '请在原签署工作台选择已发布模板，发出本次执行文书，并由各指定账号分别确认。')
        else:
            result=dict(name=name,status='Not Configured',verified=False,blocked=True,provider_request=None,
                        message='医院 CA 尚未接通，本次执行继续保持待本人签署；未产生验签、归档或费用成功回执。')
    else:frappe.throw('治疗操作无效。')
    return dict(result,name=result.get('name') or name),[dict(kind='task',name=name)],dict(patient=task.patient,encounter=key)

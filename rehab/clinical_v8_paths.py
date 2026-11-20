"""Hospital-enabled paths with evidence-derived stages and retained exit history."""
import json
import frappe
from rehab.state import authorization_error
from frappe.utils import get_datetime,getdate,now_datetime,add_days
from rehab import clinical_v8_store as S
from rehab.clinical_v8_rules import rows,text
from rehab.assessment_rules import digest
from rehab.protocol_api import version

SOURCE_TYPES={'assessment':{'Rehab Assessment Task'},'order':{'Rehab Order'},'execution':{'Rehab Treatment Task','Rehab Clinical Record'},'document':{S.RECORD,'Rehab Clinical Record','Rehab Nursing Task'}}


def setting(company):
    if not S._visible_link('Company',company):S.deny()
    names=frappe.get_all(S.RECORD,filters={'kind':'Setting','company':company},pluck='name',order_by='creation desc',limit_page_length=1)
    if not names:return dict(path_enabled=False)
    doc=S.read(names[0]);return dict(json.loads(doc.content_json),name=doc.name,modified=str(doc.modified))


def queue(filters,page):
    from rehab.clinical_v8_api import records
    kinds=['PathTemplate'] if filters.get('view')=='templates' else ['PathVariance'] if filters.get('view')=='variance' else ['Path']
    if filters.get('view')=='exited':filters=dict(filters,status='Exited')
    value=records(kinds,filters,page)
    if filters.get('company'):value['setting']=setting(filters['company'])
    value['can_configure']=S.manager()
    return value


def tasks(doc):
    result=[]
    for row in frappe.get_all(S.RECORD,filters={'kind':'PathTask','source_name':doc.name,'source_doctype':S.RECORD},pluck='name',order_by='creation,name',limit_page_length=501):
        task=S.read(row);value=json.loads(task.content_json);evidence=None
        complete=False;messages=list(getattr(frappe.local,'message_log',[]) or [])
        try:
            if value.get('reference'):
                evidence=S.evidence(value['reference'],doc.patient,doc.encounter_key,complete=False)
                complete=bool(S.evidence(value['reference'],doc.patient,doc.encounter_key,complete=True))
        except (frappe.ValidationError,frappe.PermissionError,frappe.DoesNotExistError):complete=False
        finally:frappe.local.message_log=messages
        if value['kind']=='order':complete=bool(evidence and not authorization_error(frappe.get_doc('Rehab Order', evidence['name'])))
        result.append(dict(**S.public(task),definition=value,evidence=evidence,actual_status='Completed' if complete else 'Unverified' if value.get('reference') and (not evidence or evidence.get('validity','Current')!='Current') else 'Pending',
            notice='状态来自关联原始业务；路径不能手工勾选为已做。'))
    if len(result)>500:frappe.throw('路径任务过多，须按阶段核对。')
    return result


def detail(name):
    doc=S.read(name)
    if doc.kind not in ('Path','PathVariance','PathTask','PathTemplate','PathExit'):frappe.throw('所选记录不属于临床路径。')
    value=S.public(doc)
    if doc.kind=='Path':
        value['tasks']=tasks(doc)
        value['variances']=[S.public(S.read(r)) for r in frappe.get_all(S.RECORD,filters={'kind':['in',['PathVariance','PathExit']],'source_name':doc.name},pluck='name',order_by='creation desc',limit_page_length=100)]
        value['setting']=setting(doc.company)
    return value


def admission(data):
    from rehab.project_availability import unavailable
    visit=S.context(data['patient'],data['encounter'],data['episode'],True);template=S.read(data['template'],kind='PathTemplate')
    value=json.loads(template.content_json);checks=data.get('checks',[]);problems=[]
    if not setting(visit.company)['path_enabled']:problems.append('本机构尚未启用临床路径。')
    if template.status!='Published' or template.company!=visit.company:problems.append('模板未发布、已停用或不适用于本机构。')
    if unavailable(item.get('therapy_type') for item in value.get('items',[])):problems.append('模板含已停用的治疗项目。')
    if value.get('starts_on') and getdate(value['starts_on'])>getdate():problems.append('模板尚未到启用日期。')
    if value.get('ends_on') and getdate(value['ends_on'])<getdate():problems.append('模板已超过适用日期。')
    if len(checks)!=len(value.get('admission_conditions',[])):problems.append('须逐项核对全部准入与排除条件。')
    else:
        for original,current in zip(value['admission_conditions'],checks):
            if current.get('condition')!=original['condition'] or current.get('confirmed') is not True or not current.get('finding','').strip():problems.append('准入条件未核实：'+original['condition'])
    references=[]
    definitions={f'{i+1}:{j+1}':task for i,stage in enumerate(value.get('stages',[])) for j,task in enumerate(stage.get('tasks',[]))};seen=set()
    for item in data.get('references',[]):
        task=definitions.get(item.get('task_key'))
        if not task or item['task_key'] in seen or item['reference'].get('doctype') not in SOURCE_TYPES.get(task['kind'],set()):frappe.throw('引用须对应唯一阶段任务及其业务类型。')
        seen.add(item['task_key'])
        reference=S.evidence(item['reference'],data['patient'],data['encounter'],False)
        references.append(dict(task_key=item['task_key'],reference=reference))
    return dict(ready=not problems,problems=problems,template=S.public(template),checks=checks,references=references,
        token=digest([template.name,str(template.modified),{k:v for k,v in data.items() if k!='token'},setting(visit.company)]),notice='条件未满足时保持未入径；已有医嘱、执行和费用不改变。')


def preview(action,data):
    if action=='admission':return admission(data)
    if action=='setting':return setting(data['company'])
    if action=='impact':
        doc=S.read(data['name'],kind='Path');items=tasks(doc)
        return dict(tasks=items,token=digest([doc.name,str(doc.modified),items,data.get('content')]),notice='只调整未完成阶段安排；原执行与医嘱不被路径审批改写。')
    frappe.throw('路径预览动作无效。')


def create_tasks(doc,stages,references,starts_on,inherit=None):
    found={r['task_key']:r['reference'] for r in references};inherit=inherit or {}
    for i,stage in enumerate(S.rule(rows,stages,'路径阶段',30)):
        for j,item in enumerate(S.rule(rows,stage['tasks'],'阶段任务',30)):
            key=f'{i+1}:{j+1}';kind=item.get('kind')
            if kind not in ('assessment','order','execution','document'):frappe.throw('路径任务类别无效。')
            offset=item.get('offset_days',0)
            if type(offset) is not int or not 0<=offset<=366:frappe.throw('阶段任务日期偏移须为0至366天。')
            content=dict(task_key=key,stage=i+1,stage_title=stage['title'],title=item['title'],kind=kind,required=item.get('required',True),due_on=str(add_days(starts_on,offset)),reference=found.get(key),inherited=inherit.get(key))
            S.create('PathTask',content['title'],content,doc.company,doc.patient,doc.encounter_key,doc.patient_episode,S.RECORD,doc.name,responsible=doc.responsible,status='Assigned')


def command(action,data,request):
    if action=='path_setting':
        if not S.manager():S.deny('临床路径启用范围由康复管理者维护。')
        if type(data.get('enabled')) is not bool:frappe.throw('路径启用选项无效。')
        company=S.V.ident(data['company']);reason=S.rule(text,data.get('reason',''),'启停依据')
        value=dict(path_enabled=data['enabled'],reason=reason)
        names=frappe.get_all(S.RECORD,filters={'kind':'Setting','company':company},pluck='name',limit_page_length=2)
        if len(names)>1:frappe.throw('路径启用记录重复，请先核对。')
        if names:
            doc=S.read(names[0],True);S.edit(doc,data['expected_modified'],value,'Path Enablement Changed')
        else:doc=S.create('Setting','临床路径启用范围',value,company)
        return dict(name=doc.name,status=doc.status,modified=str(doc.modified)),S.refs_for(doc),{}
    if not S.doctor():S.deny('路径准入、变异与临床处置须由康复医师办理。')
    if action in ('path_enroll','path_supplement'):
        check=admission(data)
        if action=='path_supplement':
            value=dict(problems=check['problems'],reason=S.rule(text,data.get('reason',''),'补充待办说明'),responsible=S.staff(data['responsible'],data['patient'],data['encounter']),due_on=data['due_on'])
            if get_datetime(value['due_on'])<now_datetime():frappe.throw('补充待办期限不能早于当前时间。')
            doc=S.create('PathVariance','入径资料补充待办',value,check['template']['company'],data['patient'],data['encounter'],data['episode'],status='Assigned',responsible=value['responsible'])
            S.notify(doc,doc.responsible,'临床路径有准入资料待补充')
            return dict(name=doc.name,status=doc.status),S.refs_for(doc),dict(patient=doc.patient,encounter=doc.encounter_key)
        S.V.validate_token(check['token'],data['token'])
        if not check['ready']:frappe.throw('不能入径：'+'；'.join(check['problems']))
        S.staff(data['physician'],data['patient'],data['encounter'],check['template']['company'],professional=True)
        frappe.db.sql('select name from tabPatient where name=%s for update',(data['patient'],))
        if frappe.db.exists(S.RECORD,{'kind':'Path','patient_episode':data['episode'],'status':['in',['Effective','In Progress']]}):frappe.throw('本疗程已有活动路径，请先核对原实例。')
        S.rule(text,data.get('clinical_opinion',''),'临床准入意见')
        template=check['template'];value=dict(template=template['name'],template_digest=template['content_digest'],template_snapshot=template['content'],
            checks=check['checks'],references=check['references'],starts_on=data['starts_on'],clinical_opinion=data['clinical_opinion'],physician=data['physician'])
        doc=S.create('Path',template['title'],value,template['company'],data['patient'],data['encounter'],data['episode'],responsible=data['physician'],status='Effective')
        create_tasks(doc,template['content']['stages'],check['references'],data['starts_on'])
        return dict(name=doc.name,status=doc.status,message='已建立路径与阶段待办，引用既有业务，不重复开单或计费。'),S.refs_for(doc),dict(patient=doc.patient,encounter=doc.encounter_key)
    doc=S.read(data['name'],True)
    if action=='path_bind_task':
        if doc.kind!='PathTask':S.deny()
        parent=S.read(doc.source_name,kind='Path')
        if parent.status not in ('Effective','In Progress'):frappe.throw('仅活动路径任务可以关联新的原始业务。')
        content=json.loads(doc.content_json);expected=SOURCE_TYPES[content['kind']]
        if data['reference']['doctype'] not in expected:frappe.throw('证据类型与路径阶段任务不一致。')
        content['reference']=S.evidence(data['reference'],doc.patient,doc.encounter_key,False)
        S.edit(doc,data['expected_modified'],content,'Source Business Linked')
    elif action=='path_variance':
        if doc.kind!='Path' or doc.status not in ('Effective','In Progress'):frappe.throw('请选择活动路径实例。')
        version(doc,data['expected_modified']);content=dict(data['content'])
        for k,label in [('category','变异类别'),('reason','具体原因'),('impact','临床影响')]:S.rule(text,content.get(k,''),label)
        if get_datetime(content['occurred_at'])>now_datetime():frappe.throw('实际变异发生时间不能在未来。')
        if type(content.get('stage')) is not int or not 1<=content['stage']<=len(json.loads(doc.content_json)['template_snapshot']['stages']):frappe.throw('请选择本路径的实际阶段。')
        S.staff(content['responsible'],doc.patient,doc.encounter_key,doc.company)
        doc=S.create('PathVariance','路径阶段变异',content,doc.company,doc.patient,doc.encounter_key,doc.patient_episode,S.RECORD,doc.name,responsible=content['responsible'])
    elif action=='path_adjust':
        if doc.kind!='Path' or doc.status not in ('Effective','In Progress','Returned'):frappe.throw('请选择活动路径或本人的退回调整。')
        returned=doc if doc.status=='Returned' else None
        if returned:
            version(returned,data['expected_modified'])
            if returned.author!=frappe.session.user:S.deny()
            doc=S.read(returned.previous_record,True,'Path')
            if doc.status not in ('Effective','In Progress'):frappe.throw('原活动路径状态已变化，须先核对。')
        check=preview('impact',dict(name=doc.name,content=data['content']));S.V.validate_token(check['token'],data['token'])
        value=dict(json.loads(doc.content_json));value['adjustment']=data['content'];S.rule(text,value['adjustment'].get('reason',''),'调整依据')
        if get_datetime(value['adjustment']['effective_at'])<now_datetime():frappe.throw('调整生效时间不得早于当前医院时间。')
        stages=S.rule(rows,value['adjustment']['stages'],'调整后阶段',30)
        # Completed source facts remain visible through the previous immutable instance.
        value['template_snapshot']=dict(value['template_snapshot'],stages=stages);value['previous_task_evidence']=check['tasks']
        if returned:
            S.edit(returned,data['expected_modified'],value,'Returned Path Adjustment Supplemented');proposal=returned
        else:proposal=S.create('Path',doc.title,value,doc.company,doc.patient,doc.encounter_key,doc.patient_episode,responsible=doc.responsible,previous=doc.name)
        S.submit(proposal,str(proposal.modified),data['reviewer'],'未来未完成阶段待排；原始执行保留。');doc=proposal
    elif action=='path_review':
        if doc.kind!='Path':S.deny()
        S.review(doc,data['expected_modified'],data['decision'],data['note'])
        if data['decision']=='approve':
            value=json.loads(doc.content_json);refs=[]
            definitions={f'{i+1}:{j+1}':item for i,stage in enumerate(value['template_snapshot']['stages']) for j,item in enumerate(stage['tasks'])}
            for old in value.get('previous_task_evidence',[]):
                definition=old['definition'];new=definitions.get(definition['task_key'])
                if old['actual_status']=='Completed' and new and all(new.get(k)==definition.get(k) for k in ('title','kind','required')):
                    S.evidence(definition['reference'],doc.patient,doc.encounter_key,True)
                    refs.append(dict(task_key=definition['task_key'],reference=definition['reference']))
            create_tasks(doc,value['template_snapshot']['stages'],refs,value['starts_on'])
    elif action=='path_exit':
        if doc.kind!='Path' or doc.status not in ('Effective','In Progress'):frappe.throw('所选路径已退出或未生效。')
        version(doc,data['expected_modified']);current=tasks(doc);value=dict(data['content'])
        if value.get('exit_type') not in ('Completed','Early Exit'):frappe.throw('请明确完成退出或中途退出。')
        for key,label in [('reason','退出原因'),('followup','后续方案与临床安排'),('unfinished_disposition','未结任务处置')]:S.rule(text,value.get(key,''),label)
        if get_datetime(value['occurred_at'])>now_datetime():frappe.throw('实际退出时间不能在未来。')
        if value['exit_type']=='Completed' and any(r['definition']['required'] and r['actual_status']!='Completed' for r in current):frappe.throw('仍有缺少实际完成证据的必需阶段，不能按完成退出。')
        value['tasks']=current;exit_doc=S.create('PathExit','路径退出与后续安排',value,doc.company,doc.patient,doc.encounter_key,doc.patient_episode,S.RECORD,doc.name,status='Completed',responsible=doc.responsible)
        doc.status='Exited';S.save(doc,'Path Exited',exit_doc.name)
    else:frappe.throw('临床路径操作无效。')
    return dict(name=doc.name,status=doc.status,modified=str(doc.modified)),S.refs_for(doc),dict(patient=doc.patient,encounter=doc.encounter_key)

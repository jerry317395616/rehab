"""Native assessment and bedside entry over original tasks, frozen rules and receipts."""
import json
import frappe
from frappe.utils import now_datetime,nowdate,getdate,get_system_timezone
from rehab import assessment_api as A,assessment_workbench_api as W,clinical_v8_api as V,clinical_v8_assessment as C,clinical_v8_store as S
from rehab.protocol_permissions import fields_allowed
from rehab.screening_api import atomic
from rehab.assessment_rules import digest

ACTIONS={'assessment_start','assessment_save','assessment_merge','assessment_submit','assessment_assign','assessment_delegate','assessment_cancel','signature_request'}
VIEWS={'pending','mine','signing','results','all','cancelled'}
ASSESSORS={'Rehab Physician','Rehab Therapist','Rehab Nurse'}


def access(detail=False):
    S.access();W.access(detail)


def assignment_access(data):
    action_access('assessment_assign')
    company=S.V.ident(data.get('company'),'分派机构')
    if not A._visible_link('Company',company):S.deny()
    for row in S.rule(C.rows,data.get('patients'),'患者选择',20):
        visit=S.context(row.get('patient'),row.get('encounter'),row.get('episode') or '',active=True)
        if visit.company!=company:frappe.throw('所选患者就诊与本次分派机构不一致，请按机构分批核对。')


def text(value,label,maximum=140,required=False):
    return S.rule(S.text,value or '',label,required,maximum)


def scope(name):
    access(True);task=A._read_task(S.V.ident(name))
    key=C.encounter(task)
    if not key:S.deny('请先核对评估的本次就诊来源。')
    S.context(task.patient,key)
    return task


def action_access(action,task=None):
    access();roles=S.roles()
    if action not in ACTIONS:S.deny('评估操作无效。')
    if not S.can_write():S.deny('当前只读岗位不能办理评估变更。')
    if action=='assessment_assign':
        if not A._can_assign():S.deny('当前岗位不能分派评估。')
        return
    if task is None:S.deny('评估操作缺少原始任务来源。')
    owner=task.assigned_to==frappe.session.user and task.assigned_role in roles
    if action in ('assessment_start','assessment_submit'):
        if not owner:S.deny('须由当前仍具有本任务责任岗位的主评估人办理。')
    elif action in ('assessment_delegate','assessment_cancel'):
        allowed=A.is_manager(roles=roles) or task.assigned_by==frappe.session.user and A._can_assign()
        if not allowed and (action=='assessment_cancel' or not owner):S.deny('当前岗位及原派工关系不能办理本次操作。')
    else:
        doc=C.wrapper(task);parties=(json.loads(doc.content_json).get('responsibilities',[]) if doc else [])
        delegated=any(p.get('user')==frappe.session.user and p.get('role') in roles for p in parties)
        if not owner and not delegated:S.deny('当前责任岗位已撤回，或没有本人题项录入及签署职责。')


@frappe.whitelist(methods=['GET'])
def options():
    access()
    from rehab.workbench_v15_store import choices
    return dict(companies=choices('Company'),departments=choices('Medical Department'),now=str(now_datetime()),date=nowdate(),timezone=get_system_timezone(),
        roles=sorted(S.roles()),can_assign=A._can_assign(),default_scope='visible')


def filters(value):
    data=frappe.parse_json(value) or {}
    if not isinstance(data,dict) or set(data)-{'company','department','patient','encounter','patient_episode','stage','assessment_template','starts_on','ends_on','search','view','scope'}:frappe.throw('评估检索格式或字段无效。')
    if data.get('view','pending') not in VIEWS or data.get('scope','visible') not in ('visible','mine','dispatched'):frappe.throw('评估视图或责任范围无效。')
    if data.get('stage') and data['stage'] not in ('Initial','Interim','Final'):frappe.throw('评估阶段无效。')
    for key in ('company','department','patient','encounter','patient_episode','assessment_template','search'):
        if data.get(key):data[key]=text(data[key],key,100 if key=='search' else 140)
    W.base_filters(data.get('scope','visible'),data.get('patient',''),data.get('company',''),data.get('department',''),data.get('stage',''))
    for key in ('starts_on','ends_on'):
        if data.get(key):data[key]=str(getdate(data[key]))
    if data.get('starts_on') and data.get('ends_on') and data['starts_on']>data['ends_on']:frappe.throw('开始日期不能晚于结束日期。')
    if data.get('scope')=='mine':data['assigned_to']=frappe.session.user
    if data.get('scope')=='dispatched':data['assigned_by']=frappe.session.user
    return data


@frappe.whitelist(methods=['GET'])
def queue(values=None,page=1):
    access();roles=S.roles();value=C.queue(filters(values),W.page_number(page));access()
    if S.roles()!=roles:S.deny('评估岗位授权已变化，请重新检索。')
    return value


@frappe.whitelist(methods=['GET'])
def detail(name):
    task=scope(name);value=C.detail(task.name)
    doc=C.wrapper(task)
    from rehab.workbench_v15_tasks import episode
    value.update(episode=doc.patient_episode if doc and doc.patient_episode else episode(task,C.encounter(task)) or '',can_delegate=A.is_manager() or task.assigned_by==frappe.session.user and A._can_assign() or value['can_conclude'])
    for field in ('assigned_to','assigned_by'):
        value['task'][field+'_name']=frappe.db.get_value('User',task.get(field),'full_name') or '姓名未登记'
    for row in value['content']['answers']:
        if row.get('actor'):row['actor_name']=frappe.db.get_value('User',row['actor'],'full_name') or '姓名未登记'
    return value


@frappe.whitelist(methods=['GET'])
def history(name,scope_kind='episode'):
    task=scope(name)
    from rehab.assessment_history_sources import history as source_history
    from rehab.clinical_v8_reports import marker
    value=source_history(task.name,scope_kind,'full','all')
    for group in value['groups']:
        for row in group['records']:
            row['validity']=marker(row['name'])['status']
            row['submitted_by_name']=frappe.db.get_value('User',row['submitted_by'],'full_name') or '姓名未登记'
    return value


@frappe.whitelist(methods=['GET'])
def historical(anchor,name,scope_kind='episode'):
    scope(anchor)
    from rehab.assessment_history_api import get_record
    value=get_record(anchor,name,scope_kind)
    value['record']['submitted_by_name']=frappe.db.get_value('User',value['record']['submitted_by'],'full_name') or '姓名未登记'
    return value


@frappe.whitelist(methods=['GET'])
def events(name):
    task=scope(name);doc=C.wrapper(task)
    return V.history(doc.name) if doc else dict(versions=[])


@frappe.whitelist(methods=['GET'])
def identity(name):
    task=scope(name)
    if task.status not in ('Assigned','In Progress') or task.docstatus:frappe.throw('任务已关闭或归档，请核对当前版本并保留尚未同步的输入。',frappe.TimestampMismatchError)
    from rehab.workbench_v15_tasks import active_visit,episode
    from rehab.inpatient_context import current_admission
    from rehab.assessment_context import validate_binding
    action_access('assessment_save',task)
    active_visit(task,require_bound=True)
    roles=S.roles();doc=C.wrapper(task)
    parties=json.loads(doc.content_json).get('responsibilities',[]) if doc else []
    role=task.assigned_role if task.assigned_to==frappe.session.user else next((p['role'] for p in parties if p['user']==frappe.session.user and p['role'] in roles),'')
    validate_binding(task.patient,task.company,task.care_setting,task.inpatient_record,task.patient_encounter,user=frappe.session.user,assigning=True,assigned_role=role)
    value=W.identity(task);admission=None
    if task.inpatient_record:
        admission=current_admission(task.patient,task.company,task.inpatient_record)
        if admission['state']=='permission_denied':S.deny(admission['message'])
    process=episode(task,C.encounter(task))
    if not process:frappe.throw('床旁任务尚未关联当前康复疗程，请先由有权限人员核对。')
    facts=dict(task=task.name,patient=task.patient,patient_name=value['patient_name'],sex=value.get('sex'),dob=str(value.get('dob') or ''),
        encounter=C.encounter(task),episode=process,template_digest=task.template_digest,bed=admission.get('bed') if admission else None,bed_name=admission.get('bed_name') if admission else None)
    return dict(identity=S.plain(value),admission=admission,episode=process,token=digest(facts),message='本人核对当前患者、本次就诊和床位后确认。这里只记录本人确认，不代表设备扫码或医院CA验证。')


@frappe.whitelist(methods=['GET'])
def clock():
    access();return dict(now=str(now_datetime()),timezone=get_system_timezone())


@frappe.whitelist(methods=['POST'])
def preview(action,data):
    access();data=S.rule(V.object_value,frappe.parse_json(data))
    if action=='assignment':assignment_access(data)
    elif action in ('entry','conflict'):scope(data.get('name'))
    else:frappe.throw('评估预览类型无效。')
    return C.preview(action,data)


@frappe.whitelist(methods=['GET'])
def patients(search='',selected=''):
    action_access('assessment_assign')
    if not fields_allowed('Patient',{'patient_name'}):S.deny()
    from rehab.patient_center_api import literal
    p=frappe.qb.DocType('Patient');q=frappe.get_list('Patient',fields=['name','patient_name'],run=False,order_by='patient_name,name',limit_page_length=21)
    term=text(search,'患者检索词',100)
    if term:q=q.where(p.name.like(literal(term))|p.patient_name.like(literal(term)))
    values=q.run(as_dict=True)
    if selected:
        person=S.V.P.patient_doc(S.V.ident(selected))
        values=[person]+[r for r in values if r.name!=person.name]
    return dict(people=[dict(value=r.name,label=r.patient_name+' · '+r.name) for r in values[:20]],has_more=len(values)>20)


@frappe.whitelist(methods=['GET'])
def visits(patient):
    action_access('assessment_assign');return S.V.visits(patient)


@frappe.whitelist(methods=['GET'])
def episodes(patient,encounter):
    action_access('assessment_assign');visit=S.context(patient,encounter,active=True)
    rows=frappe.get_list('Rehab Patient Episode',filters={'patient':patient,'company':visit.company,'encounter_key':encounter,'status':'Active'},fields=['name'],limit_page_length=101)
    if len(rows)>100:frappe.throw('当前疗程过多，请由档案工作人员核对。')
    return dict(people=[dict(value=r.name,label=r.name) for r in rows])


@frappe.whitelist(methods=['GET'])
def templates(search='',selected=''):
    action_access('assessment_assign')
    from rehab.assessment_profile_sources import source,resolved_snapshot
    from rehab.patient_center_api import literal
    p=frappe.qb.DocType('Patient Assessment Template');q=frappe.get_list('Patient Assessment Template',fields=['name'],run=False,order_by='name',limit_page_length=21)
    term=text(search,'量表检索词',100)
    if term:q=q.where(p.name.like(literal(term)))
    rows=q.run(as_dict=True)
    if selected:rows=[frappe._dict(name=S.V.ident(selected))]+[r for r in rows if r.name!=selected]
    values=[]
    for row in rows[:20]:
        doc=source(row.name);messages=list(getattr(frappe.local,'message_log',[]) or [])
        try:
            definition=resolved_snapshot(doc)
            values.append(dict(value=doc.name,label=doc.name,parameters=len(definition['parameters']),algorithm=definition['algorithm']))
        except frappe.PermissionError:raise
        except (ValueError,frappe.ValidationError) as error:
            frappe.local.message_log=messages
            values.append(dict(value=doc.name,label=doc.name+'（不可用）',disabled=True,title=str(error)))
    return dict(people=values,has_more=len(rows)>20)


@frappe.whitelist(methods=['GET'])
def staff(company='',search='',selected='',task=''):
    access();parent=scope(task) if task else None
    if parent:company=parent.company
    elif not A._can_assign():S.deny('请选择本人已授权的评估任务。')
    if not A._visible_link('Company',company):S.deny()
    term=text(search,'工作人员姓名',80)
    if not term:
        names={frappe.session.user}
        if selected:names.add(S.V.ident(selected))
        if parent:names.update([parent.assigned_to,parent.assigned_by])
        rows=frappe.get_all('User',filters={'name':['in',sorted(n for n in names if n)],'enabled':1,'user_type':'System User'},fields=['name','full_name'],limit_page_length=30)
    else:
        from rehab.patient_center_api import literal
        rows=frappe.get_all('User',filters={'enabled':1,'user_type':'System User'},or_filters=[['full_name','like',literal(term)],['name','like',literal(term)]],fields=['name','full_name'],order_by='full_name,name',limit_page_length=501)
        if len(rows)>500:frappe.throw('同名人员过多，请输入更完整姓名。')
    values=[]
    for row in rows:
        roles=A._roles(row.name)&ASSESSORS
        if not roles or not A._visible_link('Company',company,row.name):continue
        if parent and not S.V.quietly(lambda:S.staff(row.name,parent.patient,C.encounter(parent),parent.company),False):continue
        labels={'Rehab Physician':'康复医师','Rehab Therapist':'康复治疗师','Rehab Nurse':'康复护士'}
        values.append(dict(value=row.name,label=(row.full_name or '姓名未登记')+' · '+' / '.join(labels[r] for r in sorted(roles)),title='账号：'+row.name,roles=sorted(roles)))
        if len(values)==30:break
    return dict(people=values,has_more=len(values)==30)


@frappe.whitelist(methods=['GET'])
def goals(name,search=''):
    task=scope(name);doc=C.wrapper(task)
    return V.records(['Goal'],dict(patient=task.patient,encounter=C.encounter(task),patient_episode=doc.patient_episode if doc else '',search=text(search,'目标检索词',100)),1)


def response(value,request_id):
    return dict(accepted=True,request_id=request_id,result={k:v for k,v in value.items() if k not in ('found','request_id','operation')})


@frappe.whitelist(methods=['POST'])
@atomic
def command(action,request_id,data):
    if action not in ACTIONS:S.deny('评估操作无效。')
    data=S.rule(V.object_value,frappe.parse_json(data))
    parent=None
    if action=='assessment_assign':assignment_access(data)
    elif action=='signature_request':
        doc=S.read(data.get('name'),kind='Assessment');action_access(action,scope(doc.source_name))
    else:
        parent=scope(data.get('name'));action_access(action,parent)
    if data.get('entry_mode','desktop') not in ('desktop','bedside'):frappe.throw('评估录入方式无效。')
    bedside=bool(parent and action in ('assessment_start','assessment_save','assessment_merge','assessment_submit') and (data.get('entry_mode')=='bedside' or parent.care_setting=='Bedside'))
    previous=frappe.db.exists(S.OP,{'actor':frappe.session.user,'request_id':request_id})
    verified=None
    if bedside and not previous:
        verified=identity(parent.name)
        if data.get('identity_confirmed') is not True:frappe.throw('请先由本人核对当前床旁患者身份。')
        if data.get('bedside_token')!=verified['token']:frappe.throw('床位、患者身份、就诊或量表版本已变化，请重新进行床旁身份核对；当前输入继续保留。',frappe.TimestampMismatchError)
    value=V.command(action,request_id,data)
    if verified and not previous:
        doc=C.wrapper(A._read_task(parent.name))
        S.log(doc,'Bedside Identity Confirmed','本人确认床旁身份；非设备或CA验证。患者：'+verified['identity']['patient_name']+'；就诊：'+C.encounter(parent)+'；床位：'+str((verified['admission'] or {}).get('bed_name') or '未登记或不适用'))
    return response(value,request_id)


@frappe.whitelist(methods=['POST'])
def receipt(action,request_id):
    access();request_id=S.rule(V.request_id,request_id)
    name=frappe.db.get_value(S.OP,{'actor':frappe.session.user,'request_id':request_id},'name')
    if not name:
        if action not in ACTIONS:S.deny()
        return dict(found=False,request_id=request_id)
    doc=frappe.get_doc(S.OP,name)
    if doc.action!=action:S.deny('不能用其他操作类型查询原请求。')
    refs=json.loads(doc.refs_json)
    if action=='assessment_assign':action_access(action)
    else:
        tasks=[r['name'] for r in refs if r.get('kind')=='assessment']
        if not tasks:
            for ref in refs:
                if ref.get('kind')!='record':continue
                source=S.read(ref['name'],kind='Assessment')
                if source.source_doctype==A.TASK:tasks.append(source.source_name)
        if not tasks:S.deny('原请求缺少评估任务来源。')
        for task in tasks:action_access(action,scope(task))
    value=V.receipt(request_id)
    reply=response(value,request_id);reply['result']['recovered']=True
    return dict(reply,found=value['found'])

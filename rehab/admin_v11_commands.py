"""V11 administration commands preserve native authority and actual evidence.

Called inside admin_api.command's actor lock, object lock, and idempotent transaction.
No command runs shell code, a deployment, a database restore, or a vendor request.
"""
import json
import re
import html
import frappe
from frappe.utils import get_datetime, now_datetime
from rehab.admin_policy import canonical,digest,required,identifier,TECH_ROLES,OPS_ROLES,REVIEW_ROLES,COMMAND,controlled

SPECIAL_ACTIONS={'apply_master','staff_change_prepare','simulate_permissions','resource_impact','acupoint_preview','acupoint_approve','record_retest','record_execution','record_rollback','verify_execution','verify_restore'}


def denied(message):frappe.throw(message,frappe.PermissionError)

def result(doc):return json.loads(doc.result_json or '{}')

def native(doctype,name,version=None,write=False):
    identifier(name)
    doc=frappe.get_doc(doctype,name,for_update=write)
    doc.check_permission('write' if write else 'read')
    if write and (not version or str(doc.modified)!=str(version)):
        frappe.throw('原生来源版本已变化，请重新加载对象、核对影响并提交新版本。')
    return doc

def plain(value):return json.loads(frappe.as_json(value))

def staff_change_source(data,lock=False):
    required(data,'staff')
    dt='Healthcare Practitioner' if frappe.db.exists('Healthcare Practitioner',data['staff']) else 'User'
    doc=frappe.get_doc(dt,data['staff'],for_update=lock);doc.check_permission('write' if lock else 'read')
    user=doc.user_id if dt=='Healthcare Practitioner' else doc.name
    if not user:frappe.throw('人员尚未绑定已核实的院内账号。')
    account=frappe.get_doc('User',user,for_update=lock);account.check_permission('read')
    if account.user_type!='System User' or account.name in {'Administrator','Guest'}:frappe.throw('请选择实际院内工作人员，不能变更系统保留账号。')
    if data.get('expected_source_version') and str(doc.modified)!=str(data['expected_source_version']):frappe.throw('人员来源版本已变化，请重新加载后核对交接。')
    return doc,account

def staff_change_impact(data,company):
    """Technical metadata only; foreign-institution duties produce a bare blocker."""
    source,account=staff_change_source(data)
    task_rows=frappe.db.sql("""select name,company,department,status,starts_at,ends_at,modified
        from `tabRehab Treatment Task` where assigned_to=%s and status in ('Scheduled','Accepted')
        and ends_at>=%s order by starts_at,name limit 501""",(account.name,now_datetime()),as_dict=True)
    running=frappe.db.sql("""select name,company,treatment_task,status,actual_start,modified
        from `tabRehab Treatment Execution` where actor=%s and status='Running'
        order by name limit 501""",(account.name,),as_dict=True)
    transfers=frappe.db.sql("""select r.name,r.company,r.source_task,r.effective_from,r.modified
        from `tabRehab Transfer Request` r left join `tabRehab Transfer Decision` d on d.transfer_request=r.name
        where d.name is null and (r.from_therapist=%s or r.receiver=%s) order by r.name limit 501""",(account.name,account.name),as_dict=True)
    if any(len(rows)>500 for rows in (task_rows,running,transfers)):frappe.throw('未结职责超过本次完整核对上限，请由院内协调人先分批处理。')
    return plain(dict(source_doctype=source.doctype,source_name=source.name,source_version=str(source.modified),user=account.name,user_version=str(account.modified),account_enabled=bool(account.enabled),
        future_tasks=[row for row in task_rows if row.company==company],running_executions=[row for row in running if row.company==company],pending_transfers=[row for row in transfers if row.company==company],
        other_scope_pending=any(row.company!=company for rows in (task_rows,running,transfers) for row in rows),
        has_unsettled=bool(task_rows or running or transfers),checked_at=str(now_datetime())))

def prepare_staff_change(doc,data,actor):
    if doc.kind!='staff_change' or doc.status not in {'Draft','Returned'} or not actor['admin']:denied('仅人员管理岗位可准备尚未生效的人员交接。')
    required(data,'staff','change_type','responsible','valid_from','reason','company')
    if data['change_type'] not in {'停用','调岗'}:frappe.throw('请选择调岗或停用。')
    if data['change_type']=='调岗':required(data,'target_department');native('Medical Department',data['target_department'])
    source,account=staff_change_source(data,True)
    if account.name==actor['user']:frappe.throw('不能通过此流程变更当前操作者本人。')
    coordinator=frappe.get_doc('User',data['responsible']);coordinator.check_permission('read')
    if not coordinator.enabled or coordinator.user_type!='System User' or not TECH_ROLES&set(frappe.get_roles(coordinator.name)):frappe.throw('行政交接协调人须为有效系统管理人员；实际治疗接收人另由临床转派流程指定。')
    if not frappe.has_permission('Company','read',doc=doc.company,user=coordinator.name):denied('协调人不在此机构授权范围内。')
    snapshot=staff_change_impact(data,doc.company);current=result(doc)
    previous=current.get('staff_handoff') or {}
    if previous and (previous.get('staff')!=data['staff'] or previous.get('coordinator')!=coordinator.name or previous.get('source_name')!=source.name):frappe.throw('已生成交接待办的人员和协调人不能在原申请中更换，请保留历史并新建申请。')
    key=digest(['admin-v11-staff-handoff',doc.name]);existing=frappe.db.get_value(COMMAND,key,'receipt_json')
    if existing:
        saved=json.loads(existing);todo=frappe.get_doc('ToDo',saved['todo'])
        if saved.get('staff')!=data['staff'] or saved.get('source_name')!=source.name or saved.get('coordinator')!=coordinator.name:frappe.throw('已生成的行政交接待办属于原人员及协调人，不能复用于其他变更对象。')
        if todo.allocated_to!=coordinator.name:frappe.throw('行政待办责任已变更，请先核对原任务。')
        if todo.status!='Open':frappe.throw('原行政交接待办已结束；新增职责变化请新建申请，不能覆盖原处理结论。')
    else:
        title='人员'+data['change_type']+'行政交接核对'
        description=html.escape(title+'：'+(account.full_name or source.name))+'<br>仅协调未结职责，未代表治疗师接收，也未改派临床任务。<br><a href="/rehab/12/01?view=12-01-07&amp;record='+html.escape(doc.name,quote=True)+'">打开本次人员变更及来源核对</a>'
        todo=frappe.get_doc(dict(doctype='ToDo',allocated_to=coordinator.name,assigned_by=actor['user'],status='Open',priority='High',date=get_datetime(data['valid_from']).date(),description=description))
        todo.insert()  # Native, individually assigned work item; never a receipt on behalf of the recipient.
        with controlled():
            claim=frappe.get_doc(dict(doctype=COMMAND,name=key,actor=actor['user'],request_id='staff-handoff:'+key[:32],request_digest=digest([doc.name,data['staff'],coordinator.name]),record=doc.name,receipt_json=canonical(dict(record=doc.name,todo=todo.name,staff=data['staff'],coordinator=coordinator.name,source_name=source.name))))
            claim.__islocal=1;claim.insert(ignore_permissions=True,set_name=key)
    snapshot['digest']=digest({key:value for key,value in snapshot.items() if key not in {'checked_at'}})
    data['expected_source_version']=str(source.modified);doc.data_json=canonical(data)
    current['staff_handoff']=dict(staff=data['staff'],coordinator=coordinator.name,source_name=source.name,todo=todo.name,prepared_by=actor['user'],prepared_at=str(now_datetime()),planned_at=data['valid_from'],actual_applied=False,clinical_transfer_created=False)
    current['staff_change_impact']=snapshot
    current['handoff_tasks']=[dict(name=todo.name,doctype='ToDo',status=todo.status,responsible=coordinator.name,responsible_name=coordinator.full_name,source=source.name,source_version=str(source.modified),route='/app/todo/'+todo.name,kind='行政交接协调',clinical_acceptance=False)]
    return dict(status=doc.status,result=current)

def assert_staff_change_ready(record,data,actor):
    if not actor['admin']:denied('仅人员管理岗位可落实已审批人员变更。')
    current=result(record);prepared=current.get('staff_handoff') or {};previous=current.get('staff_change_impact') or {}
    if not prepared or not previous:frappe.throw('请先生成真实行政交接待办并核对来源、未结职责及计划生效时间。')
    if data.get('valid_from') and get_datetime(data['valid_from'])>now_datetime():frappe.throw('尚未到计划生效时间；账号和原组织仍保持原状态。')
    source,account=staff_change_source(data,True)
    if prepared.get('staff')!=data['staff'] or previous.get('source_name')!=source.name or previous.get('source_version')!=str(source.modified) or previous.get('user_version')!=str(account.modified):frappe.throw('交接核对后人员或账号来源已变化，请重新核对并审批，不能覆盖。')
    fresh=staff_change_impact(data,record.company)
    if fresh['other_scope_pending']:frappe.throw('仍存在其他机构未结职责，请由院内有权协调人员核验后再变更。')
    if fresh['has_unsettled']:frappe.throw('仍有未来任务、正在执行治疗或未决转派，请先在原临床流程完成改派、本人接收或结束处理。')
    return fresh

def staff_change_applied(record,actor):
    current=result(record);current['staff_handoff']={**(current.get('staff_handoff') or {}),'actual_applied':True,'actual_applied_at':str(now_datetime()),'applied_by':actor['user']}
    record.result_json=canonical(current)

def resource_impact(data):
    required(data,'target_doctype','target_name')
    dt=data['target_doctype'];name=data['target_name']
    if dt not in {'Rehab Resource','Therapy Type','Healthcare Service Unit'}:frappe.throw('此来源不支持预约影响核对。')
    source=native(dt,name)
    filters={'status':['in',['Scheduled','Accepted']],'ends_at':['>=',now_datetime()]}
    if dt=='Therapy Type':filters['therapy_type']=name
    elif dt=='Rehab Resource':filters['room' if source.resource_type=='Room' else 'equipment']=name
    else:
        rooms=frappe.get_list('Rehab Resource',filters={'native_service_unit':name},pluck='name',page_length=501)
        if len(rooms)>500:frappe.throw('关联场地过多，请先缩小变更范围。')
        filters['room']=['in',rooms or ['__no_room__']]
    # No patient identity or narrative is returned to the administration page.
    tasks=frappe.get_list('Rehab Treatment Task',filters=filters,fields=['name','company','department','therapy_type','starts_at','ends_at','status'],order_by='starts_at asc',page_length=501)
    if len(tasks)>500:frappe.throw('受影响预约超过500项，请缩小变更范围后重新核对。')
    value=plain(dict(source=dt,name=name,version=str(source.modified),tasks=tasks,history_preserved=True))
    value['digest']=digest(value)
    return value

def activate_source_change(record,data,actor):
    """Return None when an existing activation adapter should handle the kind."""
    kind=record.kind;operation=data.get('operation','Create')
    if kind not in {'organization','dictionary'} or operation not in {'Update','Disable'}:return None
    required(data,'target_doctype','target_name','expected_source_version','reason')
    dt=data['target_doctype']
    allowed={'Medical Department','Rehab Therapy Team'} if kind=='organization' else {'Therapy Type','Rehab Resource','Healthcare Service Unit','Diagnosis','Medical Department'}
    if dt not in allowed:frappe.throw('此主数据沿用对应专业来源维护入口。')
    if kind=='dictionary' and data.get('authority')!='Local':frappe.throw('外部权威字段必须由原系统同步，不能本地改写。')
    doc=native(dt,data['target_name'],data['expected_source_version'],True)
    if data.get('code'):
        originals=frappe.db.sql("""select json_unquote(json_extract(data_json,'$.code')) as code
            from `tabRehab Admin Record` where company=%s and kind in ('organization','dictionary') and name!=%s
            and json_unquote(json_extract(result_json,'$.activation.doctype'))=%s
            and json_unquote(json_extract(result_json,'$.activation.name'))=%s
            and (json_extract(data_json,'$.operation') is null or json_unquote(json_extract(data_json,'$.operation'))='Create')
            order by creation asc limit 2""",(record.company,record.name,dt,doc.name),as_dict=True)
        original_code=next((row.code for row in originals if row.code not in (None,'','null')),None) or doc.name
        if data['code']!=original_code:frappe.throw('原生来源的已登记本地编码不能在修改或停用时换码；请保留原映射并另行建立新版本。')
    name_field=(doc.meta.autoname or '').removeprefix('field:') if (doc.meta.autoname or '').startswith('field:') else None
    if operation=='Update' and name_field and name_field in {'department','diagnosis','therapy_type'} and data.get('label') and data['label']!=doc.get(name_field):
        frappe.throw('此原生名称同时是历史标识，不能原地改名；请新建来源并保留原标识与引用。')
    if doc.get('company') and doc.company!=record.company:denied('来源与变更机构不一致。')
    before=plain(doc.as_dict());impact=None
    if kind=='dictionary' and dt in {'Therapy Type','Rehab Resource','Healthcare Service Unit'}:
        impact=resource_impact(data)
        expected=result(record).get('resource_impact') or {}
        if impact['digest']!=expected.get('digest'):frappe.throw('当前预约影响与预览不一致，请重新核对影响后送审。')
        if data.get('impact_acknowledged') is not True:frappe.throw('请明确确认受影响预约的后续处理，原任务不会被删除。')
    if operation=='Disable':
        if doc.meta.has_field('disabled'):doc.disabled=1
        elif doc.meta.has_field('enabled'):doc.enabled=0
        elif dt=='Healthcare Service Unit':doc.allow_appointments=0
        else:frappe.throw('原生来源不提供停用字段，请保留原来源并通过组织归档流程处理。')
    else:
        field_sets={
            'Medical Department':{'department':'label'},
            'Rehab Therapy Team':{'team_name':'label','department':'department','members':'members'},
            'Therapy Type':{'therapy_type':'label','default_duration':'duration'},
            'Rehab Resource':{'resource_name':'label','department':'department','native_service_unit':'native_service_unit','area':'area','portable':'portable'},
            'Healthcare Service Unit':{'service_unit_capacity':'capacity'},
            'Diagnosis':{'diagnosis':'label'},
        }
        for target,key in field_sets[dt].items():
            if key not in data:continue
            if not doc.meta.has_field(target):frappe.throw('原生字段尚不兼容：'+target)
            if key in {'duration','capacity'} and (type(data[key]) is not int or not 1<=data[key]<=1000):frappe.throw('容量及治疗时长须为有效正整数。')
            value=data[key]
            if dt=='Rehab Therapy Team' and target=='members' and isinstance(value,list):
                prior={(row.therapist,str(row.valid_from)):row for row in doc.members}
                for row in value:
                    if not isinstance(row,dict):continue
                    member=prior.get((row.get('therapist'),str(row.get('valid_from'))))
                    row['member_role']=row.get('member_role') or (member.get('member_role') if member else None) or 'Member'
                    if member:row['mentor']=member.get('mentor')
            doc.set(target,value)
    doc.save()  # Native resource/capacity, reference and scheduling guards still run.
    return dict(doctype=dt,name=doc.name,operation=operation,before=before,after=plain(doc.as_dict()),impact=impact,history_preserved=True)

def activate_staff_change(record,data,actor):
    if data.get('change_type')!='调岗':return None
    if not actor['admin']:denied('仅人员管理岗位可以落实已审批调岗。')
    assert_staff_change_ready(record,data,actor)
    required(data,'staff','target_department','expected_source_version','reason')
    doc=native('Healthcare Practitioner',data['staff'],data['expected_source_version'],True)
    target=native('Medical Department',data['target_department'])
    if not doc.user_id:frappe.throw('人员没有核实的账号映射。')
    if frappe.db.exists('Rehab Treatment Task',{'assigned_to':doc.user_id,'status':['in',['Scheduled','Accepted']],'ends_at':['>=',now_datetime()]}) or frappe.db.exists('Rehab Treatment Execution',{'actor':doc.user_id,'status':'Running'}):
        frappe.throw('调岗前须完成未来任务改派、接收及当前执行交接；本操作不冒充接收人确认。')
    before=dict(department=doc.department,user_id=doc.user_id)
    doc.department=target.name;doc.save()
    frappe.clear_cache(user=doc.user_id)
    staff_change_applied(record,actor)
    return dict(doctype=doc.doctype,name=doc.name,before=before,after=dict(department=doc.department,user_id=doc.user_id),history_preserved=True,roles_changed=False,notice='已落实医疗人员科室变更，原岗位、资质及执行历史保持；新岗位资质需独立核验。')

def simulate_permissions(data):
    required(data,'staff','permission_cases')
    from rehab.admin_commands import staff_user
    user=staff_user(data['staff'])
    cases=data['permission_cases']
    if not isinstance(cases,list) or not 1<=len(cases)<=50:frappe.throw('权限核验需1至50项明确的来源记录。')
    rows=[]
    for index,case in enumerate(cases,1):
        if not isinstance(case,dict):frappe.throw('权限核验样例须为明确对象。')
        required(case,'doctype','name','action')
        dt=case['doctype'];action=case['action']
        if not isinstance(dt,str) or not isinstance(action,str):frappe.throw('业务对象及动作格式无效。')
        if action not in {'read','write','create','print','export'} or not (dt.startswith('Rehab ') or dt in {'Patient','Therapy Plan','Therapy Session','Patient Encounter'}):frappe.throw('权限核验对象或动作不属于康复业务。')
        source=native(dt,case['name'])
        allowed=bool(frappe.has_permission(dt,action,doc=source,user=user))
        rows.append(dict(row=index,doctype=dt,name=source.name,action=action,current_allowed=allowed,expected=case.get('expected'),passed=allowed==case.get('expected') if type(case.get('expected')) is bool else None))
    return dict(user=user,rows=rows,authority_changed=False,notice='以当前服务端真实岗位、数据范围和来源核验。草稿权限尚未授予，不把拟议矩阵当作已生效权限。')

def grantable_doctypes(mode='role'):
    rows=frappe.get_all('DocType',filters={'module':'Rehab','istable':0,'issingle':0},pluck='name',order_by='name',limit_page_length=1001)
    if len(rows)>1000:frappe.throw('请按业务域进一步限定授权对象。')
    if mode=='output':rows+=['Patient','Therapy Plan','Therapy Session','Patient Encounter']
    values=[]
    for dt in sorted(set(rows)):
        if dt.startswith('Rehab Admin ') or not frappe.get_meta(dt).permissions:continue
        actions=[key for key in (('print','export') if mode=='output' else ('read','write','create','print','export')) if frappe.has_permission(dt,key)]
        if actions:values.append(dict(value=dt,label=frappe._(dt),actions=actions))
    return values


def role_permlevels():
    """Existing native field levels only; never mutate a global DocField."""
    values={}
    for item in grantable_doctypes():
        dt=item['value'];meta=frappe.get_meta(dt);levels={0:[]}
        for field in meta.fields:
            if field.fieldtype in {'Section Break','Column Break','Tab Break','HTML','Button','Heading'}:continue
            level=int(field.permlevel or 0)
            if not 0<=level<=9:continue
            levels.setdefault(level,[]).append(dict(fieldname=field.fieldname,label=frappe._(field.label or field.fieldname)))
        values[dt]=[dict(value=level,label='权限级'+str(level)+('（文档动作）' if level==0 else '（已有字段）'),fields=fields) for level,fields in sorted(levels.items())]
    return values

def restore_targets():
    values=frappe.conf.get('rehab_admin_restore_targets') or []
    if not isinstance(values,list) or any(not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,140}',value) for value in values):frappe.throw('服务器隔离环境清单无效，请由信息科核实。')
    return [dict(value=value,label=value) for value in sorted(set(values)) if value!='rehab.myyr.top']

def activate_output(record,data,actor):
    if not actor['admin']:denied('输出授权须由有权的权限管理人员落实。')
    required(data,'staff','target_doctype','output_actions','purpose','valid_from','valid_to')
    from rehab.admin_commands import staff_user,native_doc
    user=staff_user(data['staff']);target=native('User',user)
    if not target.enabled or target.user_type!='System User':frappe.throw('输出授权只适用于有效院内人员。')
    now=now_datetime()
    if not get_datetime(data['valid_from'])<=now<get_datetime(data['valid_to']):frappe.throw('输出授权不在批准有效期内。')
    dt=data['target_doctype'];actions=data['output_actions']
    identifier(dt)
    if not (dt.startswith('Rehab ') or dt in {'Patient','Therapy Plan','Therapy Session','Patient Encounter'}) or dt.startswith('Rehab Admin ') or not frappe.db.exists('DocType',dt):frappe.throw('此对象不能通过输出授权入口开放。')
    if not frappe.get_meta(dt).permissions:frappe.throw('该来源使用独立业务输出入口，不能添加通用文档输出权限。')
    if not isinstance(actions,list) or not actions or set(actions)-{'print','export'}:frappe.throw('必须明确选择打印或导出。')
    if not frappe.has_permission(dt,'read',user=user):frappe.throw('人员尚无此业务读取岗位，输出授权不自动授予读取权限。')
    for action in actions:
        if not frappe.has_permission(dt,action):denied('不能授予超出本人范围的输出权限。')
    role_name='Rehab Output - '+digest(record.name)[:24]
    if frappe.db.exists('Role',role_name):frappe.throw('该申请已有输出角色，请查询原回执，不能重复创建。')
    role=native_doc('Role',dict(role_name=role_name,desk_access=1))
    from frappe.permissions import add_permission
    name=add_permission(dt,role.name,permlevel=0)
    perm=frappe.get_doc('Custom DocPerm',name) if name else frappe.get_doc(dict(doctype='Custom DocPerm',parent=dt,parenttype='DocType',parentfield='permissions',role=role.name,permlevel=0,if_owner=0))
    for key in ('read','write','create','submit','cancel','delete','share','report','email','select','print','export'):
        if perm.meta.has_field(key):perm.set(key,1 if key in actions else 0)
    perm.save(ignore_permissions=True) if name else perm.insert(ignore_permissions=True)
    target=frappe.get_doc('User',user,for_update=True);target.check_permission('write')
    target.append('roles',dict(role=role.name));target.save();frappe.clear_cache(user=user)
    return dict(user=user,role=role.name,source_owned=True,doctype=dt,actions=actions,patient_scope_changed=False,clinical_signing_granted=False,notice='仅授予本申请的独立输出动作。原岗位、患者数据范围和每次下载来源权限继续核验，到期收回本申请角色。')

def revoke_output(record):
    activation=result(record).get('activation') or {};role=activation.get('role');user=activation.get('user')
    if not activation.get('source_owned') or role!='Rehab Output - '+digest(record.name)[:24] or user!=record.assigned_to:frappe.throw('输出授权来源不一致，不能变更人员角色。')
    target=frappe.get_doc('User',user,for_update=True)
    target.set('roles',[row for row in target.roles if row.role!=role]);target.save(ignore_permissions=True)
    frappe.clear_cache(user=user)

def proof(doc,extra):
    from rehab.admin_evidence import has_pdf
    required(extra,'reason','evidence_reference')
    if not has_pdf(doc):frappe.throw('须上传与当前申请版本一致、完整可读的实际PDF证据。')
    return dict(actor=frappe.session.user,at=str(now_datetime()),reason=extra['reason'],evidence_reference=extra['evidence_reference'])

def complete_checks(rows,keys):
    if not isinstance(rows,list) or len(rows)!=len(keys):frappe.throw('须逐项核对全部必需场景。')
    if any(not isinstance(row,dict) or not isinstance(row.get('key'),str) for row in rows):frappe.throw('核对场景编号格式无效。')
    result_by_key={row.get('key'):row for row in rows if isinstance(row,dict)}
    if set(result_by_key)!=set(keys):frappe.throw('核对场景缺项或重复。')
    for row in rows:
        if type(row.get('passed')) is not bool or not row.get('evidence'):frappe.throw('各场景须明确实际结论及对应证据。')
    return all(row['passed'] for row in rows)

def claim_execution(doc,entry,action):
    """A unique private key prevents the same actual job being attributed twice."""
    key=digest(['admin-v11-execution',entry['environment'],entry['execution_id']])
    if frappe.db.exists(COMMAND,key):frappe.throw('该环境下的实际执行编号已经登记，请查询原执行回执，不能再归入另一申请。')
    with controlled():
        claim=frappe.get_doc(dict(doctype=COMMAND,name=key,actor=frappe.session.user,request_id='execution:'+key[:32],
            request_digest=digest([doc.name,action,entry]),record=doc.name,receipt_json=canonical(dict(record=doc.name,action=action,execution_id=entry['execution_id'],environment=entry['environment']))))
        claim.__islocal=1;claim.insert(ignore_permissions=True,set_name=key)

def validate_action(doc,action,data,extra,actor):
    if doc.kind=='role_profile' and action=='submit':
        from rehab.admin_commands import reserve_role_code
        reserve_role_code(doc,data)
    if doc.kind in {'release','restore_drill'} and action in {'feedback','verify'}:
        frappe.throw('发布和恢复须通过实际执行登记及独立验证入口，普通实施反馈不能代替部署或恢复。')
    if doc.kind=='security_issue' and action=='verify':
        checks=extra.get('checks')
        if not complete_checks(checks,('access','output','expiry','revocation')):frappe.throw('存在未通过场景，请通过实际复测登记保留失败结果并退回整改。')
        current=result(doc)
        current['retest_checks']=plain(checks)
        current['retest_history']=(current.get('retest_history') or [])+[dict(actor=actor['user'],at=str(now_datetime()),checks=plain(checks))]
        doc.result_json=canonical(current)

def handle(doc,action,data,extra,actor):
    if action not in SPECIAL_ACTIONS:return None
    current=result(doc)
    if action=='staff_change_prepare':return prepare_staff_change(doc,data,actor)
    if action=='apply_master':
        if doc.kind not in {'organization','onboarding','identity'} or doc.status not in {'Draft','Returned'} or not actor['admin']:denied('仅技术岗位可在此入口确认本次组织、账号或身份变更。')
        from rehab.admin_policy import validate_payload
        from rehab.admin_commands import activate
        validate_payload(doc.kind,data)
        if data.get('valid_from') and get_datetime(data['valid_from'])>now_datetime():frappe.throw('尚未到人员或组织的计划生效时间。')
        current['activation']=activate(doc,data,actor)
        return dict(status='Active',result=current)
    if action=='simulate_permissions':
        if doc.module_code!='02':denied('不属于权限管理对象。')
        current['permission_simulation']=simulate_permissions({**data,**extra})
        return dict(status=doc.status,result=current)
    if action=='resource_impact':
        if doc.kind!='dictionary' or doc.status not in {'Draft','Returned'}:frappe.throw('仅字典变更草稿可核对影响。')
        current['resource_impact']=resource_impact(data)
        return dict(status=doc.status,result=current)
    if action in {'acupoint_preview','acupoint_approve'}:
        activation=current.get('activation') or {}
        if doc.kind!='dictionary' or data.get('target_doctype')!='Rehab Acupoint' or activation.get('doctype')!='Rehab Acupoint':frappe.throw('须先登记本次来源词条。')
        if doc.status!='Pending Verification':frappe.throw('须先完成本版管理审核并登记为待专业核验。')
        source=native('Rehab Acupoint',activation['name'])
        if source.company!=doc.company or source.enabled:frappe.throw('词条范围不符或已完成核验，请重新读取原状态。')
        from rehab import acupoint_review
        if action=='acupoint_preview':current['acupoint_review']=acupoint_review.preview([source.name])
        else:
            if actor['user']!=doc.reviewed_by or actor['user'] in {doc.created_by,doc.get('last_edited_by'),source.owner}:denied('须由本版指定且独立于登记人的实际临床审核人核验词条。')
            required(extra,'reason','expected_digest')
            checked=current.get('acupoint_review') or {}
            if checked.get('digest')!=extra['expected_digest']:frappe.throw('请先核对本次来源词条预览。')
            current['acupoint_approval']=acupoint_review.approve([source.name],extra['expected_digest'],extra['reason'],extra.get('confirmed') is True)
            current['activation']={**activation,'pending_native_review':False}
        return dict(status='Active' if action=='acupoint_approve' else doc.status,result=current)
    if action=='record_retest':
        if doc.kind!='security_issue' or doc.status!='Pending Verification':frappe.throw('仅待复测整改问题可登记独立复测。')
        if actor['user'] in {doc.created_by,doc.assigned_to} or not (actor['admin'] or 'Rehab Security Reviewer' in actor['roles']):denied('整改须由独立安全复核岗位执行复测。')
        keys=('access','output','expiry','revocation')
        passed=complete_checks(extra.get('checks'),keys)
        entry=proof(doc,extra);entry.update(checks=plain(extra['checks']),passed=passed)
        current['retest_history']=(current.get('retest_history') or [])+[entry]
        current['retest_checks']=entry['checks'];current['verification']=entry
        return dict(status='Completed' if passed else 'In Progress',result=current)
    if doc.kind not in {'release','restore_drill'}:denied('不属于发布或隔离恢复记录。')
    if action in {'record_execution','record_rollback'}:
        if not (actor['admin'] or OPS_ROLES&actor['roles']):denied('需要对应执行岗位。')
        if doc.assigned_to!=actor['user']:denied('仅本记录实际执行责任人可以登记执行结果。')
        if doc.status not in {'Approved','Active','In Progress'}:frappe.throw('须完成审批并开始本次实际执行登记。')
        entry=proof(doc,extra)
        required(extra,'execution_id','environment','started_at','finished_at','outcome')
        identifier(extra['execution_id'],'实际执行编号')
        start=get_datetime(extra['started_at']);end=get_datetime(extra['finished_at'])
        if start>end or end>now_datetime():frappe.throw('实际执行时间须已发生，结束不早于开始。')
        if extra['outcome'] not in {'Succeeded','Failed','Unknown'}:frappe.throw('执行结果须为成功、明确失败或待核实。')
        if doc.kind=='release':
            approvals=current.get('plan_approvals') or {}
            if set(approvals)!={'business','it'} or approvals['business']['actor']==approvals['it']['actor']:frappe.throw('缺少本版独立双审批。')
            for slot,roles in [('business',{'Rehab Business Approver','Rehab Manager'}),('it',TECH_ROLES)]:
                if not roles&set(frappe.get_roles(approvals[slot]['actor'])):frappe.throw('原审批岗位已失效，须重新审批。')
                if not approvals[slot].get('at') or get_datetime(approvals[slot]['at'])>start:frappe.throw('实际执行须发生在本版双审批完成之后。')
            if not get_datetime(data['window_start'])<=start<=end<=get_datetime(data['window_end']):frappe.throw('实际执行不在本版批准窗口内。')
            required(extra,'backup_reference','backup_verified_at','deployed_version')
            if get_datetime(extra['backup_verified_at'])>start:frappe.throw('备份须在实际执行前完成核验。')
            if action=='record_execution' and extra['deployed_version']!=data['app_version']:frappe.throw('实际版本与获批版本不一致。')
            if extra['environment']!=data.get('environment','rehab.myyr.top'):frappe.throw('实际环境与批准环境不一致。')
            if action=='record_rollback':
                if not current.get('execution'):frappe.throw('须先保留原发布实际结果。')
                required(extra,'new_business_evidence')
                if extra.get('preserves_new_business') is not True:frappe.throw('回退须核对升级窗口新增业务保留证据，不能覆盖历史。')
        else:
            allowed={row['value'] for row in restore_targets()}
            local_site=getattr(frappe.local,'site','')
            is_isolated_self=(local_site==frappe.conf.db_name=='test_rehab_adminv11_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails)
            if extra['environment']!=data['isolated_target'] or extra.get('isolated_confirmed') is not True or extra['environment'] not in allowed or (extra['environment']==local_site and not is_isolated_self):
                frappe.throw('恢复仅可登记服务器已核实的获批隔离目标，生产站点不能作为演练目标。')
            if not doc.get('reviewed_at') or get_datetime(doc.reviewed_at)>start:frappe.throw('恢复演练实际执行须在独立审批完成之后。')
        key='rollback_execution' if action=='record_rollback' else 'execution'
        if current.get(key):frappe.throw('实际执行证据已登记，不能覆盖；应查询原执行并追加核验。')
        allowed=('execution_id','environment','started_at','finished_at','outcome','backup_reference','backup_verified_at','deployed_version','new_business_evidence','preserves_new_business','isolated_confirmed')
        entry.update(plain({field:extra[field] for field in allowed if field in extra}));entry['source']='Authorized operator evidence';entry['automatically_executed']=False
        claim_execution(doc,entry,action)
        current[key]=entry
        return dict(status='Pending Verification',result=current)
    if doc.status!='Pending Verification':frappe.throw('须先登记已实际发生的执行。')
    execution=current.get('rollback_execution') or current.get('execution')
    if not execution:frappe.throw('缺少实际执行记录，不能进行上线或恢复验证。')
    if actor['user'] in {doc.created_by,doc.assigned_to,execution['actor']}:denied('须由独立于申请人和执行人的人员复核。')
    if not (actor['admin'] or REVIEW_ROLES&actor['roles']):denied('缺少独立业务复核岗位。')
    if action=='verify_restore' and doc.kind!='restore_drill' or action=='verify_execution' and doc.kind!='release':frappe.throw('验证类型不属于此对象。')
    keys=('database','relationships','attachments','signatures') if doc.kind=='restore_drill' else ('version','login','business','evidence','new_business')
    passed=complete_checks(extra.get('checks'),keys)
    verification=proof(doc,extra);verification.update(checks=plain(extra['checks']),passed=passed)
    current['execution_verifications']=(current.get('execution_verifications') or [])+[verification]
    if passed and execution['outcome']!='Succeeded':frappe.throw('实际执行明确失败或结果待核实，不能验证为完成。')
    current['execution_verification']=verification
    return dict(status='Completed' if passed else 'In Progress',result=current)

def datasets(doc,actor):
    """Only data owned by the already-authorized record; no invented rows."""
    data=json.loads(doc.data_json or '{}');current=result(doc)
    events=frappe.get_all('Rehab Admin Event',filters={'record':doc.name},fields=['name','action','actor','creation','note'],order_by='creation desc',limit_page_length=101)
    for row in events:row['actor_name']=frappe.db.get_value('User',row.actor,'full_name') or '历史人员'
    value=dict(review_history=plain(events[:100]),history_truncated=len(events)>100,
        matrix=data.get('matrix') or [],field_scope=data.get('field_scope') or [],output_matrix=data.get('output_matrix') or [],
        grant_records=(current.get('activation') or {}).get('grants') or [],grant_impact=current.get('permission_simulation') or {},
        preview=current.get('preview') or [],dictionary_impact=current.get('resource_impact') or {},
        qualification_evidence=current.get('attachments') or [],code_relations=[],references=[],
        execution=current.get('execution'),rollback_execution=current.get('rollback_execution'),
        execution_verifications=current.get('execution_verifications') or [],retest_history=current.get('retest_history') or [])
    if data.get('target_doctype') in {'Therapy Type','Rehab Resource','Healthcare Service Unit'} and data.get('target_name'):
        source=native(data['target_doctype'],data['target_name'])
        value['source_version']=str(source.modified)
        links={'Therapy Type':[('Rehab Order','therapy_type'),('Rehab Staff Shift','therapy_type')],
               'Rehab Resource':[('Rehab Treatment Task','room' if source.get('resource_type')=='Room' else 'equipment')],
               'Healthcare Service Unit':[('Rehab Resource','native_service_unit')]}
        for dt,field in links[data['target_doctype']]:
            if not frappe.has_permission(dt,'read'):continue
            filters={field:source.name}
            if doc.company and frappe.get_meta(dt).has_field('company'):filters['company']=doc.company
            for row in frappe.get_list(dt,filters=filters,fields=['name','modified'],page_length=101):
                value['references'].append(dict(doctype=dt,name=row.name,modified=str(row.modified)))
    activation=current.get('activation') or {}
    value['qualification_evidence']=[dict(item=row.get('file_name') or row.get('name'),reference=row.get('sha256'),status='已登记，下载时再核验') for row in current.get('attachments') or []]
    if data.get('evidence_reference'):
        value['qualification_evidence'].append(dict(item='来源依据',reference=data['evidence_reference'],status=doc.status))
    value['evidence']=[dict(**row,actor_name=frappe.db.get_value('User',row.get('uploaded_by'),'full_name') if row.get('uploaded_by') else '未记录',status='已登记') for row in current.get('attachments') or []]
    value['grant_scope']=[dict(dimension=row.get('allow'),boundary=row.get('applicable_for'),requested=row.get('for_value')) for row in data.get('grant_scope') or [] if isinstance(row,dict)]
    value['grant_records']=[dict(name=row.get('name') or row.get('reference') or '未新增范围行',scope=' / '.join(str(row.get('fields',{}).get(key) or '') for key in ('allow','for_value','applicable_for')),status='保留原范围' if row.get('already_allowed') or row.get('already_unrestricted') else doc.status) for row in activation.get('grants') or []]
    if activation.get('role'):
        value['grant_records'].append(dict(name=activation['role'],scope=activation.get('doctype'),status=doc.status))
    value['grant_impact']=[dict(dimension=row.get('doctype')+' / '+row.get('action'),before='允许' if row.get('current_allowed') else '拒绝',after='核验期望：'+('允许' if row.get('expected') else '拒绝') if type(row.get('expected')) is bool else '未指定期望') for row in (current.get('permission_simulation') or {}).get('rows') or []]
    value['field_scope']=[dict(field=row.get('field') or row.get('fieldname'),display=row.get('display') or row.get('sensitivity'),scope=row.get('scope')) for row in data.get('field_scope') or [] if isinstance(row,dict)]
    if doc.kind=='role_profile':
        value['field_scope']=[];value['output_matrix']=data.get('matrix') or []
        value['role_boundaries']=[dict(dimension='数据范围',source='原生 User Permission 与康复逐次业务守卫',status='沿用既有范围；不把业务说明作为新增限制'),dict(dimension='敏感字段',source='现有 DocField.permlevel 对应原生矩阵',status='按实际层级配置读取/写入；同级字段不支持任意脱敏；其他岗位仍叠加'),dict(dimension='输出',source='同一 DocPerm 矩阵 print / export 与原生来源输出校验',status='独立动作核验；数据读取权不代替输出权')]
        for dt in sorted({row.get('doctype') for row in data.get('matrix') or [] if isinstance(row,dict) and isinstance(row.get('doctype'),str)}):
            if not dt.startswith('Rehab ') or dt.startswith('Rehab Admin ') or not frappe.db.exists('DocType',dt) or not frappe.has_permission(dt,'read'):continue
            for field in frappe.get_meta(dt).fields:
                if field.fieldtype in {'Section Break','Column Break','Tab Break','HTML','Button','Heading'}:continue
                granted=any(row.get('doctype')==dt and row.get('permlevel',0)==int(field.permlevel or 0) and row.get('read') for row in data.get('matrix') or [])
                planned='本版本可读' if doc.status=='Active' else '本草稿拟可读'
                value['field_scope'].append(dict(field=frappe._(field.label or field.fieldname),field_key=dt+'.'+field.fieldname,display=('界面隐藏；' if field.hidden else '')+(planned if granted else '本版本未授予读取'),scope='权限级'+str(field.permlevel or 0)+('；其他岗位仍叠加' if field.permlevel else '；叠加当前患者权限')))
                if len(value['field_scope'])>=1000:break
            if len(value['field_scope'])>=1000:break
    value['tasks']=[dict(task=row.get('task'),responsible=data.get('staff'),scope=data.get('scope')) for row in data.get('tasks') or [] if isinstance(row,dict)]
    impact=current.get('resource_impact') or {}
    value['dictionary_impact']=[dict(object=row.get('name'),change=data.get('operation') or '待核对',effect=' / '.join(str(row.get(k) or '') for k in ('starts_at','ends_at','status')),history='保留原任务与执行历史') for row in impact.get('tasks') or []]
    value['resource_impact']=[dict(object=row.get('name'),evaluation=row.get('status'),handling='先核对预约后通过原生门禁处理') for row in impact.get('tasks') or []]
    value['references']=[dict(item=row['name'],source=row['doctype'],handling='保留来源引用，版本 '+row['modified']) for row in value['references']]
    value['code_relations']=[dict(type=doc.kind,entry=data.get('target_name') or activation.get('name'),code=data.get('code') or data.get('external_code'))] if data.get('target_doctype') else []
    if activation.get('item_code'):value['code_relations'].append(dict(type='原生服务项（未启用收费）',entry=activation.get('item'),code=activation['item_code']))
    value['code_mappings']=[dict(system=data.get('system'),external_code=data.get('external_code'),object=data.get('target_doctype'),target_name=data.get('target_name'))] if doc.kind=='code_mapping' else []
    value['preview']=[dict(**row,reason='；'.join(row.get('errors') or []),status='Valid' if row.get('valid') else 'Rejected') for row in current.get('preview') or []]
    labels={'access':'访问范围','output':'输出权限','expiry':'到期撤权','revocation':'主动撤权','version':'实际版本','login':'登录入口','business':'业务恢复','evidence':'关联证据','new_business':'新增业务保留','database':'数据库','relationships':'关系完整性','attachments':'附件完整性','signatures':'签署证据'}
    verification=current.get('execution_verification') or {}
    value['execution_checks']=[dict(name=labels.get(row.get('key'),row.get('key')),evidence=row.get('evidence'),passed=row.get('passed')) for row in verification.get('checks') or []]
    value['rollback_checks']=value['execution_checks'] if current.get('rollback_execution') else []
    value['checks']=[dict(name=labels.get(row.get('key'),row.get('key') or row.get('name')),evidence=row.get('evidence'),passed=row.get('passed')) for row in current.get('retest_checks') or []]
    value['failed_checks']=[dict(name=row['name'],evidence=row['evidence'],remediation='待责任人重新实施') for row in value['checks'] if row['passed'] is False]
    value['release_approvals']=[dict(name={'business':'业务审批','it':'信息科审批'}.get(slot,slot),actor_name=frappe.db.get_value('User',row.get('actor'),'full_name') or '历史人员',evidence=row.get('reason'),status='已批准') for slot,row in (current.get('plan_approvals') or {}).items()]
    value['receipts']=[dict(at=row.get('finished_at') or row.get('at'),actor_name=frappe.db.get_value('User',row.get('actor'),'full_name') or '历史人员',stage=stage,evidence_reference=row.get('evidence_reference'),status=row.get('outcome') or ('Passed' if row.get('passed') else 'Failed'),next_action='独立核验' if stage!='独立核验' else doc.status) for stage,row in [('实际执行登记',current.get('execution')),('实际回退登记',current.get('rollback_execution')),('独立核验',current.get('execution_verification'))] if row]
    execution=current.get('execution') or {}
    value['backup_inventory']=[dict(backup_reference=execution['backup_reference'],created_at=execution.get('backup_verified_at'),status='实际责任人登记，需独立核验')] if execution.get('backup_reference') else []
    if doc.kind=='staff_change':
        impact=current.get('staff_change_impact') or {}
        rows=[dict(**row,type='待执行任务') for row in impact.get('future_tasks') or []]+[dict(**row,type='正在执行') for row in impact.get('running_executions') or []]+[dict(**row,type='待处理转派') for row in impact.get('pending_transfers') or []]
        value['impact']=rows
        value['staff_change_impact']=[dict(item=row['name'],before=row['type'],after='须通过原临床流程处理，行政待办不代替本人接收') for row in rows]
        value['staff_change_handoff']=[];value['handoff_tasks']=[]
        for row in current.get('handoff_tasks') or []:
            task=frappe.db.get_value('ToDo',row['name'],['name','status','allocated_to','modified'],as_dict=True)
            if not task:continue
            name=frappe.db.get_value('User',task.allocated_to,'full_name') or '历史人员'
            value['handoff_tasks'].append({**row,'status':task.status,'responsible':task.allocated_to,'responsible_name':name,'modified':str(task.modified)})
            value['staff_change_handoff'].append(dict(object=task.name,route='/app/todo/'+task.name,result='行政交接协调：'+task.status+' · '+name))
        value['staff_plan']=[dict(planned_at=data.get('valid_from'),actual_applied=bool(current.get('activation')),source=impact.get('source_name'),source_version=impact.get('source_version'),other_scope_pending=impact.get('other_scope_pending',False))]
    elif data.get('staff') and doc.module_code=='01':
        from rehab.admin_api import impact as staff_impact
        value['impact']=staff_impact(data['staff'],doc.company)['tasks']
        value['qualifications']=[dict(therapy_type=data.get('therapy_type'),scope=data.get('scope') or data.get('evidence_reference'),status=doc.status)] if doc.kind=='qualification' else []
        value['staff_change_impact']=[dict(item=row['name'],before=row.get('status'),after='须先完成任务交接，原任务保持') for row in value['impact']]
        value['staff_change_handoff']=[dict(object=row['name'],route='/rehab/04/04',result='待原生转派与本人接收') for row in value['impact']]
    return value

def native_data(source,name,actor):
    from rehab.admin_sources import SOURCES
    if source not in SOURCES:return {}
    dt=SOURCES[source][0];doc=native(dt,name)
    value=dict(source_version=str(doc.modified))
    if dt=='Rehab Staff Shift':
        value['qualifications']=[dict(therapy_type=doc.therapy_type,scope=doc.get('credential_reference') or '缺少原生资质依据',status='启用' if doc.enabled else '停用')]
        value['qualification_evidence']=[dict(item='班次专业核验',reference=doc.get('credential_reference') or '未提供',status='已有核验人记录' if doc.get('verified_by') else '待核实')]
        from rehab.admin_api import impact as staff_impact
        value['impact']=[row for row in staff_impact(doc.therapist,doc.company)['tasks'] if row.get('therapy_type')==doc.therapy_type]
    elif dt=='Role':
        from rehab.admin_api import role_matrix
        value['role_copy_sources']=[dict(dimension=row.get('parent'),source=doc.name,status='当前原生权限') for row in role_matrix(doc.name)['permissions']]
    elif dt=='Rehab Acupoint':
        value['acupoint_references']=[dict(item='权威来源与版本',reference=' / '.join(str(doc.get(key) or '') for key in ('source_reference','source_version')),responsible=frappe.db.get_value('User',doc.get('reviewed_by'),'full_name') if doc.get('reviewed_by') else '待专业核验')]
        if doc.get('location'):value['acupoint_references'].append(dict(item='专业定位',reference=doc.location,responsible=frappe.db.get_value('User',doc.get('reviewed_by'),'full_name') if doc.get('reviewed_by') else '待专业核验'))
    elif dt=='Rehab Resource':
        value['resource_references']=[dict(resource=doc.resource_name,constraint=doc.resource_type,impact='启用' if doc.enabled else '停用')]
        if doc.get('native_service_unit') and frappe.has_permission('Healthcare Service Unit','read',doc=doc.native_service_unit):
            unit=native('Healthcare Service Unit',doc.native_service_unit)
            value['resource_references'].append(dict(resource=unit.name,constraint='原生预约容量 '+str(unit.get('service_unit_capacity') or ''),impact='容量调整须重新核对预约'))
    if dt=='Healthcare Practitioner':
        user=doc.get('user_id');employee=doc.get('employee')
        value['identity_checks']=[dict(item='医疗人员',source=doc.name,status='原生记录存在')]
        if user:
            account=native('User',user)
            value['identity_checks'].append(dict(item='院内账号',source=account.full_name,status='启用' if account.enabled else '停用'))
            duplicates=frappe.get_list('Healthcare Practitioner',filters={'user_id':user,'name':['!=',doc.name]},fields=['name','practitioner_name'],page_length=101)
            value['identity_conflicts']=[dict(field='已有同账号人员',existing=row.practitioner_name,requested=doc.practitioner_name) for row in duplicates]
        if employee and frappe.has_permission('Employee','read',doc=employee):
            staff=native('Employee',employee);value['identity_checks'].append(dict(item='人事档案',source=staff.employee_name,status='已关联'))
        # Only authorized management records, never aggregate unrelated patients.
        from rehab.admin_api import project
        identities=[item for item in (doc.name,user) if item]
        records=frappe.db.sql("select name,data_json from `tabRehab Admin Record` where module_code='01' and kind in ('qualification','identity','staff_change') and JSON_UNQUOTE(JSON_EXTRACT(data_json,'$.staff')) in ("+','.join(['%s']*len(identities))+") order by modified desc limit 501",tuple(identities),as_dict=True)
        qualifications=[];corrections=[]
        for row in records:
            if json.loads(row.data_json or '{}').get('staff') not in {name for name in (doc.name,user) if name}:continue
            try:related=project(frappe.get_doc('Rehab Admin Record',row.name))
            except frappe.PermissionError:continue
            if related['kind']=='qualification':qualifications.append(dict(therapy_type=related['data'].get('therapy_type'),scope=related['data'].get('scope') or related['data'].get('evidence_reference'),status=related['status'],name=related['name']))
            else:corrections.append(dict(step=related['title'],evidence=related['data'].get('evidence_reference') or related['data'].get('reason'),status=related['status']))
        value.update(qualifications=qualifications,identity_corrections=corrections,related_truncated=len(records)>500)
    return value

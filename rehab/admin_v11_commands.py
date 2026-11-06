"""V11 administration commands preserve native authority and actual evidence.

Called inside admin_api.command's actor lock, object lock, and idempotent transaction.
No command runs shell code, a deployment, a database restore, or a vendor request.
"""
import json
import re
import frappe
from frappe.utils import get_datetime, now_datetime
from rehab.admin_policy import canonical,digest,required,identifier,TECH_ROLES,OPS_ROLES,REVIEW_ROLES,COMMAND,controlled

SPECIAL_ACTIONS={'apply_master','simulate_permissions','resource_impact','acupoint_preview','acupoint_approve','record_retest','record_execution','record_rollback','verify_execution','verify_restore'}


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
            doc.set(target,data[key])
    doc.save()  # Native resource/capacity, reference and scheduling guards still run.
    return dict(doctype=dt,name=doc.name,operation=operation,before=before,after=plain(doc.as_dict()),impact=impact,history_preserved=True)

def activate_staff_change(record,data,actor):
    if data.get('change_type')!='调岗':return None
    if not actor['admin']:denied('仅人员管理岗位可以落实已审批调岗。')
    required(data,'staff','target_department','expected_source_version','reason')
    doc=native('Healthcare Practitioner',data['staff'],data['expected_source_version'],True)
    target=native('Medical Department',data['target_department'])
    if not doc.user_id:frappe.throw('人员没有核实的账号映射。')
    if frappe.db.exists('Rehab Treatment Task',{'assigned_to':doc.user_id,'status':['in',['Scheduled','Accepted']],'ends_at':['>=',now_datetime()]}) or frappe.db.exists('Rehab Treatment Execution',{'actor':doc.user_id,'status':'Running'}):
        frappe.throw('调岗前须完成未来任务改派、接收及当前执行交接；本操作不冒充接收人确认。')
    before=dict(department=doc.department,user_id=doc.user_id)
    doc.department=target.name;doc.save()
    frappe.clear_cache(user=doc.user_id)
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
    if doc.kind in {'release','restore_drill'} and action in {'feedback','verify'}:
        frappe.throw('发布和恢复须通过实际执行登记及独立验证入口，普通实施反馈不能代替部署或恢复。')
    if doc.kind=='security_issue' and action=='verify':
        checks=extra.get('checks')
        if not isinstance(checks,list) or len(checks)!=4 or any(not isinstance(row,dict) or type(row.get('passed')) is not bool or not row.get('evidence') for row in checks):frappe.throw('须保存四项独立复测的实际结论和证据。')
        current=result(doc)
        current['retest_checks']=plain(checks)
        current['retest_history']=(current.get('retest_history') or [])+[dict(actor=actor['user'],at=str(now_datetime()),checks=plain(checks))]
        doc.result_json=canonical(current)

def handle(doc,action,data,extra,actor):
    if action not in SPECIAL_ACTIONS:return None
    current=result(doc)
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
        source=native('Rehab Acupoint',activation['name'])
        if source.company!=doc.company or source.enabled:frappe.throw('词条范围不符或已完成核验，请重新读取原状态。')
        from rehab import acupoint_review
        if action=='acupoint_preview':current['acupoint_review']=acupoint_review.preview([source.name])
        else:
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
               'Rehab Resource':[('Rehab Treatment Task','room' if source.resource_type=='Room' else 'equipment')],
               'Healthcare Service Unit':[('Rehab Resource','native_service_unit')]}
        for dt,field in links[data['target_doctype']]:
            if not frappe.has_permission(dt,'read'):continue
            filters={field:source.name}
            if doc.company and frappe.get_meta(dt).has_field('company'):filters['company']=doc.company
            for row in frappe.get_list(dt,filters=filters,fields=['name','modified'],page_length=101):
                value['references'].append(dict(doctype=dt,name=row.name,modified=str(row.modified)))
    return value

def native_data(source,name,actor):
    from rehab.admin_sources import SOURCES
    if source not in SOURCES:return {}
    dt=SOURCES[source][0];doc=native(dt,name)
    value=dict(source_version=str(doc.modified))
    if dt=='Healthcare Practitioner':
        user=doc.get('user_id');employee=doc.get('employee')
        value['identity_checks']=[dict(kind='医疗人员',identifier=doc.name,matched=True)]
        if user:
            account=native('User',user)
            value['identity_checks'].append(dict(kind='院内账号',identifier=user,label=account.full_name,enabled=bool(account.enabled),matched=True))
            duplicates=frappe.get_list('Healthcare Practitioner',filters={'user_id':user,'name':['!=',doc.name]},fields=['name','practitioner_name'],page_length=101)
            value['identity_conflicts']=plain(duplicates)
        if employee and frappe.has_permission('Employee','read',doc=employee):
            staff=native('Employee',employee);value['identity_checks'].append(dict(kind='人事档案',identifier=staff.name,label=staff.employee_name,matched=True))
        # Only authorized management records, never aggregate unrelated patients.
        from rehab.admin_api import project
        records=frappe.get_all('Rehab Admin Record',filters={'module_code':'01','kind':['in',['qualification','identity','staff_change']]},fields=['name','data_json'],order_by='modified desc',limit_page_length=501)
        qualifications=[];corrections=[]
        for row in records:
            if json.loads(row.data_json or '{}').get('staff') not in {name for name in (doc.name,user) if name}:continue
            try:related=project(frappe.get_doc('Rehab Admin Record',row.name))
            except frappe.PermissionError:continue
            (qualifications if related['kind']=='qualification' else corrections).append(related)
        value.update(qualifications=qualifications,identity_corrections=corrections,related_truncated=len(records)>500)
    return value

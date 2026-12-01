"""Session-authenticated administration API for the app-owned Ant Design Pro SPA."""
from rehab.function_access import individual_functions
from rehab.function_access import business_whitelist, business_functions
import json
import uuid
from functools import wraps
import frappe
from frappe.utils import cint, get_datetime, now_datetime, today
from rehab.admin_policy import (
    RECORD, EVENT, COMMAND, TECH_ROLES, REVIEW_ROLES, OPS_ROLES, RESPONSIBLE_ROLES, CLINICAL_ROLES,
    MODULES, KINDS, SAFE_ROLES, controlled, canonical, digest, validate_payload, validate_draft,
    transition, import_preview, simulate_rule, required,identifier,
)
from rehab.admin_sources import native_list, record_list, event_list, native_detail
from rehab.screening_api import atomic

def deny(message='当前岗位没有系统管理权限。'):
    frappe.throw(message,frappe.PermissionError)

def validated(fn):
    @wraps(fn)
    def run(*args,**kwargs):
        try:return fn(*args,**kwargs)
        except ValueError as error:frappe.throw(str(error),frappe.ValidationError)
    return run

def creatable(a):
    if a['admin']:return set(KINDS)
    result=set()
    if a['clinical']:result|={'qualification','dictionary','dictionary_import','code_mapping','rule'}
    if 'Rehab Security Reviewer' in a['roles']:result|={'security_check','security_issue','export_request','incident','inspection','handover','remote_session'}
    if OPS_ROLES&a['roles']:result|={'incident','inspection','backup_policy','restore_drill','knowledge','handover','remote_session'}
    return result

def authority(module=None, write=False, company=None, *, review=False):
    user=frappe.session.user
    if user=='Guest':frappe.throw('请先使用医院账号登录。',frappe.AuthenticationError)
    if company is not None and not isinstance(company,str):frappe.throw('机构编号无效。')
    staff=frappe.db.get_value('User',user,['enabled','user_type'],as_dict=True)
    if not staff or not staff.enabled or staff.user_type!='System User':deny()
    # Re-read authority; revocation is effective in an existing session too.
    roles=set(frappe.get_all('Has Role',filters={'parent':user,'parenttype':'User'},pluck='role'))
    if roles:roles-=set(frappe.get_all('Role',filters={'name':['in',list(roles)],'disabled':1},pluck='name'))
    roles.update(individual_functions(user))
    admin=user=='Administrator' or bool(TECH_ROLES & roles)
    clinical=bool(CLINICAL_ROLES & roles)
    review_only=module=='02' and not admin and bool(REVIEW_ROLES & roles)
    if not admin:
        allowed=review_only or (module in {'01','03','04'} and clinical) or (module=='06' and bool(({'Rehab Security Reviewer'}|RESPONSIBLE_ROLES|OPS_ROLES)&roles)) or (module=='07' and bool((REVIEW_ROLES|OPS_ROLES)&roles))
        if not allowed and module is not None:deny()
        if module is None and not ((TECH_ROLES|REVIEW_ROLES|OPS_ROLES|RESPONSIBLE_ROLES|CLINICAL_ROLES)&roles):deny()
    if write and not (admin or (review_only and review) or (module=='07' and bool((OPS_ROLES|REVIEW_ROLES) & roles)) or (module=='06' and bool(({'Rehab Security Reviewer'}|RESPONSIBLE_ROLES|OPS_ROLES)&roles)) or (module in {'01','03','04'} and clinical)):deny()
    if company:
        if not frappe.get_list('Company',filters={'name':company},fields=['name'],page_length=1):deny('不在当前机构授权范围内。')
    return dict(admin=admin,clinical=clinical,roles=roles,user=user,review_only=review_only)

def section(module):
    if not isinstance(module,str) or module not in MODULES:frappe.throw('管理功能编号无效。')
    return module

def parsed(value, fallback=None):
    if isinstance(value,str):
        try:return json.loads(value)
        except (ValueError,TypeError):frappe.throw('内容不是有效JSON。')
    return value if value is not None else fallback

def project(doc):
    a=authority(doc.module_code,company=doc.company)
    if a.get('review_only') and (doc.reviewer!=a['user'] or doc.status=='Draft'):deny('当前岗位仅可查看已送审且指定本人审核的权限申请。')
    if doc.module_code=='06' and not a['admin'] and 'Rehab Security Reviewer' not in a['roles'] and doc.assigned_to!=a['user']:deny('当前岗位仅可处理分派给本人的整改任务。')
    if not a['admin'] and not doc.company:deny('未指定机构的系统配置仅由系统管理岗位查看。')
    result=dict(name=doc.name,module=doc.module_code,kind=doc.kind,title=doc.title,status=doc.status,company=doc.company,department=doc.department,assigned_to=doc.assigned_to,reviewer=doc.reviewer,created_by=doc.created_by,last_edited_by=doc.get('last_edited_by'),reviewed_by=doc.reviewed_by,reviewed_at=doc.reviewed_at,version=str(doc.modified),revision=doc.revision,data=parsed(doc.data_json,{}),result=parsed(doc.result_json,{}),valid_from=doc.valid_from,valid_to=doc.valid_to)
    from rehab.admin_sources import display_users
    display_users(result)
    result['lookup_labels']={}
    for field in ('staff','responsible','user','reviewer','business_approver','it_approver'):
        identifier=result['data'].get(field)
        if not isinstance(identifier,str) or not identifier:continue
        full_name=frappe.db.get_value('User',identifier,'full_name')
        if not full_name and field=='staff':full_name=frappe.db.get_value('Healthcare Practitioner',identifier,'practitioner_name')
        if full_name:result['lookup_labels'][field]=dict(value=identifier,label=full_name)
    for key in ('feedback','verification'):
        if isinstance(result['result'].get(key),dict):display_users(result['result'][key])
    for value in result['result'].get('plan_approvals',{}).values():
        if isinstance(value,dict):display_users(value)
    blocker=None
    if doc.kind in {'connection','interface_mapping','protocol_test','migration'}:blocker='正式厂商适配器或迁移执行器尚未接入，可保存配置及核对证据，当前不能执行正式切换。'
    if doc.kind=='rule' and result['data'].get('domain')=='医嘱':blocker='医嘱仍由原生临床审核与签署服务校验；CA尚未接入，配置生效不能代替有效签署。'
    if doc.kind in {'release','restore_drill'}:blocker='须由隔离恢复或发布工具提供真实执行记录；计划审批不代表已经执行。'
    if doc.kind=='export_permission':blocker='输出须同时满足原生岗位的独立导出或打印权限；数据授权不能替代输出授权。'
    if doc.kind=='dictionary' and result['data'].get('target_doctype')=='Rehab Acupoint':blocker='经络穴位沿用已部署的专业来源核验流程，通用字典表单不能代替来源审核。'
    from rehab.admin_demo_scope import demo_company
    if demo_company(doc.company):blocker='【演示】可在本机构登记、审核和执行本地核验；不作用于正式临床、权限、外部系统和生产运维。'
    result['activation_blocker']=blocker
    if doc.kind=='rule':
        from rehab.admin_v11_integrations import rule_runtime_state
        result.update(rule_runtime_state(doc))
    result['can_edit']=doc.status in {'Draft','Returned'} and doc.kind in creatable(a)
    return result

@business_whitelist(allow_guest=True,methods=['GET'])
def bootstrap():
    user=frappe.session.user
    if user=='Guest':frappe.throw('请先使用医院账号登录。',frappe.AuthenticationError)
    from frappe.sessions import get_csrf_token
    try:a=authority()
    except frappe.PermissionError:a=dict(admin=False,roles=set(),clinical=False)
    staff=frappe.db.get_value('User',user,['full_name','user_type','enabled'],as_dict=True)
    if not staff or not staff.enabled or staff.user_type!='System User':deny()
    modules=list(MODULES) if a['admin'] else sorted(({'01','03','04'} if a['clinical'] else set())|({'02'} if REVIEW_ROLES&a['roles'] else set())|({'06','07'} if 'Rehab Security Reviewer' in a['roles'] else set())|({'06'} if (RESPONSIBLE_ROLES|OPS_ROLES)&a['roles'] else set())|({'07'} if (OPS_ROLES|REVIEW_ROLES)&a['roles'] else set()))
    return dict(user=user,full_name=staff.full_name or user,roles=sorted(a['roles']),csrf_token=get_csrf_token(),site=frappe.local.site,capabilities=dict(read=bool(modules),write=bool(creatable(a)),approve=a['clinical'] or bool(REVIEW_ROLES&a['roles']),modules=modules,create_kinds=sorted(creatable(a))),environment='测试环境' if frappe.local.site.startswith('test_') else '院内系统',version='v6-admin-20261105')

@business_whitelist(methods=['GET'])
def get_catalog():
    authority()
    from pathlib import Path
    return json.loads(Path(__file__).with_name('admin_catalog.json').read_text(encoding='utf-8'))

@business_whitelist(methods=['GET'])
def list_records(module, mode='native', source=None, search='', page=1, page_size=20, company=None, department=None, status=None, kinds=None,domain=None,actor=None,starts_on=None,ends_on=None):
    module=section(module);a=authority(module,company=company)
    if a.get('review_only') and mode!='records':return dict(rows=[],total=0,columns=[],sources=[],notice='当前岗位仅可在变更与审核中查看指定本人的权限申请；不能浏览原生权限目录。')
    assignee=a['user'] if module=='06' and not a['admin'] and 'Rehab Security Reviewer' not in a['roles'] else None
    page=max(1,min(cint(page),10000));page_size=max(1,min(cint(page_size),100));search=str(search or '')[:100]
    if not a['admin'] and not company:
        # Reviewers must choose a currently visible company before reading managed records.
        if mode in {'records','events'}:return dict(rows=[],total=0,columns=[],sources=[],notice='请先选择当前授权机构。')
    if mode=='records':
        kinds=parsed(kinds,[])
        if not isinstance(kinds,list) or any(KINDS.get(k)!=module for k in kinds):frappe.throw('业务类型不属于当前模块。')
        return record_list(module,kinds,search,page,page_size,company,status,reviewer=a['user'] if a.get('review_only') else None,allow_global=a['admin'],assignee=assignee,domain=domain)
    if mode=='events':
        return event_list(module,search,page,page_size,company,allow_global=a['admin'],assignee=assignee)
    if mode!='native':frappe.throw('查询方式无效。')
    if assignee:return dict(rows=[],total=0,columns=[],sources=[],notice='当前岗位仅可处理本人整改任务，请切换到变更与审核并选择所属机构。')
    return native_list(module,source,search,page,page_size,company,department,status,actor,starts_on,ends_on)

@business_whitelist(methods=['GET'])
def detail(name, module, source=None):
    module=section(module);a=authority(module)
    try:identifier(name)
    except ValueError as error:frappe.throw(str(error))
    if source:
        if a.get('review_only'):deny('审核岗位不能浏览原生权限目录。')
        from rehab.admin_sources import SOURCES,ALLOWED
        if source not in ALLOWED[module]:deny()
        return dict(native=native_detail(SOURCES[source][0],name))
    doc=frappe.get_doc(RECORD,name)
    if doc.module_code!=module:deny()
    return project(doc)

@business_whitelist(methods=['GET'])
def options(module):
    a=authority(section(module))
    def rows(dt, label='name'):
        if not frappe.has_permission(dt,'read'):return []
        fields=['name']+([label] if label!='name' and frappe.get_meta(dt).has_field(label) else [])
        return [dict(value=x.name,label=x.get(label) or x.name) for x in frappe.get_list(dt,fields=fields,order_by='name asc',page_length=100)]
    if a.get('review_only'):
        return dict(companies=rows('Company'),departments=[],therapy_types=[],practitioners=[],employees=[],item_groups=[],staff=[],users=[],roles=[],sources={},role_permlevels={},grant_scope_types=[],grantable_doctypes=[],output_doctypes=[],grantable_actions=[],restore_targets=[])
    users=rows('User','full_name');staff=rows('Healthcare Practitioner','practitioner_name')
    from rehab.admin_v11_commands import grantable_doctypes,role_permlevels
    from rehab.admin_grants import scope_types
    targets=frappe.conf.get('rehab_admin_restore_targets') or []
    return dict(companies=rows('Company'),departments=rows('Medical Department'),therapy_types=rows('Therapy Type'),practitioners=staff,employees=rows('Employee','employee_name'),item_groups=rows('Item Group'),staff=staff+[u for u in users if u['value'] not in {s['value'] for s in staff}],users=users,roles=sorted(SAFE_ROLES),sources=dict(his='Not Configured',ca='Not Configured',archive='Not Configured'),
                role_permlevels=role_permlevels() if module=='02' else {},grant_scope_types=scope_types() if module=='02' else [],grantable_doctypes=grantable_doctypes() if module=='02' else [],output_doctypes=grantable_doctypes('output') if module=='02' else [],grantable_actions=['read','write','create','print','export','if_owner'],
                restore_targets=[dict(value=x,label=x) for x in targets if isinstance(x,str) and x!=frappe.local.site])

@business_whitelist(methods=['GET'])
def lookup(module,field,search='',company=None,department=None):
    a=authority(section(module),company=company)
    if a.get('review_only') and field!='companies':deny('审核岗位仅可选择当前授权机构，不能检索原生权限目录。')
    if field=='related_incident':
        if not company:return []
        values=list_records('07',mode='records',kinds=['incident'],search=search,company=company,page_size=30)
        return [dict(value=row['name'],label=row.get('title') or row['name']) for row in values['rows'] if not department or not row.get('department') or row['department']==department]
    sources={'companies':('Company','name'),'departments':('Medical Department','name'),'therapy_types':('Therapy Type','name'),'staff':('User','full_name'),'users':('User','full_name'),'employees':('Employee','employee_name'),'practitioners':('Healthcare Practitioner','practitioner_name')}
    if isinstance(field,str) and field.startswith('grant_scope:'):
        from rehab.admin_grants import ALLOWS
        doctype=field.split(':',1)[1]
        if module!='02' or doctype not in ALLOWS:deny('不支持的授权来源。')
        sources[field]=(doctype,'patient_name' if doctype=='Patient' else 'name')
    if field not in sources:deny('不支持的关联查询。')
    dt,label=sources[field];search=str(search or '').strip()[:80]
    if not frappe.has_permission(dt,'read'):return []
    filters={'enabled':1,'user_type':'System User'} if dt=='User' else ({'status':'Active'} if dt=='Employee' else {})
    if company and frappe.get_meta(dt).has_field('company'):filters['company']=company
    if department and frappe.get_meta(dt).has_field('department'):filters['department']=department
    or_filters=[['name','like','%'+search+'%'],[label,'like','%'+search+'%']] if search else None
    rows=frappe.get_list(dt,filters=filters,or_filters=or_filters,fields=['name']+([label] if label!='name' else []),order_by='name asc',page_length=30)
    return [dict(value=r.name,label=r.get(label) or r.name) for r in rows]

@business_whitelist(methods=['GET'])
def evidence(name, module):
    authority(section(module))
    doc=frappe.get_doc(EVENT,name)
    if doc.module_code!=module:deny()
    if not doc.record:
        from rehab.admin_v11_audit import read,datasets
        return dict(event=read('admin_events',name),datasets=datasets('admin_events',name))
    if doc.record:project(frappe.get_doc(RECORD,doc.record))
    return {key:doc.get(key) for key in ('name','record','action','actor','request_id','before_json','after_json','note','creation')}

@business_whitelist(methods=['GET'])
def impact(staff, company=None):
    authority('01',company=company)
    user=frappe.db.get_value('Healthcare Practitioner',staff,'user_id') or staff
    # Only staffing metadata, no patient names or clinical notes in administration.
    filters=dict(assigned_to=user,status=['in',['Scheduled','Accepted']],ends_at=['>=',now_datetime()])
    if company:filters['company']=company
    rows=frappe.get_list('Rehab Treatment Task',filters=filters,fields=['name','company','department','therapy_type','starts_at','ends_at','status'],order_by='starts_at asc',page_length=100)
    return dict(staff=staff,tasks=rows,truncated=len(rows)==100,history_preserved=True)

def save_doc(doc):
    with controlled():
        if doc.doctype==COMMAND and not frappe.db.exists(COMMAND,doc.name):doc.__islocal=1
        if doc.is_new():doc.insert(ignore_permissions=True,**({'set_name':doc.name} if doc.doctype==COMMAND else {}))
        else:doc.save(ignore_permissions=True)

def append_event(doc,action,request_id,before,note=''):
    after=project(doc)
    after['authorization_snapshot']=dict(actor=frappe.session.user,roles=sorted(frappe.get_roles(frappe.session.user)),company=doc.company,module=doc.module_code)
    event=frappe.get_doc(dict(doctype=EVENT,record=doc.name,module_code=doc.module_code,kind=doc.kind,action=action,actor=frappe.session.user,request_id=request_id,before_json=canonical(before),after_json=canonical(after),note=note[:2000]))
    save_doc(event)

def ensure_reviewer(doc,data):
    if doc.kind=='release':
        required(data,'business_approver','it_approver')
        if data['business_approver']==data['it_approver'] or frappe.session.user in {data['business_approver'],data['it_approver']}:frappe.throw('业务和信息科审批须由不同于登记人的两个实际岗位分别完成。')
        for key,expected in [('business_approver',{'Rehab Business Approver','Rehab Manager'}),('it_approver',TECH_ROLES)]:
            roles=set(business_functions(data[key]))
            if not expected&roles:frappe.throw('发布计划的指定审批人缺少对应岗位。')
        return
    user=data.get('reviewer') or doc.reviewer
    if not user:frappe.throw('送审前须选择实际审核人。')
    if user==frappe.session.user:frappe.throw('登记人不能审核自己的变更。')
    staff=frappe.db.get_value('User',user,['enabled','user_type'],as_dict=True)
    if not staff or not staff.enabled or staff.user_type!='System User':frappe.throw('审核人须为已启用的院内工作人员。')
    roles=set(frappe.get_all('Has Role',filters={'parent':user,'parenttype':'User'},pluck='role'))
    if roles:roles-=set(frappe.get_all('Role',filters={'name':['in',list(roles)],'disabled':1},pluck='name'))
    roles.update(individual_functions(user))
    expected=CLINICAL_ROLES if doc.module_code in {'01','03','04'} and doc.kind not in {'onboarding','identity','organization','staff_change'} else TECH_ROLES|({'Rehab Security Reviewer'} if doc.module_code=='06' else REVIEW_ROLES)
    if not (expected&roles):frappe.throw('所选审核人缺少对应专业或管理审核岗位。')
    if doc.company and not frappe.has_permission('Company','read',doc=doc.company,user=user):frappe.throw('审核人不在此机构授权范围内。')
    doc.reviewer=user

def approval(doc,a):
    if doc.kind=='release':
        data=parsed(doc.data_json,{})
        role='business' if data.get('business_approver')==a['user'] else 'it' if data.get('it_approver')==a['user'] else None
        if not role or doc.created_by==a['user']:deny('仅该计划指定的独立业务与信息科审批人可审批。')
        expected={'Rehab Business Approver','Rehab Manager'} if role=='business' else TECH_ROLES
        if not expected&a['roles']:deny('当前审批岗位已失效。')
        return
    if doc.reviewer!=a['user']:deny('仅此版本指定审核人可提交结论。')
    if a['user'] in {doc.created_by,doc.get('last_edited_by')}:deny('不能审核本人登记或编辑的变更。')
    if doc.module_code in {'01','03','04'} and doc.kind in {'qualification','dictionary','dictionary_import','rule'} and not a['clinical']:deny('此变更须由具有对应机构权限的临床专业岗位审核。')

def validate_links(data):
    for key,dt in [('company','Company'),('department','Medical Department'),('therapy_type','Therapy Type'),('reviewer','User'),('responsible','User'),('business_approver','User'),('it_approver','User')]:
        if data.get(key):
            if not frappe.get_list(dt,filters={'name':data[key]},fields=['name'],page_length=1):deny('不能使用无权读取或不存在的关联：'+key)

def action_checks(doc,action,data,extra,a):
    result=parsed(doc.result_json,{})
    workflow_kinds={'incident','inspection','security_check','security_issue','restore_drill','handover','release','remote_session'}
    if action in {'start','feedback','verify'} and doc.kind not in workflow_kinds:frappe.throw('此类配置通过版本及生效期管理，不支持工单处理状态。')
    if action=='start' and doc.assigned_to and doc.assigned_to!=a['user']:deny('须由实际责任人本人接收并开始处理，不能代替其他工作人员确认。')
    if action=='revoke' and doc.kind in {'organization','onboarding','identity','staff_change','dictionary','dictionary_import'}:frappe.throw('已落实的原生主数据变更不能用撤销管理记录代替回退；请查看引用并提交新的专业变更。')
    if action=='revoke' and doc.kind=='rule' and not a['clinical']:deny('已发布专业规则须由临床专业岗位核对后停止。')
    if action in {'approve','return'}:approval(doc,a)
    if action in {'approve','return'} and extra.get('review_decision') not in (None,action):frappe.throw('审核结论与所选操作不一致，请重新填写本次意见。')
    if action in {'return','revoke'}:required(extra,'reason')
    if action=='submit':
        validate_payload(doc.kind,data)
        ensure_reviewer(doc,data)
        if doc.kind=='rule' and (result.get('simulation_digest')!=digest(data) or not result.get('simulation_passed')):frappe.throw('须先完成此版本全部模拟样例，并修正所有失败项后再送审。')
        if doc.kind=='dictionary_import' and (result.get('source_digest')!=digest(data) or not result.get('preview') or not any(row['valid'] for row in result['preview'])):frappe.throw('请先完成当前批次预览，至少一行通过校验后才能送审；冲突行保留且不发布。')
    if action=='feedback':
        if doc.assigned_to!=a['user']:deny('仅实际责任人可提交实施反馈。')
        required(extra,'reason','evidence_reference')
        from rehab.admin_evidence import has_pdf
        if not has_pdf(doc):frappe.throw('请先上传属于本记录、可读取且完整的实际PDF证据。')
        if doc.kind=='security_check':
            required(extra,'report_date')
            from frappe.utils import getdate
            if getdate(extra['report_date'])>getdate(today()):frappe.throw('正式报告日期不能晚于实际提交日期。')
        result['feedback']=dict(actor=a['user'],at=str(now_datetime()),reason=extra['reason'],evidence_reference=extra['evidence_reference'],**({'report_date':extra['report_date']} if doc.kind=='security_check' else {}))
    if action=='verify':
        if a['user'] in {doc.assigned_to,doc.created_by}:deny('复核人员须独立于登记人与实施责任人。')
        if not (REVIEW_ROLES&a['roles'] or a['admin']):deny('缺少独立复核岗位。')
        required(extra,'reason','evidence_reference')
        from rehab.admin_evidence import has_pdf
        if not has_pdf(doc):frappe.throw('复核关闭前须核对实际PDF材料，不能仅填写报告编号。')
        if doc.kind=='security_issue':
            checks=extra.get('checks')
            if not isinstance(checks,list) or len(checks)!=4 or any(not isinstance(c,dict) or c.get('passed') is not True or not c.get('evidence') for c in checks):frappe.throw('关闭前须逐项完成四个独立复测场景并记录证据。')
        result['verification']=dict(actor=a['user'],at=str(now_datetime()),reason=extra['reason'],evidence_reference=extra['evidence_reference'])
    doc.result_json=canonical(result)

@business_whitelist(methods=['POST'])
@atomic
@validated
def command(module,kind,action,request_id,name=None,expected_version=None,data=None,extra=None):
    module=section(module);review_action=isinstance(action,str) and action in {'approve','return'};a=authority(module,True,review=review_action)
    identifier(name,optional=True)
    if not isinstance(kind,str) or not isinstance(action,str):frappe.throw('操作类型无效。')
    if module=='06' and not a['admin'] and 'Rehab Security Reviewer' not in a['roles'] and action not in {'start','feedback','save_feedback','record_remote_session'} and not (kind=='remote_session' and action in {'save','submit'} and OPS_ROLES&a['roles']):deny('整改责任岗位只能处理本人任务并提交实施反馈。')
    if KINDS.get(kind)!=module:frappe.throw('业务类型与功能不一致。')
    if action=='save' and kind not in creatable(a):deny('当前岗位不能维护此类管理记录。')
    if not a['admin'] and kind in {'organization','onboarding','identity','staff_change','role_profile','temporary_access','cover_access','export_permission','connection','interface_mapping','migration','release'} and action not in {'approve','return','record_execution','record_rollback','verify_execution','verify_restore'} and not (kind=='release' and action=='start'):deny('此管理操作须由医院相应管理岗位执行。')
    try:uuid.UUID(str(request_id))
    except (ValueError,TypeError,AttributeError):frappe.throw('操作请求号无效。')
    data=parsed(data,{});extra=parsed(extra,{})
    from rehab.admin_policy import safe_payload
    try:safe_payload(data);safe_payload(extra)
    except ValueError as error:frappe.throw(str(error))
    # Serialize each actual actor's commands to make idempotency safe under double clicks.
    frappe.db.sql('select name from tabUser where name=%s for update',(a['user'],))
    key=digest([a['user'],request_id]);request_digest=digest(dict(module=module,kind=kind,action=action,name=name,expected_version=expected_version,data=data,extra=extra))
    if frappe.db.exists(COMMAND,key):
        old=frappe.get_doc(COMMAND,key)
        if old.request_digest!=request_digest:frappe.throw('同一请求号不能用于不同操作内容。')
        if old.record:project(frappe.get_doc(RECORD,old.record))
        return parsed(old.receipt_json)
    if name:
        doc=frappe.get_doc(RECORD,name,for_update=True)
        if doc.module_code!=module or doc.kind!=kind:deny('所选记录与当前业务不一致。')
        authority(module,True,doc.company,review=review_action)
        if str(doc.modified)!=str(expected_version):frappe.throw('记录已被其他人员更新，请刷新后重新核对。')
        before=project(doc)
    else:
        if action!='save':frappe.throw('请先保存草稿，再执行后续操作。')
        doc=frappe.new_doc(RECORD);doc.update(dict(module_code=module,kind=kind,status='Draft',revision=0,created_by=a['user'],result_json='{}'));before={}
    from rehab.admin_demo_scope import assert_local_action
    assert_local_action(doc.company if name else data.get('company'),kind,action,data if action=='save' else parsed(doc.data_json,{}))
    if action=='save':
        data={**parsed(doc.data_json,{}),**data}
        try:validate_draft(kind,data)
        except ValueError as error:frappe.throw(str(error))
        if not a['admin'] and not data.get('company'):frappe.throw('请先选择本次变更的所属机构。')
        if kind=='security_issue' and data.get('check_record'):
            check=frappe.get_doc(RECORD,data['check_record']);project(check)
            from rehab.admin_evidence import has_pdf
            if check.kind!='security_check' or check.status!='Completed' or check.company!=data.get('company') or not has_pdf(check) or not parsed(check.result_json,{}).get('feedback',{}).get('report_date'):frappe.throw('须关联同机构已完成独立核验、具有可读取正式PDF报告及日期的安全检查。')
        validate_links(data);authority(module,True,data.get('company'))
        if name and (doc.company or '')!=(data.get('company') or ''):frappe.throw('已有版本不能改换机构，请保留原记录并新建变更。')
        assigned=data.get('responsible') or data.get('staff')
        if assigned and frappe.db.exists('Healthcare Practitioner',assigned):assigned=frappe.db.get_value('Healthcare Practitioner',assigned,'user_id')
        if assigned and not frappe.db.exists('User',assigned):frappe.throw('所选工作人员未绑定有效的院内账号。')
        attachments=parsed(doc.result_json,{}).get('attachments',[])
        previous=parsed(doc.result_json,{})
        unchanged=digest(parsed(doc.data_json,{}))==digest(data)
        retained=dict(previous) if unchanged else {key:previous[key] for key in ('attachments','review_history','execution_history','rollback_history','runs','retest_history','execution_verifications','native_rule','staff_handoff','handoff_tasks','staff_change_impact','inspection_evidence','inspection_issues','remote_history','feedback_history') if key in previous}
        if previous.get('plan_approvals'):retained['review_history']=(retained.get('review_history') or [])+[dict(at=str(now_datetime()),approvals=previous['plan_approvals'],version=str(doc.modified))]
        doc.data_json=canonical(data);doc.title=data['title'];doc.company=data.get('company') or '';doc.department=data.get('department') or '';doc.assigned_to=assigned or '';doc.reviewer=data.get('reviewer') or '';doc.valid_from=data.get('valid_from');doc.valid_to=data.get('valid_to');doc.result_json=canonical(retained)
        doc.last_edited_by=a['user']
    else:data=parsed(doc.data_json,{})
    from rehab import admin_v11_commands as V11
    V11.validate_action(doc,action,data,extra,a)
    handled=V11.handle(doc,action,data,extra,a)
    if handled is None and module in {'04','05'}:
        from rehab.admin_v11_integrations import handle as integration_handle
        handled=integration_handle(doc,action,data,extra,a)
    if handled is None and module in {'06','07'}:
        from rehab.admin_v11_operations import handle as operations_handle
        handled=operations_handle(doc,action,data,extra,a)
    if handled is not None:
        doc.status=handled.get('status') or doc.status
        doc.result_json=canonical({**parsed(doc.result_json,{}),**handled.get('result',{})})
    elif action=='preview':
        if kind!='dictionary_import' or doc.status not in {'Draft','Returned'}:frappe.throw('仅导入草稿可以预览。')
        try:rows=import_preview(data.get('rows'))
        except ValueError as error:frappe.throw(str(error))
        labels=set();items=set()
        for row in rows:
            source=(data.get('rows') or [])[row['row']-1]
            if frappe.db.exists('Therapy Type',row['code']):row['valid']=False;row['errors'].append('原生项目编码已存在，禁止覆盖')
            if frappe.db.exists(RECORD,{'kind':'code_mapping','title':row['code'],'status':'Active'}):row['valid']=False;row['errors'].append('已有生效编码映射')
            if row['label'] in labels or frappe.db.exists('Therapy Type',row['label']):row['errors'].append('原生名称重复，不能覆盖旧来源')
            labels.add(row['label'])
            if frappe.db.exists(COMMAND,digest(['admin-v11-native-code',doc.company,'Therapy Type',row['code']])):row['errors'].append('本地编码已关联原来源')
            if source.get('item_code') in items:row['errors'].append('批内原生服务项编码重复')
            if source.get('item_code'):items.add(source['item_code'])
            from rehab.admin_commands import therapy_values
            try:therapy_values({**source,'item_group':source.get('item_group') or data.get('item_group')})
            except (ValueError,frappe.ValidationError,frappe.PermissionError,frappe.DoesNotExistError):
                row['errors'].append('请核对必填服务项新编码、可读项目分组及5至720分钟时长；不得使用已有服务项编码')
            row['valid']=not row['errors']
        doc.result_json=canonical({**parsed(doc.result_json,{}),'preview':rows,'source_digest':digest(data)})
    elif action=='simulate':
        if kind!='rule' or doc.status not in {'Draft','Returned'}:frappe.throw('仅规则草稿可以模拟。')
        from rehab.admin_v11_integrations import simulate
        try:rows=simulate(data,data.get('test_cases'))
        except ValueError as error:frappe.throw(str(error))
        previous=parsed(doc.result_json,{})
        runs=(previous.get('runs') or [])[-19:]+[dict(at=str(now_datetime()),rows=rows)]
        doc.result_json=canonical({**previous,'simulation_digest':digest(data),'simulation_passed':all(row['passed'] for row in rows),'rows':rows,'runs':runs})
    elif action=='assign':
        required(extra,'user','reason')
        from rehab.admin_commands import assign_role
        assignment=assign_role(doc,extra['user'],a)
        result=parsed(doc.result_json,{})
        result['assignments']=(result.get('assignments') or [])+[assignment]
        doc.result_json=canonical(result)
    else:
        try:new_status=transition(doc.status,action);action_checks(doc,action,data,extra,a)
        except ValueError as error:frappe.throw(str(error))
        if action=='activate':
            from rehab.admin_commands import activate
            if kind in {'rule','connection','interface_mapping','protocol_test','migration'}:
                from rehab.admin_v11_integrations import activate as activate_integration
                result=activate_integration(doc,data,a)
            else:result=activate(doc,data,a)
            doc.result_json=canonical({**parsed(doc.result_json,{}),'activation':result})
            if result.get('pending_native_review'):new_status='Pending Verification'
        if action=='revoke' and kind in {'temporary_access','cover_access','export_permission'}:
            from rehab.admin_grants import revoke
            revoke(doc)
        if action=='revoke' and kind=='role_profile':
            from rehab.admin_commands import revoke_role
            revoke_role(doc,a)
        if action=='approve':
            required(extra,'reason')
            if kind=='release':
                result=parsed(doc.result_json,{})
                approvals=result.get('plan_approvals') or {}
                slot='business' if data.get('business_approver')==a['user'] else 'it'
                if slot in approvals:frappe.throw('当前岗位已提交本版审批，不能重复覆盖原结论。')
                approvals[slot]=dict(actor=a['user'],at=str(now_datetime()),reason=extra['reason'])
                result['plan_approvals']=approvals;doc.result_json=canonical(result)
                new_status='Approved' if set(approvals)=={'business','it'} else 'Pending Review'
            doc.reviewed_by=a['user'];doc.reviewed_at=now_datetime()
        if kind=='release' and action in {'submit','return'}:
            result=parsed(doc.result_json,{})
            if result.get('plan_approvals'):result['review_history']=(result.get('review_history') or [])+[dict(at=str(now_datetime()),approvals=result['plan_approvals'],action=action)]
            result['plan_approvals']={};doc.result_json=canonical(result)
        doc.status=new_status
    doc.revision=cint(doc.revision)+1;save_doc(doc)
    append_event(doc,action,request_id,before,extra.get('reason',''))
    receipt=dict(success=True,status=doc.status,doctype=RECORD,name=doc.name,version=str(doc.modified),request_id=request_id,message='操作已保存；当前状态以回执为准。',result=project(doc))
    save_doc(frappe.get_doc(dict(doctype=COMMAND,name=key,actor=a['user'],request_id=request_id,request_digest=request_digest,record=doc.name,receipt_json=canonical(receipt))))
    return receipt

@business_whitelist(methods=['GET'])
def receipt(request_id):
    authority()
    key=digest([frappe.session.user,request_id])
    if not frappe.db.exists(COMMAND,key):
        from rehab.admin_v11_audit import output_receipt
        return output_receipt(request_id)
    doc=frappe.get_doc(COMMAND,key)
    if doc.actor!=frappe.session.user:deny()
    if doc.record:project(frappe.get_doc(RECORD,doc.record))
    result=parsed(doc.receipt_json)
    if result.get('audit_output'):
        from rehab.admin_v11_audit import output_receipt
        return output_receipt(request_id)
    context=result.get('original_context')
    if context:
        authority('05')
        from rehab.admin_v11_integrations import read_native
        read_native(context['source'],context['name'])
    return dict(found=True,receipt=result)

@business_whitelist(methods=['GET'])
def role_matrix(role):
    if authority('02').get('review_only'):deny('审核岗位仅可核对被派申请内的拟议矩阵，不能浏览原生权限目录。')
    if not frappe.has_permission('Role','read',doc=role):deny()
    fields=['parent','permlevel','if_owner','read','write','create','submit','cancel','delete','print','export','share','report']
    selected=','.join('p.`'+f+'`' for f in fields)
    rows=frappe.db.sql('(select '+selected+' from `tabDocPerm` p where p.role=%s and not exists (select 1 from `tabCustom DocPerm` c where c.parent=p.parent)) union all (select '+selected+' from `tabCustom DocPerm` p where p.role=%s) order by parent,permlevel limit 501',(role,role),as_dict=True)
    if len(rows)>500:frappe.throw('角色权限超过本次可完整核对范围，请在原生权限管理中按业务域拆分后再复制。')
    return dict(role=role,permissions=rows,read_only=True,notice='菜单、操作、数据范围与输出权限独立。此矩阵显示当前原生权限，不自动扩展患者数据范围。')

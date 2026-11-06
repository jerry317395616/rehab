"""Bounded, permission-aware projections of existing masters. Never return secrets."""
import json
import frappe
from frappe.utils import cint,today
from rehab.admin_policy import RECORD, EVENT

SOURCES = {
    'staff': ('Healthcare Practitioner', [('name','人员号'),('practitioner_name','姓名'),('department','科室'),('user_id','账号'),('status','状态')]),
    'employees': ('Employee', [('name','人员号'),('employee_name','姓名'),('department','科室'),('designation','岗位'),('status','状态')]),
    'departments': ('Medical Department', [('name','科室'),('department','科室名称')]),
    'teams': ('Rehab Therapy Team', [('name','编号'),('team_name','治疗组'),('company','机构'),('department','科室'),('enabled','启用')]),
    'roles': ('Role', [('name','角色'),('desk_access','桌面权限'),('disabled','停用')]),
    'therapy_types': ('Therapy Type', [('name','项目编码'),('therapy_type','项目名称'),('default_duration','默认时长')]),
    'acupoints': ('Rehab Acupoint', [('standard_code','标准编码'),('entry_name','名称'),('entry_kind','分类'),('source_reference','权威来源'),('source_version','来源版本'),('enabled','启用')]),
    'resources': ('Rehab Resource', [('name','编号'),('resource_name','资源名称'),('resource_type','类型'),('company','机构'),('department','科室'),('enabled','启用')]),
    'scheduling_rules': ('Rehab Scheduling Limit', [('name','规则编号'),('title','规则'),('version','版本'),('status','状态'),('company','机构'),('valid_from','生效日期'),('reviewer','审核人')]),
    'screening_rules': ('Rehab Screening Rule', [('name','规则编号'),('title','规则'),('version','版本'),('status','状态'),('company','机构'),('reviewer','审核人')]),
    'shifts': ('Rehab Staff Shift', [('name','编号'),('therapist','治疗师'),('company','机构'),('department','科室'),('therapy_type','可执行项目'),('starts_at','开始时间'),('ends_at','结束时间'),('enabled','启用')]),
    'integration_logs': ('Integration Request', [('name','请求编号'),('integration_request_service','服务'),('status','技术状态'),('creation','发生时间'),('modified','更新时间')]),
    'clinical_operations': ('Rehab Clinical Workspace Operation', [('name','操作编号'),('request_id','原请求号'),('action','实际操作'),('actor','操作者'),('creation','发生时间'),('modified','来源版本')]),
    'patient_operations': ('Rehab Patient Operation', [('name','操作编号'),('request_id','原请求号'),('action','实际操作'),('actor','操作者'),('creation','发生时间'),('modified','来源版本')]),
    'alert_deliveries': ('Rehab Alert Delivery', [('name','原消息编号'),('channel','渠道'),('recipient','接收人'),('status','投递状态'),('attempts','实际尝试次数'),('outcome_code','结果码'),('created_at','登记时间'),('changed_at','更新时间')]),
    'clinical_records': ('Rehab Clinical Workspace', [('name','原文书编号'),('kind','文书类别'),('revision','内容版本'),('status','业务状态'),('company','机构'),('author','作者'),('reviewer','审核人'),('modified','来源版本')]),
    'orders': ('Rehab Order', [('name','医嘱编号'),('company','机构'),('clinical_department','科室'),('status','业务状态'),('modified','来源版本')]),
    'activity_logs': ('Activity Log', [('name','事件号'),('subject','事件'),('operation','操作'),('user','账号'),('ip_address','来源IP'),('status','状态'),('creation','发生时间')]),
    'error_logs': ('Error Log', [('name','日志号'),('method','来源'),('creation','发生时间'),('seen','已读')]),
    'job_logs': ('Scheduled Job Log', [('name','任务号'),('scheduled_job_type','任务'),('status','状态'),('creation','发生时间')]),
}
DEFAULTS = {'01':'staff','02':'roles','03':'therapy_types','04':'scheduling_rules','05':'integration_logs','06':'activity_logs','07':'error_logs'}
ALLOWED = {'01':{'staff','employees','departments','teams','shifts'},'02':{'roles'},'03':{'therapy_types','acupoints','resources','departments'},'04':{'scheduling_rules','screening_rules','shifts','resources'},'05':{'integration_logs'},'06':{'activity_logs'},'07':{'error_logs','job_logs'}}
ALLOWED['05'].update({'clinical_operations','patient_operations','alert_deliveries','clinical_records','orders'})

SOURCES.update({source:(EVENT,[('name','事件号'),('action','实际操作'),('actor','操作者'),('creation','发生时间')]) for source in ('admin_events','audit_outputs')})
ALLOWED['06'].update({'admin_events','audit_outputs'})

def available_fields(dt, columns):
    meta = frappe.get_meta(dt)
    return [(key, label) for key,label in columns if key in {'name','modified','creation','owner'} or meta.has_field(key)]

def native_list(module, source=None, search='', page=1, page_size=20, company=None, department=None, status=None,actor=None,starts_on=None,ends_on=None):
    source = source or DEFAULTS[module]
    if source not in ALLOWED[module]: frappe.throw('所选数据来源不属于当前功能。',frappe.PermissionError)
    if source in {'admin_events','audit_outputs'}:
        from rehab.admin_v11_audit import listing
        return listing(source,search,page,page_size,company,department,status)
    if source in {'clinical_operations','patient_operations','alert_deliveries','clinical_records','orders'}:
        from rehab.admin_v11_integrations import native_listing
        return native_listing(source,search,page,page_size,company,department,status)
    if source=='integration_logs' and (company or department):
        return dict(rows=[],total=0,columns=[dict(key=k,title=v) for k,v in SOURCES[source][1]],sources=['Integration Request'],notice='原技术日志没有可核验的机构/科室关联，不能推定为当前范围；请查询有明确业务来源的请求，或经全局授权清除机构筛选查看技术日志。')
    dt,columns = SOURCES[source]; columns = available_fields(dt,columns)
    if not frappe.has_permission(dt,'read'): return dict(rows=[],total=0,columns=[dict(key=k,title=v) for k,v in columns],sources=[dt],notice='当前岗位没有原生来源的读取权限。')
    fields = ['name','modified'] + [k for k,_ in columns if k not in {'name','modified'}]
    filters = {}; meta = frappe.get_meta(dt)
    account_filter=source=='staff' and status in ('Enabled','Disabled','Unbound')
    if source=='activity_logs':
        from frappe.utils import get_datetime
        if actor:filters['user']=actor
        if starts_on and ends_on:
            if get_datetime(starts_on)>get_datetime(ends_on):frappe.throw('审计起始时间不能晚于结束时间。')
            filters['creation']=['between',[get_datetime(starts_on),get_datetime(ends_on)]]
        elif starts_on:filters['creation']=['>=',get_datetime(starts_on)]
        elif ends_on:filters['creation']=['<=',get_datetime(ends_on)]
    for key,value in [('company',company),('department',department),('status',None if account_filter else status)]:
        if value and meta.has_field(key): filters[key] = value
    from rehab.admin_demo_scope import DEPARTMENT, demo_company
    if source=='staff' and demo_company(company):
        # This teaching department has no HR/payroll enrollments or enabled clinicians.
        if department and department!=DEPARTMENT:filters['name']='__no_staff_mapping__'
        filters['department']=DEPARTMENT
    elif source=='staff' and company and not meta.has_field('company'):
        # A company filter must not quietly disappear on global practitioner
        # masters. Use real HR or Rehab-team associations, never guessed labels.
        if meta.has_field('employee') and frappe.has_permission('Employee','read'):
            employees=frappe.get_list('Employee',filters={'company':company},fields=['name'],page_length=1001)
            if len(employees)>1000:frappe.throw('该机构人事关联超过核对范围，请先按院内组织范围细化关联。')
            filters['employee']=['in',[r.name for r in employees] or ['__no_staff_mapping__']]
        elif meta.has_field('user_id') and frappe.has_permission('Rehab Therapy Team','read'):
            team_filters={'company':company,'enabled':1}
            if department:team_filters['department']=department
            teams=frappe.get_list('Rehab Therapy Team',filters=team_filters,fields=['name'],page_length=201)
            if len(teams)>200:frappe.throw('请先选择具体科室后查询人员。')
            members=frappe.get_all('Rehab Therapy Team Member',filters={'parent':['in',[t.name for t in teams] or ['__no_team__']],'valid_from':['<=',today()]},or_filters=[['valid_to','is','not set'],['valid_to','>=',today()]],fields=['therapist'],limit_page_length=1001)
            if len(members)>1000:frappe.throw('请进一步缩小治疗组范围后查询。')
            filters['user_id']=['in',list({r.therapist for r in members}) or ['__no_staff_mapping__']]
        else:
            filters['name']='__no_staff_mapping__'
    or_filters = [[dt,key,'like','%'+search+'%'] for key,_ in columns if meta.get_field(key) and meta.get_field(key).fieldtype in {'Data','Small Text','Link'}] if search else None
    if search: or_filters = (or_filters or []) + [[dt,'name','like','%'+search+'%']]
    args=dict(filters=filters,or_filters=or_filters)
    row_args=dict(fields=fields,order_by='modified desc, name asc',start=(page-1)*page_size,page_length=page_size,**args)
    total_args=dict(fields=[{'COUNT':'name','as':'total'}],**args)
    if account_filter:
        from frappe.model import get_permitted_fields
        if 'user_id' not in get_permitted_fields(dt,permission_type='read'):
            frappe.throw('当前岗位不能核对人员的账号状态。',frappe.PermissionError)
        staff=frappe.qb.DocType(dt);accounts=frappe.qb.DocType('User')
        linked=frappe.qb.from_(accounts).select(accounts.name)
        match=(staff.user_id.isnull()|staff.user_id.notin(linked)) if status=='Unbound' else staff.user_id.isin(linked.where(accounts.enabled==int(status=='Enabled')))
        # Keep the native personnel permission conditions for both the rows and the total.
        rows=frappe.get_list(dt,run=False,**row_args).where(match).run(as_dict=True)
        total=frappe.get_list(dt,run=False,**total_args).where(match).run(as_dict=True)[0].total
    else:
        rows=frappe.get_list(dt,**row_args)
        total=frappe.get_list(dt,**total_args)[0].total
    for row in rows:
        row['_source'] = dt
        display_users(row)
        if source=='staff' and row.get('status')=='Active':row['status_display']='启用'
        if source=='integration_logs':
            row['status_display']='技术处理完成' if row.get('status')=='Completed' else str(row.get('status') or '未知')
            row['business_status']='未提供可验证的业务回执'
        if source=='staff' and 'user_id' in row:
            user=frappe.db.get_value('User',row.user_id,['full_name','enabled'],as_dict=True) if row.get('user_id') else None
            if row.get('user_id'):
                row['account_name']=user.full_name if user else '未绑定';row['account_enabled']=bool(user and cint(user.enabled))
            row['account_status']='Unbound' if not user else 'Enabled' if cint(user.enabled) else 'Disabled'
    if source=='integration_logs':columns.append(('business_status','业务确认'))
    return dict(rows=rows,total=total,columns=[dict(key=k,title=v) for k,v in columns],sources=[dt],notice=None)

def company_scope(company=None,allow_global=False,alias='r'):
    companies=frappe.get_list('Company',filters={'name':company} if company else {},fields=['name'],page_length=501)
    if len(companies)>500:frappe.throw('请先选择具体机构后查询管理记录。')
    values=[row.name for row in companies]
    clause=alias+'.company in ('+','.join(['%s']*len(values))+')' if values else '1=0'
    if allow_global and not company:clause='('+clause+" or coalesce("+alias+".company,'')='')"
    return clause,values

def record_list(module, kinds=None, search='', page=1, page_size=20, company=None, status=None, reviewer=None,allow_global=False,assignee=None,domain=None):
    scope,scope_values=company_scope(company,allow_global)
    clauses=['r.module_code=%s',scope];values=[module,*scope_values]
    if kinds:clauses.append('r.kind in ('+','.join(['%s']*len(kinds))+')');values.extend(kinds)
    if domain:
        if module!='04' or domain not in {'医嘱','筛查','排程','消息'}:frappe.throw('规则业务域无效。')
        clauses.append("JSON_UNQUOTE(JSON_EXTRACT(r.data_json,'$.domain'))=%s");values.append(domain)
    if status:clauses.append('r.status=%s');values.append(status)
    if reviewer:clauses.extend(['r.reviewer=%s',"r.status!='Draft'"]);values.append(reviewer)
    if assignee:clauses.append('r.assigned_to=%s');values.append(assignee)
    if search:clauses.append('(r.title like %s or r.name like %s)');values.extend(['%'+search+'%']*2)
    where=' and '.join(clauses)
    fields=['name','title','kind','status','company','department','assigned_to','reviewer','revision','created_by','modified','valid_from','valid_to']
    rows=frappe.db.sql('select '+','.join('r.'+f for f in fields)+' from `tabRehab Admin Record` r where '+where+' order by r.modified desc,r.name asc limit %s offset %s',tuple(values+[page_size,(page-1)*page_size]),as_dict=True)
    total=frappe.db.sql('select count(*) from `tabRehab Admin Record` r where '+where,tuple(values))[0][0]
    for row in rows:display_users(row)
    columns=[('name','记录编号'),('title','名称'),('kind','业务类型'),('status','状态'),('revision','操作版本'),('reviewer','审核人'),('modified','更新时间')]
    return dict(rows=rows,total=total,columns=[dict(key=k,title=v) for k,v in columns],sources=[RECORD])

def event_list(module, search='', page=1, page_size=20,company=None,allow_global=False,assignee=None):
    scope,scope_values=company_scope(company,allow_global)
    clauses=['e.module_code=%s',scope];values=[module,*scope_values]
    if assignee:clauses.append('r.assigned_to=%s');values.append(assignee)
    if search:clauses.append('(e.record like %s or e.actor like %s or e.request_id like %s)');values.extend(['%'+search+'%']*3)
    where=' and '.join(clauses)
    source=' from `tabRehab Admin Event` e join `tabRehab Admin Record` r on r.name=e.record where '+where
    rows=frappe.db.sql('select e.name,e.record,e.action,e.actor,e.request_id,e.creation,e.note'+source+' order by e.creation desc,e.name desc limit %s offset %s',tuple(values+[page_size,(page-1)*page_size]),as_dict=True)
    total=frappe.db.sql('select count(*)'+source,tuple(values))[0][0]
    for row in rows:display_users(row)
    return dict(rows=rows,total=total,columns=[dict(key=k,title=v) for k,v in [('name','事件号'),('record','管理对象'),('action','实际操作'),('actor','实际操作者'),('request_id','请求号'),('creation','发生时间'),('note','说明')]],sources=[EVENT])

def display_users(row):
    for key in ('actor','user','user_id','therapist','assigned_to','reviewer','created_by','author','recipient'):
        if row.get(key):row[key+'_name']=frappe.db.get_value('User',row[key],'full_name') or '未登记姓名'

def native_detail(dt,name):
    if dt not in {x[0] for x in SOURCES.values()}:frappe.throw('不允许读取此类来源。',frappe.PermissionError)
    special=next((source for source in ('clinical_operations','patient_operations','alert_deliveries','clinical_records','orders') if SOURCES[source][0]==dt),None)
    if special:
        from rehab.admin_v11_integrations import read_native,native_projection
        return native_projection(special,read_native(special,name))
    doc=frappe.get_doc(dt,name);doc.check_permission('read')
    columns=next(cols for source,cols in SOURCES.values() if source==dt)
    keys=[k for k,_ in available_fields(dt,columns)]+['name','modified','creation','owner']
    return {key:doc.get(key) for key in keys}

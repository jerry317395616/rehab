"""Bounded, permission-aware projections of existing masters. Never return secrets."""
import json
import frappe
from frappe.utils import cint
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
    'activity_logs': ('Activity Log', [('name','事件号'),('subject','事件'),('operation','操作'),('user','账号'),('ip_address','来源IP'),('status','状态'),('creation','发生时间')]),
    'error_logs': ('Error Log', [('name','日志号'),('method','来源'),('creation','发生时间'),('seen','已读')]),
    'job_logs': ('Scheduled Job Log', [('name','任务号'),('scheduled_job_type','任务'),('status','状态'),('creation','发生时间')]),
}
DEFAULTS = {'01':'staff','02':'roles','03':'therapy_types','04':'scheduling_rules','05':'integration_logs','06':'activity_logs','07':'error_logs'}
ALLOWED = {'01':{'staff','employees','departments','teams','shifts'},'02':{'roles'},'03':{'therapy_types','acupoints','resources','departments'},'04':{'scheduling_rules','screening_rules','shifts','resources'},'05':{'integration_logs'},'06':{'activity_logs'},'07':{'error_logs','job_logs'}}

def available_fields(dt, columns):
    meta = frappe.get_meta(dt)
    return [(key, label) for key,label in columns if key in {'name','modified','creation','owner'} or meta.has_field(key)]

def native_list(module, source=None, search='', page=1, page_size=20, company=None, department=None, status=None):
    source = source or DEFAULTS[module]
    if source not in ALLOWED[module]: frappe.throw('所选数据来源不属于当前功能。',frappe.PermissionError)
    dt,columns = SOURCES[source]; columns = available_fields(dt,columns)
    if not frappe.has_permission(dt,'read'): return dict(rows=[],total=0,columns=[dict(key=k,title=v) for k,v in columns],sources=[dt],notice='当前岗位没有原生来源的读取权限。')
    fields = ['name','modified'] + [k for k,_ in columns if k not in {'name','modified'}]
    filters = {}; meta = frappe.get_meta(dt)
    for key,value in [('company',company),('department',department),('status',status)]:
        if value and meta.has_field(key): filters[key] = value
    or_filters = [[dt,key,'like','%'+search+'%'] for key,_ in columns if meta.get_field(key) and meta.get_field(key).fieldtype in {'Data','Small Text','Link'}] if search else None
    if search: or_filters = (or_filters or []) + [[dt,'name','like','%'+search+'%']]
    args=dict(filters=filters,or_filters=or_filters)
    rows=frappe.get_list(dt,fields=fields,order_by='modified desc, name asc',start=(page-1)*page_size,page_length=page_size,**args)
    total=frappe.get_list(dt,fields=[{'COUNT':'name','as':'total'}],**args)[0].total
    for row in rows:
        row['_source'] = dt
        display_users(row)
        if source == 'staff' and row.get('user_id'):
            user=frappe.db.get_value('User',row.user_id,['full_name','enabled'],as_dict=True)
            row['account_name']=user.full_name if user else '未绑定';row['account_enabled']=bool(user and user.enabled)
    return dict(rows=rows,total=total,columns=[dict(key=k,title=v) for k,v in columns],sources=[dt],notice=None)

def record_list(module, kinds=None, search='', page=1, page_size=20, company=None, status=None, reviewer=None):
    filters={'module_code':module}
    if kinds:filters['kind']=['in',kinds]
    if company:filters['company']=company
    if status:filters['status']=status
    if reviewer:filters['reviewer']=reviewer
    # Administration access is intentionally separate from clinical patient visibility.
    args=dict(filters=filters,or_filters=[['title','like','%'+search+'%'],['name','like','%'+search+'%']] if search else None)
    rows=frappe.get_all(RECORD,fields=['name','title','kind','status','company','department','assigned_to','reviewer','revision','created_by','modified','valid_from','valid_to'],order_by='modified desc, name asc',limit_start=(page-1)*page_size,limit_page_length=page_size,**args)
    total=frappe.get_all(RECORD,fields=[{'COUNT':'name','as':'total'}],**args)[0].total
    for row in rows:display_users(row)
    columns=[('name','记录编号'),('title','名称'),('kind','业务类型'),('status','状态'),('revision','版本'),('reviewer','审核人'),('modified','更新时间')]
    return dict(rows=rows,total=total,columns=[dict(key=k,title=v) for k,v in columns],sources=[RECORD])

def event_list(module, search='', page=1, page_size=20):
    args=dict(filters={'module_code':module},or_filters=[['record','like','%'+search+'%'],['actor','like','%'+search+'%'],['request_id','like','%'+search+'%']] if search else None)
    rows=frappe.get_all(EVENT,fields=['name','record','action','actor','request_id','creation','note'],order_by='creation desc, name desc',limit_start=(page-1)*page_size,limit_page_length=page_size,**args)
    total=frappe.get_all(EVENT,fields=[{'COUNT':'name','as':'total'}],**args)[0].total
    for row in rows:display_users(row)
    return dict(rows=rows,total=total,columns=[dict(key=k,title=v) for k,v in [('name','事件号'),('record','管理对象'),('action','实际操作'),('actor','实际操作者'),('request_id','请求号'),('creation','发生时间'),('note','说明')]],sources=[EVENT])

def display_users(row):
    for key in ('actor','user','therapist','assigned_to','reviewer','created_by'):
        if row.get(key):row[key+'_name']=frappe.db.get_value('User',row[key],'full_name') or '未登记姓名'

def native_detail(dt,name):
    if dt not in {x[0] for x in SOURCES.values()}:frappe.throw('不允许读取此类来源。',frappe.PermissionError)
    doc=frappe.get_doc(dt,name);doc.check_permission('read')
    columns=next(cols for source,cols in SOURCES.values() if source==dt)
    keys=[k for k,_ in available_fields(dt,columns)]+['name','modified','creation','owner']
    return {key:doc.get(key) for key in keys}

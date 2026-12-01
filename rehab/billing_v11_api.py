"""V11 financial workspaces with source authorization and durable action receipts."""
from rehab.function_access import business_whitelist
import importlib,json,uuid
from functools import wraps
import frappe
from frappe.exceptions import QueryTimeoutError,QueryDeadlockError
from frappe.utils import nowdate,now_datetime,get_system_timezone
from rehab import billing_v11_store as S
from rehab.billing_v11_models import controlled
from rehab.clinical_v8_rules import object_value
from rehab.assessment_rules import digest
from rehab.patient_portal_rules import canonical,page as page_rule
from rehab.patient_v7_policy import request_id
from rehab.protocol_api import actor_lock,checked
from rehab.screening_api import atomic
from rehab.billing_v11_readcache import endpoint as read_endpoint

class BillingRetryError(frappe.ValidationError):
    http_status_code=409

def billing_atomic(fn):
    @wraps(fn)
    def run(*args,**kwargs):
        point='billing_'+uuid.uuid4().hex[:16];frappe.db.savepoint(point)
        try:return fn(*args,**kwargs)
        except Exception as error:
            try:frappe.db.rollback(save_point=point)
            except Exception:frappe.db.rollback()
            if isinstance(error,(QueryTimeoutError,QueryDeadlockError)):
                frappe.throw('当前记录正被其他操作处理，本次事务已回滚。请先查原请求回执，再沿同一请求和内容重试。',BillingRetryError)
            raise
    return run

MODULES={'01':'billing','02':'reconciliation','03':'catalog','04':'insurance'}
def module(menu):
    if menu not in MODULES:frappe.throw('费用与医保菜单无效。')
    return importlib.import_module('rehab.billing_v11_'+MODULES[menu])

@business_whitelist(allow_guest=True,methods=['GET'])
def bootstrap():
    from rehab.document_v10_api import bootstrap as previous
    result=previous()
    result['capabilities']['billing_modules']=S.policy.menus() if S.policy.can() else []
    result['capabilities']['read']=result['capabilities']['read'] or S.policy.can()
    result['version']='v11-billing-20261106'
    return result

@business_whitelist(methods=['POST'])
@read_endpoint
def options(patient='',encounter='',episode='',company=''):
    S.access()
    from rehab.billing_v11_provider import status
    companies=frappe.get_list('Company',fields=['name'],limit_page_length=1001)
    departments=frappe.get_list('Medical Department',fields=['name'],limit_page_length=1001)
    if len(companies)>1000 or len(departments)>1000:frappe.throw('授权主数据超出在线选项范围。')
    service=status(company)
    return dict(companies=[dict(value=x.name,label=x.name) for x in companies],departments=[dict(value=x.name,label=x.name) for x in departments],
        capabilities={k:S.policy.can(k,company) for k in S.policy.ROLES},provider=service,connected=service['his']=='Ready',connection_message=service['message'],connection_scope=service['scope'],now=str(now_datetime()),date=nowdate(),timezone=get_system_timezone())

@business_whitelist(methods=['POST'])
@read_endpoint
def directory(company,search='',selected='',capability='read',department=''):
    S.policy.require('read',company,department)
    if capability not in {'read',*S.policy.ROLES}:frappe.throw('人员岗位类别无效。')
    filters={'enabled':1,'user_type':'System User'}
    rows=frappe.get_all('User',filters=filters,fields=['name','full_name'],limit_page_length=2001)
    if len(rows)>2000:frappe.throw('人员范围过大，请通过院方组织目录缩小范围。')
    term=str(search or '').casefold();out=[]
    for row in rows:
        if row.name!=selected and term and term not in (row.name+' '+(row.full_name or '')).casefold():continue
        if S.policy.can(capability,company,department,row.name):out.append(dict(value=row.name,label=row.full_name or '姓名未登记'))
    return dict(options=out[:100],rows=out[:100],has_more=len(out)>100)

@business_whitelist(methods=['POST'])
@read_endpoint
def source_options(patient='',encounter='',episode='',kind='',company='',search=''):
    S.access()
    if kind=='execution':
        from rehab.billing_v11_sources import candidates,execution
        rows=[]
        for name in candidates(dict(company=company,patient=patient)):
            try:v=execution(name)
            except frappe.PermissionError:continue
            except frappe.ValidationError:continue
            if not search or search in name:rows.append(dict(value=name,label=name+' · '+v['therapy_type'],**v))
        return dict(options=rows)
    return dict(options=[])

@business_whitelist(methods=['POST'])
@read_endpoint
def queue(menu,filters=None,page=1):
    S.access();filters=checked(object_value,frappe.parse_json(filters) or {})
    if menu not in S.policy.menus(filters.get('company',''),filters.get('department','')):S.deny('当前专业岗位无权访问此菜单。')
    result=module(menu).queue(filters,checked(page_rule,page))
    result['capabilities']={k:S.policy.can(k,filters.get('company',''),filters.get('department','')) for k in S.policy.ROLES}
    return S.plain(result)

@business_whitelist(methods=['POST'])
@read_endpoint
def readiness(menu,company,page=1):
    S.access()
    from rehab.billing_v11_readiness import queue as sources
    return S.plain(sources(menu,S.V.ident(company),checked(page_rule,page)))

@business_whitelist(methods=['POST'])
@read_endpoint
def detail(menu,name,episode=''):
    S.access()
    return S.plain(module(menu).detail(S.V.ident(name)))

@business_whitelist(methods=['POST'])
@read_endpoint
def preview(menu,action,data):
    S.access();return S.plain(module(menu).preview(action,checked(object_value,frappe.parse_json(data) or {})))

def receipt_for(doc):
    S.verify_refs(json.loads(doc.refs_json))
    return dict(json.loads(doc.receipt_json),request_id=doc.request_id,found=True,operation=doc.name)

@business_whitelist(methods=['POST'])
def receipt(request):
    S.access();request=checked(request_id,request)
    name=frappe.db.get_value(S.OP,{'actor':frappe.session.user,'request_id':request,
                                  'action':['not like','execution_charge.%']},'name')
    return receipt_for(frappe.get_doc(S.OP,name)) if name else dict(found=False,request_id=request)

@business_whitelist(methods=['POST'])
@billing_atomic
def command(action,request,data):
    S.access()
    if not S.can_write():S.deny('当前只读岗位不能修改费用与医保业务。')
    handlers=[module(menu) for menu in MODULES if action in getattr(module(menu),'ACTIONS',set())]
    if len(handlers)!=1:frappe.throw('费用与医保操作无效。')
    request=checked(request_id,request);data=checked(object_value,frappe.parse_json(data));actor_lock()
    signature=digest([action,data]);matches=frappe.db.sql('select * from `tabRehab Billing Workspace Operation` where actor=%s and request_id=%s lock in share mode',(frappe.session.user,request),as_dict=True);old=matches[0] if matches else None
    if old:
        if old.request_digest!=signature:frappe.throw('同一请求不能更改业务对象或内容。')
        return receipt_for(frappe.get_doc(dict(doctype=S.OP,**old)))
    result,refs,extra=handlers[0].command(action,data,request)
    result=S.plain(result);refs=S.plain(refs);extra=S.plain(extra or {})
    if result.get('name') and frappe.db.exists(S.RECORD,result['name']):
        record=S.read(result['name']);result['record']=S.public(record);result['modified']=str(record.modified)
    if not refs:S.deny('未提供可重新核验的原业务回执。')
    S.verify_refs(refs)
    with controlled():
        doc=frappe.get_doc(dict(doctype=S.OP,actor=frappe.session.user,request_id=request,action=action,request_digest=signature,
            target=result.get('name'),patient=extra.get('patient') or None,encounter_key=extra.get('encounter') or None,
            refs_json=canonical(refs),receipt_json=canonical(dict(result,message=result.get('message') or '本次办理已保存，请核对原始业务回执。')),extra_json=canonical(extra))).insert(ignore_permissions=True)
    return receipt_for(doc)

@business_whitelist(methods=['POST'])
def history(name):
    doc=S.read(name)
    names=frappe.get_all(S.RECORD,filters={'root_record':doc.root_record},pluck='name',order_by='revision desc',limit_page_length=101)
    if len(names)>100:frappe.throw('版本过多，请按原业务编号申请审计。')
    return dict(versions=[dict(S.public(S.read(n)),events=S.history(S.read(n))) for n in names])

@business_whitelist(methods=['GET'])
def download_report(name):
    from rehab.billing_v11_reconciliation import download
    download(name);frappe.db.commit()

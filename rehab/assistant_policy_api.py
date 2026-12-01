"""Independent clinical/technical authorization for actual model processing."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.utils import now_datetime
from rehab.assistant_rules import POLICY,EVENT,normalize_policy
from rehab.assistant_sources import manager,clinical_admin,staff_scope,policy_source,deny,access_fields
from rehab.assistant_provider import ProviderUnavailable
from rehab.protocol_api import checked,actor_lock,request_key,version
from rehab.assessment_api import _visible_link
from rehab.patient_portal_rules import canonical,digest,text,consent,page
from rehab.screening_api import atomic
from rehab.screening_rules import screening_operation


def save(d):
    with screening_operation('assistant'):d.insert(ignore_permissions=True) if d.is_new() else d.save(ignore_permissions=True)
    return d


def event(d,action,reason=''):
    save(frappe.get_doc(dict(doctype=EVENT,company=d.company,reference_doctype=d.doctype,reference_name=d.name,actor=frappe.session.user,event_time=now_datetime(),action=action,reason=reason,source_digest=d.get('source_digest') or d.get('content_digest'))))


def read(name,lock=False):
    if not (manager() or clinical_admin()):deny()
    d=frappe.get_doc(POLICY,checked(text,name,'助手口径编号'),for_update=lock);staff_scope(d.company);access_fields(POLICY)
    if digest(json.loads(d.content_json))!=d.content_digest or digest(json.loads(d.source_json))!=d.source_digest:frappe.throw('助手口径冻结摘要不一致。')
    return d


def projection(d):
    current=False
    try:current=digest(policy_source(json.loads(d.content_json)))==d.source_digest
    except frappe.PermissionError:raise
    except (ProviderUnavailable,frappe.ValidationError):pass
    return dict(document={k:d.get(k) for k in ('name','company','version','status','created_by','reviewer','reviewed_by','submitted_at','reviewed_at','review_note','withdraw_reason','modified')},content=json.loads(d.content_json),provider={k:json.loads(d.source_json)['provider'][k] for k in ('provider','model','location')},source_current=current,can_submit=manager() and d.status=='Draft' and current,can_review=clinical_admin() and d.status=='Pending Review' and d.reviewer==frappe.session.user and current,can_withdraw=manager() and d.status in ('Pending Review','Published'),clinical_execution_authorized=False,billing_authorized=False)


@business_whitelist(methods=['POST'])
@atomic
def create(content,request_id):
    if not manager():deny()
    actor_lock();access_fields(POLICY)
    if isinstance(content,str):
        if len(content.encode())>256*1024:frappe.throw('助手使用口径超过在线录入范围。')
        content=checked(json.loads,content)
    v=checked(normalize_policy,content);staff_scope(v['company']);key=request_key('assistant-policy',request_id);signature=digest(v)
    old=frappe.db.get_value(POLICY,{'request_key':key},['name','request_digest'],as_dict=True)
    if old:
        if old.request_digest!=signature:frappe.throw('同一请求不能改换使用口径。')
        return projection(read(old.name))
    frappe.db.sql('select name from tabCompany where name=%s for update nowait',(v['company'],))
    try:frozen=policy_source(v)
    except ProviderUnavailable:frappe.throw('I-ONE模型服务尚未启用或配置完整，不能冻结模型处理授权。')
    versions=frappe.get_all(POLICY,filters={'company':v['company']},fields=['version'],limit_page_length=1001)
    if len(versions)>=1000:frappe.throw('助手口径超过完整版本范围。')
    number=max([int(x.version) for x in versions] or [0])+1;family=digest(['assistant',v['company']])
    d=frappe.get_doc(dict(doctype=POLICY,company=v['company'],created_by=frappe.session.user,family=family,version=number,version_key=digest([family,number]),status='Draft',request_key=key,request_digest=signature,content_json=canonical(v),content_digest=digest(v),source_json=canonical(frozen),source_digest=digest(frozen),**{k:v[k] for k in ('title','valid_from','valid_to','review_due_on')}));save(d);event(d,'Created','制定人冻结明确的模型、知识和处理范围。');return projection(d)


@business_whitelist(methods=['POST'])
@atomic
def submit(name,expected_modified,reviewed_by,confirmed=False):
    if not manager():deny()
    actor_lock();checked(consent,confirmed);d=read(name,True);version(d,expected_modified)
    if d.status!='Draft' or reviewed_by==d.created_by:frappe.throw('未审核版本须提交给另一名临床及系统管理审核人。')
    if not clinical_admin(reviewed_by) or not _visible_link('Company',d.company,reviewed_by):deny('审核人须具同机构临床审核及系统管理权限。')
    try:frozen=policy_source(json.loads(d.content_json))
    except ProviderUnavailable:frappe.throw('模型服务已不可用，不能提交旧授权。')
    if digest(frozen)!=d.source_digest:frappe.throw('实际知识或模型配置已变化，须建立新版本。')
    d.status='Pending Review';d.reviewer=reviewed_by;d.submitted_at=now_datetime();save(d);event(d,'Submitted','提交指定独立临床及技术审核人。');return projection(d)


@business_whitelist(methods=['POST'])
@atomic
def review(name,expected_modified,decision,note,confirmed=False):
    if not clinical_admin():deny()
    actor_lock();checked(consent,confirmed);d=read(name,True);version(d,expected_modified)
    if d.status!='Pending Review' or d.reviewer!=frappe.session.user or d.created_by==frappe.session.user or decision not in ('approve','reject'):deny()
    if decision=='approve':
        try:frozen=policy_source(json.loads(d.content_json))
        except ProviderUnavailable:frappe.throw('模型服务不可用，不能批准旧授权。')
        if digest(frozen)!=d.source_digest:frappe.throw('实际知识或模型配置已变化，不能批准旧快照。')
    d.status='Published' if decision=='approve' else 'Rejected';d.reviewed_by=frappe.session.user;d.reviewed_at=now_datetime();d.review_note=checked(text,note,'实际审核依据',4000);save(d);event(d,'Approved' if decision=='approve' else 'Rejected',d.review_note);return projection(d)


@business_whitelist(methods=['POST'])
@atomic
def withdraw(name,expected_modified,reason):
    if not manager():deny()
    actor_lock();d=read(name,True);version(d,expected_modified)
    if d.status not in ('Published','Pending Review'):frappe.throw('此版本当前不能停止使用。')
    d.status='Withdrawn';d.withdraw_reason=checked(text,reason,'停止使用依据',4000);save(d);event(d,'Withdrawn',d.withdraw_reason);return dict(name=d.name,status=d.status)


@business_whitelist(methods=['POST'])
def get_record(name):return projection(read(name))


@business_whitelist(methods=['POST'])
def get_records(company,page_number=1):
    if not (manager() or clinical_admin()):deny()
    staff_scope(company);access_fields(POLICY);p=checked(page,page_number);rows=frappe.get_all(POLICY,filters={'company':company},fields=['name','version','status','title','created_by','reviewer','modified'],order_by='version desc',limit_start=(p-1)*20,limit_page_length=21)
    return dict(rows=rows[:20],page=p,has_more=len(rows)>20,can_create=manager())

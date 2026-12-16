"""Native-source accounting policies and independently verified period snapshots."""
from rehab.function_access import business_whitelist, business_functions
import json
import frappe
from frappe.utils import now_datetime,today
from rehab.economics_rules import POLICY,CLOSE,EVENT,normalize_policy,normalize_close,request,allocation_complete
from rehab.economics_sources import access,Native,policy_sources,collect,deny
from rehab.insurance_current import current_sources,read_all,read_doc,source_visible
from rehab.insurance_sources import own_fields
from rehab.patient_portal_rules import canonical,digest,text,consent,page
from rehab.protocol_api import checked,actor_lock,request_key,version
from rehab.screening_api import atomic
from rehab.screening_rules import screening_operation

TYPES={'policy':POLICY,'close':CLOSE}


def save(d):
    with screening_operation('economics'):d.insert(ignore_permissions=True) if d.is_new() else d.save(ignore_permissions=True)
    return d


def log(d,action,reason):
    save(frappe.get_doc(dict(doctype=EVENT,company=d.company,reference_doctype=d.doctype,reference_name=d.name,actor=frappe.session.user,event_time=now_datetime(),action=action,reason=reason,content_digest=d.content_digest)))


def dt(kind):
    if kind not in TYPES:frappe.throw('请选择核算口径或期间核对。')
    return TYPES[kind]


def company_lock(company):frappe.db.sql('select name from tabCompany where name=%s for update nowait',(company,))


def read(kind,name,lock=False):
    from rehab.permissions import is_manager
    access(True)
    if not (is_manager() or 'Rehab Auditor' in business_functions()):deny()
    name=checked(text,name,'核算版本编号');d=frappe.get_doc(dt(kind),name,for_update=lock)
    from rehab.role_scope import require_report
    require_report(d.company,whole=True)
    Native().read('Company',d.company)
    if not own_fields(d.doctype,{f.fieldname for f in d.meta.fields}):deny()
    if digest(json.loads(d.content_json))!=d.content_digest or digest(json.loads(d.source_json))!=d.source_digest:frappe.throw('冻结核算记录的内容或来源摘要不一致。')
    return d


def source(d):
    value=json.loads(d.content_json)
    if d.doctype==POLICY:return policy_sources(checked(normalize_policy,value))
    value=checked(normalize_close,value);query=checked(request,value['company'],value['starts_on'],value['ends_on'],['department'])
    _,frozen=checked(collect,query,True);return frozen


def projection(d,include_source=False):
    # Re-collect on every protected read; a stale snapshot is evidence, not a
    # current balance. Hidden native rows/fields remain a permission error.
    if not own_fields(d.doctype,{f.fieldname for f in d.meta.fields}):deny()
    current=False
    with current_sources():
        if include_source:
            frozen=json.loads(d.source_json);reader=Native()
            for item in frozen['records'].values():reader.read(item['doctype'],item['name'],tuple(item['fields']))
        try:current=digest(source(d))==d.source_digest
        except frappe.PermissionError:raise
        except frappe.ValidationError:pass
    fields=('name','company','version','status','created_by','reviewer','submitted_at','reviewed_by','reviewed_at','review_note','withdraw_reason','modified','content_digest','source_digest')
    from rehab.permissions import is_manager
    manage=is_manager() and (frappe.session.user=='Administrator' or 'Accounts Manager' in business_functions())
    result=dict(document={k:d.get(k) for k in fields},content=json.loads(d.content_json),source_current=current,can_submit=manage and d.status=='Draft' and current,can_review=manage and d.status=='Pending Review' and d.reviewer==frappe.session.user and current,can_withdraw=manage and d.status in ('Pending Review','Published','Verified'),clinical_execution_authorized=False,billing_authorized=False)
    if include_source:result['frozen_source']=json.loads(d.source_json)
    return result


@business_whitelist(methods=['POST'])
@atomic
def create(kind,content,request_id):
    access(True,True);actor_lock();doctype=dt(kind)
    if not own_fields(doctype,{f.fieldname for f in frappe.get_meta(doctype).fields}):deny()
    if isinstance(content,str):
        if len(content.encode())>256*1024:frappe.throw('核算口径内容超过在线录入范围。')
        try:content=json.loads(content)
        except ValueError:frappe.throw('核算口径内容无效。')
    value=checked(normalize_policy if kind=='policy' else normalize_close,content);key=request_key('economics-'+kind,request_id);signature=digest(value)
    existing=frappe.db.get_value(doctype,{'request_key':key},['name','request_digest'],as_dict=True)
    if existing:
        if existing.request_digest!=signature:frappe.throw('同一核算请求不能改换原始内容。')
        return projection(read(kind,existing.name))
    with current_sources():
        from rehab.role_scope import require_report
        require_report(value['company'],whole=True)
        Native().read('Company',value['company']);company_lock(value['company'])
        if kind=='policy':frozen=checked(policy_sources,value)
        else:
            if value['ends_on']>today():frappe.throw('不能确认未来期间费用已经完整归属。')
            query=checked(request,value['company'],value['starts_on'],value['ends_on'],['department']);data,frozen=checked(collect,query,True)
            if data['issues']:frappe.throw('本期间存在未配对治疗、未对平收费总账、退费关系或未归属费用；须处理完整后再提交核对。')
            for axis,label in (('therapist','人员'),('therapy_type','治疗项目')):
                if value.get(axis+'_costs_complete') and not allocation_complete(data,{axis}):frappe.throw('本期间仍有费用缺少'+label+'归属，不能确认该维度完整。')
        family=digest([kind,value['company'],*([value['starts_on'],value['ends_on']] if kind=='close' else [])]);versions=read_all(doctype,filters={'family':family},fields=['version'],limit_page_length=1001)
        if len(versions)>1000:frappe.throw('本核算系列超过完整版本范围。')
        number=max([int(r.version) for r in versions] or [0])+1
        fields=('title','valid_from','valid_to','review_due_on') if kind=='policy' else ('starts_on','ends_on')
        d=frappe.get_doc(dict(doctype=doctype,company=value['company'],family=family,version=number,version_key=digest([family,number]),status='Draft',created_by=frappe.session.user,content_json=canonical(value),content_digest=digest(value),source_json=canonical(frozen),source_digest=digest(frozen),request_key=key,request_digest=signature,**{k:value[k] for k in fields}));save(d);log(d,'Created','实际制定人建立未审核的冻结核算版本。');return projection(d)


def reviewer(user,company):
    from rehab.permissions import is_manager
    from rehab.knowledge_permissions import staff
    name=checked(text,user,'独立审核人');Native().read('User',name,('name','enabled','user_type'))
    d=read_doc('User',name)
    if not d.enabled or d.user_type!='System User' or not staff(name) or not is_manager(name) or name!='Administrator' and 'Accounts Manager' not in business_functions(name) or not source_visible('Company',company,name):deny('审核人须为另一名已启用、具同机构范围及康复/原生财务管理权限的系统人员。')


@business_whitelist(methods=['POST'])
@atomic
def submit(kind,name,expected_modified,reviewed_by,confirmed=False):
    access(True,True);actor_lock();checked(consent,confirmed);d=read(kind,name,True);version(d,expected_modified);company_lock(d.company)
    if d.status!='Draft' or reviewed_by==d.created_by:frappe.throw('仅未审核草稿可提交给另一人审核。')
    with current_sources():
        reviewer(reviewed_by,d.company)
        if digest(source(d))!=d.source_digest:frappe.throw('原始口径或期间来源已变化，请建立新版本，不能改写旧快照。')
        d.status='Pending Review';d.reviewer=reviewed_by;d.submitted_at=now_datetime();save(d);log(d,'Submitted','提交指定独立财务审核人。');return projection(d)


@business_whitelist(methods=['POST'])
@atomic
def review(kind,name,expected_modified,decision,note,confirmed=False):
    access(True,True);actor_lock();checked(consent,confirmed);d=read(kind,name,True);version(d,expected_modified);company_lock(d.company)
    if d.status!='Pending Review' or d.reviewer!=frappe.session.user or d.created_by==frappe.session.user or decision not in ('approve','reject'):deny('仅指定独立审核人可记录本次审核结论。')
    note=checked(text,note,'实际财务审核依据',4000)
    with current_sources():
        if decision=='approve' and digest(source(d))!=d.source_digest:frappe.throw('原生来源已变化，不能批准旧核算快照。')
        d.status=('Published' if kind=='policy' else 'Verified') if decision=='approve' else 'Rejected';d.reviewed_by=frappe.session.user;d.reviewed_at=now_datetime();d.review_note=note;save(d);log(d,'Approved' if decision=='approve' else 'Rejected',note);return projection(d)


@business_whitelist(methods=['POST'])
@atomic
def withdraw(kind,name,expected_modified,reason):
    access(True,True);actor_lock();d=read(kind,name,True);version(d,expected_modified);company_lock(d.company)
    if d.status not in ('Pending Review','Published','Verified'):frappe.throw('该版本当前不能停止使用。')
    d.withdraw_reason=checked(text,reason,'停止使用依据',4000);d.status='Withdrawn';save(d);log(d,'Withdrawn',d.withdraw_reason)
    # Stopping a stale rule must not depend on that rule becoming current.
    return dict(name=d.name,status=d.status,clinical_execution_authorized=False,billing_authorized=False)


@business_whitelist(methods=['POST'])
def get_record(kind,name,include_source=False):
    if include_source is not True and include_source is not False:frappe.throw('请选择是否查看冻结原始来源。')
    return projection(read(kind,name),include_source)


@business_whitelist(methods=['POST'])
def get_records(kind,company,page_number=1):
    from rehab.permissions import is_manager
    access(True)
    if not (is_manager() or 'Rehab Auditor' in business_functions()):deny()
    from rehab.role_scope import require_report
    require_report(company,whole=True)
    Native().read('Company',checked(text,company,'机构'));p=checked(page,page_number);doctype=dt(kind)
    if not own_fields(doctype,{'name','company','version','status','created_by','reviewer','modified','content_digest'}):deny()
    rows=read_all(doctype,filters={'company':company},fields=['name','company','version','status','created_by','reviewer','modified','content_digest'],order_by='creation desc,name',limit_start=(p-1)*20,limit_page_length=21)
    return dict(rows=rows[:20],page=p,has_more=len(rows)>20)


def certification(company,starts_on,ends_on,frozen):
    from rehab.role_scope import require_report
    require_report(company,whole=True)
    rows=read_all(CLOSE,filters={'company':company,'starts_on':starts_on,'ends_on':ends_on,'status':['in',['Verified','Withdrawn']],'reviewed_at':['is','set']},fields=['name','version','status','source_digest','content_json','content_digest'],order_by='version desc',limit_page_length=1)
    if not rows:return None
    d=rows[0]
    if not own_fields(CLOSE,{'name','status','source_digest','content_json','content_digest'}):deny()
    if d.status!='Verified' or d.source_digest!=digest(frozen):return None
    v=checked(normalize_close,json.loads(d.content_json))
    if (v['company'],v['starts_on'],v['ends_on'])!=(company,starts_on,ends_on) or canonical(v)!=d.content_json or digest(v)!=d.content_digest:frappe.throw('期间核对的冻结机构、日期或内容摘要不一致。')
    return dict(name=d.name,department_costs_complete=v['department_costs_complete'],equipment_costs_complete=v['equipment_costs_complete'],
                therapist_costs_complete=v.get('therapist_costs_complete',False),therapy_type_costs_complete=v.get('therapy_type_costs_complete',False))

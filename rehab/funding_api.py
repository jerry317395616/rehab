"""Dual-review institution controls, explicit order funding and performed allocations."""
from rehab.function_access import business_whitelist, business_functions
import json
import frappe
from frappe.utils import now_datetime,today
from rehab.screening_api import atomic
from rehab.screening_rules import screening_operation
from rehab.protocol_api import actor_lock,checked,request_key,version
from rehab.protocol_permissions import fields_allowed
from rehab.patient_portal_rules import text,page,consent,canonical,digest
from rehab.permissions import is_manager
from rehab.knowledge_permissions import staff
from rehab.insurance_sources import native,own_fields,deny
from rehab.insurance_current import current_sources,read_doc,read_all,source_visible,comparable
from rehab.funding_rules import TYPES,EVENT,kind,normalize,family,identity,selected
from rehab.funding_sources import COMMON,common_fields,collect


def access(write=False,user=None):
    user=user or frappe.session.user
    if not write:
        from rehab.billing_v11_policy import can
        if can('insurance',user=user) or can('insurance_review',user=user):return
    if not staff(user) or not (is_manager(user) or not write and 'Rehab Auditor' in business_functions(user)):deny('支付管控资料仅供具备实际来源权限的管理或审计岗位使用。')


def lock_company(company):
    native('Company',company)
    if not frappe.db.sql('select name from tabCompany where name=%s for update nowait',(company,)):deny()


def authority(evidence,user=None):
    user=user or frappe.session.user
    own={'Rehab Insurance Policy','Rehab Insurance Scope','Rehab Insurance Case','Rehab Insurance Coverage Link',*TYPES.values()}
    with current_sources():
        for item in evidence['records'].values():
            dt=item['doctype'];fields=set(item['fields'])
            if dt in own:
                if not own_fields(dt,fields,user):deny()
            elif not fields_allowed(dt,fields,user) or not source_visible(dt,item['name'],user):deny('缺少冻结支付来源的当前记录或字段权限。')
        if evidence.get('completeness'):
            from rehab.insurance_case_sources import complete_native
            for item in evidence['completeness']:complete_native('Patient Insurance Policy',{'patient':item['patient'],'docstatus':1},user)


def read(k,name,lock=False):
    access();k=checked(kind,k)
    if not own_fields(TYPES[k],common_fields(k)):deny()
    name=checked(text,name,'支付管控记录编号')
    if lock:d=frappe.get_doc(TYPES[k],name,for_update=True)
    else:
        with current_sources():d=read_doc(TYPES[k],name)
    v=checked(normalize,k,d.content_json);s=json.loads(d.source_json)
    if digest(v)!=d.content_digest or canonical(v)!=d.content_json or digest(s)!=d.source_digest or canonical(s)!=d.source_json:frappe.throw('支付管控原始摘要不一致。')
    native('Company',d.company);authority(s['evidence'])
    if k=='allocation':
        from rehab.funding_sources import price_authority
        price_authority()
    return d


def project(d):
    k=next(k for k,v in TYPES.items() if v==d.doctype);v=json.loads(d.content_json);current=False
    try:current=digest(collect(k,v))==d.source_digest
    except frappe.PermissionError:raise
    except frappe.ValidationError:pass
    quote=None
    if k=='allocation':
        info=json.loads(d.source_json)['info'];q=info['pricing'];quote=dict(row=q['row'],currency=q['currency'],billing_uom=q['billing_uom'],price_list=q['price_list'],actual_session=info['session'])
    return dict(kind=k,document={x:d.get(x) for x in COMMON-{'content_json','content_digest','source_json','source_digest'}},content=v,source_current=current,allocation_quote=quote,
        can_edit=is_manager() and d.status=='Draft',can_submit=is_manager() and d.status=='Draft',can_review=is_manager() and d.status=='Pending Review' and d.reviewer==frappe.session.user and frappe.session.user not in (d.created_by,d.last_edited_by),can_withdraw=is_manager() and d.status in ('Pending Review','Verified') and not (k=='allocation' and d.status=='Verified'),medical_policy_authorized=False,clinical_execution_authorized=False)


def save(d):
    with screening_operation('funding'):d.insert(ignore_permissions=True) if d.is_new() else d.save(ignore_permissions=True)


def event(d,action,before,reason):
    fields=('status','version','content_digest','source_digest','reviewed_by','reviewed_at');value=dict(before=before,after={x:str(d.get(x)) if d.get(x) is not None else None for x in fields},reason=reason)
    with screening_operation('funding'):frappe.get_doc(dict(doctype=EVENT,reference_doctype=d.doctype,reference_name=d.name,company=d.company,actor=frappe.session.user,event_time=now_datetime(),action=action,payload_json=canonical(value),payload_digest=digest(value))).insert(ignore_permissions=True)


def before(d):return {x:str(d.get(x)) if d.get(x) is not None else None for x in ('status','version','content_digest','source_digest','reviewed_by','reviewed_at')}


def set_content(d,v,s):
    for key in ('company','patient','rehab_order','treatment_task','insurance_case','coverage_link','mode','title','history_scope','valid_from','valid_to','review_due_on'):
        d.set(key,v.get(key))
    if v['schema'] not in ('rehab-funding-control-v1','rehab-insurance-enforcement-v1'):d.mode=s['info']['mode']
    if v['schema']=='rehab-funding-allocation-v1':d.rehab_order=s['info']['task']['rehab_order'];d.insurance_case=s['info']['case']
    d.content_json=canonical(v);d.content_digest=digest(v);d.source_json=canonical(s);d.source_digest=digest(s)


@business_whitelist(methods=['POST'])
@atomic
def create(k,content,request_id):
    actor_lock();access(True);k=checked(kind,k);v=checked(normalize,k,content);key=request_key('funding-'+k,request_id);lock_company(v['company'])
    if not own_fields(TYPES[k],common_fields(k)):deny()
    found=frappe.db.sql('select name from `tab'+TYPES[k]+'` where request_key=%s for update nowait',(key,))
    if found:
        d=read(k,found[0][0])
        if d.content_digest!=digest(v):frappe.throw('同一支付管控请求标识不能改变原始内容。')
        return project(d)
    s=collect(k,v,active=k=='allocation');fam=family(k,v);number=int(frappe.db.sql('select coalesce(max(version),0) from `tab'+TYPES[k]+'` where family=%s',(fam,))[0][0])+1
    d=frappe.get_doc(dict(doctype=TYPES[k],family=fam,version=number,version_key=digest([fam,number]),request_key=key,status='Draft',created_by=frappe.session.user,last_edited_by=frappe.session.user));set_content(d,v,s);save(d);event(d,'Drafted',None,'登记实际支付管控草稿。');return project(d)


@business_whitelist(methods=['POST'])
@atomic
def update(k,name,expected_modified,content):
    actor_lock();access(True);k=checked(kind,k);d=read(k,name);lock_company(d.company);d=read(k,name,True);version(d,expected_modified)
    if d.status!='Draft':frappe.throw('仅未提交的支付管控草稿可以修改。')
    v=checked(normalize,k,content)
    if identity(k,v)!=identity(k,json.loads(d.content_json)):frappe.throw('原业务对象和机构、患者不能改换。')
    old=before(d);set_content(d,v,collect(k,v,active=k=='allocation'));d.last_edited_by=frappe.session.user;save(d);event(d,'Updated',old,'更新尚未提交的实际核对依据。');return project(d)


@business_whitelist(methods=['POST'])
@atomic
def submit(k,name,expected_modified,reviewer,confirmed=False):
    actor_lock();access(True);checked(consent,confirmed);k=checked(kind,k);d=read(k,name);lock_company(d.company);d=read(k,name,True);version(d,expected_modified);reviewer=checked(text,reviewer,'指定独立支付核对人')
    if d.status!='Draft' or reviewer in (d.created_by,d.last_edited_by):frappe.throw('须提交草稿并指定另一名独立核对人。')
    access(True,reviewer)
    actor=frappe.db.sql('select enabled,user_type from tabUser where name=%s lock in share mode',(reviewer,))
    if not actor or actor[0]!=(1,'System User') or not own_fields(TYPES[k],common_fields(k),reviewer):deny()
    v=json.loads(d.content_json);s=collect(k,v,active=True);other=collect(k,v,reviewer,True)
    if digest(s)!=d.source_digest or digest(other)!=d.source_digest:frappe.throw('来源或报价已变化，须更新草稿后重新提交。')
    old=before(d);d.status='Pending Review';d.reviewer=reviewer;d.submitted_at=now_datetime();save(d);event(d,'Submitted',old,'申请另一名管理岗位独立核对。');return project(d)


def apply_allocation(d):
    from rehab.insurance_reservation import persist,by_task
    from rehab.insurance_current import comparable
    s=json.loads(d.source_json);info=s['info'];t=info['task']
    if by_task(t['name']):frappe.throw('已发生服务已有预留或分配历史，不能覆盖或重复占用。')
    evidence=json.loads(json.dumps(s['evidence']));fields={x:d.get(x) for x in ('name','family','version','status','content_digest','source_digest')};evidence['records'][d.doctype+'\0'+d.name]=dict(doctype=d.doctype,name=d.name,fields=comparable(d.doctype,fields));evidence['selections'][d.doctype+'\0'+d.family]=dict(doctype=d.doctype,family=d.family,name=d.name)
    q=info['pricing'];r=frappe.get_doc(dict(doctype='Rehab Insurance Reservation',task=t['name'],company=t['company'],patient=t['patient'],rehab_order=t['rehab_order'],revision=0,insurance_case=info['case'],coverage_link=info['coverage_link'],coverage=info['coverage'],qty='1',coverage_amount=q['row']['insurance_coverage_amount'],currency=q['currency'],billing_uom=q['billing_uom'],created_by=frappe.session.user,created_at=now_datetime()))
    content=dict(schema='rehab-insurance-reservation-v2',task=t,stable=info['stable'],evidence=evidence,pricing=q,reason=json.loads(d.content_json)['reference'],episode=info['episode'],allocation_basis='Performed Service',allocation_approval=d.name,actual_session=info['session'])
    persist(r,'Held','Hold','对真实已发生服务完成双人财务分配；不补造治疗前预留。',content=content)


@business_whitelist(methods=['POST'])
@atomic
def review(k,name,expected_modified,decision,reason,confirmed=False):
    actor_lock();access(True);checked(consent,confirmed);k=checked(kind,k);reason=checked(text,reason,'本次独立核对依据',2000);d=read(k,name);lock_company(d.company);d=read(k,name,True);version(d,expected_modified)
    if d.status!='Pending Review' or d.reviewer!=frappe.session.user or frappe.session.user in (d.created_by,d.last_edited_by):deny('仅指定的另一名独立核对人可以处理。')
    if decision not in ('approve','reject'):frappe.throw('请选择批准或拒绝。')
    if decision=='approve':
        if digest(collect(k,json.loads(d.content_json),active=True))!=d.source_digest:frappe.throw('实际来源、报价或期间已经变化，不能批准旧草稿。')
        newer=frappe.db.sql("select name from `tab"+TYPES[k]+"` where family=%s and version>%s and reviewed_at is not null and status in ('Verified','Withdrawn') limit 1 lock in share mode",(d.family,d.version))
        if newer:frappe.throw('已有更新的已审核版本，不能反向覆盖。')
    old=before(d);d.status='Verified' if decision=='approve' else 'Rejected';d.reviewed_by=frappe.session.user;d.reviewed_at=now_datetime();d.review_note=reason;save(d)
    if k=='allocation' and decision=='approve':apply_allocation(d)
    event(d,'Approved' if decision=='approve' else 'Rejected',old,reason);return project(d)


@business_whitelist(methods=['POST'])
@atomic
def withdraw(k,name,expected_modified,reason):
    actor_lock();access(True);k=checked(kind,k);reason=checked(text,reason,'停止后续使用的真实依据',2000);d=read(k,name);lock_company(d.company);d=read(k,name,True);version(d,expected_modified)
    if d.status not in ('Pending Review','Verified') or k=='allocation' and d.status=='Verified':frappe.throw('该状态不能直接停止，已发生服务分配须保留至原财务处理完成。')
    old=before(d);d.status='Withdrawn';d.withdraw_reason=reason;save(d);event(d,'Withdrawn',old,reason);return project(d)


@business_whitelist(methods=['POST'])
def get_record(k,name):return project(read(k,name))


@business_whitelist(methods=['POST'])
def get_records(k,company,insurance_case='',treatment_task='',page_number=1):
    access();k=checked(kind,k);p=checked(page,page_number);native('Company',company)
    if not own_fields(TYPES[k],common_fields(k)):deny()
    filters={'company':company}
    if k=='binding':
        from rehab.insurance_case_api import read as read_case
        from rehab.insurance_case_rules import CASE
        c=read_case(CASE,checked(text,insurance_case,'本次资费分类'));filters['insurance_case']=c.name
        if c.company!=company:deny()
    if k=='allocation':
        from rehab.insurance_reservation_api import task_read
        t=task_read(treatment_task)
        if t.company!=company:deny()
        filters['treatment_task']=t.name
    with current_sources():names=read_all(TYPES[k],filters=filters,pluck='name',order_by='creation desc,name desc',limit_start=(p-1)*20,limit_page_length=21)
    can_create=is_manager()
    if k=='allocation':
        from rehab.insurance_reservation import by_task
        can_create=bool(can_create and t.status=='Completed' and t.therapy_session and not by_task(t.name))
    return dict(records=[project(read(k,n)) for n in names[:20]],page=p,has_more=len(names)>20,can_create=can_create)


@business_whitelist(methods=['POST'])
def get_history(k,name,page_number=1):
    d=read(k,name);p=checked(page,page_number)
    if not own_fields(EVENT,{'reference_doctype','reference_name','company','actor','event_time','action','payload_json','payload_digest'}):deny()
    rows=frappe.get_all(EVENT,filters={'reference_doctype':d.doctype,'reference_name':d.name},fields=['actor','event_time','action','payload_json','payload_digest'],order_by='creation desc,name desc',limit_start=(p-1)*20,limit_page_length=21);result=[]
    for r in rows[:20]:
        v=json.loads(r.payload_json)
        if digest(v)!=r.payload_digest or canonical(v)!=r.payload_json:frappe.throw('支付管控回执原文摘要不一致。')
        result.append(dict(actor=r.actor,event_time=r.event_time,action=r.action,**v))
    return dict(events=result,page=p,has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
def search_orders(insurance_case,search='',page_number=1):
    access();from rehab.insurance_case_api import read as read_case
    from rehab.insurance_case_rules import CASE
    c=read_case(CASE,insurance_case);p=checked(page,page_number);fields={'name','patient','company','therapy_type','care_setting','inpatient_record','start_date','end_date','status'}
    if not fields_allowed('Rehab Order',fields):deny()
    filters={'company':c.company,'patient':c.patient,'status':['not in',['Cancelled','Rejected']]}
    if search:filters['name']=['like','%'+checked(text,search,'医嘱检索',100)+'%']
    rows=frappe.get_list('Rehab Order',filters=filters,fields=sorted(fields),order_by='creation desc,name desc',limit_start=(p-1)*20,limit_page_length=21)
    return dict(orders=rows[:20],page=p,has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
def get_clinical_status(rehab_order,service_on):
    from rehab.scheduling_api import _order
    from rehab.funding_guard import check,_control
    from rehab.insurance_rules import day
    order=_order(rehab_order);on=str(checked(day,service_on));required=bool((c:=_control(order.company)) and c.mode=='Required');valid=False;reserve=False
    try:r=check(order,on);valid=bool(r);reserve=bool(r and r['mode']=='Insured')
    except frappe.ValidationError:pass
    return dict(funding_required=required,funding_verified=valid,reservation_before_execution_required=reserve,medical_policy_authorized=False,clinical_execution_authorized=False)

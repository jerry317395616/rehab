"""Versioned directory and independent manual credential review. No clinical execution API."""
from rehab.function_access import business_whitelist, business_functions
import json,uuid
import frappe
from frappe.utils import now_datetime,today
from rehab.screening_api import atomic
from rehab.screening_rules import screening_operation
from rehab.protocol_api import actor_lock,checked,request_key,version
from rehab.permissions import is_manager
from rehab.knowledge_permissions import staff
from rehab.patient_portal_rules import text,page,consent
from rehab.assessment_api import _visible_link,_query_for
from rehab.insurance_rules import POLICY,CREDENTIAL,EVENT,canonical,digest,normalize_policy,normalize_credential
from rehab.insurance_sources import FIELDS,own_fields,native,policy_sources,credential_sources,review_user,require_staff,deny
from rehab.protocol_permissions import fields_allowed
from rehab.insurance_current import current_sources,read_all

COMMON={'name','company','status','created_by','last_edited_by','reviewer','submitted_at','reviewed_by','reviewed_at','review_note','withdraw_reason','content_json','content_digest','source_json','source_digest','modified'}
HEADER={'name','company','payor','jurisdiction','title','family','version','status','valid_from','valid_to','review_due_on','modified'}
CREDENTIAL_HEADER={'name','company','practitioner','qualification_code','status','valid_from','valid_to','modified'}


def credential_reader():
    from rehab.insurance_sources import insurance_reader
    return review_user() or 'Rehab Auditor' in business_functions() or insurance_reader()


@business_whitelist(methods=['POST'])
def get_options():
    require_staff()
    return dict(can_create=is_manager(),can_read_credentials=credential_reader(),can_read_enforcement=is_manager() or 'Rehab Auditor' in business_functions(),clinical_checks_active=False)


@business_whitelist(methods=['POST'])
def get_catalog_import_template(schema):
    manager()
    from rehab.insurance_import_rules import template,MAX_BYTES
    return dict(csv=checked(template,schema),max_bytes=MAX_BYTES,max_rows=1000)


@business_whitelist(methods=['POST'])
def preview_catalog_import(company,payor,schema,content,existing_catalog=None):
    """Read-only mapping preflight. Saving/reviewing still checks original sources."""
    manager()
    from rehab.insurance_import_rules import parse_catalog_csv,combine_catalog
    if not own_fields(POLICY,COMMON|HEADER):deny()
    company=checked(text,company,'本版机构');payor=checked(text,payor,'原生支付方')
    rows=checked(parse_catalog_csv,content,schema)
    combined=checked(combine_catalog,[] if existing_catalog is None else existing_catalog,rows,schema)
    value=dict(schema=schema,company=company,payor=payor,catalog=combined,rules=[],excluded_items=[])
    with current_sources():snapshot=policy_sources(value,active=True)
    return dict(company=company,payor=payor,schema=schema,catalog=rows,count=len(rows),combined_count=len(combined),source_digest=digest(snapshot),writes_performed=False,
                notice='仅核对目录映射及来源，不导入价格、报销比例、支付条件或临床规则。填入草稿后仍须核对实际政策依据、保存并独立审核；保存与审核时重新核查来源。')


@business_whitelist(methods=['POST'])
def search_source(kind,search='',page_number=1,code_system=None):
    require_staff();p=checked(page,page_number);kind=checked(text,kind,'医保来源类型')
    # An explicit allowlist prevents this source picker becoming a general
    # document or User-profile endpoint. Parent Code System access is separate.
    if kind not in FIELDS:frappe.throw('不支持此医保来源类型。')
    if kind=='Healthcare Practitioner' and not credential_reader():deny()
    if not fields_allowed(kind,FIELDS[kind]):deny()
    filters={}
    if search:filters['name']=['like','%'+checked(text,search,'来源检索词',100)+'%']
    if kind=='Code Value':
        system=native('Code System',code_system);filters['code_system']=system['name']
    rows=frappe.get_list(kind,fields=['name'],filters=filters,order_by='name asc',limit_start=(p-1)*20,limit_page_length=21)
    # Repeat document-level permission checks; list query conditions alone do
    # not necessarily invoke has_permission hooks for each returned record.
    for row in rows[:20]:native(kind,row.name)
    return dict(sources=rows[:20],page=p,has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
def get_credentials(company,page_number=1):
    require_staff();company=checked(text,company,'机构');p=checked(page,page_number)
    if not credential_reader() or not _visible_link('Company',company) or not own_fields(CREDENTIAL,CREDENTIAL_HEADER) or not fields_allowed('Healthcare Practitioner',FIELDS['Healthcare Practitioner']):deny()
    fields=','.join('`'+k+'`' for k in sorted(CREDENTIAL_HEADER))
    where=_query_for('Healthcare Practitioner',frappe.session.user)
    rows=frappe.db.sql(f'select {fields} from `tab{CREDENTIAL}` where company=%s and practitioner in ({where}) order by creation desc,name desc limit 21 offset '+str((p-1)*20),(company,),as_dict=True)
    for row in rows[:20]:native('Healthcare Practitioner',row.practitioner)
    return dict(credentials=rows[:20],page=p,has_more=len(rows)>20,can_create=is_manager())


def save(doc):
    with screening_operation('insurance-config'):doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc


def log(doc,action,detail):
    save(frappe.get_doc(dict(doctype=EVENT,reference_doctype=doc.doctype,reference_name=doc.name,company=doc.company,actor=frappe.session.user,event_time=now_datetime(),action=action,detail=detail,content_digest=doc.content_digest)))


def fetch(dt,name,lock=False):
    name=checked(text,name,'医保配置编号')
    if lock:frappe.db.sql(f'select name from `tab{dt}` where name=%s for update nowait',(name,))
    return frappe.get_doc(dt,name,for_update=lock)


def source(doc,user=None,active=False):
    value=checked(normalize_policy,doc.content_json) if doc.doctype==POLICY else checked(normalize_credential,doc.content_json)
    with current_sources():return policy_sources(value,user,active) if doc.doctype==POLICY else credential_sources(value,user,active)


def serialize_company(company):
    # Native action gates hold this row shared. Review/withdrawal cannot cross
    # a clinical transaction's observation boundary or wait on stale snapshots.
    frappe.db.sql('select name from tabCompany where name=%s for update nowait',(company,))


def read(dt,name,lock=False):
    require_staff();doc=fetch(dt,name,lock)
    if dt==CREDENTIAL and not credential_reader():deny('资质核验档案仅由机构审核岗位和审计岗位访问。')
    fields=COMMON|(HEADER if dt==POLICY else {'practitioner','qualification_code','verification_reference','valid_from','valid_to'})
    if not own_fields(dt,fields) or not _visible_link('Company',doc.company):deny()
    if dt==POLICY and not _visible_link('Insurance Payor',doc.payor):deny()
    source(doc)
    return doc


def result(doc):
    current=source(doc)
    return dict(document={k:doc.get(k) for k in sorted(COMMON-{'source_json','content_json'}|({'payor','jurisdiction','title','family','version','valid_from','valid_to','review_due_on'} if doc.doctype==POLICY else {'practitioner','qualification_code','verification_reference','valid_from','valid_to'}))},content=json.loads(doc.content_json),source_current=digest(current)==doc.source_digest,can_edit=is_manager() and doc.status=='Draft',can_submit=is_manager() and doc.status=='Draft',can_review=doc.status=='Pending Review' and doc.reviewer==frappe.session.user and frappe.session.user not in (doc.created_by,doc.last_edited_by) and review_user(),can_withdraw=is_manager() and doc.status in ('Pending Review','Published','Verified'))


def previous(dt,key,payload):
    found=frappe.db.get_value(dt,{'request_key':key},['name','request_digest'],as_dict=True)
    if found and found.request_digest!=payload:frappe.throw('同一请求编号已用于不同医保配置。')
    return read(dt,found.name) if found else None


def manager():
    require_staff()
    if not is_manager():deny('仅机构康复管理者可登记或修改待审核医保配置。')


def creator_check(dt,value):
    manager()
    fields=COMMON|(HEADER if dt==POLICY else {'practitioner','qualification_code','verification_reference','valid_from','valid_to'})
    if not own_fields(dt,fields):deny()
    with current_sources():return policy_sources(value) if dt==POLICY else credential_sources(value)


@business_whitelist(methods=['POST'])
def get_policy(name):return result(read(POLICY,name))


@business_whitelist(methods=['POST'])
def get_credential(name):return result(read(CREDENTIAL,name))


def history(dt,name,page_number):
    doc=read(dt,name);p=checked(page,page_number)
    fields=['actor','event_time','action','detail','content_digest']
    if not own_fields(EVENT,set(fields)|{'reference_doctype','reference_name','company'}):deny()
    rows=frappe.get_all(EVENT,filters={'reference_doctype':dt,'reference_name':doc.name},fields=fields,order_by='creation desc,name desc',limit_start=(p-1)*20,limit_page_length=21)
    return dict(events=rows[:20],page=p,has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
def get_policy_history(name,page_number=1):return history(POLICY,name,page_number)


@business_whitelist(methods=['POST'])
def get_credential_history(name,page_number=1):return history(CREDENTIAL,name,page_number)


@business_whitelist(methods=['POST'])
def get_policies(company,payor=None,page_number=1):
    require_staff();company=checked(text,company,'机构');p=checked(page,page_number)
    if not _visible_link('Company',company) or not own_fields(POLICY,HEADER):deny()
    params=[company];where=f'payor in ({_query_for("Insurance Payor",frappe.session.user)})'
    if payor:
        payor=checked(text,payor,'原生支付方')
        if not _visible_link('Insurance Payor',payor):deny()
        where+=' and payor=%s';params.append(payor)
    fields=','.join('`'+k+'`' for k in sorted(HEADER))
    rows=frappe.db.sql(f'select {fields} from `tab{POLICY}` where company=%s and ({where}) order by creation desc,name desc limit 21 offset '+str((p-1)*20),params,as_dict=True)
    return dict(policies=rows[:20],page=p,has_more=len(rows)>20,can_create=is_manager())


@business_whitelist(methods=['POST'])
@atomic
def create_policy(content,request_id,previous_policy=None):
    actor_lock();value=checked(normalize_policy,content);snapshot=creator_check(POLICY,value)
    key=request_key('insurance-policy-create',request_id);payload=digest([value,previous_policy]);old=previous(POLICY,key,payload)
    if old:return result(old)
    serialize_company(value['company']);snapshot=creator_check(POLICY,value)
    family=uuid.uuid4().hex;number=1
    if previous_policy:
        prior=fetch(POLICY,previous_policy)
        # Replacement must remain possible when an obsolete native code was
        # removed. Only lineage/scope is read here; no old content is projected.
        if not own_fields(POLICY,{'name','company','payor','jurisdiction','family','version'}) or not _visible_link('Company',prior.company) or not _visible_link('Insurance Payor',prior.payor):deny()
        if (prior.company,prior.payor,prior.jurisdiction)!=(value['company'],value['payor'],value['jurisdiction']):frappe.throw('新版本不能改变原系列机构、支付方和统筹地区。')
        frappe.db.sql(f'select name from `tab{POLICY}` where family=%s and version=1 for update nowait',(prior.family,));family=prior.family
        number=int(frappe.db.sql(f'select max(version) from `tab{POLICY}` where family=%s lock in share mode',(family,))[0][0])+1
    doc=save(frappe.get_doc(dict(doctype=POLICY,company=value['company'],payor=value['payor'],jurisdiction=value['jurisdiction'],title=value['title'],valid_from=value['valid_from'],valid_to=value['valid_to'],review_due_on=value['review_due_on'],family=family,version=number,version_key=digest([family,number]),status='Draft',created_by=frappe.session.user,last_edited_by=frappe.session.user,content_json=canonical(value),content_digest=digest(value),source_json=canonical(snapshot),source_digest=digest(snapshot),request_key=key,request_digest=payload)))
    log(doc,'Policy drafted','建立未发布的目录及规则草稿；不启用诊疗或计费校验。');return result(doc)


@business_whitelist(methods=['POST'])
@atomic
def create_credential(content,request_id):
    actor_lock();value=checked(normalize_credential,content);snapshot=creator_check(CREDENTIAL,value)
    key=request_key('insurance-credential-create',request_id);payload=digest(value);old=previous(CREDENTIAL,key,payload)
    if old:return result(old)
    serialize_company(value['company']);snapshot=creator_check(CREDENTIAL,value)
    fields={k:value[k] for k in ('company','practitioner','qualification_code','verification_reference','valid_from','valid_to')}
    doc=save(frappe.get_doc(dict(doctype=CREDENTIAL,**fields,status='Draft',created_by=frappe.session.user,last_edited_by=frappe.session.user,content_json=canonical(value),content_digest=digest(value),source_json=canonical(snapshot),source_digest=digest(snapshot),request_key=key,request_digest=payload)))
    log(doc,'Credential drafted','登记待独立核验的实际档案依据；不冒充外部执业资质联网验证。');return result(doc)


def update(dt,name,expected_modified,content):
    actor_lock();manager();doc=read(dt,name,True);version(doc,expected_modified)
    serialize_company(doc.company)
    if doc.status!='Draft':frappe.throw('仅未提交草稿可修改；原始审核记录须保留。')
    value=checked(normalize_policy,content) if dt==POLICY else checked(normalize_credential,content)
    keys=('company','payor','jurisdiction') if dt==POLICY else ('company','practitioner','qualification_code')
    if any(value[k]!=doc.get(k) for k in keys):frappe.throw('不能改变原始核验对象或政策范围，请建立独立记录。')
    snapshot=creator_check(dt,value);doc.update({k:value[k] for k in value if k in ('title','valid_from','valid_to','review_due_on','verification_reference')})
    doc.update(dict(last_edited_by=frappe.session.user,content_json=canonical(value),content_digest=digest(value),source_json=canonical(snapshot),source_digest=digest(snapshot)))
    save(doc);log(doc,'Draft updated','修改尚未提交审核的医保配置。');return result(doc)


@business_whitelist(methods=['POST'])
@atomic
def update_policy(name,expected_modified,content):return update(POLICY,name,expected_modified,content)


@business_whitelist(methods=['POST'])
@atomic
def update_credential(name,expected_modified,content):return update(CREDENTIAL,name,expected_modified,content)


def submit(dt,name,expected_modified,reviewer,confirmed):
    actor_lock();manager();doc=read(dt,name,True);version(doc,expected_modified);checked(consent,confirmed)
    reviewer=checked(text,reviewer,'指定独立审核人')
    if doc.status!='Draft' or reviewer in (doc.created_by,doc.last_edited_by) or not review_user(reviewer):frappe.throw('须从草稿指定另一名有权限的独立审核人。')
    serialize_company(doc.company)
    if not own_fields(dt,COMMON|(HEADER if dt==POLICY else CREDENTIAL_HEADER|{'verification_reference'}),reviewer):deny()
    current=source(doc,active=True);other=source(doc,reviewer,True)
    if digest(current)!=doc.source_digest or digest(other)!=doc.source_digest:frappe.throw('原生编码或身份来源已变化，请在草稿中重新核对后提交。')
    doc.update(dict(status='Pending Review',reviewer=reviewer,submitted_at=now_datetime()));save(doc);log(doc,'Review requested','申请指定岗位实际核对政策依据或资质档案。');return result(doc)


@business_whitelist(methods=['POST'])
@atomic
def submit_policy(name,expected_modified,reviewer,confirmed=False):return submit(POLICY,name,expected_modified,reviewer,confirmed)


@business_whitelist(methods=['POST'])
@atomic
def submit_credential(name,expected_modified,reviewer,confirmed=False):return submit(CREDENTIAL,name,expected_modified,reviewer,confirmed)


def review(dt,name,expected_modified,decision,reason,confirmed):
    actor_lock();doc=read(dt,name,True);version(doc,expected_modified);checked(consent,confirmed)
    if not review_user() or doc.status!='Pending Review' or doc.reviewer!=frappe.session.user or frappe.session.user in (doc.created_by,doc.last_edited_by):deny('须由指定独立审核人处理本次申请。')
    serialize_company(doc.company)
    if decision not in ('approve','reject'):frappe.throw('审核决定无效。')
    reason=checked(text,reason,'实际核对或拒绝依据',2000)
    if decision=='approve':
        current=source(doc,active=True)
        if digest(current)!=doc.source_digest:frappe.throw('原生来源已变化，不能审核原摘要版本。')
        if doc.doctype==CREDENTIAL and current['Healthcare Practitioner'][0]['user_id']==frappe.session.user:deny('不能独立核验自己的医师资质。')
        if (dt==CREDENTIAL and str(doc.valid_to)<today()) or (dt==POLICY and str(doc.review_due_on)<today()):frappe.throw('资质有效期或政策复核日期已经过期。')
        if dt==POLICY:
            frappe.db.sql(f'select name from `tab{POLICY}` where family=%s and version=1 for update nowait',(doc.family,))
            with current_sources():others=read_all(POLICY,filters={'family':doc.family,'status':['in',['Published','Withdrawn']]},fields=['version','valid_from','status','reviewed_at'],limit_page_length=0)
            if any((x.status!='Withdrawn' or x.reviewed_at) and (int(x.version)>=doc.version or str(x.valid_from)>str(doc.valid_from)) for x in others):frappe.throw('已有更新已审核版本，或生效日期早于原系列版本；须重新核对版本衔接。')
    doc.update(dict(status=('Published' if dt==POLICY else 'Verified') if decision=='approve' else 'Rejected',reviewed_by=frappe.session.user,reviewed_at=now_datetime(),review_note=reason))
    save(doc);log(doc,'Review '+decision,reason);return result(doc)


@business_whitelist(methods=['POST'])
@atomic
def review_policy(name,expected_modified,decision,reason,confirmed=False):return review(POLICY,name,expected_modified,decision,reason,confirmed)


@business_whitelist(methods=['POST'])
@atomic
def review_credential(name,expected_modified,decision,reason,confirmed=False):return review(CREDENTIAL,name,expected_modified,decision,reason,confirmed)


def withdraw(dt,name,expected_modified,reason):
    actor_lock();manager();doc=fetch(dt,name,True)
    # Stopping future use must remain possible after native coding or provider
    # access has been revoked. This operation returns no retained source data.
    if not _visible_link('Company',doc.company) or not own_fields(dt,{'name','company','status','modified','withdraw_reason'}):deny()
    serialize_company(doc.company)
    version(doc,expected_modified)
    if doc.status not in ('Pending Review','Published','Verified'):frappe.throw('仅待审核或已审核记录可停止后续使用。')
    doc.status='Withdrawn';doc.withdraw_reason=checked(text,reason,'停止使用的实际依据',2000);save(doc);log(doc,'Withdrawn',doc.withdraw_reason);return dict(name=doc.name,status=doc.status,modified=doc.modified)


@business_whitelist(methods=['POST'])
@atomic
def withdraw_policy(name,expected_modified,reason):return withdraw(POLICY,name,expected_modified,reason)


@business_whitelist(methods=['POST'])
@atomic
def withdraw_credential(name,expected_modified,reason):return withdraw(CREDENTIAL,name,expected_modified,reason)

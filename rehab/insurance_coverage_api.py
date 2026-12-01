"""Reviewed project association and read-only native balances. No quota reservation."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.utils import now_datetime,today
from rehab.screening_api import atomic
from rehab.screening_rules import screening_operation
from rehab.protocol_api import actor_lock,checked,request_key,version
from rehab.assessment_api import _visible_link,_query_for
from rehab.patient_portal_rules import text,page,consent,canonical,digest
from rehab.permissions import is_manager
from rehab.insurance_api import COMMON,log
from rehab.insurance_rules import EVENT
from rehab.insurance_sources import own_fields,native,require_staff,review_user,deny
from rehab.insurance_case_rules import CASE,select_version
from rehab.insurance_case_api import read as read_case
from rehab.insurance_case_sources import resolve_case
from rehab.insurance_coverage_rules import LINK,normalize_link,family
from rehab.insurance_coverage_sources import collect,read_native,FIELDS
from rehab.protocol_permissions import fields_allowed

HEADERS={'name','company','patient','insurance_case','therapy_type','coverage','billing_uom','currency','valid_from','valid_to','reference','family','version','status','modified'}


def manager():
    require_staff()
    if not is_manager():deny('仅机构管理岗位可登记或修改项目保障关联。')


def save(d):
    with screening_operation('insurance-coverage'):d.insert(ignore_permissions=True) if d.is_new() else d.save(ignore_permissions=True)
    return d


def fetch(name,lock=False):
    name=checked(text,name,'项目保障关联编号')
    if lock:frappe.db.sql(f'select name from `tab{LINK}` where name=%s for update nowait',(name,))
    return frappe.get_doc(LINK,name,for_update=lock)


def read(name,lock=False):
    require_staff();d=fetch(name,lock)
    if not own_fields(LINK,HEADERS|COMMON):deny()
    collect(checked(normalize_link,d.content_json))
    return d


def result(d):
    value=checked(normalize_link,d.content_json);source,live,_=collect(value)
    return dict(document={k:d.get(k) for k in sorted((HEADERS|COMMON)-{'content_json','source_json'})},content=value,source_current=digest(source)==d.source_digest,native=live,
        can_edit=is_manager() and d.status=='Draft',can_submit=is_manager() and d.status=='Draft',can_review=d.status=='Pending Review' and d.reviewer==frappe.session.user and frappe.session.user not in (d.created_by,d.last_edited_by) and review_user(),can_withdraw=is_manager() and d.status in ('Pending Review','Verified'),clinical_execution_authorized=False,billing_authorized=False,quota_reserved=False,insurance_rule_check_performed=False)


@business_whitelist(methods=['POST'])
def get_link(name):return result(read(name))


@business_whitelist(methods=['POST'])
def get_ledger(name,page_number=1):
    d=read(name);p=checked(page,page_number);value=checked(normalize_link,d.content_json)
    source,_,_=collect(value)
    if not source['price_list']:frappe.throw('原生保障单缺少实际价目表及币种来源，不能按声明币种完成收费对账。')
    from rehab.insurance_ledger_sources import read_pool
    report,rows=read_pool(value)
    return dict(ledger=report,rows=rows[(p-1)*20:p*20],page=p,has_more=len(rows)>p*20,association_status=d.status,association_source_current=digest(source)==d.source_digest,
        billing_uom=value['billing_uom'],currency=value['currency'])


@business_whitelist(methods=['POST'])
def get_links(insurance_case,page_number=1):
    p=checked(page,page_number);c=read_case(CASE,insurance_case)
    headers=HEADERS-{'reference'}
    if not own_fields(LINK,headers) or not fields_allowed('Patient Insurance Coverage',{'name'}) or not fields_allowed('Therapy Type',{'name'}):deny()
    columns=','.join('`'+k+'`' for k in sorted(headers))
    q=_query_for('Patient Insurance Coverage',frappe.session.user);t=_query_for('Therapy Type',frappe.session.user)
    rows=frappe.db.sql(f'select {columns} from `tab{LINK}` where insurance_case=%s and company=%s and patient=%s and coverage in ({q}) and therapy_type in ({t}) order by creation desc,name desc limit 21 offset '+str((p-1)*20),(c.name,c.company,c.patient),as_dict=True)
    for row in rows[:20]:
        if not _visible_link('Patient Insurance Coverage',row.coverage) or not _visible_link('Therapy Type',row.therapy_type):deny()
    return dict(links=rows[:20],page=p,has_more=len(rows)>20,can_create=is_manager() and c.status=='Verified' and c.mode=='Insured',insurance_case=dict(name=c.name,company=c.company,patient=c.patient,mode=c.mode,status=c.status))


@business_whitelist(methods=['POST'])
def search_coverages(insurance_case,search='',page_number=1):
    c=read_case(CASE,insurance_case);p=checked(page,page_number)
    if c.status!='Verified' or c.mode!='Insured':frappe.throw('须先独立核对本次医保资费分类。')
    if not fields_allowed('Patient Insurance Coverage',FIELDS['Patient Insurance Coverage']):deny()
    filters={'company':c.company,'patient':c.patient,'insurance_policy':c.insurance_policy}
    if search:filters['name']=['like','%'+checked(text,search,'保障单检索',100)+'%']
    rows=frappe.get_list('Patient Insurance Coverage',filters=filters,fields=['name'],order_by='name asc',limit_start=(p-1)*20,limit_page_length=21)
    out=[]
    for row in rows[:20]:
        source=read_native('Patient Insurance Coverage',row.name)
        out.append({k:source[k] for k in ('name','status','docstatus','item_code','template_dt','template_dn','coverage_validity_end_date')})
    return dict(coverages=out,page=p,has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
def get_project_source(insurance_case,therapy_type,coverage):
    c=read_case(CASE,insurance_case);therapy_type=checked(text,therapy_type,'原生治疗项目');coverage=checked(text,coverage,'原生患者保障单')
    if c.mode!='Insured' or c.status!='Verified':frappe.throw('须先核对本次医保资费分类。')
    therapy=native('Therapy Type',therapy_type);row=read_native('Patient Insurance Coverage',coverage)
    item=read_native('Item',row['item_code']);uom=read_native('UOM',item['stock_uom'])
    if therapy['item'] != item['name']:
        from rehab.charge_binding import assert_current_mapping
        assert_current_mapping(c.company,therapy_type,item['name'])
    if (row['company'],row['patient'],row['insurance_policy'],row['item_code'])!=(c.company,c.patient,c.insurance_policy,item['name']):deny('所选原生项目保障不属于本次患者、保单或项目。')
    if (row['template_dt'] or row['template_dn']) and (row['template_dt'],row['template_dn'])!=('Therapy Type',therapy_type):frappe.throw('所选保障单属于其他原生服务。')
    price_list=read_native('Price List',row['price_list']) if row['price_list'] else None
    if price_list:native('Currency',price_list['currency'])
    return dict(therapy_type=therapy_type,item_code=item['name'],billing_uom=uom['name'],must_be_whole_number=uom['must_be_whole_number']=='1',coverage=row['name'],status=row['status'],docstatus=row['docstatus'],price_list=price_list['name'] if price_list else None,currency=price_list['currency'] if price_list else None)


@business_whitelist(methods=['POST'])
@atomic
def create_link(content,request_id):
    actor_lock();manager();value=checked(normalize_link,content)
    if not own_fields(LINK,HEADERS|COMMON):deny()
    source,_,_=collect(value)
    if source['case']['status']!='Verified':frappe.throw('须先核对本次资费分类再登记项目关联。')
    key=request_key('insurance-coverage-link-create',request_id);payload=digest(value);old=frappe.db.get_value(LINK,{'request_key':key},['name','request_digest'],as_dict=True)
    if old:
        if old.request_digest!=payload:frappe.throw('同一请求编号已经用于不同项目关联。')
        return result(read(old.name))
    frappe.db.sql('select name from tabCompany where name=%s for update nowait',(value['company'],));series=family(source['case']['family'],value['therapy_type'])
    number=int(frappe.db.sql(f'select coalesce(max(version),0) from `tab{LINK}` where family=%s',(series,))[0][0])+1
    fields={k:value[k] for k in HEADERS if k in value}
    d=save(frappe.get_doc(dict(doctype=LINK,**fields,family=series,version=number,version_key=digest([series,number]),status='Draft',created_by=frappe.session.user,last_edited_by=frappe.session.user,content_json=canonical(value),content_digest=digest(value),source_json=canonical(source),source_digest=digest(source),request_key=key,request_digest=payload)))
    log(d,'Coverage link drafted','登记本次就诊与原生项目保障、计量及币种的待核对关联；不占用额度。');return result(d)


@business_whitelist(methods=['POST'])
@atomic
def update_link(name,expected_modified,content):
    actor_lock();manager();d=read(name,True);version(d,expected_modified)
    if d.status!='Draft':frappe.throw('仅未提交草稿可修改；已核对项目关联须建立新版本。')
    value=checked(normalize_link,content);source,_,_=collect(value)
    if source['case']['status']!='Verified' or (value['company'],value['patient'],value['therapy_type'])!=(d.company,d.patient,d.therapy_type) or family(source['case']['family'],value['therapy_type'])!=d.family:frappe.throw('不能改变原始患者、机构或就诊项目系列。')
    d.update({k:value[k] for k in HEADERS if k in value});d.update(dict(last_edited_by=frappe.session.user,content_json=canonical(value),content_digest=digest(value),source_json=canonical(source),source_digest=digest(source)))
    save(d);log(d,'Coverage link updated','更新尚未提交的项目保障关联及实际来源快照。');return result(d)


@business_whitelist(methods=['POST'])
@atomic
def submit_link(name,expected_modified,reviewer,confirmed=False):
    actor_lock();manager();d=read(name,True);version(d,expected_modified);checked(consent,confirmed);reviewer=checked(text,reviewer,'指定项目保障独立核对人')
    if d.status!='Draft' or reviewer in (d.created_by,d.last_edited_by) or not review_user(reviewer):frappe.throw('须指定另一名具备来源权限的独立核对人。')
    if not own_fields(LINK,HEADERS|COMMON,reviewer):deny()
    value=checked(normalize_link,d.content_json);current,_,_=collect(value,active=True);other,_,_=collect(value,reviewer,True)
    if digest(current)!=d.source_digest or digest(other)!=d.source_digest:frappe.throw('原生来源已变化，请重新核对并保存草稿后提交。')
    d.update(dict(status='Pending Review',reviewer=reviewer,submitted_at=now_datetime()));save(d);log(d,'Coverage link review requested','申请独立核对本次项目、就诊、原生保障及计量币种依据。');return result(d)


@business_whitelist(methods=['POST'])
@atomic
def review_link(name,expected_modified,decision,reason,confirmed=False):
    actor_lock();d=read(name,True);version(d,expected_modified);checked(consent,confirmed)
    if not review_user() or d.status!='Pending Review' or d.reviewer!=frappe.session.user or frappe.session.user in (d.created_by,d.last_edited_by):deny('须由指定独立核对人处理本次项目关联。')
    if decision not in ('approve','reject'):frappe.throw('核对决定无效。')
    reason=checked(text,reason,'本次实际项目保障核对依据',2000)
    if decision=='approve':
        current,_,_=collect(checked(normalize_link,d.content_json),active=True)
        if digest(current)!=d.source_digest:frappe.throw('原生项目保障依据已经变化，不能批准旧快照。')
        frappe.db.sql('select name from tabCompany where name=%s for update nowait',(d.company,))
        rows=frappe.get_all(LINK,filters={'family':d.family,'status':['in',['Verified','Withdrawn']]},fields=['version','valid_from','status','reviewed_at'],limit_page_length=0)
        if any((r.status!='Withdrawn' or r.reviewed_at) and (int(r.version)>=d.version or str(r.valid_from)>str(d.valid_from)) for r in rows):frappe.throw('已有更新核对版本或适用起始日倒置，须核对版本衔接。')
    d.update(dict(status='Verified' if decision=='approve' else 'Rejected',reviewed_by=frappe.session.user,reviewed_at=now_datetime(),review_note=reason));save(d);log(d,'Coverage link review '+decision,reason);return result(d)


@business_whitelist(methods=['POST'])
@atomic
def withdraw_link(name,expected_modified,reason):
    actor_lock();manager();d=fetch(name,True)
    if not own_fields(LINK,{'name','company','patient','status','modified','withdraw_reason'}) or not _visible_link('Company',d.company) or not _visible_link('Patient',d.patient):deny()
    version(d,expected_modified)
    if d.status not in ('Pending Review','Verified'):frappe.throw('仅待核对或已核对关联可停止后续使用。')
    d.status='Withdrawn';d.withdraw_reason=checked(text,reason,'停止本关联的实际依据',2000);save(d);log(d,'Coverage link withdrawn',d.withdraw_reason);return dict(name=d.name,status=d.status,modified=d.modified)


@business_whitelist(methods=['POST'])
def get_history(name,page_number=1):
    d=read(name);p=checked(page,page_number);fields=['actor','event_time','action','detail','content_digest']
    if not own_fields(EVENT,set(fields)|{'reference_doctype','reference_name','company'}):deny()
    rows=frappe.get_all(EVENT,filters={'reference_doctype':LINK,'reference_name':d.name},fields=fields,order_by='creation desc,name desc',limit_start=(p-1)*20,limit_page_length=21)
    return dict(events=rows[:20],page=p,has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
def preview_current(insurance_case,therapy_type,service_on):
    c=read_case(CASE,insurance_case);therapy_type=checked(text,therapy_type,'实际治疗项目');native('Therapy Type',therapy_type)
    value=json.loads(c.content_json);current,_=resolve_case(c.company,c.patient,value['episode_type'],value['episode'],service_on)
    if current.name!=c.name:frappe.throw('本服务日期已有更新资费分类，请从实际适用分类核对。')
    if not own_fields(LINK,HEADERS|COMMON):deny()
    rows=frappe.get_all(LINK,filters={'family':family(c.family,therapy_type)},fields=['name','version','status','valid_from','valid_to','reviewed_at'],limit_page_length=0)
    selected=checked(select_version,rows,service_on,today(),accepted='Verified');d=read(selected['name'])
    stable,live,policy=collect(checked(normalize_link,d.content_json),active=True,service_on=service_on)
    if d.insurance_case!=c.name or digest(stable)!=d.source_digest:frappe.throw('当前项目关联或其原生来源已变化，须以新版本核对。')
    return dict(link_name=d.name,link_version=d.version,insurance_case=c.name,therapy_type=therapy_type,service_on=service_on,native=live,policy_name=policy.name,policy_version=policy.version,clinical_execution_authorized=False,billing_authorized=False,insurance_rule_check_performed=False,quota_reserved=False)

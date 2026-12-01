"""Own-patient projections and explicit, revocable hospital-issued delegation."""
from rehab.function_access import business_whitelist, business_functions
from contextlib import contextmanager
from datetime import timedelta
import json
import frappe
from frappe.utils import now_datetime,today,getdate,get_system_timezone
from frappe.rate_limiter import rate_limit
from rehab.assessment_api import _visible_link
from rehab.permissions import is_manager
from rehab.knowledge_permissions import staff
from rehab.protocol_api import checked,actor_lock,request_key,version
from rehab.protocol_permissions import fields_allowed
from rehab.screening_api import atomic
from rehab.screening_rules import screening_operation
from rehab.patient_portal_rules import ACCESS,EVENT,MESSAGE,CHANGE,POLICY,canonical,digest,text,consent,expiry,contact_change,contact_fields,contact_feedback,page,received_days
from rehab.patient_portal_permissions import portal_account,clinician,native_scope,permission

AFIELDS=['name','patient','company','portal_user','care_contact','expires_on','status','granted_by','granted_at','identity_reference','consent_json','consent_digest','consented_at','revoked_by','revoked_at','revoke_reason','modified']
CFIELDS={'name','patient','company','access','requested_by','requested_at','status','content_json','content_digest','patient_modified','reviewed_by','reviewed_at','review_note','patient_feedback','modified'}

def deny(message='没有此患者服务资料的当前访问权限。'):frappe.throw(message,frappe.PermissionError)
def grant_projection_allowed(fields):
    if frappe.session.user=='Administrator':return True
    levels=set(frappe.get_meta(MESSAGE).get_permlevel_access(permission_type='read',user=frappe.session.user))
    return all(frappe.get_meta(ACCESS).get_field(k).permlevel in levels for k in fields)
def save(doc):
    with screening_operation('patient-portal'):doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc
def event(grant,action,detail):
    save(frappe.get_doc(dict(doctype=EVENT,access=grant.name,patient=grant.patient,company=grant.company,actor=frappe.session.user,action=action,event_time=now_datetime(),detail=detail,digest=digest([grant.name,grant.status,str(grant.consented_at or ''),str(grant.revoked_at or '')]))))
def read(dt,name,lock=False):
    if not staff():deny()
    name=checked(text,name,'编号')
    if lock:frappe.db.sql(f'select name from `tab{dt}` where name=%s for update nowait',(name,))
    doc=frappe.get_doc(dt,name,for_update=lock);doc.check_permission('read')
    required=set(AFIELDS) if dt==ACCESS else CFIELDS if dt==CHANGE else {'patient','company','access'}
    if not permission(doc,'read') or not fields_allowed(dt,required):deny()
    return doc

@contextmanager
def as_user(user):
    original=frappe.session.user
    try:frappe.set_user(user);yield
    finally:frappe.set_user(original)

def patient_lock():
    if not portal_account():deny('请使用已核对的患者本人专用门户账号。')
    row=frappe.db.sql('select enabled,user_type from tabUser where name=%s for update nowait',(frappe.session.user,),as_dict=True)
    if not row or not row[0].enabled or row[0].user_type!='Website User':deny()

def live(grant,active=True,lock=False):
    if not portal_account(grant.portal_user) or (active and grant.status!='Active') or grant.status=='Revoked' or getdate(grant.expires_on)<getdate(today()):deny('患者访问授权尚未生效、已撤回或已到期。')
    if not is_manager(grant.granted_by) or not native_scope(grant.patient,grant.company,grant.granted_by):deny('医院授权人的当前患者或机构权限已变化，请联系医院重新核对。')
    with as_user(grant.granted_by):
        if not fields_allowed(ACCESS,set(AFIELDS)) or not _visible_link(ACCESS,grant.name):deny()
    if lock:frappe.db.sql('select name from tabPatient where name=%s for update nowait',(grant.patient,))
    person=frappe.get_doc('Patient',grant.patient,for_update=lock)
    matches=frappe.get_all('Patient',filters={'user_id':grant.portal_user},pluck='name',limit_page_length=2)
    if person.user_id!=grant.portal_user or person.status!='Active' or matches!=[grant.patient]:deny('患者本人关联已变化或不唯一，请医院重新核对。')
    return person

def own(name,active=True,lock=False):
    if not portal_account():deny('请使用患者本人专用门户账号。')
    name=checked(text,name,'授权编号')
    if lock:frappe.db.sql(f'select name from `tab{ACCESS}` where name=%s and portal_user=%s for update nowait',(name,frappe.session.user))
    row=frappe.db.get_value(ACCESS,{'name':name,'portal_user':frappe.session.user},'name')
    if not row:deny()
    grant=frappe.get_doc(ACCESS,row,for_update=lock);person=live(grant,active,lock)
    return grant,person

def patient_access(grant,person):
    return dict(name=grant.name,company=grant.company,patient_name=person.patient_name,status=grant.status,expires_on=grant.expires_on,consent=json.loads(grant.consent_json),consent_digest=grant.consent_digest,consented_at=grant.consented_at,care_contact_name=frappe.db.get_value('User',grant.care_contact,'full_name') or '康复团队')

@business_whitelist(methods=['POST'])
@rate_limit(limit=120,seconds=60,user_based=True,ip_based=False)
def get_portal(page_number=1):
    if not portal_account():deny('请使用医院已核对的患者本人账号。')
    p=checked(page,page_number);out=[];unavailable=[]
    rows=frappe.get_all(ACCESS,filters={'portal_user':frappe.session.user,'status':['in',['Pending Consent','Active']]},pluck='name',order_by='creation desc,name desc',limit_start=(p-1)*100,limit_page_length=101)
    for name in rows[:100]:
        g=frappe.get_doc(ACCESS,name)
        try:person=live(g,False)
        except frappe.PermissionError:
            # Only ownership of this opaque consent record is disclosed. A stale
            # binding must expose no copied patient, company, clinician or source.
            unavailable.append(dict(name=name,can_revoke=True));continue
        out.append(patient_access(g,person))
    return dict(accesses=out,unavailable_accesses=unavailable,page=p,has_more=len(rows)>100,timezone=get_system_timezone(),server_now=str(now_datetime()),authentication='Current authenticated patient account; hospital verified native Patient.user_id')

@business_whitelist(methods=['POST'])
@atomic
def accept_consent(name,consent_digest,confirmed=False):
    patient_lock();grant,person=own(name,False,True)
    checked(consent,confirmed)
    if grant.consent_digest!=consent_digest:frappe.throw('同意文本已变化，请重新阅读。')
    if grant.status=='Active':return patient_access(grant,person)
    grant.status='Active';grant.consented_at=now_datetime();save(grant);event(grant,'Patient consented','患者本人明确同意固定版本的服务范围。')
    return patient_access(grant,person)

@business_whitelist(methods=['POST'])
@atomic
def revoke_access(name,reason):
    patient_lock();name=checked(text,name,'授权编号');reason=checked(text,reason,'撤回说明',1000)
    row=frappe.db.get_value(ACCESS,{'name':name,'portal_user':frappe.session.user},'name')
    if not row:deny()
    frappe.db.sql(f'select name from `tab{ACCESS}` where name=%s for update nowait',(name,));grant=frappe.get_doc(ACCESS,name,for_update=True)
    if grant.status!='Revoked':
        grant.update(dict(status='Revoked',active_key=None,revoked_by=frappe.session.user,revoked_at=now_datetime(),revoke_reason=reason));save(grant);event(grant,'Patient revoked',reason)
    return dict(name=grant.name,status=grant.status)

@business_whitelist()
def get_options(patient=None,company=None):
    if not staff() or not (clinician() or 'Rehab Auditor' in business_functions()):deny()
    result=dict(companies=frappe.get_list('Company',fields=['name'],limit_page_length=500),can_create=is_manager(),contacts=[],portal_user=None)
    if patient and company and is_manager():
        if not native_scope(patient,company):deny()
        user=frappe.db.get_value('Patient',patient,'user_id')
        result['portal_user']=user if user and portal_account(user) else None
        for who in frappe.get_all('User',filters={'enabled':1,'user_type':'System User'},pluck='name',limit_page_length=5000):
            if clinician(who) and native_scope(patient,company,who):result['contacts'].append(dict(name=who,full_name=frappe.db.get_value('User',who,'full_name')))
    return result

@business_whitelist()
def get_team_inbox(company=None,page_number=1):
    from rehab.patient_portal_permissions import base_query
    if not staff() or not (clinician() or 'Rehab Auditor' in business_functions()):deny()
    if not grant_projection_allowed({'patient','company','status','expires_on','care_contact'}):deny('没有授权目录字段的当前读取权限。')
    p=checked(page,page_number);q=base_query(dt=ACCESS);params=[]
    if not is_manager() and 'Rehab Auditor' not in business_functions():q+=' and care_contact=%s';params.append(frappe.session.user)
    if company:q+=' and company=%s';params.append(checked(text,company,'机构'))
    rows=frappe.db.sql(f'select name,patient,company,status,expires_on,care_contact from `tab{ACCESS}` where {q} order by creation desc,name desc limit 21 offset '+str((p-1)*20),params,as_dict=True)
    for row in rows:row['patient_name']=frappe.db.get_value('Patient',row.patient,'patient_name')
    return dict(accesses=rows[:20],page=p,has_more=len(rows)>20)

def delegated_auditor():
    from rehab.function_access import individual_functions
    return 'Rehab Auditor' in individual_functions(frappe.session.user) and staff() and not is_manager()


@business_whitelist()
def get_accesses(company=None,patient=None,page_number=1):
    if not staff() or not (is_manager() or 'Rehab Auditor' in business_functions()):deny()
    p=checked(page,page_number);filters={k:v for k,v in dict(company=company,patient=patient).items() if v}
    if delegated_auditor():
        from rehab.portal_audit import access_list
        return access_list(filters,p,AFIELDS)
    rows=frappe.get_list(ACCESS,filters=filters,fields=[x for x in AFIELDS if x not in ('consent_json','identity_reference')],order_by='creation desc',limit_start=(p-1)*20,limit_page_length=21)
    return dict(accesses=rows[:20],page=p,has_more=len(rows)>20)

@business_whitelist()
def get_access(name):
    if delegated_auditor():
        from rehab.portal_audit import access_detail
        return access_detail(checked(text,name,'授权编号'),AFIELDS)
    grant=read(ACCESS,name)
    return dict(access={k:grant.get(k) for k in AFIELDS},can_revoke=is_manager() and grant.status!='Revoked',events=frappe.get_list(EVENT,filters={'access':name},fields=['actor','action','event_time','detail'],order_by='creation desc',limit_page_length=100))

@business_whitelist(methods=['POST'])
@atomic
def create_access(patient,company,portal_user,care_contact,expires_on,identity_reference,request_id,identity_confirmed=False):
    if not staff() or not is_manager() or not native_scope(patient,company):deny()
    actor_lock();checked(consent,identity_confirmed);date=checked(expiry,expires_on,today());reference=checked(text,identity_reference,'本人身份核对记录依据',1000)
    if not portal_account(portal_user) or not clinician(care_contact) or not native_scope(patient,company,care_contact):frappe.throw('须使用专用患者本人账号，并指定有当前范围权限的康复联系人。')
    frappe.db.sql('select name from tabCompany where name=%s for update nowait',(company,));frappe.db.sql('select name from tabPatient where name=%s for update nowait',(patient,))
    person=frappe.get_doc('Patient',patient,for_update=True)
    if person.user_id!=portal_user or person.status!='Active' or frappe.get_all('Patient',filters={'user_id':portal_user},pluck='name',limit_page_length=2)!=[patient]:frappe.throw('须先在原生患者档案完成唯一的本人门户账号关联。')
    key=request_key('patient-access',request_id);payload=digest([patient,company,portal_user,care_contact,date,reference]);old=frappe.db.get_value(ACCESS,{'request_key':key},['name','request_digest'],as_dict=True)
    if old:
        if old.request_digest!=payload:frappe.throw('该请求编号已用于其他患者访问授权。')
        return get_access(old.name)
    active=digest([portal_user,company])
    if frappe.db.exists(ACCESS,{'active_key':active}):frappe.throw('该机构内已有待同意或有效授权，请先撤回原授权再重新核对。')
    grant=save(frappe.get_doc(dict(doctype=ACCESS,patient=patient,company=company,portal_user=portal_user,care_contact=care_contact,expires_on=date,status='Pending Consent',granted_by=frappe.session.user,granted_at=now_datetime(),identity_reference=reference,consent_json=canonical(POLICY),consent_digest=digest(POLICY),active_key=active,request_key=key,request_digest=payload)))
    event(grant,'Hospital verified','登记实际本人身份核对依据；等待患者本人明确同意。');return get_access(grant.name)

@business_whitelist(methods=['POST'])
@atomic
def revoke_by_hospital(name,expected_modified,reason):
    actor_lock();grant=read(ACCESS,name,True);version(grant,expected_modified)
    if not is_manager():deny()
    if grant.status!='Revoked':
        grant.update(dict(status='Revoked',active_key=None,revoked_by=frappe.session.user,revoked_at=now_datetime(),revoke_reason=checked(text,reason,'撤回说明',1000)));save(grant);event(grant,'Hospital revoked',grant.revoke_reason)
    return get_access(name)

def require_projection(grant,doctype,fields):
    if not fields_allowed(doctype,set(fields),grant.granted_by):deny('原始资料的当前字段权限已变化。')

def verified_contact_content(raw,expected):
    value=checked(contact_change,raw)
    if canonical(value)!=raw or digest(value)!=expected:frappe.throw('联系方式申请内容或摘要不一致，请联系医院核对。')
    return value

@business_whitelist(methods=['POST'])
def get_messages(name,page_number=1):
    from rehab.patient_message_receipts import projection
    grant,_=own(name);require_projection(grant,MESSAGE,{'body','sender','recipient','sent_at','direction'})
    p=checked(page,page_number)
    rows=frappe.get_list(MESSAGE,user=grant.granted_by,filters={'access':grant.name},fields=['name','body','body_digest','direction','sent_at'],order_by='creation desc,name desc',limit_start=(p-1)*30,limit_page_length=31)
    for row in rows:
        if digest(row.body)!=row.body_digest:frappe.throw('留言归档摘要不一致。')
        row['receipt']=projection(frappe.get_doc(MESSAGE,row.name),grant,grant.granted_by,True)
        row.pop('body_digest',None)
    return dict(messages=rows[:30],page=p,has_more=len(rows)>30,external_notifications_sent=False)

def lock_grant(name):
    name=checked(text,name,'授权编号')
    frappe.db.sql(f'select name from `tab{ACCESS}` where name=%s for update nowait',(name,))
    return frappe.get_doc(ACCESS,name,for_update=True)

def staff_message_grant(name,lock=False):
    if not staff() or not (clinician() or 'Rehab Auditor' in business_functions()):deny()
    grant=lock_grant(name) if lock else frappe.get_doc(ACCESS,checked(text,name,'授权编号'))
    if not native_scope(grant.patient,grant.company) or (not is_manager() and 'Rehab Auditor' not in business_functions() and grant.care_contact!=frappe.session.user):deny()
    # Clinicians receive a narrow inbox projection without general grant-document
    # access; these source field levels still apply to their delegated copies.
    if not grant_projection_allowed({'patient','company','care_contact','portal_user','status','expires_on'}):deny()
    return grant

def received_messages(company,days,include_receipts=False):
    """Collect actual messages addressed to the current clinical team member."""
    if not clinician() or not frappe.has_permission(MESSAGE,'read'):deny()
    required={'access','patient','company','direction','sender','recipient','sent_at','body','body_digest'}
    if not fields_allowed(MESSAGE,required):deny('患者留言原始字段的当前读取权限不足。')
    if company:
        company=checked(text,company,'机构')
        if not _visible_link('Company',company):deny()
    n=checked(received_days,days)
    now=now_datetime();start=now-timedelta(days=n);user=frappe.session.user
    filters={'recipient':user,'direction':'Patient','sent_at':['between',[start,now]]}
    if company:filters['company']=company
    rows=frappe.get_list(MESSAGE,filters=filters,fields=['name'],order_by='sent_at desc,name desc',limit_page_length=2001)
    if len(rows)>2000:frappe.throw('当前时间范围的留言超过完整核验上限，请缩短查询天数。')
    visible=[];grants={}
    for row in rows:
        if not _visible_link(MESSAGE,row.name,user):continue
        doc=frappe.get_doc(MESSAGE,row.name)
        if doc.access not in grants:
            try:
                grant=staff_message_grant(doc.access);live(grant,True);grants[doc.access]=grant
            except (frappe.PermissionError,frappe.DoesNotExistError):grants[doc.access]=None
        grant=grants[doc.access]
        if grant is None:continue
        if ((company and doc.company!=company) or doc.patient!=grant.patient or doc.company!=grant.company or
            doc.sender!=grant.portal_user or doc.recipient!=user or doc.direction!='Patient'):
            frappe.throw('患者留言来源关联不一致，请联系管理员核对。')
        if digest(doc.body)!=doc.body_digest:frappe.throw('患者留言归档摘要不一致，请联系管理员核对。')
        visible.append(dict(name=doc.name,access=grant.name,patient=grant.patient,company=grant.company,
            patient_name=frappe.db.get_value('Patient',grant.patient,'patient_name'),sent_at=doc.sent_at,body=doc.body))
        if include_receipts:
            from rehab.patient_message_receipts import projection
            visible[-1]['receipt']=projection(doc,grant,user,active=True)
    return visible,n,now


@business_whitelist(methods=['POST'])
def get_received_messages(company,days=7,page_number=1,receipt_state='All'):
    company=checked(text,company,'机构');p=checked(page,page_number)
    if not isinstance(receipt_state,str) or receipt_state not in ('All','Unread','Read','Handled'):frappe.throw('请选择有效的留言处理状态。')
    visible,n,now=received_messages(company,days,True);offset=(p-1)*20
    complete=all(r['receipt']['available'] for r in visible)
    counts={s:sum(r['receipt'].get('state')==s for r in visible) if complete else None for s in ('Unread','Read','Handled')}
    if receipt_state!='All':
        if not complete:deny('回执来源当前不可用，不能把未知状态当作待阅留言。')
        visible=[r for r in visible if r['receipt']['state']==receipt_state]
    return dict(messages=visible[offset:offset+20],page=p,has_more=len(visible)>offset+20,
        days=n,as_of=str(now),receipt_counts=counts,receipt_state=receipt_state,external_notifications_sent=False)


@business_whitelist(methods=['POST'])
def get_received_summary():
    if not clinician():return dict(applicable=False)
    visible,_,now=received_messages(None,1)
    rows=[{key:r[key] for key in ('access','company','patient_name','sent_at')} for r in visible[:5]]
    return dict(applicable=True,count=len(visible),messages=rows,has_more=len(visible)>5,
        as_of=str(now),external_notifications_sent=False)


@business_whitelist(methods=['POST'])
@rate_limit(limit=12,seconds=60,user_based=True,ip_based=False)
@atomic
def send_message(name,body,request_id):
    patient_lock();grant,_=own(name,True,True)
    if not clinician(grant.care_contact) or not native_scope(grant.patient,grant.company,grant.care_contact):deny('指定康复联系人当前不可接收，请联系医院重新核对。')
    require_projection(grant,MESSAGE,{'body','sender','recipient','sent_at','direction'})
    return append_message(grant,'Patient',grant.care_contact,body,request_id)

def append_message(grant,direction,recipient,body,request_id):
    body=checked(text,body,'留言',4000);key=request_key('patient-message',request_id);payload=digest([grant.name,direction,recipient,body])
    old=frappe.db.get_value(MESSAGE,{'request_key':key},['name','request_digest'],as_dict=True)
    if old:
        if old.request_digest!=payload:frappe.throw('该发送请求已用于其他留言。')
        return dict(name=old.name,reused=True,external_notifications_sent=False)
    doc=save(frappe.get_doc(dict(doctype=MESSAGE,access=grant.name,patient=grant.patient,company=grant.company,direction=direction,sender=frappe.session.user,recipient=recipient,sent_at=now_datetime(),body=body,body_digest=digest(body),request_key=key,request_digest=payload)))
    event(grant,'Message appended','患者服务保存一条实际'+('本人留言' if direction=='Patient' else '团队回复')+'；未自动发送外部通知。')
    if direction=='Patient':
        from rehab.patient_message_events import schedule_hint
        schedule_hint(doc.name,recipient)
    return dict(name=doc.name,reused=False,external_notifications_sent=False)

@business_whitelist(methods=['POST'])
@atomic
def reply_message(name,body,request_id):
    actor_lock()
    if not clinician():deny()
    grant=staff_message_grant(name,True);live(grant,True,True)
    if not fields_allowed(MESSAGE,{'body','sender','recipient','sent_at','direction'}):deny()
    return append_message(grant,'Staff',grant.portal_user,body,request_id)

@business_whitelist()
def get_team_messages(name,page_number=1):
    from rehab.patient_message_receipts import projection,MESSAGE_FIELDS
    grant=staff_message_grant(name);p=checked(page,page_number)
    if not fields_allowed(MESSAGE,MESSAGE_FIELDS):deny()
    rows=frappe.get_list(MESSAGE,filters={'access':grant.name},fields=['name','direction','sender','recipient','body','sent_at'],order_by='creation desc,name desc',limit_start=(p-1)*30,limit_page_length=31)
    for row in rows:row['receipt']=projection(frappe.get_doc(MESSAGE,row.name),grant,frappe.session.user)
    can_reply=False
    if clinician():
        try:live(grant,True);can_reply=True
        except frappe.PermissionError:pass
    return dict(messages=rows[:30],page=p,has_more=len(rows)>30,access=name,patient=grant.patient,company=grant.company,can_reply=can_reply)

@business_whitelist(methods=['POST'])
@atomic
def request_contact_change(name,content,request_id):
    patient_lock();grant,person=own(name,True,True);require_projection(grant,'Patient',{'mobile','phone','modified'})
    c=checked(contact_change,content);require_projection(grant,'Patient',contact_fields(c));key=request_key('patient-contact',request_id);payload=digest([grant.name,c]);old=frappe.db.get_value(CHANGE,{'request_key':key},['name','request_digest'],as_dict=True)
    if old:
        if old.request_digest!=payload:frappe.throw('该申请请求已用于其他联系方式。')
        return dict(name=old.name,status=frappe.db.get_value(CHANGE,old.name,'status'))
    if all(c[k]==(person.get(k) or '') for k in contact_fields(c)):frappe.throw('联系方式未变化。')
    if frappe.db.exists(CHANGE,{'access':grant.name,'status':'Submitted'}):frappe.throw('已有未处理的联系方式申请，请等待处理或先撤销。')
    doc=save(frappe.get_doc(dict(doctype=CHANGE,access=grant.name,patient=grant.patient,company=grant.company,requested_by=frappe.session.user,requested_at=now_datetime(),status='Submitted',content_json=canonical(c),content_digest=digest(c),patient_modified=person.modified,request_key=key,request_digest=payload)))
    event(grant,'Contact requested','本人提出联系方式申请；不修改登录账号或身份关联。');return dict(name=doc.name,status=doc.status)

@business_whitelist(methods=['POST'])
def get_contact_changes(name,page_number=1):
    grant,_=own(name);require_projection(grant,'Patient',{'mobile','phone'});require_projection(grant,CHANGE,{'content_json','content_digest','status','patient_feedback','reviewed_at'})
    p=checked(page,page_number);rows=frappe.get_all(CHANGE,filters={'access':grant.name},fields=['name','content_json','content_digest','status','requested_at','reviewed_at','patient_feedback'],order_by='creation desc,name desc',limit_start=(p-1)*20,limit_page_length=21)
    # Internal staff reasons may contain verification references; patients see outcome only.
    for row in rows:
        row['content']=verified_contact_content(row.pop('content_json'),row.pop('content_digest'));row['patient_feedback']=row['patient_feedback'] or ''
        if 'email' in row['content'] and not fields_allowed('Patient',{'email'},grant.granted_by):
            row['content'].pop('email');row['email_hidden']=True
    return dict(changes=rows[:20],page=p,has_more=len(rows)>20)

@business_whitelist(methods=['POST'])
def get_owned_contact_change_handles(page_number=1):
    if not portal_account():deny()
    p=checked(page,page_number)
    # These handles remain usable without revealing the revoked source data.
    rows=frappe.get_all(CHANGE,filters={'requested_by':frappe.session.user,'status':'Submitted'},fields=['name','requested_at'],order_by='creation desc,name desc',limit_start=(p-1)*20,limit_page_length=21)
    return dict(handles=rows[:20],page=p,has_more=len(rows)>20)

@business_whitelist(methods=['POST'])
@atomic
def cancel_contact_change(name):
    patient_lock();name=checked(text,name,'申请编号');row=frappe.db.get_value(CHANGE,{'name':name,'requested_by':frappe.session.user},['name','access'],as_dict=True)
    if not row:deny()
    # Withdrawing an outstanding request must remain possible after the grant
    # expires or is revoked.  Only the opaque record owned by this account is
    # involved; no patient or company projection is returned.
    grant=lock_grant(row.access)
    if grant.portal_user!=frappe.session.user:deny()
    frappe.db.sql(f'select name from `tab{CHANGE}` where name=%s for update nowait',(name,));doc=frappe.get_doc(CHANGE,name,for_update=True)
    if doc.requested_by!=frappe.session.user or doc.access!=grant.name or doc.patient!=grant.patient or doc.company!=grant.company:deny()
    if doc.status!='Submitted':frappe.throw('该申请已经处理，不能撤销。')
    doc.update(dict(status='Cancelled',reviewed_by=frappe.session.user,reviewed_at=now_datetime(),review_note='患者本人撤销未处理申请。'));save(doc);event(grant,'Contact cancelled','患者撤销未处理的联系方式申请。');return dict(name=name,status=doc.status)

@business_whitelist()
def get_team_contact_changes(company=None,page_number=1):
    if not (clinician() or (staff() and 'Rehab Auditor' in business_functions())):deny()
    p=checked(page,page_number);rows=frappe.get_list(CHANGE,filters={'company':company} if company else {},fields=['name','access','patient','company','status','content_json','content_digest','requested_at','modified'],order_by='creation desc,name desc',limit_start=(p-1)*20,limit_page_length=21)
    from frappe.model import get_permitted_fields
    can_resolve=clinician();write_fields=set(get_permitted_fields('Patient',user=frappe.session.user,permission_type='write'))
    for row in rows[:20]:
        row['can_apply']=False
        content=verified_contact_content(row.content_json,row.pop('content_digest',None))
        if can_resolve and contact_fields(content).issubset(write_fields) and frappe.has_permission('Patient','write',doc=frappe.get_doc('Patient',row.patient)):
            try:live(frappe.get_doc(ACCESS,row.access),True);row['can_apply']=True
            except frappe.PermissionError:pass
    return dict(changes=rows[:20],page=p,has_more=len(rows)>20,can_resolve=can_resolve)

@business_whitelist(methods=['POST'])
@atomic
def resolve_contact_change(name,expected_modified,action,reason,confirmed=False,patient_feedback=''):
    actor_lock()
    if not clinician():deny()
    initial=read(CHANGE,name);grant=lock_grant(initial.access)
    doc=read(CHANGE,name,True);version(doc,expected_modified)
    if doc.status!='Submitted' or action not in ('apply','reject'):frappe.throw('申请状态或处理动作无效。')
    reason=checked(text,reason,'核对处理依据',1000)
    feedback=checked(contact_feedback,action,patient_feedback)
    if action=='apply':
        checked(consent,confirmed);person=live(grant,True,True);person.check_permission('write')
        from frappe.model import get_permitted_fields
        c=verified_contact_content(doc.content_json,doc.content_digest)
        require_projection(grant,'Patient',contact_fields(c))
        if not contact_fields(c).issubset(set(get_permitted_fields('Patient',user=frappe.session.user,permission_type='write'))):deny('没有本次申请所需的原生患者联系方式字段修改权限。')
        version(person,str(doc.patient_modified))
        for field in contact_fields(c):person.set(field,c[field])
        person.save()
    doc.update(dict(status='Applied' if action=='apply' else 'Rejected',reviewed_by=frappe.session.user,reviewed_at=now_datetime(),review_note=reason,patient_feedback=feedback));save(doc);event(grant,'Contact '+doc.status,'医护按原生患者权限核对处理联系方式申请。');return dict(name=doc.name,status=doc.status)

@business_whitelist(methods=['POST'])
def get_dashboard(name):
    from rehab.patient_portal_sources import dashboard
    grant,person=own(name);return dashboard(grant,person)

@business_whitelist(methods=['POST'])
def get_timeline(name,kind,page_number=1):
    from rehab.patient_portal_sources import timeline
    grant,_=own(name);return timeline(grant,kind,checked(page,page_number))


@business_whitelist(methods=['POST'])
def get_assessment_detail(name,assessment):
    from rehab.patient_portal_sources import assessment_detail
    grant,_=own(name);return assessment_detail(grant,assessment)


@business_whitelist(methods=['POST'])
def get_assessment_comparison(name,assessment,scope='Encounter'):
    from rehab.patient_portal_sources import assessment_comparison
    grant,_=own(name);return assessment_comparison(grant,assessment,scope)


@business_whitelist(methods=['POST'])
def get_treatment_history_detail(name,treatment):
    from rehab.patient_portal_sources import treatment_history_detail
    grant,_=own(name);return treatment_history_detail(grant,treatment)


@business_whitelist(methods=['POST'])
def get_followup_detail(name,followup):
    from rehab.patient_portal_sources import followup_detail
    grant,_=own(name);return followup_detail(grant,followup)

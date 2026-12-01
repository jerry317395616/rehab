"""Permission-aware staff assignments and patient-owned, revocable education."""
from rehab.function_access import business_whitelist
import json
import hashlib
import frappe
from frappe.utils import now_datetime
from werkzeug.wrappers import Response
from rehab import patient_portal_api as P,knowledge_api as K,knowledge_sources as S,education_permissions as W
from rehab.education_rules import ASSIGNMENT,CONSENT,EVENT,POLICY,canonical,digest,note,recipients,receipt_state,patient_content,education_operation
from rehab.knowledge_rules import confirmation,byte_range
from rehab.knowledge_media import storage_path
from rehab.protocol_api import checked,actor_lock,request_key,version
from rehab.protocol_permissions import fields_allowed
from rehab.patient_portal_permissions import base_query
from rehab.screening_api import atomic
from rehab.scheduling_writes import controlled_write
from rehab.read_projection import read_view

FIELDS={'access','patient','company','portal_user','article','title','category','status','content_json','content_digest','staff_note','created_by','sent_by','sent_at','consent','consent_digest','opened_at','acknowledged_at','closed_by','closed_at','close_reason','modified'}
CONSENT_FIELDS={'access','patient','company','portal_user','policy_json','policy_digest','status','confirmed_at','revoked_at','revoke_reason'}
EVENT_FIELDS={'assignment','consent','patient','company','action','actor','event_time','reason','source_digest'}
GRANT_FIELDS={'patient','company','portal_user','status','expires_on','granted_by'}

def deny(message='当前患者宣教资料的读取或办理权限不足。'):frappe.throw(message,frappe.PermissionError)
def access(write=False):
    if not (W.writer() if write else W.reader()):deny()
    S.require_fields(ASSIGNMENT,FIELDS);S.require_fields(EVENT,EVENT_FIELDS)
def save(doc,action):
    with education_operation(action):doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc
def event(doc,action,reason):
    save(frappe.get_doc(dict(doctype=EVENT,assignment=doc.name if doc.doctype==ASSIGNMENT else None,consent=doc.name if doc.doctype==CONSENT else None,
        patient=doc.patient,company=doc.company,action=action,actor=frappe.session.user,event_time=now_datetime(),reason=reason,
        source_digest=doc.content_digest if doc.doctype==ASSIGNMENT else doc.policy_digest)),'event')
def projection_fields():
    levels=set(frappe.get_meta(ASSIGNMENT).get_permlevel_access(permission_type='read',user=frappe.session.user))
    if not all(frappe.get_meta(P.ACCESS).get_field(key).permlevel in levels for key in GRANT_FIELDS):deny('患者服务来源字段的当前权限不足。')
def grant_staff(name,active=None,lock=False):
    projection_fields();name=checked(K.text,name,'患者服务授权',140)
    grant=P.lock_grant(name) if lock else frappe.get_doc(P.ACCESS,name)
    if not P.native_scope(grant.patient,grant.company):deny()
    if active is not None:P.live(grant,active)
    return grant
def source(name,company,published=True):
    doc=K.read('Rehab Knowledge Article',name)
    S.row(doc,set(K.FIELDS)|S.CONTENT_FIELDS|S.REVIEW_FIELDS)
    if doc.audience!='Education' or doc.company!=company:deny('只能选择本机构、当前有权读取的患者宣教资料。')
    content=S.content(doc)
    if published and not S.published(doc):frappe.throw('资料尚未有效审核发布、已撤回或已到复审日期。')
    return doc,content
def frozen(doc):
    article,content=source(doc.article,doc.company,False)
    if canonical(content)!=doc.content_json or digest(content)!=doc.content_digest:frappe.throw('发送内容与原资料版本不一致，请联系医院核对。')
    if doc.sent_at:
        S.require_fields(CONSENT,CONSENT_FIELDS)
        enrollment=frappe.get_doc(CONSENT,doc.consent);enrollment.check_permission('read')
        if not W.permission(enrollment,'read') or (enrollment.access,enrollment.patient,enrollment.company,enrollment.portal_user)!=(doc.access,doc.patient,doc.company,doc.portal_user) or enrollment.policy_json!=canonical(POLICY) or enrollment.policy_digest!=doc.consent_digest or enrollment.policy_digest!=digest(POLICY):deny('原发送使用的服务确认来源不一致。')
    return article,content
def consent_for(grant,lock=False):
    name=frappe.db.get_value(CONSENT,{'access':grant.name,'status':'Active','active_key':digest([grant.name,POLICY['version']])},'name')
    if not name:frappe.throw('患者尚未本人开启宣教服务，请先由本人在患者入口确认。')
    if lock:frappe.db.sql(f'select name from `tab{CONSENT}` where name=%s for update nowait',(name,))
    doc=frappe.get_doc(CONSENT,name,for_update=lock)
    if K.staff():
        S.require_fields(CONSENT,CONSENT_FIELDS);doc.check_permission('read')
        if not W.permission(doc,'read'):deny()
    if (doc.patient,doc.company,doc.portal_user)!=(grant.patient,grant.company,grant.portal_user) or doc.policy_json!=canonical(POLICY) or doc.policy_digest!=digest(POLICY):deny('宣教服务确认来源或范围不一致。')
    return doc
def row(name,lock=False):
    access();name=checked(K.text,name,'宣教记录',140)
    if lock:frappe.db.sql(f'select name from `tab{ASSIGNMENT}` where name=%s for update nowait',(name,))
    doc=frappe.get_doc(ASSIGNMENT,name,for_update=lock);doc.check_permission('read')
    if not W.permission(doc,'read'):deny()
    grant=grant_staff(doc.access)
    if (doc.patient,doc.company,doc.portal_user)!=(grant.patient,grant.company,grant.portal_user):deny()
    frozen(doc)
    return doc
def header(doc):
    S.require_fields('Patient',P.PATIENT_FIELDS if hasattr(P,'PATIENT_FIELDS') else {'patient_name','status','user_id'})
    return {**{key:doc.get(key) for key in FIELDS-{'content_json','portal_user','consent_digest'}},'name':doc.name,
        'patient_name':frappe.db.get_value('Patient',doc.patient,'patient_name'),'receipt_state':receipt_state(doc)}
def history(doc,page=1):
    p=K.page_number(page)
    rows=frappe.get_list(EVENT,filters={'assignment':doc.name},fields=['name',*EVENT_FIELDS],order_by='creation desc,name desc',limit_start=(p-1)*50,limit_page_length=50)
    total=frappe.get_list(EVENT,filters={'assignment':doc.name},fields=[{'COUNT':'name','as':'total'}])[0].total
    return dict(events=rows,total=total,people=S.authorized_user_names([item.actor for item in rows]))
def result(doc):
    article,content=frozen(doc);people=S.authorized_user_names([doc.created_by,doc.sent_by,doc.closed_by])
    material=K.get_article(article.name)['media']
    ready=True;reason=''
    if doc.status=='Draft':
        try:grant=grant_staff(doc.access,True);consent_for(grant);source(doc.article,doc.company)
        except (frappe.PermissionError,frappe.ValidationError) as error:ready=False;reason=str(error);frappe.clear_messages()
    return dict(record=header(doc),content=content,media=material,people=people,can_edit=doc.status=='Draft' and W.writer(),
        can_send=doc.status=='Draft' and W.writer() and ready,send_reason=reason,can_withdraw=doc.status=='Available' and W.writer(),publication_current=S.published(article))

@business_whitelist()
@read_view
def get_assignment(name):return result(row(name))

@business_whitelist()
@read_view
def get_history(name,page=1):return history(row(name),page)

@business_whitelist()
@read_view
def get_queue(company=None,search='',status='',page=1):
    access();p=K.page_number(page);term=checked(K.text,search,'检索词',100,False).casefold();filters={}
    if company:
        if not K._visible_link('Company',company):deny()
        filters['company']=company
    if status:
        if status not in ('Draft','Available','Opened','Acknowledged','Withdrawn','Deleted'):frappe.throw('宣教状态无效。')
        filters['status']='Available' if status in ('Opened','Acknowledged') else status
    else:filters['status']=['!=','Deleted']
    candidates=frappe.get_list(ASSIGNMENT,filters=filters,fields=['name'],order_by='modified desc,name desc',limit_page_length=2001)
    if len(candidates)>2000:frappe.throw('宣教范围超过完整核验数量，请按机构或状态缩小范围。')
    output=[]
    for item in candidates:
        doc=row(item.name);value=header(doc)
        if status in ('Opened','Acknowledged') and value['receipt_state']!=status:continue
        if term and not any(term in str(value.get(key) or '').casefold() for key in ('title','patient_name','category')):continue
        output.append(value)
    start=(p-1)*20
    return dict(rows=output[start:start+20],total=len(output),can_create=W.writer())

@business_whitelist()
@read_view
def get_options(company=None,search='',page=1):
    access();projection_fields();p=K.page_number(page);term=checked(K.text,search,'患者姓名',100,False).casefold()
    companies=frappe.get_list('Company',fields=['name'],limit_page_length=1001)
    if len(companies)>1000:frappe.throw('机构目录超过在线范围，请先由管理员核对组织目录。')
    if not company:return dict(companies=companies,recipients=[],total=0,page=p,has_more=False,can_create=W.writer())
    if company and not K._visible_link('Company',company):deny()
    scope=base_query(frappe.session.user,P.ACCESS);args=[company]
    query=f'select name from `tab{P.ACCESS}` where ({scope}) and company=%s and status in (\'Pending Consent\',\'Active\')'
    if term:
        query+=' and patient in (select name from tabPatient where patient_name like %s)'
        args.append('%'+term.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%')
    rows=frappe.db.sql(query+' order by creation desc,name desc limit 1001',args,as_dict=True)
    if len(rows)>1000:frappe.throw('患者授权范围过大，请输入患者姓名缩小范围。')
    values=[]
    for item in rows:
        grant=grant_staff(item.name);name=frappe.db.get_value('Patient',grant.patient,'patient_name')
        if term and term not in str(name or '').casefold():continue
        available=True;reason=''
        try:P.live(grant,True);consent_for(grant)
        except (frappe.PermissionError,frappe.ValidationError) as error:available=False;reason=str(error);frappe.clear_messages()
        values.append(dict(name=grant.name,patient_name=name,company=grant.company,status=grant.status,ready=available,reason=reason))
    return dict(companies=companies,recipients=values[(p-1)*20:p*20],total=len(values),page=p,has_more=len(values)>p*20,can_create=W.writer())

@business_whitelist()
@read_view
def get_articles(company,search='',page=1,category='',impairment=''):
    access();term=checked(K.text,search,'资料关键词',100,False).casefold();p=K.page_number(page)
    category=checked(K.text,category,'病种或主题分类',100,False);impairment=checked(K.text,impairment,'功能障碍分类',100,False)
    if not K._visible_link('Company',company):deny()
    docs=S.visible('Rehab Knowledge Article',set(K.FIELDS)|S.CONTENT_FIELDS|S.REVIEW_FIELDS,{'company':company,'audience':'Education','status':'Published'})
    docs=[doc for doc in docs if S.published(doc)]
    categories=sorted({doc.category for doc in docs if doc.category});impairments=sorted({doc.impairment for doc in docs if doc.impairment})
    docs=[doc for doc in docs if (not category or doc.category==category) and (not impairment or doc.impairment==impairment) and (not term or term in S.content(doc)['title'].casefold())]
    return dict(articles=[dict(name=doc.name,title=doc.title,category=doc.category,impairment=doc.impairment,content_digest=doc.content_digest,version=doc.version) for doc in docs[(p-1)*20:p*20]],categories=categories,impairments=impairments,page=p,has_more=len(docs)>p*20,total=len(docs))

def apply_content(doc,article,content,staff_note):
    doc.update(dict(article=article.name,title=content['title'],category=content['category'],content_json=canonical(content),content_digest=digest(content),
        staff_note=checked(note,staff_note),active_key=digest([doc.access,article.name])))
def fresh_staff(doc,published=False,active=False):
    with K.fresh_authority():
        access(True);grant=grant_staff(doc.access,active if active else False)
        source(doc.article,grant.company,published)
        if active:consent_for(grant)

@business_whitelist(methods=['POST'])
@controlled_write
@atomic
def create_assignment(access_name,article,staff_note,request_id):
    access(True);actor_lock();grant=grant_staff(access_name,False,True);origin,content=source(article,grant.company);K.family_lock(origin)
    key=request_key('patient-education',request_id);payload=digest([access_name,article,digest(content),checked(note,staff_note)])
    existing=frappe.db.get_value(ASSIGNMENT,{'request_key':key},['name','request_digest'],as_dict=True)
    if existing:
        if existing.request_digest!=payload:frappe.throw('同一请求不能更换患者、资料或说明。')
        return {**get_assignment(existing.name),'reused':True}
    if frappe.db.exists(ASSIGNMENT,{'active_key':digest([grant.name,origin.name])}):frappe.throw('该患者已有此版本的未撤回宣教，请查询原记录。')
    doc=frappe.get_doc(dict(doctype=ASSIGNMENT,access=grant.name,patient=grant.patient,company=grant.company,portal_user=grant.portal_user,status='Draft',
        created_by=frappe.session.user,request_key=key,request_digest=payload));apply_content(doc,origin,content,staff_note)
    save(doc,'create');event(doc,'created','建立未发送的患者宣教草稿。');fresh_staff(doc,True)
    return {**result(doc),'reused':False}

@business_whitelist(methods=['POST'])
@controlled_write
@atomic
def update_assignment(name,expected_modified,article,staff_note):
    access(True);actor_lock();current=row(name);grant_staff(current.access,False,True);doc=row(name,True);version(doc,expected_modified)
    if doc.status!='Draft':frappe.throw('仅未发送草稿可以编辑。')
    origin,content=source(article,doc.company);K.family_lock(origin)
    existing=frappe.db.get_value(ASSIGNMENT,{'active_key':digest([doc.access,origin.name])},'name')
    if existing and existing!=doc.name:frappe.throw('该患者已有此版本的未撤回宣教。')
    apply_content(doc,origin,content,staff_note);save(doc,'edit');event(doc,'edited','修改未发送的资料及患者可见说明。');fresh_staff(doc,True)
    return result(doc)

@business_whitelist(methods=['POST'])
@controlled_write
@atomic
def change_assignment(name,expected_modified,action,reason,confirmed=False):
    access(True);actor_lock();current=row(name);grant=grant_staff(current.access,None,True);doc=row(name,True);version(doc,expected_modified)
    reason=checked(K.text,reason,'办理说明',1000)
    if action=='send':
        checked(confirmation,confirmed,'核对患者和发送资料') or frappe.throw('请明确核对患者及将发送的资料。')
        if doc.status=='Available':return result(doc)
        if doc.status!='Draft':frappe.throw('只能发送未发送草稿。')
        P.live(grant,True);enrollment=consent_for(grant,True);origin,content=frozen(doc);K.family_lock(origin)
        source(doc.article,doc.company);K.assign_content_check(origin,content)
        doc.update(dict(status='Available',sent_by=frappe.session.user,sent_at=now_datetime(),consent=enrollment.name,consent_digest=enrollment.policy_digest))
        save(doc,'send');event(doc,'sent',reason);fresh_staff(doc,True,True)
    elif action in ('withdraw','delete'):
        expected='Available' if action=='withdraw' else 'Draft'
        if doc.status!=expected:frappe.throw('宣教状态已变化，请刷新后重试。')
        doc.update(dict(status='Withdrawn' if action=='withdraw' else 'Deleted',active_key=None,closed_by=frappe.session.user,closed_at=now_datetime(),close_reason=reason))
        save(doc,action);event(doc,action,reason)
        with K.fresh_authority():access(True);grant_staff(doc.access);source(doc.article,doc.company,False)
    else:frappe.throw('宣教操作无效。')
    return result(doc)

@business_whitelist(methods=['POST'])
@controlled_write
@atomic
def batch_send(accesses,article,staff_note,request_id,confirmed=False):
    access(True);checked(confirmation,confirmed,'批量发送确认') or frappe.throw('请确认所选患者、资料及服务状态。')
    request_key('education-batch',request_id)
    values=checked(recipients,accesses);actor_lock();output=[]
    for name in values:grant_staff(name,True,True)
    for name in values:
        value=create_assignment(name,article,staff_note,digest([request_id,name]));record=value['record']
        sent=change_assignment(record['name'],str(record['modified']),'send','批量发送：'+checked(note,staff_note),True)
        output.append(sent['record'])
    return dict(rows=output,count=len(output),external_notifications_sent=False)

def patient_enrollment(grant):
    try:doc=consent_for(grant)
    except frappe.ValidationError:frappe.clear_messages();return None
    return dict(name=doc.name,confirmed_at=doc.confirmed_at,status=doc.status,policy_digest=doc.policy_digest)

def require_patient_enrollment(grant,lock=False):
    try:return consent_for(grant,lock)
    except frappe.ValidationError:
        frappe.clear_messages();deny('本人宣教服务尚未开启或已关闭，请重新核对服务范围。')

@business_whitelist(methods=['POST'])
def get_patient_portal():
    value=P.get_portal()
    for grant in value['accesses']:
        g=frappe.get_doc(P.ACCESS,grant['name']);grant['education']=patient_enrollment(g)
    value['education_policy']=POLICY;value['education_policy_digest']=digest(POLICY)
    value['revocable_consents']=frappe.get_all(CONSENT,filters={'portal_user':frappe.session.user,'status':'Active'},fields=['name','access'],limit_page_length=1001)
    if len(value['revocable_consents'])>1000:frappe.throw('宣教服务确认超过在线范围，请联系医院核对。')
    return value

@business_whitelist(methods=['POST'])
@controlled_write
@atomic
def enroll(name,policy_digest,confirmed=False):
    P.patient_lock();grant,_=P.own(name,True,True);checked(confirmation,confirmed,'本人开启宣教服务') or frappe.throw('请本人阅读并明确确认宣教服务范围。')
    if policy_digest!=digest(POLICY):frappe.throw('服务范围已变化，请重新阅读。')
    old=frappe.db.get_value(CONSENT,{'active_key':digest([grant.name,POLICY['version']])},'name')
    if old:return patient_enrollment(grant)
    doc=save(frappe.get_doc(dict(doctype=CONSENT,access=grant.name,patient=grant.patient,company=grant.company,portal_user=grant.portal_user,
        policy_json=canonical(POLICY),policy_digest=digest(POLICY),status='Active',confirmed_at=now_datetime(),active_key=digest([grant.name,POLICY['version']]))),'enroll')
    event(doc,'enrolled','当前本人账号明确开启固定范围的宣教服务。')
    with K.fresh_authority():P.own(name)
    return patient_enrollment(grant)

@business_whitelist(methods=['POST'])
@controlled_write
@atomic
def unenroll(name,reason):
    P.patient_lock();name=checked(K.text,name,'宣教服务确认',140)
    existing=frappe.db.get_value(CONSENT,{'name':name,'portal_user':frappe.session.user},'access')
    if not existing:deny()
    grant=P.lock_grant(existing)
    if grant.portal_user!=frappe.session.user:deny()
    frappe.db.sql(f'select name from `tab{CONSENT}` where name=%s for update nowait',(name,));doc=frappe.get_doc(CONSENT,name,for_update=True)
    if doc.status=='Active':
        doc.update(dict(status='Revoked',active_key=None,revoked_at=now_datetime(),revoke_reason=checked(K.text,reason,'关闭说明',1000)));save(doc,'unenroll');event(doc,'unenrolled',doc.revoke_reason)
    return dict(name=doc.name,status=doc.status)

def patient_source(name,grant_name=None,lock=False):
    if not P.portal_account():deny()
    name=checked(K.text,name,'患者宣教',140)
    handle=frappe.db.get_value(ASSIGNMENT,{'name':name,'portal_user':frappe.session.user},'access')
    if not handle or grant_name and grant_name!=handle:deny()
    grant,person=P.own(handle,True,lock);enrollment=require_patient_enrollment(grant,lock)
    if lock:frappe.db.sql(f'select name from `tab{ASSIGNMENT}` where name=%s for update nowait',(name,))
    doc=frappe.get_doc(ASSIGNMENT,name,for_update=lock)
    if (doc.access,doc.patient,doc.company,doc.portal_user)!=(grant.name,grant.patient,grant.company,frappe.session.user) or doc.status!='Available':deny('该宣教尚未发送或已撤回。')
    # Renewed service confirmation is explicit; previous immutable sends remain linked to their original confirmation.
    with P.as_user(grant.granted_by):
        access();current=row(doc.name);article,content=frozen(current)
        if not S.published(article):deny('原宣教资料已停止有效发布，请联系康复团队。')
        materials=K.get_article(article.name)['media'];people=S.authorized_user_names([doc.sent_by])
    return doc,grant,content,materials,people

def patient_result(name):
    doc,grant,content,materials,people=patient_source(name)
    return dict(record={key:doc.get(key) for key in ('name','title','category','staff_note','sent_at','opened_at','acknowledged_at','modified')},
        content=patient_content(content),media=[{**{key:item.get(key) for key in ('name','title','media_kind','mime_type','byte_size','duration')},
            'url':'/api/method/rehab.education_api.patient_media?assignment='+doc.name+'&media_name='+item['name']} for item in materials],
        sender_name=people.get(doc.sent_by,'康复团队'),receipt_state=receipt_state(doc))

@business_whitelist(methods=['POST'])
@read_view
def get_patient_queue(name,search='',category='',state='',page=1):
    grant,_=P.own(name);require_patient_enrollment(grant);p=K.page_number(page);term=checked(K.text,search,'资料检索',100,False).casefold()
    docs=frappe.get_all(ASSIGNMENT,filters={'access':grant.name,'portal_user':frappe.session.user,'status':'Available'},fields=['name'],order_by='sent_at desc,name desc',limit_page_length=2001)
    if len(docs)>2000:frappe.throw('已发送资料超过在线范围，请联系医院分期调阅。')
    output=[];categories=set()
    for item in docs:
        try:doc,g,content,materials,people=patient_source(item.name,grant.name)
        except (frappe.PermissionError,frappe.DoesNotExistError):frappe.clear_messages();continue
        categories.add(doc.category)
        if category and doc.category!=category or state and receipt_state(doc)!=state:continue
        if term and term not in (doc.title+' '+content['summary']+' '+doc.category).casefold():continue
        output.append(dict(name=doc.name,title=doc.title,category=doc.category,sent_at=doc.sent_at,opened_at=doc.opened_at,acknowledged_at=doc.acknowledged_at,receipt_state=receipt_state(doc)))
    with K.fresh_authority():P.own(name);require_patient_enrollment(frappe.get_doc(P.ACCESS,name))
    return dict(rows=output[(p-1)*20:p*20],total=len(output),categories=sorted(categories),page=p)

@business_whitelist(methods=['POST'])
@controlled_write
@atomic
def open_patient_assignment(name):
    P.patient_lock();doc,grant,content,materials,people=patient_source(name,lock=True)
    if not doc.opened_at:doc.opened_at=now_datetime();save(doc,'open');event(doc,'opened','本人账号首次打开宣教正文。')
    with K.fresh_authority():patient_source(name)
    return patient_result(name)

@business_whitelist(methods=['POST'])
@controlled_write
@atomic
def acknowledge(name,expected_modified,confirmed=False):
    P.patient_lock();checked(confirmation,confirmed,'本人确认收到') or frappe.throw('请明确确认已收到资料。')
    doc,grant,content,materials,people=patient_source(name,lock=True);version(doc,expected_modified)
    if not doc.opened_at:frappe.throw('请先打开并查阅资料。')
    if not doc.acknowledged_at:doc.acknowledged_at=now_datetime();save(doc,'acknowledge');event(doc,'acknowledged','本人账号明确确认收到资料；不据此认定训练或治疗完成。')
    with K.fresh_authority():patient_source(name)
    return patient_result(name)

@business_whitelist(methods=['GET','HEAD'])
def patient_media(assignment,media_name):
    doc,grant,content,materials,people=patient_source(assignment)
    item=next((item for item in materials if item['name']==media_name),None)
    if not item:deny()
    with P.as_user(grant.granted_by):
        media=S.row(K.read('Rehab Knowledge Media',media_name),set(K.MEDIA_FIELDS)|S.MEDIA_BYTES)
        identity=S.media_identity(media);data=storage_path(media.storage_key).read_bytes()
        if len(data)!=media.byte_size or hashlib.sha256(data).hexdigest()!=media.sha256:frappe.throw('宣教素材字节校验失败。')
    with K.fresh_authority():
        again,g,c,m,p=patient_source(assignment)
        with P.as_user(g.granted_by):
            current=S.row(K.read('Rehab Knowledge Media',media_name),set(K.MEDIA_FIELDS)|S.MEDIA_BYTES)
            if S.media_identity(current)!=identity:deny()
    headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff','Vary':'Cookie, Authorization','Accept-Ranges':'bytes'}
    try:start,end,partial=byte_range(frappe.request.headers.get('Range'),len(data))
    except ValueError:return Response(status=416,headers={**headers,'Content-Range':f'bytes */{len(data)}'})
    if partial:headers['Content-Range']=f'bytes {start}-{end}/{len(data)}'
    response=Response(data[start:end+1] if frappe.request.method!='HEAD' else b'',status=206 if partial else 200,mimetype=item['mime_type'],headers=headers)
    response.headers['Content-Length']=str(end-start+1)
    if item['media_kind']=='Document':response.headers['Content-Disposition']='attachment; filename="education.pdf"'
    return response

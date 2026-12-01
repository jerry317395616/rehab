"""Versioned, independently reviewed scoring for the native shared scale library."""
from rehab.function_access import business_whitelist, business_functions
import json
import frappe
from frappe.utils import now_datetime
from rehab.assessment_rules import base_snapshot,digest
from rehab.assessment_profile_rules import PROFILE,EVENT,NATIVE_FIELD,SCHEMA,normalize,exported,unpack
from rehab.assessment_profile_sources import TEMPLATE, source, own_access, deny, library_staff, scale_admin
from rehab.assessment_api import _query_for
from rehab.protocol_api import actor_lock,checked,request_key,version
from rehab.knowledge_permissions import reviewer as clinical_reviewer
from rehab.knowledge_rules import confirmation
from rehab.permissions import is_manager
from rehab.patient_portal_rules import canonical,text,page
from rehab.screening_api import atomic
from rehab.screening_rules import screening_operation

PUBLIC=['name','template','title','version','status','created_by','reviewer','reviewed_by','reviewed_at','review_note','modified','content_digest']


def library_manager(user=None):
    return is_manager(user) or scale_admin(user)


def library_reviewer(user=None):
    return clinical_reviewer(user) or (scale_admin(user) and frappe.has_permission(TEMPLATE, "read", user=user))


def writer():
    return bool(library_staff() and (library_manager() or {'Rehab Physician', 'Rehab Clinical Reviewer'}.intersection(business_functions())))


def save(doc):
    with screening_operation('assessment-profile'):doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc


def event(doc,action,reason):
    save(frappe.get_doc(dict(doctype=EVENT,profile=doc.name,actor=frappe.session.user,event_time=now_datetime(),action=action,reason=reason,content_digest=doc.content_digest)))


def read(name,lock=False):
    own_access();name=checked(text,name,'评分规则编号');doc=frappe.get_doc(PROFILE,name,for_update=lock)
    if doc.status=='Draft' or not doc.template:deny()
    if doc.status in ('Pending Review','Rejected') and not (library_manager() or frappe.session.user in (doc.created_by,doc.reviewer) or 'Rehab Auditor' in business_functions()):deny()
    source(doc.template)
    if digest(checked(normalize,doc.content_json))!=doc.content_digest:frappe.throw('评分定义摘要不一致。')
    return doc


def result(doc):
    return dict(profile={k:doc.get(k) for k in PUBLIC},content=json.loads(doc.content_json),source_current=digest(base_snapshot(source(doc.template).as_dict()))==json.loads(doc.content_json)['base_digest'],can_review=not doc.get('source_stamp') and doc.status=='Pending Review' and doc.reviewer==frappe.session.user and doc.created_by!=frappe.session.user and library_reviewer(),can_withdraw=writer() and doc.status in ('Pending Review','Published','Superseded') and (library_manager() or frappe.session.user in (doc.created_by,doc.reviewed_by)),can_copy=writer())


@business_whitelist(methods=['POST'])
def options():
    own_access();return dict(can_create=writer())


@business_whitelist(methods=['POST'])
def templates(search='',page_number=1):
    own_access();p=checked(page,page_number);search=checked(text,search or '','量表检索词',100,True)
    rows=frappe.get_list('Patient Assessment Template',fields=['name'],filters={'name':['like','%'+search+'%']} if search else {},order_by='name',limit_start=(p-1)*20,limit_page_length=21)
    for row in rows[:20]:source(row.name)
    return dict(templates=rows[:20],page=p,has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
def template_version(name):
    own_access();name=checked(text,name,'原生量表');doc=source(name);base=base_snapshot(doc.as_dict())
    reviewers=[]
    if writer():
        users=frappe.get_all('User',filters={'enabled':1,'user_type':'System User'},fields=['name','full_name'],limit_page_length=5001)
        if len(users)>5000:frappe.throw('人员目录超过完整在线核对范围，请按医院人员范围整理后重试。')
        from rehab.assessment_profile_sources import template_allowed
        from rehab.assessment_api import _visible_link
        for u in users:
            if u.name!=frappe.session.user and library_reviewer(u.name) and template_allowed(u.name) and _visible_link('Patient Assessment Template',name,u.name):reviewers.append(dict(name=u.name,label=u.full_name or u.name))
    return dict(base_snapshot=base,base_digest=digest(base),reviewers=reviewers,has_scoring_profile=bool(doc.get(NATIVE_FIELD)))


@business_whitelist(methods=['POST'])
def get_profiles(template=None,page_number=1):
    own_access();p=checked(page,page_number);params=[];where="status<>'Draft' and template in ("+_query_for('Patient Assessment Template',frappe.session.user)+')'
    if template:
        template=checked(text,template,'原生量表');source(template);where+=' and template=%s';params.append(template)
    if not (library_manager() or 'Rehab Auditor' in business_functions()):where+=" and (status not in ('Pending Review','Rejected') or created_by=%s or reviewer=%s)";params.extend([frappe.session.user]*2)
    rows=frappe.db.sql('select '+','.join('`'+k+'`' for k in PUBLIC)+f' from `tab{PROFILE}` where '+where+' order by creation desc,name desc limit 21 offset '+str((p-1)*20),params,as_dict=True)
    for row in rows[:20]:source(row.template)
    return dict(profiles=rows[:20],page=p,has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
def get_profile(name):return result(read(name))


@business_whitelist(methods=['POST'])
def history(name,page_number=1):
    doc=read(name);p=checked(page,page_number)
    rows=frappe.get_all(EVENT,filters={'profile':doc.name},fields=['actor','event_time','action','reason'],order_by='creation desc,name desc',limit_start=(p-1)*20,limit_page_length=21)
    return dict(events=rows[:20],page=p,has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
@atomic
def create_profile(template,expected_base_digest,title,source_reference,items,reviewer,request_id):
    own_access()
    if not writer():deny('当前账号缺少量表评分编制权限。')
    actor_lock();template=checked(text,template,'原生量表');items=checked(unpack,items);reviewer=checked(text,reviewer,'独立审核人')
    key=request_key('assessment-profile-create',request_id);payload=digest([template,expected_base_digest,title,source_reference,items,reviewer])
    old=frappe.db.get_value(PROFILE,{'request_key':key},['name','request_digest'],as_dict=True)
    if old:
        if old.request_digest!=payload:frappe.throw('同一请求编号不能登记不同评分定义。')
        return result(read(old.name))
    native=source(template,lock=True);base=base_snapshot(native.as_dict())
    active=frappe.db.get_value(PROFILE,{'template':native.name,'status':'Published'},'content_json')
    if active and 'rules' in json.loads(active):deny('含高级规则的量表请通过量表题库管理修订。')
    if digest(base)!=expected_base_digest:frappe.throw('原生量表已变化，请重新载入后制定评分。')
    if reviewer==frappe.session.user or not library_reviewer(reviewer):frappe.throw('须指定另一位具有当前来源权限的量表审核人。')
    source(template,reviewer)
    content=checked(normalize,dict(schema=SCHEMA,title=title,source_reference=source_reference,base_snapshot=base,base_digest=digest(base),items=items))
    count=int(frappe.db.sql(f'select coalesce(max(version),0) from `tab{PROFILE}` where template=%s lock in share mode',(template,))[0][0])+1
    if count>100:frappe.throw('同一原生量表最多100个评分版本，请按医院流程整理版本。')
    doc=save(frappe.get_doc(dict(doctype=PROFILE,template=template,title=content['title'],version=count,version_key=digest([template,count]),status='Pending Review',created_by=frappe.session.user,reviewer=reviewer,content_json=canonical(content),content_digest=digest(content),request_key=key,request_digest=payload)))
    event(doc,'Submitted','制定逐项评分并提交独立审核；尚未应用到新派工。');return result(doc)


@business_whitelist(methods=['POST'])
@atomic
def review_profile(name,expected_modified,decision,reason,clinical_confirmed,rights_confirmed):
    actor_lock();doc=read(name);native=source(doc.template,lock=True);doc=read(name,True);version(doc,expected_modified)
    if doc.get('source_stamp'):deny('此修订请在量表题库管理中审核。')
    if doc.status!='Pending Review' or doc.reviewer!=frappe.session.user or doc.created_by==frappe.session.user or not library_reviewer():deny('须由指定的另一位审核人核对。')
    reason=checked(text,reason,'实际审核依据',2000)
    if decision not in ('approve','reject'):frappe.throw('审核决定无效。')
    if decision=='approve':
        if not (checked(confirmation,clinical_confirmed,'逐项计分、说明及适用范围') and checked(confirmation,rights_confirmed,'评分依据及内容权属')):
            frappe.throw('请确认已核对逐项计分、适用范围及内容权属。')
        if not library_staff(doc.created_by):deny('评分制定人已失去业务资格，不能继续审批原待审稿。')
        source(doc.template,doc.created_by)
        content=checked(normalize,doc.content_json)
        if digest(base_snapshot(native.as_dict()))!=content['base_digest']:frappe.throw('原生量表版本已变化，请重新制定和审核评分规则。')
        existing=frappe.db.sql(f"select name,version from `tab{PROFILE}` where template=%s and status='Published' for update nowait",(doc.template,),as_dict=True)
        if any('rules' in json.loads(frappe.db.get_value(PROFILE,row.name,'content_json') or '{}') for row in existing):
            deny('含高级规则的量表请通过量表题库管理修订。')
        if any(row.version>=doc.version for row in existing):
            frappe.throw('已有更新版本发布，请从当前版本重新修订。')
        for row in existing:
            previous=frappe.get_doc(PROFILE,row.name,for_update=True);previous.status='Superseded';previous.active_key=None;save(previous);event(previous,'Superseded','由新版评分规则替代：'+doc.name)
        doc.status='Published';doc.active_key=digest(doc.template)
    else:doc.status='Rejected'
    doc.reviewed_by=frappe.session.user;doc.reviewed_at=now_datetime();doc.review_note=reason;save(doc)
    if decision=='approve':
        from rehab.assessment_profile_sources import set_native
        with screening_operation('assessment-profile'):set_native(native,exported(doc.content_json,doc.name,doc.version))
    event(doc,'Published' if decision=='approve' else 'Rejected',reason);return result(doc)


@business_whitelist(methods=['POST'])
@atomic
def withdraw_profile(name,expected_modified,reason):
    if not writer():deny()
    actor_lock();doc=read(name);native=source(doc.template,lock=True);doc=read(name,True);version(doc,expected_modified)
    if doc.status not in ('Pending Review','Published','Superseded') or not (library_manager() or frappe.session.user in (doc.created_by,doc.reviewed_by)):deny()
    reason=checked(text,reason,'停止使用评分规则的实际依据',2000)
    doc.status='Withdrawn';doc.active_key=None;doc.review_note=reason;save(doc)
    current=json.loads(native.get(NATIVE_FIELD)) if native.get(NATIVE_FIELD) else None
    if current and current['definition']==doc.name:
        from rehab.assessment_profile_sources import set_native
        with screening_operation('assessment-profile'):set_native(native,dict(schema='rehab-assessment-profile-disabled-v1',definition=doc.name,version=doc.version))
    event(doc,'Withdrawn',reason);return result(doc)

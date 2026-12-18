"""Source-authorized internal clinical referrals and retained handoffs."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.utils import now_datetime
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.patient_portal_rules import canonical
from rehab.permissions import is_manager
from rehab.protocol_api import actor_lock, checked, request_key, version
from rehab.protocol_permissions import fields_allowed
from rehab.referral_models import operation
from rehab.referral_rules import application, feedback, transition, text
from rehab.screening_api import atomic

REFERRAL='Rehab Referral'; EVENT='Rehab Referral Event'; MAX=1000
REHAB_ROLES={'Rehab Physician','Rehab Clinical Reviewer','Rehab Therapist','Rehab Nurse'}


def enabled(user):
    row=frappe.db.get_value('User',user,['enabled','user_type'],as_dict=True)
    return bool(row and row.enabled and row.user_type=='System User')

def clinical_physician(user=None):
    user=user or frappe.session.user
    if not enabled(user):return False
    if user=='Administrator' or 'Rehab Physician' in frappe.get_roles(user):return True
    return bool('Physician' in frappe.get_roles(user) and frappe.db.exists('Healthcare Practitioner',{'user_id':user,'status':'Active'}))

def rehab_clinician(user=None):
    user=user or frappe.session.user
    return bool(enabled(user) and (user=='Administrator' or set(frappe.get_roles(user)).intersection(REHAB_ROLES)))

def visit(patient,encounter,user=None,expected_company=None):
    user=user or frappe.session.user
    patient=checked(text,patient,'患者',140);encounter=checked(text,encounter,'就诊',160)
    prefix,sep,name=encounter.partition(':')
    if not sep or prefix not in ('ip','pe') or not name:frappe.throw('须选择具体住院或门诊就诊。')
    kind='Inpatient Record' if prefix=='ip' else 'Patient Encounter'
    needed={'patient','company','medical_department'}
    if not fields_allowed(kind,needed,user) or not _visible_link('Patient',patient,user) or not _visible_link(kind,name,user):
        frappe.throw('无权读取本次患者或就诊来源。',frappe.PermissionError)
    doc=frappe.get_doc(kind,name)
    if doc.patient!=patient or doc.docstatus==2 or (expected_company and doc.company!=expected_company):
        frappe.throw('患者、机构和就诊来源不一致。',frappe.PermissionError)
    if not _visible_link('Company',doc.company,user):frappe.throw('无权读取就诊机构。',frappe.PermissionError)
    return doc

def participant(doc,user=None):
    if (doc.request_key or "").startswith("consult:"):return False
    user=user or frappe.session.user
    if not enabled(user):return False
    requester=user==doc.requester and clinical_physician(user)
    recipient=user==doc.recipient and rehab_clinician(user)
    feedback=(user==doc.feedback_recipient and user!=doc.requester and clinical_physician(user) and
        bool(frappe.db.exists('Healthcare Practitioner',{'user_id':user,'status':'Active','department':doc.source_department})))
    if not (requester or recipient or feedback or is_manager(user)):return False
    try:
        visit(doc.patient,doc.encounter_key,user,doc.company)
        return bool(_visible_link('Medical Department',doc.source_department,user) and _visible_link('Medical Department',doc.target_department,user))
    except frappe.PermissionError:
        return False

def read(name,lock=False):
    name=checked(text,name,'转介编号',140)
    if lock:frappe.db.sql('select name from `tabRehab Referral` where name=%s for update nowait',(name,))
    doc=frappe.get_doc(REFERRAL,name,for_update=lock)
    if not participant(doc):frappe.throw('无权读取此转介及其就诊来源。',frappe.PermissionError)
    if digest(json.loads(doc.application_json))!=doc.application_digest or (doc.feedback_json and digest(json.loads(doc.feedback_json))!=doc.feedback_digest):
        frappe.throw('转介内容摘要不一致，请联系管理员。')
    return doc

def recipient_ok(user,patient,encounter,company,source_department,target_department):
    if not rehab_clinician(user):frappe.throw('接收人须为启用的康复医护人员。')
    visit(patient,encounter,user,company)
    if not all(_visible_link('Medical Department',name,user) for name in (source_department,target_department)):
        frappe.throw('接收人无权读取申请或目标科室。',frappe.PermissionError)

def save(doc,action):
    with operation(action):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc

def snapshot(doc):
    return dict(patient=doc.patient,company=doc.company,encounter_key=doc.encounter_key,source_department=doc.source_department,
        requester=doc.requester,feedback_recipient=doc.feedback_recipient or doc.requester,recipient=doc.recipient,target_department=doc.target_department,status=doc.status,
        application=json.loads(doc.application_json),feedback=json.loads(doc.feedback_json) if doc.feedback_json else None)

def log(doc,action,reason):
    value=snapshot(doc)
    save(frappe.get_doc(dict(doctype=EVENT,referral=doc.name,actor=frappe.session.user,event_time=now_datetime(),
        action=action,reason=reason,snapshot_json=canonical(value),snapshot_digest=digest(value))),'event')

def notify(users):
    for user in set(users):
        frappe.publish_realtime('rehab_referral_changed',{},user=user,after_commit=True)

@business_whitelist(methods=['POST'])
def get_options():
    user=frappe.session.user
    if not enabled(user):frappe.throw('当前账号不能访问临床转介。',frappe.PermissionError)
    submit=clinical_physician(user);receive=rehab_clinician(user)
    if not (submit or receive):frappe.throw('当前岗位不能使用临床转介。',frappe.PermissionError)
    return dict(can_submit=submit,can_receive=receive,notice='站内转介，须按实际就诊、岗位和授权范围核对。')

@business_whitelist(methods=['POST'])
def list_referrals(box='received',page=1):
    user=frappe.session.user
    if not enabled(user) or box not in ('received','sent','feedback') or (box in ('sent','feedback') and not clinical_physician(user)) or (box=='received' and not rehab_clinician(user)):
        frappe.throw('当前账号不能访问此转介收件箱。',frappe.PermissionError)
    try:page=int(page)
    except (ValueError,TypeError):frappe.throw('页码无效。')
    if not 1<=page<=10000:frappe.throw('页码无效。')
    field={'received':'recipient','sent':'requester','feedback':'feedback_recipient'}[box]
    filters={field:user,"request_key":["not like","consult:%"]}
    if box=='feedback':filters['status']='Feedback'
    names=frappe.get_all(REFERRAL,filters=filters,pluck='name',order_by='modified desc,name desc',limit_page_length=MAX+1)
    if len(names)>MAX:frappe.throw('转介候选超过安全核对范围，请联系管理员。')
    visible=[]
    for name in names:
        doc=frappe.get_doc(REFERRAL,name)
        if participant(doc,user):visible.append(doc)
    rows=[dict(name=d.name,patient=d.patient,company=d.company,source_department=d.source_department,target_department=d.target_department,
        status=d.status,requester=d.requester,recipient=d.recipient,modified=str(d.modified)) for d in visible[(page-1)*20:page*20]]
    return dict(rows=rows,page=page,has_more=len(visible)>page*20,notice='仅显示本人可读取就诊来源的站内转介。')

@business_whitelist(methods=['POST'])
def get_referral(name):
    doc=read(name);events=frappe.get_all(EVENT,filters={'referral':doc.name},fields=['actor','event_time','action','reason','snapshot_json','snapshot_digest'],order_by='creation asc,name asc',limit_page_length=MAX+1)
    if len(events)>MAX:frappe.throw('转介历史过多，请联系管理员核对。')
    history=[]
    for row in events:
        value=json.loads(row.snapshot_json)
        if digest(value)!=row.snapshot_digest:frappe.throw('转介历史摘要不一致，请联系管理员。')
        history.append(dict(actor=row.actor,event_time=str(row.event_time),action=row.action,reason=row.reason,snapshot=value))
    return dict(name=doc.name,modified=str(doc.modified),**snapshot(doc),history=history,
        is_requester=doc.requester==frappe.session.user,is_recipient=doc.recipient==frappe.session.user,
        notice='站内转介记录；不代表已发送 HIS、完成 CA 签章或生成治疗医嘱。')

@business_whitelist(methods=['POST'])
@atomic
def submit(patient,encounter,recipient,target_department,content,request_id,feedback_recipient=''):
    user=frappe.session.user
    if not clinical_physician(user):frappe.throw('仅临床医师可提交转介。',frappe.PermissionError)
    source=visit(patient,encounter,user);department=source.medical_department
    if not department or not _visible_link('Medical Department',department,user):frappe.throw('原就诊须记录有权读取的申请科室。')
    recipient=checked(text,recipient,'康复接收人',140);target_department=checked(text,target_department,'接收科室',140)
    if not _visible_link('Medical Department',target_department,user):frappe.throw('无权读取接收科室。',frappe.PermissionError)
    recipient_ok(recipient,patient,encounter,source.company,department,target_department)
    feedback_recipient=checked(text,feedback_recipient or user,'申请科室反馈接收人',140)
    if feedback_recipient!=user:
        if not clinical_physician(feedback_recipient) or not frappe.db.exists('Healthcare Practitioner',{'user_id':feedback_recipient,'status':'Active','department':department}):
            frappe.throw('反馈接收人须为申请科室已登记的在岗临床医师。',frappe.PermissionError)
        visit(patient,encounter,feedback_recipient,source.company)
        if not all(_visible_link('Medical Department',x,feedback_recipient) for x in (department,target_department)):
            frappe.throw('反馈接收人无权读取申请或接收科室。',frappe.PermissionError)
    if isinstance(content,str):content=checked(json.loads,content)
    value=checked(application,content);actor_lock();key=request_key('clinical-referral',request_id)
    sig=digest([patient,encounter,recipient,target_department,feedback_recipient,value])
    existing=frappe.db.get_value(REFERRAL,{'request_key':key},['name','request_digest'],as_dict=True)
    if existing:
        if existing.request_digest!=sig:frappe.throw('同一请求编号不能用于不同转介。')
        return get_referral(existing.name)
    doc=save(frappe.get_doc(dict(doctype=REFERRAL,patient=patient,company=source.company,encounter_key=encounter,
        source_department=department,requester=user,feedback_recipient=feedback_recipient,recipient=recipient,target_department=target_department,status='Submitted',
        application_json=canonical(value),application_digest=digest(value),request_key=key,request_digest=sig)),'submit')
    log(doc,'Submitted','');notify([recipient]);return get_referral(doc.name)

@business_whitelist(methods=['POST'])
@atomic
def act(name,expected_modified,action,reason='',content=None,recipient='',target_department=''):
    doc=read(name,True);version(doc,expected_modified);user=frappe.session.user
    if (doc.request_key or "").startswith("consult:"):
        frappe.throw("请在康复会诊中办理该申请。",frappe.PermissionError)
    checked(transition,doc.status,action,is_requester=doc.requester==user and clinical_physician(user),
        is_recipient=doc.recipient==user,is_rehab_clinician=rehab_clinician(user))
    reason=checked(text,reason,'操作依据',4000,action in ('return','transfer','correct_feedback'))
    old_recipient=doc.recipient
    if action=='resubmit':
        recipient_ok(doc.recipient,doc.patient,doc.encounter_key,doc.company,doc.source_department,doc.target_department)
        if isinstance(content,str):content=checked(json.loads,content)
        value=checked(application,content);doc.application_json=canonical(value);doc.application_digest=digest(value);doc.status='Submitted'
    elif action=='return':doc.status='Returned'
    elif action=='accept':doc.status='Accepted'
    elif action=='transfer':
        recipient=checked(text,recipient,'康复接收人',140);target_department=checked(text,target_department,'接收科室',140)
        if not _visible_link('Medical Department',target_department,user):frappe.throw('无权读取接收科室。',frappe.PermissionError)
        recipient_ok(recipient,doc.patient,doc.encounter_key,doc.company,doc.source_department,target_department)
        if not _visible_link('Medical Department',target_department,doc.requester):frappe.throw('申请人无权读取目标科室，无法接收该转派反馈。',frappe.PermissionError)
        if doc.feedback_recipient and not _visible_link('Medical Department',target_department,doc.feedback_recipient):frappe.throw('申请科室反馈接收人无权读取目标科室。',frappe.PermissionError)
        if (recipient,target_department)==(doc.recipient,doc.target_department):frappe.throw('请选择不同的接收人或团队。')
        doc.recipient=recipient;doc.target_department=target_department;doc.status='Submitted'
    elif action in ('feedback','correct_feedback'):
        targets={doc.requester,doc.feedback_recipient or doc.requester}
        if not all(participant(doc,target) for target in targets):
            frappe.throw('申请科室的反馈接收人当前无权读取本次就诊，请先核对岗位及来源权限。',frappe.PermissionError)
        if isinstance(content,str):content=checked(json.loads,content)
        value=checked(feedback,content);doc.feedback_json=canonical(value);doc.feedback_digest=digest(value);doc.status='Feedback'
    save(doc,action);log(doc,action,reason);notify([doc.requester,old_recipient,doc.recipient]+([doc.feedback_recipient] if action in ('feedback','correct_feedback') and doc.feedback_recipient else []))
    return dict(name=doc.name,status=doc.status,transferred=True) if action=='transfer' and not participant(doc,user) else get_referral(doc.name)

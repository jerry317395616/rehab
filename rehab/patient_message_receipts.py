"""Current-authority projections and recipient-only append-only receipts."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.utils import now_datetime,get_system_timezone
from rehab import patient_message_rules as R
from rehab.protocol_api import checked,request_key
from rehab.protocol_permissions import fields_allowed
from rehab.patient_portal_rules import MESSAGE,page,text
from rehab.patient_portal_permissions import portal_account,clinician
from rehab.screening_api import atomic
from rehab.screening_rules import screening_operation

FIELDS=set(R.PAYLOAD_FIELDS)|{'sequence_key','event_digest'}
MESSAGE_FIELDS={'access','patient','company','direction','sender','recipient','sent_at','body','body_digest'}

def portal():
    from rehab import patient_portal_api
    return patient_portal_api

def allowed(user):
    # Private event records have no generic read permissions. Their explicit
    # projections use the current message reader's field levels instead.
    meta=frappe.get_meta(R.EVENT)
    levels=set(frappe.get_meta(MESSAGE).get_permlevel_access(permission_type='read',user=user))
    return all(meta.get_field(k) and meta.get_field(k).permlevel in levels for k in FIELDS)

def validate_message(doc,grant,user):
    P=portal()
    if not fields_allowed(MESSAGE,MESSAGE_FIELDS,user) or not P._visible_link(MESSAGE,doc.name,user):P.deny()
    if doc.access!=grant.name or doc.patient!=grant.patient or doc.company!=grant.company:P.deny('留言原始关联已变化，请联系医院核对。')
    if ((doc.direction=='Patient' and (doc.sender!=grant.portal_user or doc.recipient!=grant.care_contact)) or
            (doc.direction=='Staff' and doc.recipient!=grant.portal_user)):P.deny('留言的原始参与方与授权不一致。')
    return checked(R.source,doc)

def subject(message,lock=False,active=False):
    P=portal();message=checked(text,message,'留言编号')
    row=frappe.db.get_value(MESSAGE,{'name':message},['access'],as_dict=True)
    if not row:P.deny()
    patient=portal_account()
    if patient:grant,_=P.own(row.access,True,lock);reader=grant.granted_by
    else:
        grant=P.staff_message_grant(row.access,lock);reader=frappe.session.user
        if active:P.live(grant,True,lock)
    if lock:frappe.db.sql(f'select name from `tab{MESSAGE}` where name=%s for update nowait',(message,))
    doc=frappe.get_doc(MESSAGE,message,for_update=lock)
    fingerprint=validate_message(doc,grant,reader)
    return doc,grant,reader,patient,fingerprint

def rows(message,limit=2,start=0):
    # A locking current read prevents a previously primed transaction from
    # borrowing an old receipt version after another session commits.
    query=frappe.get_all(R.EVENT,filters={'message':message},fields=['name',*sorted(FIELDS)],order_by='sequence desc',limit_start=start,limit_page_length=limit,run=False)
    return query.for_update(nowait=True).run(as_dict=True)

def current(doc,fingerprint):
    values=rows(doc.name)
    if not values:return R.initial(),R.digest(['initial',fingerprint])
    latest=values[0];value=checked(R.verify,latest)
    for row in values:
        checked(R.verify,row)
        if row.source_digest!=fingerprint or row.message!=doc.name or row.access!=doc.access or row.patient!=doc.patient or row.company!=doc.company or row.recipient!=doc.recipient or row.actor!=doc.recipient:portal().deny('留言回执的原始来源不一致。')
    if latest.sequence==1:
        previous=R.initial();prior=R.digest(['initial',fingerprint])
    else:
        if len(values)!=2 or values[1].sequence!=latest.sequence-1:frappe.throw('留言回执历史序号不连续。')
        previous=checked(R.verify,values[1]);prior=values[1].event_digest
    if latest.prior_digest!=prior or checked(R.advance,previous,latest.action,latest.note or '',latest.acted_at,doc.direction)!=value:frappe.throw('留言回执状态与原始历史不一致。')
    return value,latest.event_digest

def committed_authority(message,fingerprint,active=False):
    from rehab.knowledge_api import fresh_authority
    with fresh_authority():
        # Internal callers may read their own newly inserted, uncommitted
        # message. It has no committed receipt authority yet: display unknown.
        if not frappe.db.exists(MESSAGE,message):return None
        actual=subject(message,False,active)
        if actual[4]!=fingerprint:portal().deny('留言原始资料已变化，请刷新后重新核对。')
        return dict(receipts_allowed=allowed(actual[2]),active=actual[1].status=='Active')

def projection(doc,grant,reader,patient=False,active=False):
    fingerprint=validate_message(doc,grant,reader)
    authority=committed_authority(doc.name,fingerprint,active or patient)
    if authority is None or not authority['receipts_allowed'] or not allowed(reader):return dict(available=False,state=None,can_acknowledge=False,can_handle=False,can_reopen=False)
    value,version=current(doc,fingerprint)
    can_act=doc.recipient==frappe.session.user and grant.status=='Active' and authority['active']
    if not patient:
        try:portal().live(grant,True)
        except frappe.PermissionError:can_act=False
        can_act=can_act and clinician()
    return dict(available=True,**value,version=version,timezone=get_system_timezone(),
        can_acknowledge=can_act and value['state']=='Unread',
        can_handle=can_act and not patient and doc.direction=='Patient' and value['state']=='Read',
        can_reopen=can_act and not patient and doc.direction=='Patient' and value['state']=='Handled')

@business_whitelist(methods=['POST'])
@atomic
def acknowledge(message,action,expected_version,request_id,note=''):
    P=portal()
    checked(R.command,action,note,expected_version)
    if portal_account():P.patient_lock()
    else:
        if not clinician():P.deny()
        P.actor_lock()
    # A primed transaction cannot borrow a withdrawn grant or old role. Read
    # current authority before locking a possibly stale original grant row.
    from rehab.knowledge_api import fresh_authority
    with fresh_authority():
        actual=subject(message,False,True)
        if actual[0].recipient!=frappe.session.user or not allowed(actual[2]):P.deny('只有当前实际接收人可以登记留言回执。')
        if actual[3] and action!='Read':P.deny('患者本人只能确认已阅团队回复。')
        current_fingerprint=actual[4]
    doc,grant,reader,patient,fingerprint=subject(message,True,True)
    if fingerprint!=current_fingerprint or doc.recipient!=frappe.session.user or not allowed(reader):P.deny()
    value,version=current(doc,fingerprint)
    key=request_key('patient-message-receipt',request_id)
    request=R.digest([doc.name,action,expected_version,note])
    old=frappe.db.get_value(R.EVENT,{'request_key':key},['name','message','request_digest','acted_at'],as_dict=True)
    if old:
        if old.message!=doc.name or old.request_digest!=request:frappe.throw('该回执请求已经用于其他操作。')
        return dict(receipt=projection(doc,grant,reader,patient),event=old.name,acted_at=old.acted_at,reused=True)
    if not isinstance(expected_version,str) or expected_version!=version:frappe.throw('留言回执已变化，请刷新后重新核对。')
    snapshot=checked(R.advance,value,action,note,now_datetime(),doc.direction)
    values=dict(doctype=R.EVENT,message=doc.name,access=grant.name,patient=grant.patient,company=grant.company,
        recipient=doc.recipient,source_digest=fingerprint,sequence=snapshot['sequence'],sequence_key=R.digest([doc.name,snapshot['sequence']]),
        action=action,actor=frappe.session.user,acted_at=snapshot['last_action_at'],note=snapshot['note'],
        snapshot_json=R.canonical(snapshot),prior_digest=version,request_key=key,request_digest=request)
    event=frappe.get_doc(values);event.event_digest=R.digest(R.payload(event))
    with screening_operation('patient-message-receipt'):event.insert(ignore_permissions=True)
    return dict(receipt=projection(doc,grant,reader,patient),event=event.name,acted_at=event.acted_at,reused=False)

@business_whitelist(methods=['POST'])
def get_history(message,page_number=1):
    doc,grant,reader,patient,fingerprint=subject(message)
    authority=committed_authority(doc.name,fingerprint,patient)
    if authority is None or not authority['receipts_allowed'] or not allowed(reader):portal().deny('留言回执字段或原始授权的当前读取权限不足。')
    current(doc,fingerprint);p=checked(page,page_number);records=rows(doc.name,31,(p-1)*30)
    result=[]
    for row in records[:30]:
        checked(R.verify,row)
        if row.source_digest!=fingerprint or row.message!=doc.name or row.actor!=doc.recipient or any(row.get(k)!=doc.get(k) for k in ('access','patient','company','recipient')):portal().deny()
        result.append(dict(action=row.action,acted_at=row.acted_at,note=row.note or '',sequence=row.sequence))
    return dict(events=result,page=p,has_more=len(records)>30,timezone=get_system_timezone())

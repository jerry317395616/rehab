"""Shared source authorization, immutable versions and actual clinical receipts."""
import json
import frappe
from frappe.utils import now_datetime,get_datetime
from rehab import patient_v7_api as V
from rehab import patient_episode_api as E
from rehab import referral_api as R
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.patient_portal_rules import canonical
from rehab.protocol_api import checked,version
from rehab.clinical_v8_rules import text,object_value,require_review
from rehab.clinical_v8_models import controlled

RECORD='Rehab Clinical Workspace'
EVENT='Rehab Clinical Workspace Event'
OP='Rehab Clinical Workspace Operation'
TEMPLATES={'PlanTemplate','PathTemplate','Setting'}
PUBLIC=['name','kind','title','company','patient','encounter_key','patient_episode','source_doctype','source_name','root_record','previous_record','revision','status','author','responsible','reviewer','modified','creation','content_digest','submitted_at','reviewed_at','effective_at','archived_at']


def roles():return V.live_roles()
def access():V.guard('01')
def can_write():return frappe.session.user=='Administrator' or bool(roles()&{'Rehab Physician','Rehab Therapist','Rehab Nurse','Rehab Clinical Reviewer','Rehab Manager'})
def clinical():return frappe.session.user=='Administrator' or bool(roles()&{'Rehab Physician','Rehab Clinical Reviewer'})
def doctor():return frappe.session.user=='Administrator' or 'Rehab Physician' in roles()
def manager():return frappe.session.user=='Administrator' or 'Rehab Manager' in roles()
def deny(message='当前患者、就诊、来源版本或本人职责不允许此操作。'):frappe.throw(message,frappe.PermissionError)
def rule(fn,*args,**kwargs):return checked(fn,*args,**kwargs)
def plain(value):return V.serial(value)


def context(patient,encounter,episode='',active=False):
    patient=V.ident(patient);encounter=V.ident(encounter)
    visit=R.visit(patient,encounter)
    if episode:
        e,_,_=E.read_episode(V.ident(episode))
        if (e.patient,e.company,e.encounter_key)!=(patient,visit.company,encounter):deny('疗程与患者、本次就诊不一致。')
        if active and e.status!='Active':frappe.throw('本康复疗程已结束，不能新建在治业务。')
    if active and visit.doctype == "Patient Encounter":
        from rehab.outpatient_queue import check_care
        check_care(visit)
    if active and visit.doctype=='Inpatient Record' and visit.status=='Discharged':frappe.throw('本次住院已出院，不能新建在院诊疗业务。')
    return visit


def staff(user,patient='',encounter='',company='',professional=False):
    user=V.ident(user,'责任人员')
    if not R.enabled(user):deny('所选人员未启用或不是院内工作人员。')
    actual=V.live_roles(user)
    if user!='Administrator' and not actual&({'Rehab Physician','Rehab Clinical Reviewer'} if professional else {'Rehab Physician','Rehab Clinical Reviewer','Rehab Therapist','Rehab Nurse','Rehab Manager'}):deny('所选人员当前没有所需临床岗位。')
    if patient: R.visit(patient,encounter,user,company)
    return user


def _read_record(name,lock=False,kind=None):
    access();name=V.ident(name)
    doc=frappe.get_doc(RECORD,name,for_update=lock)
    if kind and doc.kind!=kind:frappe.throw('所选记录类型不正确。')
    if doc.patient:context(doc.patient,doc.encounter_key,doc.patient_episode)
    elif not _visible_link('Company',doc.company):deny()
    if doc.kind=='MDT':
        value=json.loads(doc.content_json)
        if doc.source_doctype==RECORD:
            from rehab.plan_consult import check_reader
            check_reader(doc,value)
        participants={p['user'] for p in value.get('participants',[]) if not p.get('expires_at') or get_datetime(p['expires_at'])>=now_datetime()}|{doc.author,doc.responsible}
        if not manager() and frappe.session.user not in participants:deny('仅本次会议实际参与人员可读取病例协作资料。')
    if doc.kind=='MDTAction':
        value=json.loads(doc.content_json)
        if frappe.session.user not in {doc.responsible,value.get('transfer',{}).get('recipient')}:read(value['meeting'])
    if doc.kind=='MDTOpinion':read(doc.source_name)
    return doc


def read(name,lock=False,kind=None):
    name=V.ident(name);chain=getattr(frappe.local,'clinical_v8_read_chain',set())
    if name in chain:deny('临床证据关联存在循环，请先核对原始引用。')
    frappe.local.clinical_v8_read_chain=chain|{name}
    try:
        doc=_read_record(name,lock,kind);value=json.loads(doc.content_json)
        if doc.source_doctype=='Rehab Assessment Task':
            from rehab.assessment_history_sources import access as scale_access
            from rehab.assessment_api import _read_task,_public_task
            scale_access();source=_read_task(doc.source_name);_public_task(source)
            key='ip:'+source.inpatient_record if source.inpatient_record else 'pe:'+source.patient_encounter if source.patient_encounter else ''
            if (source.patient,key)!=(doc.patient,doc.encounter_key):deny()
        elif doc.source_doctype=='Rehab Order':evidence(dict(doctype=doc.source_doctype,name=doc.source_name),doc.patient,doc.encounter_key,False)
        elif doc.source_doctype==RECORD and doc.kind!='MDTAction':read(doc.source_name)
        if doc.kind=='Output' and doc.author!=frappe.session.user:deny('受控输出仅供本次申请人调阅。')
        refs=[]
        if doc.kind=='Goal' and value.get('baseline'):refs.append(dict(doctype='Rehab Assessment Task',name=value['baseline']))
        if doc.kind=='MDT':refs.extend(value.get('case_pack',[]))
        if doc.kind=='Summary':refs.extend(value.get('evidence',[]))
        for ref in refs:evidence(dict(doctype=ref['doctype'],name=ref['name']),doc.patient,doc.encounter_key,False)
        if doc.kind=='Plan':
            for goal in value.get('goals',[]):read(goal,kind='Goal')
            for item in value.get('items',[]):
                if item.get('reuse_order'):evidence(dict(doctype='Rehab Order',name=item['reuse_order']),doc.patient,doc.encounter_key,False)
        return doc
    finally:frappe.local.clinical_v8_read_chain=chain


def public(doc,detail=True):
    result=plain({k:doc.get(k) for k in PUBLIC})
    if doc.patient:result['patient_name']=V.P.patient_doc(doc.patient).patient_name
    for key in ('author','responsible','reviewer'):
        if doc.get(key):result[key+'_name']=frappe.db.get_value('User',doc.get(key),'full_name') or doc.get(key)
    if detail:result['content']=json.loads(doc.content_json)
    return result


def log(doc,action,note='',before=None,*,interim=None,review_basis=None):
    snapshot = public(doc)
    if review_basis:
        snapshot['review_basis'] = review_basis
    if interim is not None:
        # A report-bound decision must not appear in the generic event note.
        snapshot["interim"] = interim
    with controlled():
        event=frappe.get_doc(dict(doctype=EVENT,record=doc.name,actor=frappe.session.user,action=action,
            before_digest=before,after_digest=doc.content_digest,snapshot_json=canonical(snapshot),note=note)).insert(ignore_permissions=True)
    return event.name


def save(doc,action,note='',*,interim=None,review_basis=None):
    old=frappe.db.get_value(RECORD,doc.name,'content_digest') if not doc.is_new() else None
    with controlled():doc.save(ignore_permissions=True)
    read(doc.name)
    log(doc,action,note,old,interim=interim,review_basis=review_basis)
    return public(doc)


def create(kind,title,value,company,patient='',encounter='',episode='',source_doctype='',source_name='',responsible='',reviewer='',previous=None,status='Draft'):
    access()
    if not can_write():deny()
    value=rule(object_value,value);name=frappe.generate_hash(length=12)
    prior=read(previous,True,kind) if previous else None
    if patient:visit=context(patient,encounter,episode,active=kind in {'Goal','Plan','Path','MDT','OrderDraft'})
    if not _visible_link('Company',company):deny()
    if patient and visit.company!=company:deny()
    if prior and (prior.company,prior.patient,prior.encounter_key,prior.patient_episode)!=(company,patient or None,encounter or None,episode or None):deny('新版不能改变原患者、就诊或疗程。')
    if prior:
        tail=frappe.get_all(RECORD,filters={'root_record':prior.root_record},fields=['revision'],order_by='revision desc',limit_page_length=1)
        revision=(tail[0].revision if tail else prior.revision)+1
    else:revision=1
    with controlled():
        doc=frappe.get_doc(dict(doctype=RECORD,name=name,kind=kind,title=rule(text,title,'名称',True,160),company=company,
            patient=patient or None,encounter_key=encounter or None,patient_episode=episode or None,
            source_doctype=source_doctype or None,source_name=source_name or None,root_record=prior.root_record if prior else name,
            previous_record=prior.name if prior else None,revision=revision,status=status,author=frappe.session.user,
            responsible=responsible or None,reviewer=reviewer or None,content_json=canonical(value),content_digest=digest(value))).insert(ignore_permissions=True,set_name=name)
    log(doc,'Created')
    return doc


def edit(doc,expected,value,action='Saved'):
    version(doc,expected)
    if doc.status not in ('Draft','Returned','Scheduled','In Progress','Assigned'):frappe.throw('当前版本已锁定，请发起新的修订。')
    if not can_write():deny()
    value=rule(object_value,value);doc.content_json=canonical(value);doc.content_digest=digest(value)
    return save(doc,action)


def review(doc,expected,decision,note):
    version(doc,expected)
    if not clinical():deny('需要实际临床审核岗位，系统管理权限不授予临床批准权。')
    rule(require_review,doc.author,doc.reviewer,frappe.session.user,doc.status)
    note=rule(text,note,'审核意见',True,4000)
    if decision not in ('approve','return'):frappe.throw('审核结论无效。')
    doc.status='Returned' if decision=='return' else 'Published' if doc.kind in {'PlanTemplate','PathTemplate'} else 'Pending Signature' if doc.kind in {'ReportChange','Summary'} else 'Effective'
    doc.reviewed_at=now_datetime()
    if doc.status=='Effective':doc.effective_at=now_datetime()
    if doc.kind=='Path' and doc.status=='Effective':
        at=json.loads(doc.content_json).get('adjustment',{}).get('effective_at')
        if at and get_datetime(at)>now_datetime():doc.status='Scheduled';doc.effective_at=get_datetime(at)
    if decision=='approve' and doc.status!='Scheduled' and doc.previous_record and doc.kind in {'Plan','Path','PlanTemplate','PathTemplate'}:
        prior=read(doc.previous_record,True)
        if prior.status in ('Effective','Published'):prior.status='Superseded';save(prior,'Superseded','后继版本 '+doc.name)
    return save(doc,'Review Approved' if decision=='approve' else 'Review Returned',note)


def submit(doc,expected,reviewer,note=''):
    version(doc,expected)
    if doc.author!=frappe.session.user or doc.status not in ('Draft','Returned'):deny('仅本版本作者可提交本人草稿。')
    staff(reviewer,doc.patient,doc.encounter_key,doc.company,professional=True)
    if reviewer==doc.author:frappe.throw('请指定另一位临床医师复核。')
    doc.reviewer=reviewer;doc.status='Pending Review';doc.submitted_at=now_datetime()
    result=save(doc,'Submitted',note)
    result['notification']=notify(doc,reviewer,'诊疗业务有待审核事项')
    return result


def notify(doc,user,title):
    if not user or not R.enabled(user):return dict(status='Unavailable')
    section={'Assessment':'01','ReportChange':'02','Plan':'03','OrderDraft':'04','Path':'05','MDT':'06','MDTAction':'06','Summary':'06'}.get(doc.kind,'03')
    return V.notify_user(user,title,'/rehab/03/'+section+'?record='+doc.name,RECORD,doc.name)


def evidence(ref,patient,encounter,complete=True):
    if not isinstance(ref,dict) or set(ref)-{'doctype','name','digest','modified','status','validity'}:frappe.throw('证据来源无效。')
    dt=ref.get('doctype');name=V.ident(ref.get('name'))
    if dt==RECORD:
        doc=read(name)
        if doc.kind not in ('Plan','Summary','Goal'):frappe.throw('请选择实际方案、小结或目标证据，而非协作容器或输出文件。')
        if doc.patient!=patient or doc.encounter_key!=encounter:deny('证据不属于本次患者就诊。')
        if complete and doc.status not in ('Effective','Completed'):frappe.throw('该临床证据尚未完成核验。')
        value=dict(doctype=dt,name=name,modified=str(doc.modified),digest=doc.content_digest,status=doc.status)
    elif dt=='Rehab Assessment Task':
        from rehab.assessment_history_sources import read as read_assessment,access as scale_access
        scale_access()
        if complete:doc,record,_,_=read_assessment(name)
        else:
            from rehab.assessment_api import _read_task
            doc=_read_task(name);record={}
            if doc.docstatus==1 and doc.status=='Completed':doc,record,_,_=read_assessment(name)
        key='ip:'+doc.inpatient_record if doc.inpatient_record else 'pe:'+doc.patient_encounter if doc.patient_encounter else ''
        if (doc.patient,key)!=(patient,encounter):deny('评估报告不属于本次患者就诊。')
        if complete:
            from rehab.clinical_v8_reports import assert_usable
            assert_usable(doc)
        value=dict(doctype=dt,name=name,modified=str(doc.modified),digest=record.get('record_digest') or doc.template_digest,status=doc.status)
        from rehab.clinical_v8_reports import marker
        value['validity']=marker(doc.name)['status']
    elif dt in ('Rehab Order','Rehab Treatment Task','Rehab Clinical Record','Rehab Nursing Task'):
        if not _visible_link(dt,name):deny()
        doc=frappe.get_doc(dt,name);doc.check_permission('read')
        fields={'patient','company','modified','status'}
        if dt=='Rehab Order':fields|={'clinical_notes','prescription_json','inpatient_record','patient_encounter'}
        if not V.P.allowed(dt,fields):deny('临床证据字段权限不完整。')
        if dt=='Rehab Order':order=doc
        else:
            if not V.P.allowed(dt,{'rehab_order'}):deny()
            if not doc.get('rehab_order'):frappe.throw('证据缺少明确医嘱关联。')
            if not _visible_link('Rehab Order',doc.rehab_order):deny()
            order=frappe.get_doc('Rehab Order',doc.rehab_order)
        key='ip:'+order.inpatient_record if order.inpatient_record else 'pe:'+order.patient_encounter if order.patient_encounter else ''
        if (doc.patient,key)!=(patient,encounter):deny('证据不属于本次患者就诊。')
        if complete and dt=='Rehab Order':
            from rehab.state import authorization_error
            if problem := authorization_error(doc):
                frappe.throw(problem)
        if complete and dt!='Rehab Order' and doc.status not in ('Completed','Submitted'):frappe.throw('原始临床业务尚未完成。')
        value=dict(doctype=dt,name=name,modified=str(doc.modified),digest=digest([dt,name,str(doc.modified)]),status=doc.status)
    else:frappe.throw('不支持此证据类型。')
    if ref.get('digest') and ref['digest']!=value['digest']:frappe.throw('证据版本已变化，请重新核对。',frappe.TimestampMismatchError)
    return value


def refs_for(doc):
    return [dict(kind='record',name=doc.name)]+([dict(kind='visit',patient=doc.patient,name=doc.encounter_key)] if doc.patient else [])


def verify_refs(refs):
    for ref in refs:
        if ref['kind']=='record':read(ref['name'])
        elif ref['kind']=='assessment':
            from rehab.assessment_api import _read_task
            _read_task(ref['name'])
        elif ref['kind']=='order':
            if not _visible_link('Rehab Order',ref['name']):deny()
            doc=frappe.get_doc('Rehab Order',ref['name']);context(doc.patient,'ip:'+doc.inpatient_record if doc.inpatient_record else 'pe:'+doc.patient_encounter)
        elif ref['kind']=='visit':context(ref['patient'],ref['name'])
        elif ref['kind']=='company':
            if not _visible_link('Company',ref['name']):deny()
        else:deny()

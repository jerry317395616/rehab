"""Version-bound signature evidence and independently acknowledged archives."""
import json
import frappe
from frappe.utils import now_datetime
from rehab import document_v10_store as S
from rehab.assessment_rules import digest
from rehab.protocol_api import version
from rehab.patient_portal_rules import canonical

ACTIONS={'sign_request','sign_query','sign_verify','document_revise','archive_send','archive_query','archive_repair','archive_ticket','document_export','terminal_open'}
def provider(kind):
    hooks=frappe.get_hooks('rehab_document_'+kind+'_provider') or []
    if len(hooks)>1:frappe.throw('文书服务配置不唯一，请联系接口管理员。')
    return frappe.get_attr(hooks[0])() if hooks else None

def related(doc,kinds):
    return [S.read(n) for n in frappe.get_all(S.RECORD,filters={'source_doctype':S.RECORD,'source_name':doc.name,'kind':['in',list(kinds)]},pluck='name',order_by='creation,name',limit_page_length=501)]

def current(doc):
    body=S.value(doc)
    if doc.kind=='DocumentIndex':
        from rehab.document_v10_sources import read_source
        source=read_source(doc.source_doctype,doc.source_name)
        if source['digest']!=body['source_digest']:frappe.throw('原始正文已变化，请回到源业务重新核对并生成新版本。',frappe.TimestampMismatchError)
    return body

def progress(doc,include_evidence=True):
    body=S.value(doc);entries=related(doc,{'SignatureEvidence','PatientCapture','SignatureRequest','ArchiveRequest','ArchiveTicket'})
    signatures=[r for r in entries if r.kind=='SignatureEvidence' and r.status=='Verified']
    captures=[r for r in entries if r.kind=='PatientCapture' and r.status=='Captured']
    chain=[]
    for signer in body.get('signers',[]):
        evidence=next((r for r in signatures if S.value(r).get('signer')==signer['user'] and S.value(r).get('document_digest')==doc.content_digest),None)
        chain.append(dict(user=signer['user'],role=signer['role'],name=frappe.db.get_value('User',signer['user'],'full_name') or '姓名未登记',
            status='Verified' if evidence else 'Pending',evidence=evidence.name if evidence else None,evidence_type='CA' if evidence else None,at=str(evidence.creation) if evidence else None))
    if body.get('patient_required'):
        capture=next((r for r in captures if S.value(r)['document_digest']==doc.content_digest),None)
        chain.append(dict(user=None,role='Patient',name='患者或已核验临床代理人',status='Captured' if capture else 'Pending',evidence=capture.name if capture else None,
            evidence_type='非CA手写确认' if capture else None,at=str(capture.creation) if capture else None))
    complete=bool(chain) and all(r['status'] in ('Verified','Captured') for r in chain)
    archives=[r for r in entries if r.kind=='ArchiveRequest'];archive=archives[-1] if archives else None
    signature_status='Complete' if complete else 'Pending Signature' if doc.status=='Pending Signature' else doc.status
    result=dict(signature_status=signature_status,archive_status=archive.status if archive else 'Not Archived',chain=chain,
        permissions=dict(edit=doc.kind in ('Communication','Consent') and doc.author==frappe.session.user and doc.status in ('Draft','Returned'),submit=doc.author==frappe.session.user and doc.status in ('Draft','Returned'),
            sign=doc.status=='Pending Signature' and any(r['user']==frappe.session.user and r['status']=='Pending' for r in chain),
            patient_capture=doc.status=='Pending Signature' and bool(body.get('patient_required')) and not captures and S.can_write(),
            proxy_capture=doc.status=='Pending Signature' and bool(body.get('patient_required')) and not captures and S.doctor(),
            revise=complete and S.can_write(),archive=complete and archive_actor(),export=export_allowed(doc)),
        provider=dict(ca='Ready' if provider('signature') else 'Not Configured',archive='Ready' if provider('archive') else 'Not Configured'))
    if include_evidence:result.update(requests=[S.public(r) for r in entries if r.kind in ('SignatureRequest','ArchiveRequest','ArchiveTicket')],captures=[S.public(r) for r in captures],evidence=[S.public(r) for r in signatures])
    return result

def archive_actor():return S.manager() or 'Rehab Medical Records' in S.roles()
def export_allowed(doc,mode='export'):
    if mode not in ('print','export'):return False
    if not frappe.has_permission('Patient',mode,doc=doc.patient):return False
    if doc.kind=='DocumentIndex':return bool(frappe.has_permission(doc.source_doctype,mode,doc=doc.source_name))
    return S.manager() or doc.author==frappe.session.user and bool(frappe.has_permission('Rehab Clinical Record',mode))

def queue(filters,page):
    from rehab.document_v10_documents import queue as original
    result=original(filters,1);rows=[]
    # Read all bounded pages before applying responsibilities; pagination is after scope filtering.
    for p in range(2,(result['total']+19)//20+1):result['rows'].extend(original(filters,p)['rows'])
    for row in result['rows']:
        if row['kind']=='Source':continue
        state=progress(S.read(row['name']),False);view=filters.get('view','all')
        if view=='mine' and not state['permissions']['sign']:continue
        if view=='patient' and not any(p['role']=='Patient' and p['status']=='Pending' for p in state['chain']):continue
        if view=='archive' and (state['signature_status']!='Complete' or state['archive_status']=='Archived'):continue
        if view=='failed' and state['archive_status'] not in ('Failed','Unknown'):continue
        if view=='archived' and state['archive_status']!='Archived':continue
        rows.append(dict(row,**state))
    return dict(rows=rows[(page-1)*20:page*20],total=len(rows),page=page,has_more=len(rows)>page*20)
def detail(name):
    from rehab.document_v10_documents import detail as original
    return original(name)
def preview(action,data):
    doc=S.read(data['name']);current(doc);state=detail(doc.name)
    if action in ('check','signature','archive','export','evidence','revision'):return state
    frappe.throw('签署核对类型无效。')

def child(doc,kind,title,body,status='Draft'):
    return S.create(kind,title,body,doc.company,doc.patient,doc.encounter_key,doc.patient_episode or '',S.RECORD,doc.name,status=status)
def update_request(req,body,status,action):
    req.content_json=canonical(body);req.content_digest=digest(body);req.status=status;S.save(req,action)

def service_call(service,method,payload):
    if not service:return dict(status='Not Configured',message='医院服务尚未接通，未向外部发送请求。')
    try:
        value=getattr(service,method)(payload)
        if not isinstance(value,dict) or value.get('status') not in ('Pending','Unknown','Failed','Succeeded'):raise ValueError('Invalid response')
        return value
    except Exception:
        frappe.log_error(title='Document provider request requires reconciliation')
        return dict(status='Unknown',message='外部服务结果未知，请先查询原请求。')

def sign_response(doc,req,response):
    body=S.value(req);status=response['status'];body['response']=response
    if status=='Succeeded':
        valid=response.get('verified') is True and response.get('document_digest')==doc.content_digest and response.get('signer')==body['signer'] and all(response.get(k) for k in ('provider_request','certificate_subject','certificate_serial','verification_time','signature_digest'))
        if not valid:status='Unknown';body['response']=dict(status='Unknown',message='回执未通过文书摘要、本人证书和验签核对。')
        else:
            existing=next((r for r in related(doc,{'SignatureEvidence'}) if S.value(r).get('request')==req.name),None)
            if not existing:child(doc,'SignatureEvidence','本人CA签署证据',dict(request=req.name,signer=body['signer'],document_digest=doc.content_digest,provider_response=response),'Verified')
    update_request(req,body,status,'Signature Result Reconciled')
    return dict(name=doc.name,request_name=req.name,status=status,message=body['response'].get('message') or '已核对本版本签署回执。')

def archive_response(doc,req,response):
    body=S.value(req);status=response['status'];body['response']=response
    if status=='Succeeded':
        if response.get('document_digest')!=doc.content_digest or response.get('package_digest')!=body['package_digest'] or not all(response.get(k) for k in ('archive_id','received_at','provider_request')):status='Unknown';body['response']=dict(status='Unknown',message='归档回执与原版本或包摘要不一致。')
        else:status='Archived'
    update_request(req,body,status,'Archive Result Reconciled')
    return dict(name=doc.name,request_name=req.name,status=status,message=body['response'].get('message') or '已保存对应版本归档回执。')

def command(action,data,request):
    from rehab.document_v10_documents import DOCUMENT_KINDS
    doc=S.read(data['name'],True)
    if doc.kind not in DOCUMENT_KINDS:S.deny('当前对象不是文书正文。')
    body=current(doc)
    if action in ('sign_request','document_revise','archive_send','document_export','terminal_open'):version(doc,data['expected_modified'])
    if action=='terminal_open':
        from rehab.document_v10_terminal import open_session
        result=open_session(doc,data)
    elif action=='document_export':
        from rehab.document_v10_output import generate
        result=generate(doc,data)
    elif action=='sign_request':
        state=progress(doc)
        if not state['permissions']['sign']:S.deny('只能由本版本所列待签责任人使用本人证书签署。')
        if data.get('confirmed') is not True or data.get('expected_digest')!=doc.content_digest:frappe.throw('请重新预览并主动核对当前正文。')
        previous=[r for r in related(doc,{'SignatureRequest'}) if S.value(r)['signer']==frappe.session.user]
        unresolved=next((r for r in reversed(previous) if r.status in ('Pending','Unknown','Requested','Succeeded')),None)
        if unresolved:return dict(name=doc.name,request_name=unresolved.name,status=unresolved.status,message='请先查询本版本原签署请求。'),S.refs_for(doc)+S.refs_for(unresolved),{}
        req=child(doc,'SignatureRequest','本人CA签署请求',dict(signer=frappe.session.user,document_digest=doc.content_digest,client_request=request),'Requested')
        response=service_call(provider('signature'),'sign',dict(request=req.name,signer=frappe.session.user,document=detail(doc.name),document_digest=doc.content_digest))
        result=sign_response(doc,req,response)
    elif action=='sign_query':
        req=S.read(data['request_name'],True,'SignatureRequest')
        if req.source_name!=doc.name or S.value(req)['signer']!=frappe.session.user:S.deny()
        if req.status=='Succeeded':result=dict(name=doc.name,request_name=req.name,status=req.status)
        else:result=sign_response(doc,req,service_call(provider('signature'),'query',dict(request=req.name,signer=frappe.session.user,document_digest=doc.content_digest)))
    elif action=='sign_verify':
        evidence=S.read(data['evidence'],kind='SignatureEvidence')
        if evidence.source_name!=doc.name:S.deny()
        response=service_call(provider('signature'),'verify',dict(evidence=S.value(evidence),document_digest=doc.content_digest))
        verified=response.get('status')=='Succeeded' and response.get('verified') is True and response.get('document_digest')==doc.content_digest
        S.log(evidence,'Verification Appended',canonical(dict(verified=verified,response=response)))
        result=dict(name=doc.name,evidence=evidence.name,verified=verified,status=response['status'],message='本次验证已追加保存，原签名证据保留。')
    elif action=='document_revise':
        if not progress(doc)['permissions']['revise']:S.deny('本版本签署尚不完整或无修订权限。')
        reason=S.rule(S.text,data.get('reason',''),'修订原因')
        pending=frappe.get_all(S.RECORD,filters={'previous_record':doc.name,'status':['in',['Draft','Returned','Pending Signature']]},pluck='name',limit_page_length=2)
        if pending:
            draft=S.read(pending[0]);result=dict(name=draft.name,status=draft.status,reused=True,source_url=detail(draft.name)['source']['url'])
        elif doc.kind=='DocumentIndex':
            change=child(doc,'DocumentRevision','已签文书修订申请',dict(reason=reason,original_digest=doc.content_digest,source_refs=[dict(doctype=doc.source_doctype,name=doc.source_name)]))
            result=dict(name=change.name,status='Draft',source_url=detail(doc.name)['source']['url'],message='修订申请已保存，请到唯一来源表单办理临床更正；源修订完成后生成独立新正文与签署链。')
        else:
            content={k:v for k,v in body.items() if k not in ('signers','patient_required')};content['late_reason']=reason
            draft=S.create(doc.kind,doc.title,content,doc.company,doc.patient,doc.encounter_key,doc.patient_episode or '',previous=doc.name)
            S.log(draft,'Revision Requested',reason);result=dict(name=draft.name,status=draft.status,source_url='/07/01?record='+draft.name)
    elif action=='archive_send':
        if not progress(doc)['permissions']['archive'] or data.get('confirmed') is not True:S.deny('归档须由档案岗位核对完整签署链及当前版本。')
        previous=related(doc,{'ArchiveRequest'})
        prior=previous[-1] if previous else None
        if prior and prior.status not in ('Failed','Not Configured'):return dict(name=doc.name,request_name=prior.name,status=prior.status,message='本版本已有归档请求，请查询原回执。'),S.refs_for(doc)+S.refs_for(prior),{}
        package=dict(document_digest=doc.content_digest,sections=detail(doc.name)['sections'],evidence=[S.public(r) for r in related(doc,{'SignatureEvidence','PatientCapture'})])
        package_digest=digest(package)
        if prior:
            if not S.value(prior).get('repair_verified'):frappe.throw('原失败请求须先核验附件完整性。')
            req=prior
        else:req=child(doc,'ArchiveRequest','医院病历归档请求',dict(document_digest=doc.content_digest,package_digest=package_digest,package=package),'Requested')
        result=archive_response(doc,req,service_call(provider('archive'),'send',dict(request=req.name,document=doc.name,document_digest=doc.content_digest,package_digest=package_digest,package=package)))
    elif action in ('archive_query','archive_repair','archive_ticket'):
        if not archive_actor():S.deny('需要本次归档岗位。')
        req=S.read(data['request_name'],True,'ArchiveRequest')
        if req.source_name!=doc.name:S.deny()
        if action=='archive_query':
            result=dict(name=doc.name,request_name=req.name,status=req.status) if req.status=='Archived' else archive_response(doc,req,service_call(provider('archive'),'query',dict(request=req.name,document_digest=doc.content_digest,package_digest=S.value(req)['package_digest'])))
        elif action=='archive_repair':
            stored=S.value(req)
            if req.status not in ('Failed','Not Configured'):frappe.throw('结果未知时必须先查询原请求，不得直接重送。')
            if data.get('expected_digest')!=doc.content_digest or digest(stored['package'])!=stored['package_digest']:frappe.throw('原附件或正文摘要不一致，不能重送。')
            stored['repair_verified']=True;update_request(req,stored,req.status,'Original Archive Package Rechecked');result=dict(name=doc.name,request_name=req.name,status=req.status,repair_verified=True)
        else:
            ticket=child(doc,'ArchiveTicket','归档失败核查工单',dict(request=req.name,reason=S.rule(S.text,data.get('reason',''),'核查原因')),'Open')
            result=dict(name=doc.name,ticket=ticket.name,status=ticket.status)
    else:frappe.throw('签署归档动作无效。')
    refs=S.refs_for(doc)
    if result.get('request_name'):refs+=S.refs_for(S.read(result['request_name']))
    return result,refs,dict(patient=doc.patient,encounter=doc.encounter_key)

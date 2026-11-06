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
        if frappe.db.exists(S.RECORD,{'kind':'DocumentIndex','root_record':doc.root_record,'revision':['>',doc.revision]}):frappe.throw('本版本已有独立修订正文，请办理当前版本；原正文与签署证据仅保留历史调阅。',frappe.TimestampMismatchError)
        from rehab.document_v10_sources import read_source,effective_source
        ref=effective_source(doc);source=read_source(ref['doctype'],ref['name'],episode=doc.patient_episode or '',ready=True)
        if source['digest']!=body['source_digest']:frappe.throw('原始正文已变化，请回到源业务重新核对并生成新版本。',frappe.TimestampMismatchError)
    elif doc.kind=='Consent' and doc.status not in ('Draft','Returned'):
        from rehab.consent_api import template
        from rehab.document_v10_sources import read_source
        tpl=template(body.get('template',''))
        if tpl.status!='Published' or tpl.company!=doc.company or tpl.purpose!='ClinicalConsent' or str(tpl.version)!=str(body.get('template_version')) or tpl.content_digest!=body.get('template_digest') or digest(body.get('template_snapshot',{}))!=tpl.content_digest:
            frappe.throw('本版本告知模板已撤回或版本改变，请重新核对有效模板；原签署历史保留。',frappe.TimestampMismatchError)
        ref=body.get('activity_source') or {}
        if ref.get('doctype') not in ('Rehab Order','Rehab Treatment Task') or not ref.get('name'):frappe.throw('本版本缺少明确的诊疗活动来源。')
        source=read_source(ref['doctype'],ref['name'],doc.patient,doc.encounter_key,doc.patient_episode or '')
        if ref.get('digest')!=source['digest']:frappe.throw('具体诊疗活动已变化，请重新告知并生成独立版本。',frappe.TimestampMismatchError)
    return body

def evidence_state(evidence,verifications):
    checks=[r for r in verifications if S.value(r).get('evidence')==evidence.name and S.value(r).get('document_digest')==S.value(evidence).get('document_digest')]
    return S.value(checks[-1]).get('verification_status','Unknown') if checks else 'Verified'

def progress(doc,include_evidence=True):
    body=S.value(doc);entries=related(doc,{'SignatureEvidence','SignatureVerification','PatientCapture','SignatureRequest','ArchiveRequest','ArchiveTicket'})
    signatures=[r for r in entries if r.kind=='SignatureEvidence' and r.status=='Verified']
    verifications=[r for r in entries if r.kind=='SignatureVerification']
    captures=[r for r in entries if r.kind=='PatientCapture' and r.status=='Captured']
    chain=[]
    for signer in body.get('signers',[]):
        evidence=next((r for r in signatures if S.value(r).get('signer')==signer['user'] and S.value(r).get('document_digest')==doc.content_digest),None)
        chain.append(dict(user=signer['user'],role=signer['role'],name=frappe.db.get_value('User',signer['user'],'full_name') or '姓名未登记',
            status=evidence_state(evidence,verifications) if evidence else 'Pending',evidence=evidence.name if evidence else None,evidence_type='CA' if evidence else None,at=str(evidence.creation) if evidence else None))
    if body.get('patient_required'):
        capture=next((r for r in captures if S.value(r)['document_digest']==doc.content_digest),None)
        chain.append(dict(user=None,role='Patient',name='患者或已核验临床代理人',status='Captured' if capture else 'Pending',evidence=capture.name if capture else None,
            evidence_type='非CA手写确认' if capture else None,at=str(capture.creation) if capture else None))
    complete=bool(chain) and all(r['status'] in ('Verified','Captured') for r in chain)
    archives=[r for r in entries if r.kind=='ArchiveRequest'];archive=archives[-1] if archives else None
    signature_status='Complete' if complete else 'Failed' if any(r['status']=='Failed' for r in chain) else 'Unknown' if any(r['status']=='Unknown' for r in chain) else 'Pending Signature' if doc.status=='Pending Signature' else doc.status
    result=dict(signature_status=signature_status,archive_status=archive.status if archive else 'Not Archived',chain=chain,
        permissions=dict(edit=doc.kind in ('Communication','Consent') and doc.author==frappe.session.user and doc.status in ('Draft','Returned'),submit=doc.author==frappe.session.user and doc.status in ('Draft','Returned'),
            sign=doc.status=='Pending Signature' and any(r['user']==frappe.session.user and r['status']=='Pending' for r in chain),
            patient_capture=doc.status=='Pending Signature' and bool(body.get('patient_required')) and not captures and S.can_write(),
            proxy_capture=doc.status=='Pending Signature' and bool(body.get('patient_required')) and not captures and S.doctor(),
            revise=complete and S.can_write(),archive=complete and archive_actor(),print=export_allowed(doc,'print'),export=export_allowed(doc)),
        provider=dict(ca='Ready' if provider('signature') else 'Not Configured',archive='Ready' if provider('archive') else 'Not Configured'))
    if include_evidence:result.update(requests=[S.public(r) for r in entries if r.kind in ('SignatureRequest','ArchiveRequest','ArchiveTicket')],captures=[S.public(r) for r in captures],evidence=[S.public(r) for r in signatures],verifications=[S.public(r) for r in verifications])
    return result

def archive_actor():return S.manager() or 'Rehab Medical Records' in S.roles()
def native_output_rights(doctype,name,mode,seen=None):
    """Use original output gates behind private wrappers; read access is not export."""
    from rehab.case_note_api import output_permission
    seen=set(seen or ());identity=(doctype,name)
    if identity in seen or len(seen)>50:S.deny('输出来源存在循环或超过可核验范围。')
    seen.add(identity)
    if doctype=='Rehab Clinical Workspace':
        native=S.V8.read(name);body=json.loads(native.content_json)
        output_permission('Patient',native.patient,mode)
        visit='Inpatient Record' if native.encounter_key.startswith('ip:') else 'Patient Encounter'
        output_permission(visit,native.encounter_key[3:],mode)
        if native.kind=='ReportChange':return native_output_rights(native.source_doctype,native.source_name,mode,seen)
        if native.kind not in ('Summary','Plan','Goal','MDT') or not frappe.has_permission('Rehab Clinical Record',mode):S.deny('当前岗位缺少临床文书独立输出权限。')
        refs=list(body.get('evidence',[]))+list(body.get('case_pack',[]))+list(body.get('source_refs',[]))
        if body.get('baseline'):refs.append(dict(doctype='Rehab Assessment Task',name=body['baseline']))
        if native.source_doctype:refs.append(dict(doctype=native.source_doctype,name=native.source_name))
        for ref in refs:native_output_rights(ref['doctype'],ref['name'],mode,seen)
        return True
    if doctype=='Rehab Consent Case':
        from rehab.consent_api import staff_case
        native,_,_,_=staff_case(name)
        output_permission('Patient',native.patient,mode)
        return native_output_rights(native.source_doctype,native.source_name,mode,seen)
    if doctype=='Rehab Treatment Execution':
        from rehab.document_v10_sources import read_source
        source=read_source(doctype,name);task=frappe.db.get_value(doctype,name,'treatment_task')
        if mode=='export':
            from rehab.treatment_v9_records import export_rights
            export_rights([dict(task=task,patient=source['patient'],encounter=source['encounter_key'])]);return True
        return native_output_rights('Rehab Treatment Task',task,mode,seen)
    if doctype=='Rehab Assessment Task':
        from rehab.clinical_v8_reports import output_rights
        native=frappe.get_doc(doctype,name);return output_rights(doctype,name,native.patient,mode)
    output_permission(doctype,name,mode);return True

def export_allowed(doc,mode='export'):
    if mode not in ('print','export'):return False
    messages=list(getattr(frappe.local,'message_log',[]) or [])
    try:
        if not frappe.has_permission('Patient',mode,doc=doc.patient):return False
        if doc.kind=='DocumentIndex':
            from rehab.document_v10_sources import effective_source
            ref=effective_source(doc);return bool(native_output_rights(ref['doctype'],ref['name'],mode))
        allowed=S.manager() or doc.author==frappe.session.user and bool(frappe.has_permission('Rehab Clinical Record',mode))
        if allowed and doc.kind=='Consent' and S.value(doc).get('activity_source'):
            ref=S.value(doc)['activity_source'];return bool(native_output_rights(ref['doctype'],ref['name'],mode))
        return allowed
    except (frappe.PermissionError,frappe.ValidationError,frappe.DoesNotExistError):return False
    finally:frappe.local.message_log=messages

def queue(filters,page):
    from rehab.document_v10_documents import queue as original
    result=original(filters,1,None);rows=[]
    for row in result['rows']:
        if row['kind']=='Source':continue
        if row.get('unavailable'):
            if filters.get('view','all') in ('all','failed'):rows.append(row)
            continue
        state=row;view=filters.get('view','all')
        if view=='mine' and not state['permissions']['sign']:continue
        if view=='patient' and not any(p['role']=='Patient' and p['status']=='Pending' for p in state['chain']):continue
        if view=='archive' and (state['signature_status']!='Complete' or state['archive_status']=='Archived'):continue
        if view=='failed' and state['archive_status'] not in ('Failed','Unknown'):continue
        if view=='archived' and state['archive_status']!='Archived':continue
        rows.append(row)
    return dict(rows=rows[(page-1)*20:page*20],total=len(rows),page=page,has_more=len(rows)>page*20)
def detail(name,episode=''):
    from rehab.document_v10_documents import detail as original
    return original(name,episode)
def preview(action,data):
    doc=S.read(data['name']);current(doc);state=detail(doc.name)
    if action in ('check','signature','archive','export','evidence','revision'):return state
    frappe.throw('签署核对类型无效。')

def child(doc,kind,title,body,status='Draft'):
    return S.create(kind,title,body,doc.company,doc.patient,doc.encounter_key,doc.patient_episode or '',S.RECORD,doc.name,status=status)
def update_request(req,body,status,action):
    req.content_json=canonical(body);req.content_digest=digest(body);req.status=status;S.save(req,action)

def external_key(doc,kind,request):
    return digest([kind,frappe.session.user,request,doc.name,doc.content_digest])

def provider_key(req):return S.value(req).get('external_request_key') or req.name

def service_call(service,method,payload):
    if not service:return dict(status='Not Configured',message='医院服务尚未接通，未向外部发送请求。')
    try:
        value=getattr(service,method)(payload)
        if not isinstance(value,dict) or value.get('status') not in ('Pending','Unknown','Failed','Succeeded'):raise ValueError('Invalid response')
        allowed={'status','message','document_digest','signer','provider_request','certificate_subject','certificate_serial','verification_time','signature_digest','verified','archive_id','received_at','package_digest'}
        return {key:value[key] for key in allowed if key in value}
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
    # Historical evidence and immutable successful receipts remain inspectable
    # after a source/template change. New clinical effects still require current().
    body=S.value(doc) if action in ('sign_query','sign_verify','archive_query','archive_ticket','document_revise') else current(doc)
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
        prior=previous[-1] if previous else None
        if prior and prior.status in ('Failed','Not Configured'):req=prior
        else:req=child(doc,'SignatureRequest','本人CA签署请求',dict(signer=frappe.session.user,document_digest=doc.content_digest,client_request=request,external_request_key=external_key(doc,'signature',request)),'Requested')
        response=service_call(provider('signature'),'sign',dict(request=provider_key(req),signer=frappe.session.user,document=detail(doc.name),document_digest=doc.content_digest))
        result=sign_response(doc,req,response)
    elif action=='sign_query':
        req=S.read(data['request_name'],True,'SignatureRequest')
        if req.source_name!=doc.name or S.value(req)['signer']!=frappe.session.user:S.deny()
        if req.status=='Succeeded':result=dict(name=doc.name,request_name=req.name,status=req.status)
        else:result=sign_response(doc,req,service_call(provider('signature'),'query',dict(request=provider_key(req),signer=frappe.session.user,document_digest=doc.content_digest)))
    elif action=='sign_verify':
        evidence=S.read(data['evidence'],kind='SignatureEvidence')
        if evidence.source_name!=doc.name:S.deny()
        response=service_call(provider('signature'),'verify',dict(evidence=S.value(evidence),document_digest=doc.content_digest))
        expected=S.value(evidence);original=expected.get('provider_response',{})
        bound=response.get('document_digest')==doc.content_digest and response.get('signer')==expected.get('signer') and all(response.get(k)==original.get(k) and response.get(k) for k in ('certificate_serial','signature_digest','provider_request'))
        verified=response.get('status')=='Succeeded' and response.get('verified') is True and bound
        verification_status='Verified' if verified else 'Failed' if bound and (response.get('verified') is False or response.get('status')=='Failed') else 'Unknown'
        audit=child(doc,'SignatureVerification','签名验证追加记录',dict(evidence=evidence.name,document_digest=doc.content_digest,verification_status=verification_status,response=response),'Completed')
        S.log(evidence,'Verification Appended',canonical(dict(verification=audit.name,verified=verified,status=verification_status)))
        result=dict(name=doc.name,evidence=evidence.name,verification=audit.name,verified=verified,status=verification_status,message='本次验证已追加保存，原签名证据保留；归档以最新可核验结果为准。')
    elif action=='document_revise':
        if not progress(doc)['permissions']['revise']:S.deny('本版本签署尚不完整或无修订权限。')
        reason=S.rule(S.text,data.get('reason',''),'修订原因')
        pending=frappe.get_all(S.RECORD,filters={'previous_record':doc.name,'status':['in',['Draft','Returned','Pending Signature']]},pluck='name',limit_page_length=2)
        if doc.kind=='DocumentIndex':pending=frappe.get_all(S.RECORD,filters={'kind':'DocumentRevision','source_doctype':S.RECORD,'source_name':doc.name,'status':'Draft'},pluck='name',limit_page_length=2)
        if pending:
            draft=S.read(pending[0]);result=dict(name=draft.name,status=draft.status,reused=True,source_url=detail(doc.name if doc.kind=='DocumentIndex' else draft.name)['source']['url'])
        elif doc.kind=='DocumentIndex':
            from rehab.document_v10_sources import effective_source
            ref=effective_source(doc)
            change=child(doc,'DocumentRevision','已签文书修订申请',dict(reason=reason,original_digest=doc.content_digest,source_refs=[ref]))
            result=dict(name=change.name,status='Draft',source_url=detail(doc.name)['source']['url'],message='修订申请已保存，请到唯一来源表单办理临床更正；源修订完成后生成独立新正文与签署链。')
        else:
            from rehab.document_v10_documents import SOURCE_FIELDS
            content={k:v for k,v in body.items() if k in SOURCE_FIELDS};content['late_reason']=reason
            if isinstance(content.get('activity_source'),dict):content['activity_source']={k:v for k,v in content['activity_source'].items() if k in ('doctype','name')}
            if doc.kind=='Consent':content['read_confirmed']=False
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
        else:req=child(doc,'ArchiveRequest','医院病历归档请求',dict(document_digest=doc.content_digest,package_digest=package_digest,package=package,external_request_key=external_key(doc,'archive',request)),'Requested')
        result=archive_response(doc,req,service_call(provider('archive'),'send',dict(request=provider_key(req),document=doc.name,document_digest=doc.content_digest,package_digest=package_digest,package=package)))
    elif action in ('archive_query','archive_repair','archive_ticket'):
        if not archive_actor():S.deny('需要本次归档岗位。')
        req=S.read(data['request_name'],True,'ArchiveRequest')
        if req.source_name!=doc.name:S.deny()
        if action=='archive_query':
            result=dict(name=doc.name,request_name=req.name,status=req.status) if req.status=='Archived' else archive_response(doc,req,service_call(provider('archive'),'query',dict(request=provider_key(req),document_digest=doc.content_digest,package_digest=S.value(req)['package_digest'])))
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

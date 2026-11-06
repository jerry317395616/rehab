"""Read the unique clinical source; document lists never own editable copies."""
import json
from urllib.parse import quote
import frappe
from rehab import document_v10_store as S
from rehab.assessment_rules import digest

TYPES={'Rehab Assessment Task','Rehab Treatment Task','Rehab Treatment Execution','Rehab Clinical Record','Rehab Order','Rehab Clinical Workspace','Rehab Consent Case',S.RECORD}
def section(title,text='',rows=None):return dict(title=title,text=str(text or ''),**({'rows':S.plain(rows)} if rows else {}))
def read_source(doctype,name,patient='',encounter='',episode='',ready=False):
    if doctype not in TYPES:S.deny('不支持的原始文书来源。')
    S.access();name=S.V.ident(name);sections=[];signers=[];patient_required=False;ep='';author='';available=False;kind=''
    if doctype=='Rehab Assessment Task':
        from rehab.assessment_api import _read_task,_public_task
        from rehab.clinical_v8_assessment import encounter as encounter_of,wrapper
        doc=_read_task(name);original=_public_task(doc);key=encounter_of(doc);author=doc.assigned_to
        available=doc.docstatus==1 and doc.status=='Completed';kind='Assessment';title=(doc.template_name_snapshot or '康复评估')+'报告'
        rows=[{k:row.get(k) for k in ('parameter','description','answered','score','minimum_score','maximum_score')} for row in original.get('responses',[])]
        sections=[section('评估内容',rows=rows),section('专业结论',doc.conclusion),section('后续建议',doc.recommendations)]
        w=wrapper(doc)
        if w:ep=w.patient_episode or '';signers=[dict(user=u,role='Clinician') for u in S.V8.value(w).get('signers',[])] if hasattr(S.V8,'value') else []
        url='/03/01?record='+quote(name);patient_required=True
    elif doctype in ('Rehab Treatment Task','Rehab Treatment Execution','Rehab Clinical Record','Rehab Order'):
        from rehab import treatment_v9_store as T
        doc,order,key=T.source(doctype,name);kind='Execution' if doctype!='Rehab Order' else 'Order'
        title='治疗执行记录' if kind=='Execution' else '康复医嘱'
        if doctype=='Rehab Treatment Task':
            from rehab.treatment_v9_records import facts
            _,_,run,actual,records=facts(doc)
            sections=[section('实际治疗',rows=[actual] if actual else []),section('关联临床记录',rows=records)]
            author=run.actor if run else doc.assigned_to;ep=run.episode if run else '';available=bool(actual and actual.get('status') in ('Ended','Submitted','Completed','Interrupted'))
        elif doctype=='Rehab Treatment Execution':
            from rehab.execution_api import public
            sections=[section('实际治疗',rows=[public(doc)])];author=doc.actor;ep=doc.episode or '';available=doc.status in ('Ended','Interrupted')
        elif doctype=='Rehab Clinical Record':
            sections=[section('临床观察',doc.get('observation') or doc.get('notes')),section('实际结果',doc.get('outcome'))];author=doc.recorded_by;available=doc.status=='Submitted'
        else:
            sections=[section('治疗项目',doc.therapy_type),section('临床说明',doc.clinical_notes),section('医嘱处方',doc.prescription_json)];author=doc.get('clinical_reviewer') or doc.owner;available=doc.status in ('Awaiting Signature','Authorized')
        url=('/03/04' if kind=='Order' else '/04/06')+'?record='+quote(doc.treatment_task if doctype=='Rehab Treatment Execution' else name)
    elif doctype=='Rehab Clinical Workspace':
        doc=S.V8.read(name);body=json.loads(doc.content_json)
        if doc.kind not in ('Summary','ReportChange'):S.deny('仅支持原始康复小结或评估修订文书。')
        key=doc.encounter_key;ep=doc.patient_episode or '';author=doc.author;kind='Summary' if doc.kind=='Summary' else 'AssessmentRevision';title=doc.title
        labels={'functional_change':'功能变化','goal_evaluation':'目标完成情况','unfinished':'未完成与后续安排','conclusion':'专业结论','recommendations':'建议','facts':'事实与依据','reason':'修订原因'}
        sections=[section(label,body[k]) for k,label in labels.items() if body.get(k)]
        if body.get('evidence'):sections.append(section('原始依据',rows=body['evidence']))
        signers=[dict(user=u,role='Clinician') for u in body.get('signers',[])];available=doc.status in ('Pending Signature','Effective','Completed')
        url=('/03/03' if doc.kind=='Summary' else '/03/02')+'?record='+quote(name)
    elif doctype=='Rehab Consent Case':
        from rehab.consent_api import staff_case
        doc,body,fresh,_=staff_case(name);original=read_source(doc.source_doctype,doc.source_name)
        key=original['encounter_key'];ep=original.get('patient_episode','');author=doc.issued_by;kind='Consent';title=body.get('title','知情同意文书');patient_required=True
        sections=[section('告知正文',body.get('body') or body.get('content') or body.get('purpose'))]+original['sections'];available=fresh
        signers=[dict(user=row['user'],role=party) for party,row in body.get('participants',{}).items() if party!='Patient']
        url='/desk/rehab-consents?name='+quote(name)
    else:
        doc=S.read(name);body=S.value(doc)
        if doc.kind not in ('Communication','Consent','DocumentIndex','DocumentRevision'):S.deny('请选择临床文书正文。')
        key=doc.encounter_key;ep=doc.patient_episode or '';author=doc.author;kind=body.get('type') or doc.kind;title=doc.title
        if doc.kind=='DocumentIndex':sections=body['sections'];available=doc.status=='Pending Signature'
        else:
            labels={'occurred_at':'实际发生时间','participants':'参与人','activity':'具体诊疗活动','notice':'告知内容','risks':'风险与替代方案','response':'患者意见与理解','body':'沟通内容','late_reason':'补记原因'}
            sections=[section(label,body[k]) for k,label in labels.items() if body.get(k)];available=doc.status=='Pending Signature'
        signers=body.get('signers',[]);patient_required=bool(body.get('patient_required',doc.kind=='Consent'));url='/07/01?record='+quote(name)
    visit=S.context(doc.patient,key,ep)
    if patient and patient!=doc.patient or encounter and encounter!=key or episode and ep and episode!=ep:S.deny('原始来源不属于所选患者、就诊或疗程。')
    if episode and not ep:
        S.context(doc.patient,key,episode)
        from rehab.patient_episode_api import selected_sources
        scope=selected_sources(episode,doc.patient,key)['sources']
        if not any(name in values for values in scope.values() if isinstance(values,(list,tuple,set))):S.deny('原始来源尚未明确关联本疗程。')
        ep=episode
    if ready and not available:frappe.throw('原业务尚未达到可冻结待签状态，请先完成源表单。')
    if not signers and author:signers=[dict(user=author,role='Clinician')]
    result=dict(doctype=doctype,name=name,patient=doc.patient,patient_name=S.V.P.patient_doc(doc.patient).patient_name,company=visit.company,
        encounter_key=key,patient_episode=ep,title=title,type=kind,status=doc.status,modified=str(doc.modified),author=author,
        author_name=frappe.db.get_value('User',author,'full_name') or '姓名未登记',sections=S.plain(sections),ready=available,required_signers=signers,patient_required=patient_required)
    result['digest']=digest([doctype,name,doc.patient,key,ep,sections])
    result['source_url']=url+'&p='+quote(doc.patient)+'&enc='+quote(key)+('&ep='+quote(ep) if ep else '')
    return result

def source_options(patient,encounter,episode=''):
    S.context(patient,encounter,episode);result=[]
    for dt in TYPES-{'Rehab Treatment Execution'}:
        criteria={'patient':patient}
        if dt=='Rehab Clinical Workspace':criteria['kind']=['in',['Summary','ReportChange']]
        if dt==S.RECORD:criteria['kind']=['in',['Communication','Consent']]
        names=frappe.get_all(dt,filters=criteria,pluck='name',order_by='modified desc',limit_page_length=501)
        if len(names)>500:frappe.throw('本患者来源过多，请缩小就诊或按业务编号定位。')
        for name in names:
            row=S.V.quietly(lambda:read_source(dt,name,patient,encounter,episode))
            if row:result.append(dict(row,value=dt+'|'+name,label=row['title']+' · '+name))
    return result

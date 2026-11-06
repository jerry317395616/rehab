"""Read the unique clinical source; document lists never own editable copies."""
import json
from urllib.parse import quote
import frappe
from rehab import document_v10_store as S
from rehab.assessment_rules import digest

TYPES={'Rehab Assessment Task','Rehab Treatment Task','Rehab Treatment Execution','Rehab Clinical Record','Rehab Order','Rehab Clinical Workspace','Rehab Consent Case','Rehab Care Course','Rehab Specialty Record',S.RECORD}

class SourceUnavailableError(frappe.PermissionError):
    """A source has no explicit visit, or no longer exists; never guess its scope."""

def effective_source(doc):
    ref=S.value(doc).get('effective_source') or {}
    return dict(doctype=ref.get('doctype') or doc.source_doctype,name=ref.get('name') or doc.source_name)
def section(title,text='',rows=None):return dict(title=title,text=str(text or ''),**({'rows':S.plain(rows)} if rows else {}))

def episode_sources(episode,patient,key):
    S.context(patient,key,episode)
    from rehab.patient_episode_api import selected_sources
    cache=S.read_cache();scope_key=(episode,patient,key)
    scope=cache['episodes'].get(scope_key) if cache is not None else None
    if scope is None:
        scope=selected_sources(episode,patient,key)['sources']
        if cache is not None:cache['episodes'][scope_key]=scope
    return scope

def linked_to_episode(doctype,name,patient,key,company,scope,seen=None):
    seen=set(seen or ());identity=(doctype,name)
    if identity in seen or len(seen)>20:S.deny('原始来源关联存在循环。')
    seen.add(identity)
    section_name={'Rehab Order':'orders','Rehab Assessment Task':'assessments'}.get(doctype)
    if section_name:return name in scope.get(section_name,[])
    if doctype in ('Rehab Treatment Task','Rehab Treatment Execution','Rehab Clinical Record','Rehab Care Course'):
        order=frappe.db.get_value(doctype,name,'rehab_order')
        if not order or order not in scope.get('orders',[]):return False
        original=read_source('Rehab Order',order,patient,key)
        if original['company']!=company:S.deny('原始医嘱与本次文书机构不一致。')
        return True
    if doctype in ('Rehab Consent Case','Rehab Clinical Workspace'):
        original=frappe.get_doc(doctype,name)
        if doctype=='Rehab Clinical Workspace' and original.kind!='ReportChange':return False
        return linked_to_episode(original.source_doctype,original.source_name,patient,key,company,scope,seen)
    return False

def read_source(doctype,name,patient='',encounter='',episode='',ready=False):
    cache=S.read_cache();key=(doctype,name,patient,encounter,episode,ready)
    if cache is not None and key in cache['sources']:return cache['sources'][key]
    result=_read_source(doctype,name,patient,encounter,episode,ready)
    if cache is not None:cache['sources'][key]=result
    return result

def _read_source(doctype,name,patient='',encounter='',episode='',ready=False):
    if doctype not in TYPES:S.deny('不支持的原始文书来源。')
    S.access();name=S.V.ident(name);sections=[];signers=[];patient_required=False;ep='';author='';available=False;kind=''
    if not frappe.db.exists(doctype,name):frappe.throw('原始来源已不可用，不能调阅或生成正文。',SourceUnavailableError)
    if doctype=='Rehab Care Course':
        from rehab.document_v10_quality import course_source
        order=frappe.db.get_value(doctype,name,'rehab_order')
        order_visit=frappe.db.get_value('Rehab Order',order,['inpatient_record','patient_encounter']) if order else None
        if not order_visit or not any(order_visit):frappe.throw('原始疗程未明确关联就诊，不能推定归属或调阅正文。',SourceUnavailableError)
        result=course_source(name,patient,encounter)
        if episode and result.get('patient_episode')!=episode:
            visit=S.context(result['patient'],result['encounter_key'],episode)
            if visit.company!=result['company'] or result.get('patient_episode') or not linked_to_episode(doctype,name,result['patient'],result['encounter_key'],result['company'],episode_sources(episode,result['patient'],result['encounter_key'])):S.deny('原始疗程未通过明确医嘱关联所选患者疗程。')
            result=dict(result,patient_episode=episode,digest=digest([result['digest'],episode]))
        if ready and not result.get('ready'):frappe.throw('原业务尚未达到可冻结待签状态，请先完成源表单。')
        return result
    if doctype=='Rehab Assessment Task':
        from rehab.assessment_api import _read_task,_public_task
        from rehab.clinical_v8_assessment import encounter as encounter_of,wrapper
        doc=_read_task(name);original=_public_task(doc);key=encounter_of(doc);author=doc.assigned_to
        if not key:frappe.throw('原始来源未明确关联就诊，不能推定归属或调阅正文。',SourceUnavailableError)
        available=doc.docstatus==1 and doc.status=='Completed';kind='Assessment';title=(doc.template_name_snapshot or '康复评估')+'报告'
        rows=[{k:row.get(k) for k in ('parameter','description','answered','score','minimum_score','maximum_score')} for row in original.get('responses',[])]
        sections=[section('评估内容',rows=rows),section('专业结论',doc.conclusion),section('后续建议',doc.recommendations)]
        w=wrapper(doc)
        if w:ep=w.patient_episode or '';signers=[dict(user=u,role='Clinician') for u in json.loads(w.content_json).get('signers',[])]
        url='/03/01?record='+quote(name);patient_required=True
    elif doctype in ('Rehab Treatment Task','Rehab Treatment Execution','Rehab Clinical Record','Rehab Order'):
        from rehab import treatment_v9_store as T
        order_name=name if doctype=='Rehab Order' else frappe.db.get_value(doctype,name,'rehab_order')
        if doctype=='Rehab Treatment Execution':
            task_name=frappe.db.get_value(doctype,name,'treatment_task');order_name=frappe.db.get_value('Rehab Treatment Task',task_name,'rehab_order') if task_name else None
        order_visit=frappe.db.get_value('Rehab Order',order_name,['inpatient_record','patient_encounter']) if order_name else None
        if not order_visit or not any(order_visit):frappe.throw('原始来源未明确关联就诊，不能推定归属或调阅正文。',SourceUnavailableError)
        doc,order,key=T.source(doctype,name);kind='Execution' if doctype!='Rehab Order' else 'Order'
        title='治疗执行记录' if kind=='Execution' else '康复医嘱'
        if doctype=='Rehab Treatment Task':
            from rehab.treatment_v9_records import facts
            _,_,run,actual,records=facts(doc)
            sections=[section('实际治疗',rows=[actual] if actual else []),section('关联临床记录',rows=records)]
            from rehab.specialty_v14_store import task_evidence
            specialty_records=task_evidence(doc.name)
            if specialty_records:sections.append(section('专科实际记录',rows=specialty_records))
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
        if not frappe.db.get_value(doctype,name,'encounter_key'):frappe.throw('原始来源未明确关联就诊，不能推定归属或调阅正文。',SourceUnavailableError)
        doc=S.V8.read(name);body=json.loads(doc.content_json)
        if doc.kind not in ('Summary','ReportChange'):S.deny('仅支持原始康复小结或评估修订文书。')
        key=doc.encounter_key;ep=doc.patient_episode or '';author=doc.author;kind='Summary' if doc.kind=='Summary' else 'AssessmentRevision';title=doc.title
        labels={'functional_change':'功能变化','goal_evaluation':'目标完成情况','unfinished':'未完成与后续安排','conclusion':'专业结论','recommendations':'建议','facts':'事实与依据','reason':'修订原因'}
        sections=[section(label,body[k]) for k,label in labels.items() if body.get(k)]
        if body.get('evidence'):sections.append(section('原始依据',rows=body['evidence']))
        signers=[dict(user=u,role='Clinician') for u in body.get('signers',[])];available=doc.status in ('Pending Signature','Effective','Completed')
        if doc.kind=='ReportChange':
            # The independent review is the source of the correction. A request
            # alone, or a void decision, must never become a replacement report.
            original=read_source(doc.source_doctype,doc.source_name)
            available=available and body.get('change_type')=='Revision' and bool(doc.reviewed_at) and bool(doc.reviewer) and doc.reviewer!=doc.author
            revised=[]
            for item in original['sections']:
                if item['title']=='专业结论' and body.get('conclusion'):revised.append(section('专业结论',body['conclusion']))
                elif item['title']=='后续建议' and body.get('recommendations'):revised.append(section('后续建议',body['recommendations']))
                elif item['title']=='评估内容' and body.get('answers'):
                    rows=[dict(parameter=k,score=v) for k,v in body['answers'].items()] if isinstance(body['answers'],dict) else body['answers']
                    revised.append(section('修订后评估内容',rows=rows))
                else:revised.append(item)
            sections=revised+[section(label,body[k]) for k,label in (('reason','修订原因'),('facts','事实与依据'),('occurred_at','事实发生时间')) if body.get(k)]
            signers=[dict(user=u,role='Clinician') for u in dict.fromkeys([doc.author,doc.reviewer]) if u]
            patient_required=original['patient_required'];ep=ep or original['patient_episode']
        url=('/03/03' if doc.kind=='Summary' else '/03/02')+'?record='+quote(name)
    elif doctype=='Rehab Specialty Record':
        from rehab import specialty_v14_store as specialty
        doc=specialty.read(name,'ClinicalReport');body=specialty.value(doc)
        if not doc.patient or doc.project_key:S.deny('科研报告不进入临床签署链。')
        key=doc.encounter_key;ep=doc.episode or '';author=doc.owner_actor;title=doc.title
        kind={'CGA':'Assessment','TonguePressure':'Assessment','TCMSummary':'Summary'}.get(body.get('report_type'),'Execution')
        available=doc.status=='Ready'
        sections=[section('专业结论',body.get('conclusion')),section('患者反应',body.get('reaction')),
                  section('干预建议',body.get('recommendations'))]
        if body.get('partial'):sections.insert(0,section('部分结果','未完成维度和原因见下方明细。'))
        for field,label in (('dimensions','维度及实际来源'),('statistics','原始采集统计'),('inputs','原始片段摘要'),('rounds','实际训练轮次'),('nodes','原疗程节点评估')):
            if body.get(field):sections.append(section(label,rows=body[field]))
        review=body.get('professional_review',{})
        if review:
            sections.append(section('专业复核',review.get('note')))
            signers=[dict(user=user,role='Clinician') for user in dict.fromkeys([author,review['actor']])]
        state={'01':'10','02':'09','03':'08','04':'06','05':'10'}[doc.menu_code]
        url=f'/05/{doc.menu_code}?view={state}&record='+quote(name)
        if doc.source_name:url+='&task='+quote(doc.source_name)+'&dt='+quote(doc.source_doctype)
    elif doctype=='Rehab Consent Case':
        from rehab.consent_api import staff_case
        doc,body,fresh,_=staff_case(name);original=read_source(doc.source_doctype,doc.source_name)
        key=original['encounter_key'];ep=original.get('patient_episode','');author=doc.issued_by;kind='Consent';title=body.get('title','知情同意文书');patient_required=True
        sections=[section('告知正文',body.get('body') or body.get('content') or body.get('purpose'))]+original['sections']
        available=fresh and doc.status in ('Open','Collected') and frappe.db.get_value('Rehab Consent Template',doc.template,'status')=='Published'
        signers=[dict(user=row['user'],role=party) for party,row in body.get('participants',{}).items() if party!='Patient']
        url='/desk/rehab-consents?name='+quote(name)
    else:
        doc=S.read(name);body=S.value(doc)
        if doc.kind not in ('Communication','Consent','DocumentIndex','DocumentRevision'):S.deny('请选择临床文书正文。')
        key=doc.encounter_key;ep=doc.patient_episode or '';author=doc.author;kind=body.get('type') or doc.kind;title=doc.title
        if doc.kind=='DocumentIndex':sections=body['sections'];available=doc.status=='Pending Signature'
        else:
            labels={'occurred_at':'实际发生时间','communication_target':'沟通对象','participants':'参与人','activity':'具体诊疗活动','notice':'告知内容','risks':'风险与替代方案','response':'患者意见与理解','body':'沟通内容','late_reason':'补记原因'}
            sections=[section(label,body[k]) for k,label in labels.items() if body.get(k)];available=doc.status=='Pending Signature'
            if doc.kind=='Consent' and body.get('template_snapshot'):
                sections.insert(0,section('医院审核的告知正文',body['template_snapshot'].get('body')))
                sections.insert(0,section('告知模板与版本',str(body.get('template',''))+' · V'+str(body.get('template_version',''))))
        signers=body.get('signers',[]);patient_required=bool(body.get('patient_required',doc.kind=='Consent'));url='/07/01?record='+quote(name)
    if not key:frappe.throw('原始来源未明确关联就诊，不能推定归属或调阅正文。',SourceUnavailableError)
    visit=S.context(doc.patient,key,ep)
    if doc.get('company') and doc.company!=visit.company:S.deny('原始来源与本次就诊机构不一致。')
    if patient and patient!=doc.patient or encounter and encounter!=key or episode and ep and episode!=ep:S.deny('原始来源不属于所选患者、就诊或疗程。')
    if episode and not ep:
        scope=episode_sources(episode,doc.patient,key)
        if not linked_to_episode(doctype,name,doc.patient,key,visit.company,scope):S.deny('原始来源尚未通过明确医嘱或评估关联本疗程。')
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
    with S.queue_cache():return _source_options(patient,encounter,episode)

def _source_options(patient,encounter,episode=''):
    S.context(patient,encounter,episode);result=[]
    visit_field='inpatient_record' if encounter.startswith('ip:') else 'patient_encounter' if encounter.startswith('pe:') else None
    order_names=frappe.get_all('Rehab Order',filters=dict(patient=patient,**({visit_field:encounter[3:]} if visit_field else {})),pluck='name',limit_page_length=501)
    if len(order_names)>500:frappe.throw('本次就诊医嘱来源过多，请按原始业务编号定位。')
    for dt in TYPES-{'Rehab Treatment Execution'}:
        criteria={'patient':patient}
        if dt=='Rehab Specialty Record':
            if not frappe.db.table_exists(dt):continue
            criteria.update(kind='ClinicalReport',encounter_key=encounter)
        if dt=='Rehab Clinical Workspace':criteria['kind']=['in',['Summary','ReportChange']]
        if dt==S.RECORD:criteria['kind']=['in',['Communication','Consent']]
        if dt in ('Rehab Assessment Task','Rehab Order') and visit_field:criteria[visit_field]=encounter[3:]
        elif dt in ('Rehab Clinical Workspace',S.RECORD):criteria['encounter_key']=encounter
        elif dt in ('Rehab Treatment Task','Rehab Clinical Record','Rehab Care Course'):criteria['rehab_order']=['in',order_names or ['__none__']]
        names=frappe.get_all(dt,filters=criteria,pluck='name',order_by='modified desc',limit_page_length=501)
        if len(names)>500:frappe.throw('本患者来源过多，请缩小就诊或按业务编号定位。')
        for name in names:
            row=S.V.quietly(lambda:read_source(dt,name,patient,encounter,episode))
            if row:result.append(dict(row,value=dt+'|'+name,label=row['title']+' · '+name))
    return result

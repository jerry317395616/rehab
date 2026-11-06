"""Single-source document discovery, communication and consent source forms."""
import json
from urllib.parse import quote
import frappe
from frappe.utils import get_datetime,now_datetime,getdate,nowdate
from rehab import document_v10_store as S
from rehab.document_v10_sources import read_source,source_options,effective_source,SourceUnavailableError
from rehab.assessment_rules import digest
from rehab.patient_portal_rules import canonical
from rehab.protocol_api import version
from rehab.document_v10_document_rules import document_category,document_type_matches

ACTIONS={'document_save','document_submit','document_freeze','document_access_request'}
DOCUMENT_KINDS={'Communication','Consent','DocumentIndex','DocumentRevision'}
SOURCE_FIELDS={'type','occurred_at','participants','activity','notice','risks','response','body','late_reason','template','template_version','read_confirmed','activity_source'}

def display_state(row):
    row['workflow_status']=row['status']
    if row.get('signature_status')=='Complete':row['status']='Archived' if row.get('archive_status')=='Archived' else 'Signed'
    return row

def unavailable_index(name):
    """Show only an authorized index's identity, never its inaccessible snapshot."""
    doc=frappe.get_doc(S.RECORD,name)
    if doc.kind!='DocumentIndex':S.deny()
    S.context(doc.patient,doc.encounter_key,doc.patient_episode)
    if digest(S.value(doc))!=doc.content_digest:frappe.throw('存储正文摘要校验失败。')
    row=S.public(doc,detail=False);row['type']=S.value(doc).get('type')
    row.update(content={},sections=[],source={},chain=[],versions=[],events=[],fresh=False,unavailable=True,status='Unavailable',
        signature_status='Unavailable',archive_status='Unavailable',message='原始来源不可用，正文、签署与输出已停用；请联系原业务核对就诊关联。',
        permissions={k:False for k in ('edit','submit','sign','patient_capture','proxy_capture','revise','archive','export')},provider=dict(ca='Not Configured',archive='Not Configured'))
    return row
def quiet(fn):
    messages=list(getattr(frappe.local,'message_log',[]) or [])
    try:return fn()
    except (frappe.PermissionError,frappe.DoesNotExistError):return None
    finally:frappe.local.message_log=messages

def source_row(source):
    return dict(name=source['doctype']+'|'+source['name'],kind='Source',title=source['title'],patient=source['patient'],patient_name=source['patient_name'],company=source['company'],
        encounter_key=source['encounter_key'],patient_episode=source['patient_episode'],revision=1,status=source['status'],type=source['type'],
        source_doctype=source['doctype'],source_name=source['name'],source_url=source['source_url'],signature_status='Not Prepared',archive_status='Not Archived',
        modified=source['modified'],content_digest=source['digest'],author=source['author'],author_name=source['author_name'],ready=source['ready'])

def queue(filters,page,page_size=20):
    with S.queue_cache():return _queue(filters,page,page_size)

def _queue(filters,page,page_size=20):
    rows=S.records(list(DOCUMENT_KINDS),{k:v for k,v in filters.items() if k!='status'},1,limit=2000)['rows']
    criteria={'kind':'DocumentIndex'}
    for key in ('patient','company','patient_episode'):
        if filters.get(key):criteria[key]=filters[key]
    if filters.get('encounter') and filters['encounter']!='current':criteria['encounter_key']=filters['encounter']
    for name in frappe.get_all(S.RECORD,filters=criteria,pluck='name',limit_page_length=2001):
        try:S.read(name)
        except SourceUnavailableError:
            row=quiet(lambda:unavailable_index(name))
            if row:rows.append(row)
        except frappe.PermissionError:pass
    indexed={(r.get('content',{}).get('effective_source',{}).get('doctype') or r['source_doctype'],r.get('content',{}).get('effective_source',{}).get('name') or r['source_name']) for r in rows if r['kind']=='DocumentIndex'}
    if filters.get('patient') and filters.get('encounter') and filters['encounter']!='current':sources=source_options(filters['patient'],filters['encounter'],filters.get('patient_episode',''))
    else:
        sources=[]
        for dt in ('Rehab Assessment Task','Rehab Treatment Task','Rehab Clinical Workspace','Rehab Consent Case'):
            criteria={}
            for key in ('patient','company'):
                if filters.get(key):criteria[key]=filters[key]
            if dt=='Rehab Clinical Workspace':criteria['kind']=['in',['Summary','ReportChange']]
            if filters.get('starts_on') or filters.get('date'):criteria['modified']=['between',[(filters.get('starts_on') or filters['date'])+' 00:00:00',(filters.get('ends_on') or filters.get('date') or nowdate())+' 23:59:59.999999']]
            names=frappe.get_all(dt,filters=criteria,pluck='name',order_by='modified desc',limit_page_length=501)
            if len(names)>500:frappe.throw('原始文书超过500份，请按患者或日期缩小范围。')
            for name in names:
                item=quiet(lambda:read_source(dt,name))
                if item:sources.append(item)
    rows.extend(source_row(source) for source in sources if document_category(source['type']) and source['doctype']!=S.RECORD and (source['doctype'],source['name']) not in indexed)
    from rehab.document_v10_signing import progress
    for row in rows:
        if row['kind']!='Source' and not row.get('unavailable'):
            row.update(progress(S.read(row['name']),include_evidence=False));row['type']=row.get('content',{}).get('type') or row['kind']
            row['source_url']='/07/01?record='+quote(row['name'])
            display_state(row)
    def matched(row):
        if not document_type_matches(row.get('type') or row.get('content',{}).get('type') or row['kind'],filters.get('type','')):return False
        if filters.get('starts_on') or filters.get('date'):
            day=str(row.get('modified',''))[:10]
            if not (filters.get('starts_on') or filters['date'])<=day<=(filters.get('ends_on') or filters.get('date') or nowdate()):return False
        requested_status='Complete' if filters.get('status')=='Signed' else filters.get('status')
        if requested_status and requested_status not in (row['status'],row.get('signature_status'),row.get('archive_status')):return False
        if filters.get('encounter') and filters['encounter']!='current' and filters['encounter']!=row.get('encounter_key'):return False
        if filters.get('patient_episode') and filters['patient_episode']!=row.get('patient_episode'):return False
        term=str(filters.get('search','')).casefold()
        if term and term not in ' '.join(str(row.get(k) or '') for k in ('name','title','patient','patient_name','source_name')).casefold():return False
        return True
    rows=sorted([row for row in rows if matched(row)],key=lambda r:(str(r['modified']),r['name']),reverse=True)
    return dict(rows=rows if page_size is None else rows[(page-1)*page_size:page*page_size],total=len(rows),page=page,has_more=bool(page_size is not None and len(rows)>page*page_size))

def detail(name,episode=''):
    if '|' in name:
        dt,key=name.split('|',1);source=read_source(dt,key,episode=episode);row=source_row(source)
        return dict(row,content={},sections=source['sections'],display_sections=source.get('display_sections'),source=dict(doctype=dt,name=key,url=source['source_url'],digest=source['digest'],modified=source['modified']),chain=[],versions=[],events=[],fresh=True,
            required_signers=source['required_signers'],patient_required=source['patient_required'],permissions=dict(edit=False,submit=bool(document_category(source['type'])) and source['ready'] and S.can_write(),sign=False,patient_capture=False,proxy_capture=False,revise=False,archive=False,export=False),provider=dict(ca='Not Configured',archive='Not Configured'))
    try:doc=S.read(name)
    except SourceUnavailableError:return unavailable_index(name)
    if doc.kind not in DOCUMENT_KINDS:S.deny('请选择正文文书。')
    body=S.value(doc);source=read_source(S.RECORD,doc.name);fresh=True;source_value=dict(doctype=S.RECORD,name=doc.name,url=source['source_url'],digest=source['digest'],modified=str(doc.modified))
    if doc.kind=='DocumentIndex':
        ref=effective_source(doc);live=read_source(ref['doctype'],ref['name'],episode=doc.patient_episode or '');fresh=live['digest']==body['source_digest'];source_value=dict(doctype=ref['doctype'],name=ref['name'],url=live['source_url'],digest=live['digest'],modified=live['modified'])
    from rehab.document_v10_signing import progress,current
    invalid=''
    if doc.status not in ('Draft','Returned'):
        try:current(doc)
        except (frappe.PermissionError,frappe.ValidationError) as exc:fresh=False;invalid=str(exc);frappe.clear_messages()
    result=S.public(doc);result.update(progress(doc));result.update(sections=source['sections'],source=source_value,fresh=fresh,events=S.history(doc))
    if body.get('type')=='CareCourse':
        from rehab.document_v10_quality import course_display_sections
        result['display_sections']=course_display_sections(result['sections'])
    display_state(result)
    if not fresh:
        result['message']=invalid or '原始正文已变化，请核对原业务后生成新版本。'
        for key in ('sign','patient_capture','proxy_capture','archive','export'):result['permissions'][key]=False
    names=frappe.get_all(S.RECORD,filters={'root_record':doc.root_record},pluck='name',order_by='revision desc',limit_page_length=101)
    if len(names)>100:frappe.throw('文书版本过多，请按原始编号审计。')
    result['versions']=[S.public(S.read(n),detail=False) for n in names]
    return result

def preview(action,data):
    if action=='sources':return dict(rows=[dict(row,**({'document':row['name']} if row['doctype']==S.RECORD else {})) for row in source_options(data['patient'],data['encounter'],data.get('episode','')) if document_category(row['type'])])
    if action in ('document','source','validate'):return detail(data['name']) if data.get('name') else read_source(data['source']['doctype'],data['source']['name'],data.get('patient',''),data.get('encounter',''),data.get('episode',''))
    if action=='templates':
        from rehab.consent_api import template,template_result
        if not S._visible_link('Company',data['company']):S.deny()
        names=frappe.get_all('Rehab Consent Template',filters={'company':data['company'],'status':'Published','purpose':'ClinicalConsent'},pluck='name',limit_page_length=501)
        if len(names)>500:frappe.throw('有效模板过多，请由医院管理员整理模板版本。')
        rows=[]
        for name in names:
            tpl=template(name);row=template_result(tpl);row['template'].update(purpose=tpl.purpose,title=tpl.title);rows.append(row)
        return dict(rows=rows,has_more=False)
    frappe.throw('文书预览类型无效。')

def signer_rules(raw,doc,patient_required):
    if not isinstance(raw,list) or not 1<=len(raw)<=8:frappe.throw('请明确1至8位必要责任签署人员。')
    out=[]
    for row in raw:
        user=S.staff(row.get('user'),doc.patient,doc.encounter_key,doc.company)
        if user in [r['user'] for r in out]:frappe.throw('必要签署人员不能重复。')
        role=row.get('role','Clinician')
        if role not in ('Clinician','Physician','Therapist','Nurse','Reviewer'):frappe.throw('签署职责无效。')
        required={'Physician':{'Rehab Physician'},'Therapist':{'Rehab Therapist'},'Nurse':{'Rehab Nurse'},'Reviewer':{'Rehab Clinical Reviewer'}}.get(role)
        if required and user!='Administrator' and not required&S.V.live_roles(user):S.deny('所选人员没有对应签署职责。')
        out.append(dict(user=user,role=role))
    if doc.author not in [r['user'] for r in out]:frappe.throw('必要签署链须包含本版本实际作者。')
    return out,bool(patient_required)

def normalize(content,kind,complete=False):
    body=dict(S.rule(S.object_value,content))
    allowed=SOURCE_FIELDS
    if set(body)-allowed:frappe.throw('来源表单包含不支持的字段。')
    for key in allowed-{'type','read_confirmed','activity_source'}:body[key]=S.rule(S.text,body.get(key,''),key,False,10000 if key=='body' else 4000)
    body['type']=kind
    if body['occurred_at'] and get_datetime(body['occurred_at'])>now_datetime():frappe.throw('实际发生时间不能晚于当前医院时间。')
    if complete:
        required=['occurred_at','participants','body'] if kind=='Communication' else ['occurred_at','activity','notice','risks','response','template','template_version']
        for key in required:S.rule(S.text,body.get(key,''),{'body':'沟通内容','activity':'具体诊疗活动','notice':'告知内容','risks':'风险与替代方案','response':'患者理解与意见','participants':'参与人','occurred_at':'实际发生时间','template':'告知模板','template_version':'模板版本'}.get(key,key))
        if (now_datetime()-get_datetime(body['occurred_at'])).total_seconds()>86400 and not body['late_reason']:frappe.throw('跨日补记须说明原因，录入时间由系统另行留存。')
        if kind=='Consent' and body.get('read_confirmed') is not True:frappe.throw('请主动确认已完成本次告知宣读。')
    return body

def command(action,data,request):
    if action=='document_access_request':
        purpose=S.rule(S.text,data.get('purpose',''),'调阅用途');target=S.rule(S.text,data.get('target',''),'指定文书或历史疗程',True,160)
        expires=get_datetime(data.get('expires_at'))
        if not now_datetime()<expires or (expires-now_datetime()).days>30:frappe.throw('调阅期限须在未来30天内。')
        if data.get('scope')!=['read']:frappe.throw('调阅申请不能自动包含打印或导出权限。')
        content=dict(target=target,purpose=purpose,expires_at=str(expires),scope=['read'],patient_reference=S.rule(S.text,data.get('patient',''),'患者参考',False,160),episode_reference=S.rule(S.text,data.get('episode',''),'疗程参考',False,160))
        doc=S.create('AccessRequest','跨疗程调阅申请',content,status='Pending')
        return dict(name=doc.name,status='Pending',message='申请已受理；获批并由授权管理配置指定记录与期限前，受限正文及附件仍不可调阅。'),S.refs_for(doc),{}
    if action=='document_freeze':
        source=read_source(data['source']['doctype'],data['source']['name'],episode=data.get('episode',''),ready=True)
        if not document_category(source['type']):frappe.throw('该记录是诊疗活动或质控来源，请回到对应业务入口；不能另建独立文书索引。')
        if source['doctype']==S.RECORD:frappe.throw('本模块文书须从本人草稿提交，不能再次复制为来源索引。')
        if source['digest']!=data['expected_digest']:frappe.throw('原始文书内容已变化，请重新预览。',frappe.TimestampMismatchError)
        anchor=dict(doctype=source['doctype'],name=source['name'])
        if source['doctype']=='Rehab Clinical Workspace':
            native=S.V8.read(source['name'])
            if native.kind=='ReportChange':anchor=dict(doctype=native.source_doctype,name=native.source_name)
            elif native.previous_record:
                native=S.V8.read(native.root_record);anchor=dict(doctype='Rehab Clinical Workspace',name=native.name)
        # Serialize the unique source identity across actors before deduplication.
        frappe.db.sql('select name from `tab'+anchor['doctype']+'` where name=%s for update',(anchor['name'],))
        # Re-read under the canonical source lock; a pre-lock digest is not a commit check.
        source=read_source(data['source']['doctype'],data['source']['name'],episode=data.get('episode',''),ready=True)
        if source['digest']!=data['expected_digest']:frappe.throw('原始文书内容已变化，请重新预览。',frappe.TimestampMismatchError)
        existing=frappe.get_all(S.RECORD,filters={'kind':'DocumentIndex','source_doctype':anchor['doctype'],'source_name':anchor['name']},pluck='name',order_by='revision desc',limit_page_length=101)
        for name in existing:
            prior=S.read(name)
            if S.value(prior)['source_digest']==source['digest']:return dict(name=prior.name,status=prior.status,reused=True),S.refs_for(prior),{}
        if len(existing)>100:frappe.throw('来源版本过多，请审计核对。')
        body=dict(type=source['type'],sections=source['sections'],source_digest=source['digest'],source_modified=source['modified'],signers=source['required_signers'],patient_required=source['patient_required'])
        if (anchor['doctype'],anchor['name'])!=(source['doctype'],source['name']):
            body.update(effective_source=dict(doctype=source['doctype'],name=source['name']),source_refs=[dict(doctype=source['doctype'],name=source['name'])])
        episode=source['patient_episode']
        if existing:
            prior=S.read(existing[0]);episode=prior.patient_episode or ''
            if source['patient_episode'] and source['patient_episode']!=episode:S.deny('源修订不能改绑原文书疗程。')
        doc=S.create('DocumentIndex',source['title'],body,source['company'],source['patient'],source['encounter_key'],episode,anchor['doctype'],anchor['name'],previous=existing[0] if existing else None,status='Pending Signature')
        if existing:
            applications=frappe.get_all(S.RECORD,filters={'kind':'DocumentRevision','source_doctype':S.RECORD,'source_name':existing[0],'status':'Draft'},pluck='name',limit_page_length=101)
            if len(applications)>100:frappe.throw('修订申请过多，请核对原版本。')
            for name in applications:
                application=S.read(name,True);value=S.value(application);value.update(result_document=doc.name,result_revision=doc.revision,effective_source=dict(doctype=source['doctype'],name=source['name']))
                S.edit(application,str(application.modified),value,'Source Revision Linked');application.status='Completed';S.save(application,'Revision Materialized')
        return dict(name=doc.name,status=doc.status),S.refs_for(doc),{}
    if action=='document_save':
        kind=data.get('kind')
        if kind not in ('Consent','Communication') or kind=='Consent' and not S.doctor():S.deny('知情同意告知须由实际医师办理。')
        content=normalize(data.get('content'),kind)
        visit=S.context(data['patient'],data['encounter'],data.get('episode',''))
        if data.get('name'):
            doc=S.read(data['name'],True,kind)
            if doc.author!=frappe.session.user or (doc.patient,doc.encounter_key,doc.patient_episode or '')!=(data['patient'],data['encounter'],data.get('episode','')):S.deny()
            S.edit(doc,data['expected_modified'],content)
        else:doc=S.create(kind,'康复诊疗活动知情同意' if kind=='Consent' else '医患沟通记录',content,visit.company,data['patient'],data['encounter'],data.get('episode',''))
    elif action=='document_submit':
        doc=S.read(data['name'],True);version(doc,data['expected_modified'])
        if doc.kind not in ('Consent','Communication') or doc.author!=frappe.session.user or doc.status not in ('Draft','Returned'):S.deny()
        if data.get('confirmed') is not True:frappe.throw('请主动核对本次文书。')
        body=normalize(S.value(doc),doc.kind,True)
        if doc.kind=='Consent':
            if not S.doctor():S.deny('知情同意告知须由本次有职责的实际医师办理。')
            from rehab.consent_api import template
            tpl=template(body['template'])
            if tpl.status!='Published' or tpl.company!=doc.company or tpl.purpose!='ClinicalConsent' or str(tpl.version)!=str(body['template_version']):frappe.throw('告知模板机构、用途或已发布版本不一致。')
            ref=body.get('activity_source')
            if not isinstance(ref,dict) or ref.get('doctype') not in ('Rehab Order','Rehab Treatment Task') or not ref.get('name'):frappe.throw('请选择本次具体医嘱或治疗任务原始业务记录。')
            source=read_source(ref['doctype'],ref['name'],doc.patient,doc.encounter_key,doc.patient_episode or '')
            body['activity_source']=dict(doctype=ref['doctype'],name=ref['name'],digest=source['digest'])
            body['template_snapshot']=json.loads(tpl.content_json);body['template_digest']=tpl.content_digest
        signers,patient_required=signer_rules(data.get('signers'),doc,data.get('patient_required'))
        if doc.kind=='Consent' and set(body['template_snapshot'].get('parties',[]))-{'Patient'}-{r['role'] for r in signers}:frappe.throw('签署链须包括医院模板要求的全部医护职责。')
        body.update(signers=signers,patient_required=doc.kind=='Consent' or patient_required)
        S.edit(doc,str(doc.modified),body,'Source Content Checked');doc.status='Pending Signature';doc.submitted_at=now_datetime();S.save(doc,'Submitted For Signature')
    else:frappe.throw('文书办理动作无效。')
    return dict(name=doc.name,status=doc.status,modified=str(doc.modified)),S.refs_for(doc),dict(patient=doc.patient,encounter=doc.encounter_key)

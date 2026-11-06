"""Single-source document discovery, communication and consent source forms."""
import json
from urllib.parse import quote
import frappe
from frappe.utils import get_datetime,now_datetime,getdate,nowdate
from rehab import document_v10_store as S
from rehab.document_v10_sources import read_source,source_options
from rehab.assessment_rules import digest
from rehab.patient_portal_rules import canonical
from rehab.protocol_api import version

ACTIONS={'document_save','document_submit','document_freeze','document_access_request'}
DOCUMENT_KINDS={'Communication','Consent','DocumentIndex','DocumentRevision'}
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

def queue(filters,page):
    rows=S.records(list(DOCUMENT_KINDS),{k:v for k,v in filters.items() if k!='status'},1,limit=2000)['rows']
    indexed={(r['source_doctype'],r['source_name']) for r in rows if r['kind']=='DocumentIndex'}
    if filters.get('patient') and filters.get('encounter') and filters['encounter']!='current':sources=source_options(filters['patient'],filters['encounter'],filters.get('patient_episode',''))
    else:
        sources=[]
        for dt in ('Rehab Assessment Task','Rehab Treatment Task','Rehab Clinical Workspace','Rehab Consent Case'):
            criteria={}
            for key in ('patient','company'):
                if filters.get(key):criteria[key]=filters[key]
            if dt=='Rehab Clinical Workspace':criteria['kind']='Summary'
            if filters.get('starts_on') or filters.get('date'):criteria['modified']=['between',[(filters.get('starts_on') or filters['date'])+' 00:00:00',(filters.get('ends_on') or filters.get('date') or nowdate())+' 23:59:59.999999']]
            names=frappe.get_all(dt,filters=criteria,pluck='name',order_by='modified desc',limit_page_length=501)
            if len(names)>500:frappe.throw('原始文书超过500份，请按患者或日期缩小范围。')
            for name in names:
                item=quiet(lambda:read_source(dt,name))
                if item:sources.append(item)
    rows.extend(source_row(source) for source in sources if source['doctype']!=S.RECORD and (source['doctype'],source['name']) not in indexed)
    from rehab.document_v10_signing import progress
    for row in rows:
        if row['kind']!='Source':
            row.update(progress(S.read(row['name']),include_evidence=False));row['type']=row.get('content',{}).get('type') or row['kind']
            row['source_url']='/07/01?record='+quote(row['name'])
    def matched(row):
        if filters.get('status') and filters['status'] not in (row['status'],row.get('signature_status'),row.get('archive_status')):return False
        if filters.get('type') and filters['type']!=row.get('type'):return False
        if filters.get('encounter') and filters['encounter']!='current' and filters['encounter']!=row.get('encounter_key'):return False
        if filters.get('patient_episode') and filters['patient_episode']!=row.get('patient_episode'):return False
        term=str(filters.get('search','')).casefold()
        if term and term not in ' '.join(str(row.get(k) or '') for k in ('name','title','patient','patient_name','source_name')).casefold():return False
        return True
    rows=sorted([row for row in rows if matched(row)],key=lambda r:(str(r['modified']),r['name']),reverse=True)
    return dict(rows=rows[(page-1)*20:page*20],total=len(rows),page=page,has_more=len(rows)>page*20)

def detail(name):
    if '|' in name:
        dt,key=name.split('|',1);source=read_source(dt,key);row=source_row(source)
        return dict(row,content={},sections=source['sections'],source=dict(doctype=dt,name=key,url=source['source_url'],digest=source['digest'],modified=source['modified']),chain=[],versions=[],events=[],fresh=True,
            required_signers=source['required_signers'],patient_required=source['patient_required'],permissions=dict(edit=False,submit=source['ready'] and S.can_write(),sign=False,patient_capture=False,proxy_capture=False,revise=False,archive=False,export=False),provider=dict(ca='Not Configured',archive='Not Configured'))
    doc=S.read(name)
    if doc.kind not in DOCUMENT_KINDS:S.deny('请选择正文文书。')
    body=S.value(doc);source=read_source(S.RECORD,doc.name);fresh=True;source_value=dict(doctype=S.RECORD,name=doc.name,url=source['source_url'],digest=source['digest'],modified=str(doc.modified))
    if doc.kind=='DocumentIndex':
        live=read_source(doc.source_doctype,doc.source_name);fresh=live['digest']==body['source_digest'];source_value=dict(doctype=doc.source_doctype,name=doc.source_name,url=live['source_url'],digest=live['digest'],modified=live['modified'])
    from rehab.document_v10_signing import progress
    result=S.public(doc);result.update(progress(doc));result.update(sections=source['sections'],source=source_value,fresh=fresh,events=S.history(doc))
    names=frappe.get_all(S.RECORD,filters={'root_record':doc.root_record},pluck='name',order_by='revision desc',limit_page_length=101)
    if len(names)>100:frappe.throw('文书版本过多，请按原始编号审计。')
    result['versions']=[S.public(S.read(n),detail=False) for n in names]
    return result

def preview(action,data):
    if action=='sources':return dict(rows=source_options(data['patient'],data['encounter'],data.get('episode','')))
    if action in ('document','source','validate'):return detail(data['name']) if data.get('name') else read_source(data['source']['doctype'],data['source']['name'],data.get('patient',''),data.get('encounter',''),data.get('episode',''))
    if action=='templates':
        from rehab.consent_api import template,template_result
        if not S._visible_link('Company',data['company']):S.deny()
        names=frappe.get_all('Rehab Consent Template',filters={'company':data['company'],'status':'Published','purpose':'ClinicalConsent'},pluck='name',limit_page_length=501)
        if len(names)>500:frappe.throw('有效模板过多，请由医院管理员整理模板版本。')
        return dict(rows=[template_result(template(n)) for n in names],has_more=False)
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
    allowed={'type','occurred_at','participants','activity','notice','risks','response','body','late_reason','template','template_version','read_confirmed','activity_source'}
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
        if source['digest']!=data['expected_digest']:frappe.throw('原始文书内容已变化，请重新预览。',frappe.TimestampMismatchError)
        # Serialize the unique source identity across actors before deduplication.
        frappe.db.sql('select name from `tab'+source['doctype']+'` where name=%s for update',(source['name'],))
        existing=frappe.get_all(S.RECORD,filters={'kind':'DocumentIndex','source_doctype':source['doctype'],'source_name':source['name']},pluck='name',order_by='revision desc',limit_page_length=101)
        for name in existing:
            prior=S.read(name)
            if S.value(prior)['source_digest']==source['digest']:return dict(name=prior.name,status=prior.status,reused=True),S.refs_for(prior),{}
        if len(existing)>100:frappe.throw('来源版本过多，请审计核对。')
        body=dict(type=source['type'],sections=source['sections'],source_digest=source['digest'],source_modified=source['modified'],signers=source['required_signers'],patient_required=source['patient_required'])
        doc=S.create('DocumentIndex',source['title'],body,source['company'],source['patient'],source['encounter_key'],source['patient_episode'],source['doctype'],source['name'],previous=existing[0] if existing else None,status='Pending Signature')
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
            from rehab.consent_api import template
            tpl=template(body['template'])
            if tpl.status!='Published' or tpl.company!=doc.company or tpl.purpose!='ClinicalConsent' or str(tpl.version)!=str(body['template_version']):frappe.throw('告知模板机构、用途或已发布版本不一致。')
            ref=body.get('activity_source')
            if not isinstance(ref,dict):frappe.throw('请选择本次具体诊疗活动的原始业务记录。')
            source=read_source(ref['doctype'],ref['name'],doc.patient,doc.encounter_key,doc.patient_episode or '')
            body['activity_source']=dict(doctype=ref['doctype'],name=ref['name'],digest=source['digest'])
            body['template_snapshot']=json.loads(tpl.content_json);body['template_digest']=tpl.content_digest
        signers,patient_required=signer_rules(data.get('signers'),doc,data.get('patient_required'))
        body.update(signers=signers,patient_required=doc.kind=='Consent' or patient_required)
        S.edit(doc,str(doc.modified),body,'Source Content Checked');doc.status='Pending Signature';doc.submitted_at=now_datetime();S.save(doc,'Submitted For Signature')
    else:frappe.throw('文书办理动作无效。')
    return dict(name=doc.name,status=doc.status,modified=str(doc.modified)),S.refs_for(doc),dict(patient=doc.patient,encounter=doc.encounter_key)

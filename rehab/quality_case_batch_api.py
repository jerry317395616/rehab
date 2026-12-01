"""Preview and atomically create independently reviewable case drafts from native evidence."""
from rehab.function_access import business_whitelist
import json
import frappe
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.protocol_api import actor_lock,request_key,checked
from rehab.protocol_permissions import fields_allowed
from rehab.quality_permissions import reader,writer,scope
from rehab.quality_case_sources import episode,capture
from rehab.quality_case_rules import CASE
from rehab.quality_case_batch_rules import BATCH,parameters,blank,extract_scales,references,admission_names
from rehab.screening_api import atomic
from rehab.screening_rules import canonical,screening_operation
from rehab.knowledge_rules import text

FIELDS={'company','actor','params_json','results_json','refs_json','data_digest','preview_digest','created_count','skipped_count'}
PUBLIC=['name','company','actor','creation','created_count','skipped_count','preview_digest','data_digest']


def access(company=None,write=False):
    if not reader() or write and not writer() or company and not _visible_link('Company',company):frappe.throw('无权读取或建立本机构病例采集批次。',frappe.PermissionError)
    if not fields_allowed(BATCH,FIELDS):frappe.throw('缺少采集批次字段权限。',frappe.PermissionError)

@business_whitelist(methods=['POST'])
def inspect_clinical_events(company,admissions):
    """Read a bounded complete batch twice; never select a clinical source."""
    from rehab.knowledge_api import fresh_authority
    from rehab.quality_event_sources import candidates
    company=checked(text,company,'机构',140);names=checked(admission_names,admissions)
    def collect():
        access(company,True);out=[];count=0
        for name in names:
            admission=episode(name)
            if admission['company']!=company or not scope(company,admission['department']):
                frappe.throw('住院患者超出本机构或科室权限。',frappe.PermissionError)
            value=candidates(name);count+=len(value['rows'])
            if count>2000:frappe.throw('本批实际诊疗来源超过2000项，请减少住院记录后重新查询。')
            out.append(dict(admission=name,rows=value['rows'],sources=value['sources'],as_of=value['as_of'],note=value['note']))
        return out
    result=collect()
    # A long batch cannot reuse a revoked permission or return a stale source
    # projection merely because its first transaction still sees an old snapshot.
    def projection(rows):return [dict(admission=r['admission'],rows=r['rows'],sources=r['sources']) for r in rows]
    with fresh_authority():
        current=collect()
        if digest(projection(result))!=digest(projection(current)):
            frappe.throw('查询期间实际来源或权限已变化，请重新查询。')
    return dict(results=current,note='仅供逐项核对，不自动选择来源、认定全院首次诊疗或建立病例。')


def existing(admission):
    from rehab import quality_case_api as cases
    rows=frappe.get_all(CASE,filters={'company':admission['company'],'inpatient_record':admission['name'],'status':['in',['Draft','In Review','Verified']]},fields=['name'],order_by='creation desc,name desc',limit_page_length=101)
    if len(rows)>100:frappe.throw('本次住院的病例状态需人工核对，不能自动建档。')
    result=[]
    for row in rows:
        if not _visible_link(CASE,row.name):frappe.throw('当前病例状态或来源权限不允许本次自动建档。',frappe.PermissionError)
        doc=cases.read(row.name)
        result.append(dict(name=doc.name,status=doc.status,modified=str(doc.modified),content_digest=doc.content_digest,source_digest=doc.source_digest))
    return result



def inventory(admission,collections):
    analysis=[]
    for collection in collections:
        rows={r['name']:r for r in collection['rows']};issues={r['name']:r['note'] for r in collection['issues']};sources=[]
        for name in sorted(set(rows)|set(issues)):
            if not _visible_link('Rehab Assessment Task',name):frappe.throw('评估来源权限已变化，请重新采集。',frappe.PermissionError)
            doc=frappe.get_doc('Rehab Assessment Task',name)
            if doc.patient!=admission['patient'] or doc.company!=admission['company'] or doc.inpatient_record!=admission['name']:frappe.throw('评估来源身份已变化，请重新采集。')
            sources.append(dict(name=name,patient=doc.patient,company=doc.company,department=doc.department or '',admission=doc.inpatient_record,stage=doc.stage or '',observed_at=str(doc.assessed_at or ''),issue=issues.get(name,'')))
        source=collection['source'];analysis.append(dict(mapping=source['name'],version=source['version'],definition_digest=source['definition_digest'],sources=sources))
    return analysis


def prepare(company,params,lock=False):
    from rehab import quality_diagnosis_api as diagnosis,quality_scale_api as scales
    from rehab.quality_diagnosis_rules import matches
    from rehab.quality_scale_rules import snapshot as scale_snapshot
    access(company,True);p=checked(parameters,params);diag=None;policy={};purpose_names=set()
    if lock:
        for name in p['admissions']:
            if not _visible_link('Inpatient Record',name):frappe.throw('住院来源不可读取。',frappe.PermissionError)
            frappe.db.sql('select name from `tabInpatient Record` where name=%s for update nowait',(name,))
    if p['diagnosis_map']:
        doc=diagnosis.read(p['diagnosis_map'],lock)
        if doc.company!=company or doc.status!='Approved' or not diagnosis.source_names(doc,lock):frappe.throw('病种映射须属于本机构、已审核且原生诊断仍一致。')
        diag=dict(name=doc.name,version=doc.version,definition_digest=doc.definition_digest,definition=json.loads(doc.definition_json))
    for name in p['scale_maps']:
        source=checked(scale_snapshot,scales.read(name,lock))
        if source['company']!=company:frappe.throw('量表映射与机构不一致。')
        names={r['purpose'] for r in source['definition']['purposes']}
        if purpose_names&names:frappe.throw('同一质控用途不能同时选用多个量表映射。')
        purpose_names|=names;policy[name]=source
    proposals=[];source_count=0;first_sources={r['admission']:r for r in p.get('first_sources',[])}
    for name in p['admissions']:
        admission=episode(name,lock=lock)
        if admission['company']!=company or not scope(company,admission['department']):frappe.throw('住院患者超出本机构或科室权限。',frappe.PermissionError)
        old=existing(admission);row=dict(admission=name,patient=admission['patient'],patient_name=admission['patient_name'],company=company,department=admission['department'],admission_snapshot=admission,existing=old)
        if old:
            if name in first_sources:frappe.throw('已有病例的住院不能通过批量采集更改首次诊疗依据，请编辑或修订原病例。')
            row.update(action='Skip',case=old[0]['name'],content=None,analysis=[],warnings=['已有草稿、待审或核验病例；保留原版，需通过原病例编辑或修订。'],evidence={});proposals.append(row);continue
        content=blank('本次住院按明确来源批量采集；共用批次说明仅保存在受控批次记录中。');warnings=[]
        selected=first_sources.get(name)
        if selected:
            content['first_intervention']=dict(state='Recorded',at=selected['occurred_at'],reference=selected['reference'],
                therapy_session=selected['name'] if selected['kind']=='Treatment' else '',assessment_task=selected['name'] if selected['kind']=='Assessment' else '')
            warnings.append('首次诊疗时间依据由人员选择，仍须核对全院范围并经独立临床审核。')
        if diag:
            c=diag['definition'];day=admission['admitted_at'][:10];found=matches(c,admission['diagnoses']) if c['valid_from']<=day<=c['valid_to'] else []
            if found:
                content['diagnosis_map']=diag['name']
                for found_row in found:content['classification'][found_row['group']]=dict(state='Yes',reference='审核病种映射 '+diag['version']+' / '+diag['name']+' / '+diag['definition_digest'])
            else:warnings.append('病种映射未匹配或不在适用入院日期，相关声明保留未知。')
        collections=[scales.candidates(name,n) for n in p['scale_maps']]
        analysis=inventory(admission,collections);source_count+=sum(len(c['sources']) for c in analysis)
        if source_count>2000:frappe.throw('本批候选评估条目超过2000项，请减少住院或量表映射后重新采集。')
        warnings+=checked(extract_scales,content,collections)
        source,refs=capture(name,content,lock=lock)
        row.update(action='Create',case='',content=content,warnings=warnings,analysis=analysis,evidence=dict(source_digest=digest(source),refs=refs,candidates=collections))
        proposals.append(row)
    token=digest([company,p,diag,policy,proposals])
    return p,proposals,token


def public_preview(rows,token):
    return dict(preview_digest=token,rows=[dict(admission=r['admission'],patient_name=r['patient_name'],department=r['department'],action=r['action'],case=r['case'],warnings=r['warnings'],positive=[k for k,v in (r['content'] or {}).get('classification',{}).items() if v['state']=='Yes'],bindings=(r['content'] or {}).get('bindings',[]),first_intervention=(r['content'] or {}).get('first_intervention')) for r in rows],created_count=sum(r['action']=='Create' for r in rows),skipped_count=sum(r['action']=='Skip' for r in rows))


@business_whitelist(methods=['POST'])
def preview(company,params):
    _,rows,token=prepare(company,params);return public_preview(rows,token)


def read(name):
    from rehab.quality_case_batch_permissions import permission
    access();doc=frappe.get_doc(BATCH,checked(text,name,'采集批次编号',140));doc.check_permission('read')
    if not permission(doc,'read'):frappe.throw('缺少批次或原始病例的当前读取权限。',frappe.PermissionError)
    p=json.loads(doc.params_json);rows=json.loads(doc.results_json);refs=json.loads(doc.refs_json)
    if (digest([doc.company,p,rows,refs])!=doc.data_digest or doc.created_count!=sum(r['action']=='Create' for r in rows) or doc.skipped_count!=sum(r['action']=='Skip' for r in rows)):frappe.throw('采集批次来源摘要不一致。')
    return doc


@business_whitelist()
def get_batch(name):
    from rehab import quality_case_api as cases
    doc=read(name);rows=json.loads(doc.results_json)
    for row in rows:
        current=cases.get_case(row['case']);row.update(current_status=current['case']['status'],source_stale=current['source_stale'])
    return dict(batch={k:doc.get(k) for k in PUBLIC},params=json.loads(doc.params_json),rows=rows)


@business_whitelist()
def get_batches(company,page=1):
    access(company);page=checked(int,page)
    if not 1<=page<=10000:frappe.throw('页码无效。')
    rows=frappe.get_list(BATCH,filters={'company':company},fields=PUBLIC,order_by='creation desc,name desc',limit_start=(page-1)*20,limit_page_length=21)
    return dict(batches=rows[:20],page=page,has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
@atomic
def create_batch(company,params,expected_digest,request_id):
    from rehab import quality_case_api as cases
    access(company,True);actor_lock();p=checked(parameters,params);key=request_key('quality-case-batch',request_id);payload=digest([company,p,expected_digest]);old=frappe.db.get_value(BATCH,{'request_key':key},['name','request_digest'],as_dict=True)
    if old:
        if old.request_digest!=payload:frappe.throw('此采集请求已用于其他范围或预览。')
        return get_batch(old.name)
    p,rows,token=prepare(company,p,lock=True)
    if token!=expected_digest:frappe.throw('住院、映射、评估或病例状态已变化，请重新预览后建立草稿。')
    results=[]
    for row in rows:
        name=row['case']
        if row['action']=='Create':
            created=cases.create_case(row['admission'],row['content'],digest([key,row['admission']]))
            if created['source_stale'] or created['case']['source_digest']!=row['evidence']['source_digest']:frappe.throw('创建期间原始依据已变化，本批已回滚，请重新预览。')
            name=created['case']['name']
        result=dict(admission=row['admission'],patient=row['patient'],patient_name=row['patient_name'],company=company,department=row['department'],action=row['action'],case=name,warnings=row['warnings'],analysis=row['analysis'])
        if row['action']=='Create' and row['admission'] in {r['admission'] for r in p.get('first_sources',[])}:
            result['first_refs']={k:row['evidence']['refs'][k] for k in ('interventions','intervention_assessments') if k in row['evidence']['refs']}
        results.append(result)
    refs=references(results);doc=frappe.get_doc(dict(doctype=BATCH,company=company,actor=frappe.session.user,params_json=canonical(p),results_json=canonical(results),refs_json=canonical(refs),preview_digest=token,
        data_digest=digest([company,p,results,refs]),created_count=sum(r['action']=='Create' for r in rows),skipped_count=sum(r['action']=='Skip' for r in rows),request_key=key,request_digest=payload))
    with screening_operation('quality-case-batch'):doc.insert(ignore_permissions=True)
    return get_batch(doc.name)

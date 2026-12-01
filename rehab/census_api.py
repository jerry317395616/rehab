from rehab.function_access import business_whitelist
import csv,io,json,traceback
import frappe
from frappe.utils import now_datetime
from rehab.knowledge_permissions import staff
from rehab.protocol_api import actor_lock,request_key,checked
from rehab.assessment_rules import digest
from rehab.screening_rules import RULE,canonical,screening_operation
from rehab.screening_api import filters,rules_for,projection,atomic,active
from rehab.screening_sources import allowed,admission_scope
from rehab.census_rules import RUN,summarize,snapshot_digest
from rehab.census_permissions import permission


def access():
    if not staff():frappe.throw('无权访问全院筛查统计。',frappe.PermissionError)


@business_whitelist()
def get_options():
    access()
    from rehab.quality_permissions import reader,writer
    from rehab.quality_catalog import METRICS
    return dict(companies=frappe.get_list('Company',fields=['name'],limit_page_length=500),can_quality=reader(),can_create_quality=writer(),quality_metrics=METRICS if reader() else [],can_request=allowed(dict(age_min=None,age_max=None,vitals=[])))


def save(doc):
    with screening_operation('census'):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc


def read(name):
    access();doc=frappe.get_doc(RUN,name);doc.check_permission('read')
    if not permission(doc,'read'):frappe.throw('统计快照的原始来源或字段已超出当前读取权限。',frappe.PermissionError)
    return doc


@business_whitelist(methods=['POST'])
@atomic
def request_census(company,department=None,request_id=None):
    access();filters(company,department);actor_lock();key=request_key('census',request_id);payload=digest([company,department or ''])
    old=frappe.db.get_value(RUN,{'request_key':key},['name','request_digest'],as_dict=True)
    if old:
        if old.request_digest!=payload:frappe.throw('此统计请求编号已用于不同范围。')
        return get_census(old.name)
    if not allowed(dict(age_min=None,age_max=None,vitals=[])):frappe.throw('缺少筛查统计所需的原始字段权限。',frappe.PermissionError)
    inpatient_rules,unavailable_ip=rules_for(company,'Inpatient')
    outpatient_rules,unavailable_pe=rules_for(company,'Outpatient')
    rules=inpatient_rules+outpatient_rules;unavailable=unavailable_ip+unavailable_pe
    refs=dict(rules=[dict(name=r.name,digest=r.content_digest) for r in rules],admissions=[],vitals=[],encounters=[],outpatient_vitals=[],scope_unavailable=[dict(inpatient=unavailable_ip,outpatient=unavailable_pe)])
    doc=save(frappe.get_doc(dict(doctype=RUN,company=company,department=department,actor=frappe.session.user,status='Queued',
        requested_at=now_datetime(),request_key=key,request_digest=payload,unavailable_rules=unavailable,refs_json=canonical(refs))))
    if frappe.conf.get('disable_async'):build(doc.name)
    else:frappe.enqueue('rehab.census_api.build',name=doc.name,queue=frappe.conf.get('rehab_census_queue') or 'long',timeout=1800,enqueue_after_commit=True,job_id='rehab-census-'+doc.name)
    return get_census(doc.name)


def build(name):
    """Worker uses the requester, never an Administrator data projection."""
    original=frappe.session.user;doc=frappe.get_doc(RUN,name,for_update=True)
    if doc.status!='Queued':return
    point='census_build';frappe.db.savepoint(point)
    try:
        frappe.set_user(doc.actor);read(name);rules=[];refs=json.loads(doc.refs_json)
        refs.setdefault('encounters',[]);refs.setdefault('outpatient_vitals',[])
        for row in refs['rules']:
            rule=frappe.get_doc(RULE,row['name'])
            if rule.content_digest!=row['digest'] or not active(rule):frappe.throw('筛查规则在统计开始前已变化。')
            rules.append(rule)
        at=now_datetime();rows=[];vitals={};outpatient_vitals={};base=dict(age_min=None,age_max=None,vitals=[])
        unavailable=refs.get('scope_unavailable',[dict(inpatient=doc.unavailable_rules,outpatient=doc.unavailable_rules)])[0]
        inpatient_rules=[r for r in rules if json.loads(r.content_json).get('care_setting','Inpatient')=='Inpatient']
        outpatient_rules=[r for r in rules if json.loads(r.content_json).get('care_setting','Inpatient')=='Outpatient']
        condition="ip.company=%s and ip.docstatus!=2 and ip.status in ('Admitted','Discharge Scheduled')"+(' and ip.medical_department=%s' if doc.department else '')
        params=[doc.company]+([doc.department] if doc.department else [])
        population="from `tabInpatient Record` ip inner join tabPatient p on p.name=ip.patient and p.inpatient_record=ip.name where "+condition
        raw=frappe.db.sql('select count(*) '+population,params)[0][0]
        names=frappe.db.sql('select ip.name '+population+' and ip.name in ('+admission_scope(base)+') order by ip.name limit 50001',params,pluck=True)
        if len(names)>50000:frappe.throw('统计超过 50000 人，请按科室拆分。')
        for offset in range(0,len(names),100):
            selected=names[offset:offset+100]
            batch,_=projection(doc.company,doc.department,0,100,at,inpatient_rules,unavailable['inpatient'],admissions=selected,include_refs=True)
            if len(batch)!=len(selected):frappe.throw('采集期间住院关联已变化，请重新生成统计。')
            for row in batch:
                provenance=row.pop('source_refs');refs['admissions'].append(provenance['admission'])
                for v in provenance['vitals']:vitals[v['name']]=v
            rows.extend(batch)
        from rehab.screening_outpatient_sources import encounter_scope,allowed as outpatient_allowed
        from rehab.screening_outpatient_api import projection as outpatient_projection
        pe_condition="pe.company=%s and pe.encounter_date=%s and (pe.encounter_time is null or pe.encounter_time<=%s) and pe.docstatus!=2 and pe.status in ('Open','Ordered','Completed')"+(' and pe.medical_department=%s' if doc.department else '')
        pe_params=[doc.company,str(at.date()),str(at.time())]+([doc.department] if doc.department else [])
        pe_population="from `tabPatient Encounter` pe inner join tabPatient pp on pp.name=pe.patient where "+pe_condition
        raw_out=frappe.db.sql('select count(*) '+pe_population,pe_params)[0][0]
        encounter_names=frappe.db.sql('select pe.name '+pe_population+' and pe.name in ('+encounter_scope(base)+') order by pe.name limit 50001',pe_params,pluck=True)
        if len(names)+len(encounter_names)>50000:frappe.throw('统计超过 50000 次就诊，请按科室拆分。')
        for offset in range(0,len(encounter_names),100):
            selected=encounter_names[offset:offset+100]
            batch,_=outpatient_projection(doc.company,doc.department,0,100,at,outpatient_rules,unavailable['outpatient'],encounters=selected,include_refs=True)
            if len(batch)!=len(selected):frappe.throw('采集期间门诊接诊来源已变化，请重新生成统计。')
            for row in batch:
                provenance=row.pop('source_refs');refs['encounters'].append(provenance['encounter'])
                for v in provenance['vitals']:outpatient_vitals[v['name']]=v
            rows.extend(batch)
        refs['vitals']=list(vitals.values());refs['outpatient_vitals']=list(outpatient_vitals.values());summary=summarize(rows)
        doc.refs_json=canonical(refs);doc.data_json=canonical(dict(rows=rows,summary=summary,as_of=str(at)));doc.data_digest=snapshot_digest(rows,refs,summary)
        if len(doc.data_json.encode())>25*1024*1024:frappe.throw('统计快照超过 25 MiB，请按科室拆分。')
        native_scope=frappe.has_permission('Patient Encounter','read') and outpatient_allowed(base)
        doc.status='Completed';doc.scanned=len(rows);doc.complete_scope=int(raw==len(names) and raw_out==len(encounter_names) and bool(native_scope));doc.finished_at=now_datetime();save(doc)
        if not permission(doc,'read'):frappe.throw('统计期间来源权限发生变化。',frappe.PermissionError)
    except Exception as error:
        frappe.db.rollback(save_point=point);doc=frappe.get_doc(RUN,name,for_update=True)
        frappe.log_error(title='Rehab census failed',message=type(error).__name__+'\n'+''.join(traceback.format_tb(error.__traceback__)))
        doc.status='Failed';doc.finished_at=now_datetime();doc.error_note='统计未完成：请核对来源、规则和权限后重新请求。';save(doc)
    finally:frappe.set_user(original)


@business_whitelist()
def get_census(name,page=1):
    doc=read(name);page=checked(int,page)
    if not 1<=page<=100000:frappe.throw('页码无效。')
    result=dict(name=doc.name,status=doc.status,company=doc.company,department=doc.department,requested_at=doc.requested_at,finished_at=doc.finished_at,
        error_note=doc.error_note,complete_scope=bool(doc.complete_scope),unavailable_rules=doc.unavailable_rules,rows=[],summary=None,page=page,has_more=False,digest=doc.data_digest)
    if doc.status=='Queued':
        from frappe.utils.background_jobs import get_job_status
        state=get_job_status('rehab-census-'+doc.name)
        result['worker_status']=str(state.value if hasattr(state,'value') else state or 'Not yet queued or unavailable')
    if doc.status=='Completed':
        data=json.loads(doc.data_json);refs=json.loads(doc.refs_json)
        if snapshot_digest(data['rows'],refs,data['summary'])!=doc.data_digest:frappe.throw('统计数据摘要校验失败。')
        result.update(rows=data['rows'][(page-1)*30:page*30],summary=data['summary'],as_of=data['as_of'],has_more=len(data['rows'])>page*30,outpatient_included='encounters' in refs)
    return result


@business_whitelist()
def get_censuses(company=None,page=1):
    access();page=checked(int,page)
    if not 1<=page<=10000:frappe.throw('页码无效。')
    rows=frappe.get_list(RUN,filters={'company':company} if company else {},fields=['name','company','department','actor','status','requested_at','scanned'],order_by='creation desc',limit_start=(page-1)*20,limit_page_length=21)
    return dict(runs=rows[:20],page=page,has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
def export_page(name,page=1):
    for dt in ('Patient','Inpatient Record'):
        if not frappe.has_permission(dt,'export'):frappe.throw('台账需要原生患者与住院记录的导出权限。',frappe.PermissionError)
    result=get_census(name,page)
    if result['status']!='Completed':frappe.throw('统计尚未完整完成。')
    if result.get('outpatient_included') and not frappe.has_permission('Patient Encounter','export'):
        frappe.throw('导出含门诊接诊的台账需要门诊接诊原生导出权限。',frappe.PermissionError)
    output=io.StringIO(newline='');writer=csv.writer(output)
    if int(page)==1:writer.writerow(['快照','截至时间','患者编号','患者姓名','就诊类型','就诊记录','科室','状态','规则','版本','风险','部位','病种','判断','缺失项'])
    for row in result['rows']:
        for m in row['matches'] or [{}]:
            values=[name,result['as_of'],row['patient'],row['patient_name'],'门诊' if row.get('care_setting')=='Outpatient' else '住院',row.get('encounter') or row.get('admission'),row['department'],row['state'],m.get('title',''),m.get('version',''),m.get('risk',''),m.get('region',''),m.get('disease_group',''),m.get('state',''),';'.join(m.get('missing',[]))]
            writer.writerow(["'"+str(v) if str(v).lstrip().startswith(('=','+','-','@','\t','\r')) else str(v) for v in values])
    return dict(content=output.getvalue(),digest=result['digest'],has_more=result['has_more'],patients=result['summary']['patients'])

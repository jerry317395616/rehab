"""Staff assessment print preparation; no CA claim, external transmission or clinical inference."""
from rehab.function_access import business_whitelist
import json,re
import frappe
from frappe.utils import now_datetime,get_system_timezone
from rehab import assessment_api as A
from rehab.assessment_history_sources import access,read,history
from rehab.assessment_history_rules import episode_filters,previous
from rehab.assessment_rules import digest,integer
from rehab.protocol_api import actor_lock,checked,request_key
from rehab.protocol_permissions import fields_allowed
from rehab.insurance_sources import own_fields
from rehab.patient_portal_rules import canonical,page
from rehab.screening_api import atomic
from rehab.screening_rules import screening_operation

EVENT='Rehab Assessment Report Event'
FIELDS={'anchor','actor','prepared_at','report_kind','scope','metric','report_digest','identity_digest','sources_json','request_key','request_digest'}
WARNING='系统内归档评估报告；未通过CA验签，不代表医院电子病历归档、治疗或计费授权。分数及分差不自动解释为诊断或疗效。'

def event_access():
    access()
    if not own_fields(EVENT,FIELDS):A._deny('当前账号没有报告准备记录的全部字段权限。')

def person(name,mode='print'):
    from rehab.insurance_current import current_sources,read_doc,source_visible
    if not fields_allowed('Patient',{'patient_name'}):A._deny('当前账号没有患者姓名字段权限。')
    with current_sources():
        if not source_visible('Patient',name):A._deny('当前账号不能读取此患者。')
        doc=read_doc('Patient',name)
    if mode and not doc.has_permission(mode):A._deny('当前账号缺少患者的打印权限。')
    return doc

def options(name):
    A._require_access();doc=A._read_task(name)
    if doc.status!='Completed' or doc.docstatus!=1:return dict(can_print=False)
    from rehab.assessment_history_sources import episode
    messages=list(getattr(frappe.local,'message_log',None) or [])
    try:
        event_access()
        if not doc.has_permission('print'):return dict(can_print=False)
        person(doc.patient);episode(doc,'print')
        return dict(can_print=True)
    except frappe.PermissionError:return dict(can_print=False)
    finally:frappe.local.message_log=messages

def snapshot(name,kind,scope,metric):
    event_access()
    if kind not in ('single','comparison') or scope not in ('episode','patient'):frappe.throw('报告类型或范围无效。')
    metric=checked(integer,metric,'对比项目')
    doc,anchor,definition,native=read(name,mode='print');p=person(doc.patient)
    if not 0<=metric<=len(definition['parameters']):frappe.throw('对比项目超出该冻结量表的范围。')
    if kind=='single' and (scope!='episode' or metric!=0):frappe.throw('单份评估报告不接受其他比较范围或项目。')
    if doc.get('signature_verified') or doc.get('signature_status')!='Not Connected':frappe.throw('评估签章状态与当前未接通的验签服务不一致，请核对原始记录。')
    records=[anchor];sources=[]
    if kind=='comparison':
        data=history(name,scope,'summary','current');group=next(g for g in data['groups'] if g['template_digest']==anchor['template_digest']);records=group['records']
        for row in records:
            current,value,_,_=read(row['name'],mode='print')
            if value['record_digest']!=row['record_digest']:frappe.throw('比较来源已变化，请刷新后重试。')
            if current.get('signature_verified') or current.get('signature_status')!='Not Connected':frappe.throw('比较来源签章状态与当前验签服务不一致。')
    for row in records:sources.append(dict(name=row['name'],template_digest=row['template_digest'],record_digest=row['record_digest'],episode_digest=digest(row.get('episode_source'))))
    selected=dict(idx=0,parameter='总分') if metric==0 else {k:definition['parameters'][metric-1][k] for k in ('idx','parameter','description','minimum_score','maximum_score')}
    values=[{k:r[k] for k in ('name','stage','assessed_at','submitted_at','submitted_by','total_score','episode','episode_source','scores','record_digest')} for r in records]
    native_context=dict(kind=anchor['episode']['kind'],name=(native.name if native else None),modified=str(native.modified) if native and native.modified else None)
    value=dict(schema='rehab.assessment-report.v1',report_kind=kind,scope=scope,timezone=get_system_timezone(),patient=dict(id=p.name,name=p.patient_name,name_at_assignment=doc.patient_name),company=doc.company,department=doc.department,template=dict(name=anchor['template'],digest=anchor['template_digest'],description=definition['description'],scoring_rule=anchor.get('scoring_rule')),anchor=anchor,context=native_context,metric=selected,records=values,differences=previous(records,metric),notice=WARNING,official_emr_archived=False,ca_signature_verified=False)
    return value,sources

@business_whitelist(methods=['POST'])
def get_preview(name,kind='single',scope='episode',metric=0):
    value,_=snapshot(name,kind,scope,metric)
    return dict(report=value,report_digest=digest(value))

@business_whitelist(methods=['POST'])
@atomic
def prepare(name,kind,scope,metric,expected_digest,request_id):
    actor_lock();key=request_key('assessment-report-print',request_id)
    if not isinstance(expected_digest,str) or not re.fullmatch('[0-9a-f]{64}',expected_digest):frappe.throw('请先预览并核对报告内容。')
    value,sources=snapshot(name,kind,scope,metric);actual=digest(value)
    if actual!=expected_digest:frappe.throw('患者、就诊、评估或报告范围已变化，请重新预览核对。')
    request_digest=digest([name,kind,scope,integer(metric),expected_digest])
    prior=frappe.db.get_value(EVENT,{'request_key':key},['name','prepared_at','request_digest','report_digest'],as_dict=True)
    if prior:
        if prior.request_digest!=request_digest or prior.report_digest!=actual:frappe.throw('同一报告请求编号不能准备不同内容。')
        return dict(report=value,report_digest=actual,event=prior.name,prepared_at=str(prior.prepared_at),prepared_by=frappe.session.user,reused=True)
    with screening_operation('assessment-report'):
        event=frappe.get_doc(dict(doctype=EVENT,anchor=name,actor=frappe.session.user,prepared_at=now_datetime(),report_kind=kind,scope=scope,metric=integer(metric),report_digest=actual,identity_digest=digest([value['patient'],value['company']]),sources_json=canonical(sources),request_key=key,request_digest=request_digest)).insert(ignore_permissions=True)
    return dict(report=value,report_digest=actual,event=event.name,prepared_at=str(event.prepared_at),prepared_by=event.actor,reused=False)

@business_whitelist(methods=['POST'])
def get_history(name,page_number=1):
    event_access();anchor,_,_,_=read(name,complete=False);number=checked(page,page_number)
    p=person(anchor.patient,mode=None);identity=digest([dict(id=p.name,name=p.patient_name,name_at_assignment=anchor.patient_name),anchor.company]);cache={}
    rows=frappe.get_all(EVENT,filters={'anchor':anchor.name},fields=['name','actor','prepared_at','report_kind','scope','metric','report_digest','identity_digest','sources_json'],order_by='creation desc,name desc',limit_start=(number-1)*20,limit_page_length=21)
    for row in rows[:20]:
        refs=json.loads(row.pop('sources_json'))
        row['source_changed']=row.pop('identity_digest')!=identity
        for item in refs:
            if item['name'] not in cache:cache[item['name']]=read(item['name'])
            doc,current,_,_=cache[item['name']]
            if doc.patient!=anchor.patient or doc.company!=anchor.company:A._deny()
            if current['record_digest']!=item['record_digest'] or digest(current.get('episode_source'))!=item['episode_digest']:row['source_changed']=True
        row['source_count']=len(refs)
    return dict(events=rows[:20],page=number,has_more=len(rows)>20,notice='只记录已准备的报告内容，不证明已实际打印、保存PDF或对外发送。')

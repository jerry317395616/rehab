"""Independently reviewed exchange formats and frozen, previewed CSV packages.

No network submission is implemented. A generated/downloaded package is not
an external receipt, acknowledgement, or proof of regulatory acceptance.
"""
from rehab.function_access import business_whitelist
import base64
import csv
import hashlib
import io
import json
import zipfile
import frappe
from frappe.utils import now_datetime
from rehab import quality_api as qa
from rehab.assessment_rules import digest
from rehab.knowledge_permissions import reviewer
from rehab.knowledge_rules import confirmation
from rehab.permissions import is_manager
from rehab.protocol_api import actor_lock,checked,request_key,version
from rehab.protocol_permissions import fields_allowed
from rehab.quality_discovery_api import check_company
from rehab.quality_exchange_models import package_value,report_snapshot
from rehab.quality_exchange_permissions import permission,sources_readable
from rehab.quality_exchange_rules import PROFILE,EVENT,PACKAGE,normalize,normalize_batch,normalize_packages,render,validate
from rehab.quality_permissions import reader,writer
from rehab.quality_rules import REPORT
from rehab.screening_api import atomic
from rehab.screening_rules import canonical,screening_operation,text

FORMAT_FIELDS={'company','reference_report','definition_digest','format_json','format_digest','status','created_by','reviewed_by','reviewed_at','review_note','active_key','request_key','request_digest'}
PACKAGE_FIELDS={'company','format','report','format_digest','report_digest','data_digest','created_by','generated_at','request_key','request_digest'}
EVENT_FIELDS={'format','package','actor','event_time','action','reason','format_digest','package_digest'}

def require(dt,fields):
    if not fields_allowed(dt,fields):frappe.throw('缺少交换格式、来源或审计所需字段权限。',frappe.PermissionError)

def save(doc):
    with screening_operation('quality_exchange'):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc

def event(doc,action,reason,package=None):
    require(EVENT,EVENT_FIELDS)
    save(frappe.get_doc(dict(doctype=EVENT,format=doc.name,package=package.name if package else None,
        actor=frappe.session.user,event_time=now_datetime(),action=action,reason=reason,format_digest=doc.format_digest,
        package_digest=package.data_digest if package else None)))

def read(dt,name,lock=False):
    if dt not in (PROFILE,PACKAGE) or not reader() or not sources_readable(frappe.session.user):frappe.throw('无权访问交换格式或完整来源。',frappe.PermissionError)
    require(dt,FORMAT_FIELDS if dt==PROFILE else PACKAGE_FIELDS)
    doc=frappe.get_doc(dt,checked(text,name,'编号',140),for_update=lock);doc.check_permission('read')
    if not permission(doc,'read'):frappe.throw('无权访问该交换记录及其原始报表。',frappe.PermissionError)
    if dt==PROFILE:
        reference=qa.read(REPORT,doc.reference_report)
        definition=json.loads(reference.definition_json);value=json.loads(doc.format_json)
        if digest(definition)!=doc.definition_digest or digest(value)!=doc.format_digest or canonical(value)!=doc.format_json or checked(validate,value,doc.company,doc.reference_report,definition)!=value:
            frappe.throw('交换格式或参考指标定义摘要不一致。')
    return doc

def current_reference(doc,lock=False):
    reference=qa.read(REPORT,doc.reference_report,lock);qa.export_report(reference.name)
    if reference.company!=doc.company or reference.definition_digest!=doc.definition_digest:frappe.throw('参考报表或指标定义已变化。')
    return reference

def current_pair(format_name,report_name,lock=False):
    fmt=read(PROFILE,format_name,lock)
    if fmt.status!='Approved':frappe.throw('交换格式未审核或已撤回。')
    reference=current_reference(fmt,lock);report=qa.read(REPORT,report_name,lock);qa.export_report(report.name)
    if report.company!=fmt.company or report.definition_digest!=fmt.definition_digest:frappe.throw('报表机构或指标定义与审核格式不一致。')
    value=package_value(fmt,report)
    return fmt,reference,report,value

def preview_data(fmt,report,value):
    raw=base64.b64decode(value['csv_base64'],validate=True);sha=hashlib.sha256(raw).hexdigest()
    fingerprint=digest([fmt.format_digest,report.content_digest,sha,value['manifest']])
    rows=list(csv.reader(io.StringIO(raw.decode('utf-8-sig'))))
    return dict(format=fmt.name,report=report.name,sha256=sha,preview_digest=fingerprint,headers=rows[0],rows=rows[1:11],
                total_rows=len(rows)-1,omitted=value['manifest']['omitted'],scope_note=value['manifest']['scope_note'],
                note='未连接任何监管平台；格式与目标编码须由医院核验，未列入的指标不会导出。')

@business_whitelist()
def options(reference_report):
    if not writer():frappe.throw('当前账号不能编制交换格式。',frappe.PermissionError)
    report=qa.read(REPORT,reference_report);qa.export_report(report.name);definition=json.loads(report.definition_json)
    return dict(company=report.company,report=report.name,start=str(report.period_start),end=str(report.period_end),
        version=report.catalog_version,definition_digest=report.definition_digest,
        metrics=[dict(code=m['code'],title=m['title'],unit=m['unit']) for m in definition['metrics']])

@business_whitelist()
def list_formats(company):
    check_company(company);require(PROFILE,FORMAT_FIELDS-{'format_json','request_key','request_digest'})
    return frappe.get_list(PROFILE,filters={'company':company},fields=['name','reference_report','status','created_by','reviewed_by','reviewed_at','format_digest','modified'],order_by='creation desc,name desc',limit_page_length=200)

@business_whitelist()
def get_format(name):
    doc=read(PROFILE,name);require(EVENT,EVENT_FIELDS);value=json.loads(doc.format_json)
    definition=json.loads(qa.read(REPORT,doc.reference_report).definition_json)
    return dict(format={k:doc.get(k) for k in ('name','company','reference_report','status','created_by','reviewed_by','reviewed_at','review_note','format_digest','modified')},
        definition=value,omitted=[dict(code=m['code'],title=m['title']) for m in definition['metrics'] if m['code'] not in value['metric_map']],
        events=frappe.get_list(EVENT,filters={'format':doc.name},fields=['actor','event_time','action','reason','package','package_digest'],order_by='creation desc',limit_page_length=100),
        can_review=bool(doc.status=='Pending Review' and writer() and reviewer() and doc.created_by!=frappe.session.user),
        can_withdraw=bool(doc.status=='Approved' and writer() and (is_manager() or doc.reviewed_by==frappe.session.user)))

@business_whitelist(methods=['POST'])
@atomic
def create_format(reference_report,content,request_id):
    if not writer():frappe.throw('当前账号不能编制交换格式。',frappe.PermissionError)
    require(PROFILE,FORMAT_FIELDS);require(EVENT,EVENT_FIELDS);actor_lock()
    report=qa.read(REPORT,reference_report,True);qa.export_report(report.name)
    definition=json.loads(report.definition_json);value=checked(normalize,content,report.company,report.name,definition)
    if not value['valid_from']<=str(report.period_start)<=str(report.period_end)<=value['valid_to']:frappe.throw('参考报表期间须在格式适用期内。')
    key=request_key('quality-exchange-format',request_id);payload=digest([report.name,value])
    prior=frappe.db.get_value(PROFILE,{'request_key':key},['name','request_digest'],as_dict=True)
    if prior:
        if prior.request_digest!=payload:frappe.throw('请求编号已用于其他格式。')
        return get_format(prior.name)
    doc=save(frappe.get_doc(dict(doctype=PROFILE,company=report.company,reference_report=report.name,definition_digest=report.definition_digest,
        format_json=canonical(value),format_digest=digest(value),status='Pending Review',created_by=frappe.session.user,request_key=key,request_digest=payload)))
    event(doc,'Created','待独立审核字段、目标编码和适用范围。');return get_format(doc.name)

@business_whitelist(methods=['POST'])
@atomic
def review_format(name,expected_modified,action,reason,source_confirmed=False,fields_confirmed=False,scope_confirmed=False):
    if action not in ('approve','reject','withdraw'):frappe.throw('交换格式操作无效。')
    actor_lock();doc=read(PROFILE,name,True);version(doc,expected_modified);reason=checked(text,reason,'审核说明',2000)
    if action in ('approve','reject'):
        if not writer() or not reviewer() or doc.created_by==frappe.session.user or doc.status!='Pending Review':frappe.throw('须由独立临床审核人审核交换格式。',frappe.PermissionError)
        if action=='approve':
            if not all(checked(confirmation,x,'交换格式审核确认') for x in (source_confirmed,fields_confirmed,scope_confirmed)):frappe.throw('须确认来源、字段和指标范围。')
            current_reference(doc,True);value=json.loads(doc.format_json)
            frappe.db.sql('select name from tabCompany where name=%s for update nowait',(doc.company,))
            key=digest([doc.company,value['destination'],value['title'],doc.definition_digest])
            if frappe.db.sql(f'select name from `tab{PROFILE}` where active_key=%s for update',(key,)):frappe.throw('同一机构已有该有效格式，请先撤回原版。')
            doc.status='Approved';doc.active_key=key
        else:doc.status='Rejected'
        doc.reviewed_by=frappe.session.user;doc.reviewed_at=now_datetime();doc.review_note=reason
    else:
        if doc.status!='Approved' or not writer() or not (is_manager() or doc.reviewed_by==frappe.session.user):frappe.throw('当前账号不能撤回交换格式。',frappe.PermissionError)
        doc.status='Withdrawn';doc.active_key=None;doc.review_note=reason
    save(doc);event(doc,action,reason[:120]);return get_format(doc.name)

@business_whitelist(methods=['POST'])
def preview(format,report):
    fmt,_,source,value=current_pair(format,report)
    return preview_data(fmt,source,value)

@business_whitelist(methods=['POST'])
@atomic
def generate(format,report,expected_preview_digest,confirmed,request_id):
    if not writer():frappe.throw('当前账号不能生成交换包。',frappe.PermissionError)
    if not checked(confirmation,confirmed,'交换格式和未映射范围'):frappe.throw('须确认目标格式、编码和未映射范围。')
    require(PACKAGE,PACKAGE_FIELDS);require(EVENT,EVENT_FIELDS);actor_lock()
    fmt,_,source,value=current_pair(format,report,True);view=preview_data(fmt,source,value)
    if view['preview_digest']!=checked(text,expected_preview_digest,'预览摘要',64):frappe.throw('预览或来源已变化，请重新预览。')
    key=request_key('quality-exchange-package',request_id);payload=digest([fmt.name,source.name,view['preview_digest']])
    prior=frappe.db.get_value(PACKAGE,{'request_key':key},['name','request_digest'],as_dict=True)
    if prior:
        if prior.request_digest!=payload:frappe.throw('请求编号已用于其他交换数据。')
        return get_package(prior.name)
    encoded=canonical(value)
    if len(encoded.encode('utf-8'))>6*1024*1024:frappe.throw('交换包超过大小限制，请缩小来源报表。')
    doc=save(frappe.get_doc(dict(doctype=PACKAGE,company=fmt.company,format=fmt.name,report=source.name,format_digest=fmt.format_digest,
        report_digest=source.content_digest,data_json=encoded,data_digest=digest(value),created_by=frappe.session.user,generated_at=now_datetime(),request_key=key,request_digest=payload)))
    event(fmt,'Generated','仅生成院内交换数据；未发送或取得外部回执。',doc);return get_package(doc.name)

@business_whitelist(methods=['POST'])
@atomic
def generate_batch(format,items,confirmed):
    if not writer():frappe.throw('当前账号不能生成交换包。',frappe.PermissionError)
    if not checked(confirmation,confirmed,'交换格式和未映射范围'):frappe.throw('须确认每份报表的目标格式、编码和未映射范围。')
    selected=checked(normalize_batch,items);actor_lock();packages=[]
    for item in selected:
        result=generate(format,item['report'],item['expected_preview_digest'],True,item['request_id'])
        packages.append(result['package'])
    return dict(packages=packages,count=len(packages),note='整批已生成或复用院内交换包；未发送至监管平台。')

@business_whitelist()
def get_package(name):
    doc=read(PACKAGE,name);fmt=read(PROFILE,doc.format)
    return dict(package={k:doc.get(k) for k in ('name','company','format','report','format_digest','report_digest','data_digest','created_by','generated_at')},
        format_status=fmt.status,note='生成不等于已上报；下载前会重新核验当前来源及格式。')

@business_whitelist()
def list_packages(company):
    check_company(company);require(PACKAGE,PACKAGE_FIELDS)
    return frappe.get_list(PACKAGE,filters={'company':company},fields=['name','format','report','data_digest','created_by','generated_at'],order_by='creation desc,name desc',limit_page_length=200)

@business_whitelist(methods=['POST'])
@atomic
def download(name):
    actor_lock();doc=read(PACKAGE,name,True);fmt,_,source,current=current_pair(doc.format,doc.report,True)
    value=json.loads(doc.data_json)
    if digest(value)!=doc.data_digest or canonical(value)!=doc.data_json or current!=value or doc.report_digest!=source.content_digest or doc.format_digest!=fmt.format_digest:
        frappe.throw('交换包或其当前来源摘要不一致。')
    view=preview_data(fmt,source,value);event(fmt,'Downloaded','下载院内交换数据；未发送或取得外部回执。',doc)
    return dict(filename='rehab-quality-exchange.csv',content=value['csv_base64'],sha256=view['sha256'],omitted=view['omitted'],note=view['note'])

@business_whitelist(methods=['POST'])
@atomic
def download_batch(packages):
    names=checked(normalize_packages,packages);actor_lock();files=[];total=0;expected=None
    for name in names:
        doc=read(PACKAGE,name,True);identity=(doc.company,doc.format)
        if expected is not None and identity!=expected:frappe.throw('同一批下载须属于同一机构和已审核交换格式。')
        expected=identity;result=download(name);raw=base64.b64decode(result['content'],validate=True);total+=len(raw)
        if total>8*1024*1024:frappe.throw('批量交换数据超过8 MiB，请分批下载。')
        files.append(dict(package=name,report=doc.report,format=doc.format,filename=f'quality-{len(files)+1:02d}.csv',sha256=result['sha256'],omitted=result['omitted'],raw=raw))
    manifest=dict(schema='rehab-quality-exchange-batch-v1',note='院内数据包，未发送或取得监管平台回执。',files=[{k:v for k,v in item.items() if k!='raw'} for item in files])
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        for item in files:archive.writestr(item['filename'],item['raw'])
        archive.writestr('manifest.json',canonical(manifest).encode('utf-8'))
    raw=out.getvalue()
    if len(raw)>10*1024*1024:frappe.throw('批量交换压缩包超过10 MiB，请分批下载。')
    return dict(filename='rehab-quality-exchange-batch.zip',content=base64.b64encode(raw).decode('ascii'),sha256=hashlib.sha256(raw).hexdigest(),files=manifest['files'],note=manifest['note'])

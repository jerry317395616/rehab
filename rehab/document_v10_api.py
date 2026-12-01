"""V10 document and quality workflows with source-bound, auditable commands."""
from rehab.function_access import business_whitelist
import importlib,json
import frappe
from frappe.utils import nowdate,now_datetime,get_system_timezone
from rehab import document_v10_store as S
from rehab.document_v10_models import controlled
from rehab.clinical_v8_rules import object_value
from rehab.assessment_rules import digest
from rehab.patient_portal_rules import canonical,page as page_rule
from rehab.patient_v7_policy import request_id
from rehab.protocol_api import actor_lock,checked
from rehab.screening_api import atomic

MODULES={'01':'documents','02':'signing','03':'quality','04':'rectification','05':'metrics'}
def module(menu):
    if menu not in MODULES:frappe.throw('文书与质控菜单无效。')
    return importlib.import_module('rehab.document_v10_'+MODULES[menu])

@business_whitelist(allow_guest=True,methods=['GET'])
def bootstrap():
    from rehab.treatment_v9_api import bootstrap as previous
    result=previous()
    result['capabilities']['document_modules']=list(MODULES) if result['capabilities'].get('patient_modules') and not frappe.conf.get('rehab_document_frontend_disabled') else []
    result['version']='v10-documents-20261106'
    return result

@business_whitelist(methods=['POST'])
def options(patient='',encounter='',episode=''):
    S.access()
    from rehab.clinical_v8_api import options as previous
    result=previous(patient,encounter,episode)
    result['capabilities'].update(quality=S.manager() or S.clinical(),archive=S.manager(),export=S.manager())
    result['now']=str(now_datetime());result['date']=nowdate();result['timezone']=get_system_timezone()
    return result

@business_whitelist(methods=['POST'])
def directory(company,search='',selected=''):
    from rehab.clinical_v8_api import directory as previous
    return previous(company,search,selected)

@business_whitelist(methods=['POST'])
def source_options(patient,encounter,episode='',kind=''):
    from rehab.document_v10_sources import source_options as read
    with S.queue_cache():return read(patient,encounter,episode)

@business_whitelist(methods=['POST'])
def queue(menu,filters=None,page=1,page_size=20):
    S.access()
    from rehab.document_v10_document_rules import document_page_size
    size=checked(document_page_size,page_size)
    with S.queue_cache():return S.plain(module(menu).queue(checked(object_value,frappe.parse_json(filters) or {}),checked(page_rule,page),**({'page_size':size} if menu=='01' else {})))

@business_whitelist(methods=['POST'])
def detail(menu,name,episode=''):
    S.access()
    with S.queue_cache():return S.plain(module(menu).detail(S.V.ident(name),**({'episode':episode} if menu in ('01','02') else {})))

@business_whitelist(methods=['POST'])
def preview(menu,action,data):
    S.access()
    with S.queue_cache():return S.plain(module(menu).preview(action,checked(object_value,frappe.parse_json(data) or {})))

def receipt_for(doc):
    S.verify_refs(json.loads(doc.refs_json))
    return dict(json.loads(doc.receipt_json),request_id=doc.request_id,found=True,operation=doc.name)

@business_whitelist(methods=['POST'])
def receipt(request):
    S.access();request=checked(request_id,request)
    name=frappe.db.get_value(S.OP,{'actor':frappe.session.user,'request_id':request},'name')
    return receipt_for(frappe.get_doc(S.OP,name)) if name else dict(found=False,request_id=request)

@business_whitelist(methods=['POST'])
@atomic
def command(action,request,data):
    S.access()
    if not S.can_write():S.deny('当前只读岗位不能修改文书与质控业务。')
    handlers=[module(menu) for menu in MODULES if action in getattr(module(menu),'ACTIONS',set())]
    if len(handlers)!=1:frappe.throw('文书与质控操作无效。')
    request=checked(request_id,request);data=checked(object_value,frappe.parse_json(data));actor_lock()
    signature=digest([action,data]);old=frappe.db.get_value(S.OP,{'actor':frappe.session.user,'request_id':request},['name','request_digest'],as_dict=True)
    if old:
        if old.request_digest!=signature:frappe.throw('同一请求不能更改业务对象或内容。')
        return receipt_for(frappe.get_doc(S.OP,old.name))
    result,refs,extra=handlers[0].command(action,data,request)
    result=S.plain(result);refs=S.plain(refs);extra=S.plain(extra or {})
    if not refs:S.deny('未提供可重新核验的原业务回执。')
    S.verify_refs(refs)
    with controlled():
        doc=frappe.get_doc(dict(doctype=S.OP,actor=frappe.session.user,request_id=request,action=action,request_digest=signature,
            target=result.get('name'),patient=extra.get('patient') or None,encounter_key=extra.get('encounter') or None,
            refs_json=canonical(refs),receipt_json=canonical(dict(result,message=result.get('message') or '本次办理已保存，请核对原始业务回执。')),extra_json=canonical(extra))).insert(ignore_permissions=True)
    return receipt_for(doc)

@business_whitelist(methods=['POST'])
def history(name):
    doc=S.read(name)
    names=frappe.get_all(S.RECORD,filters={'root_record':doc.root_record},pluck='name',order_by='revision desc',limit_page_length=101)
    if len(names)>100:frappe.throw('版本过多，请按原业务编号申请审计。')
    return dict(versions=[dict(S.public(S.read(n)),events=S.history(S.read(n))) for n in names])

@business_whitelist(methods=['GET'])
def download_package(name):
    from rehab.document_v10_metrics import download_package as download
    result=download(name);frappe.db.commit();return result

@business_whitelist(methods=['GET'])
def download_report(name):
    from rehab.document_v10_metrics import download_report as download
    result=download(name);frappe.db.commit();return result

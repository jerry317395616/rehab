"""V11 administration read models; original sources and authority stay authoritative."""
import json
from pathlib import Path
import frappe
from frappe.utils import cint
from rehab import admin_api as A
from rehab.admin_policy import RECORD, EVENT, KINDS, canonical
from rehab.admin_sources import SOURCES, ALLOWED, display_users

RECORD_DATASETS = {
    'role_profiles': ['role_profile'], 'temporary_access': ['temporary_access'],
    'cover_access': ['cover_access'], 'grant_records': ['temporary_access','cover_access','export_permission'],
    'qualifications': ['qualification'], 'identity_corrections': ['identity'],
    'code_relations': ['code_mapping'], 'dictionary_changes': ['dictionary','dictionary_import','code_mapping'],
    'rules': ['rule'], 'connections': ['connection'], 'protocol_tests': ['protocol_test'],
    'migrations': ['migration'], 'security_checks': ['security_check'],
    'security_issues': ['security_issue'], 'export_requests': ['export_request'],
    'incidents': ['incident'], 'inspections': ['inspection'],
    'backup_inventory': ['backup_policy'], 'restore_drills': ['restore_drill'],
    'releases': ['release'], 'handovers': ['handover'],
}

def plain(value):
    return json.loads(frappe.as_json(value))

def definition(module,view):
    A.section(module)
    if not isinstance(view,str):frappe.throw('页面编号无效。')
    menus=json.loads(Path(__file__).with_name('admin_catalog.json').read_text(encoding='utf-8'))
    menu=next(m for m in menus if m['module']==module)
    found=next((s for s in menu['states'] if s['id']==view),None)
    if not found:frappe.throw('所选页面不属于当前功能。')
    return found

def structured_rows(value):
    if isinstance(value,list):return [dict(row) if isinstance(row,dict) else {'value':row} for row in value]
    if isinstance(value,dict):return [dict(field=k,value=v) for k,v in value.items()]
    return []

def record_datasets(doc):
    projected=A.project(doc);data=projected['data'];result=projected['result']
    rows=frappe.get_all(EVENT,filters={'record':doc.name},fields=['name','action','actor','request_id','note','creation'],order_by='creation desc',limit_page_length=100)
    for row in rows:display_users(row)
    datasets={
        'events':rows,'context':[{ 'field':key,'value':value } for key,value in {**data,'name':doc.name,'status':doc.status,'revision':doc.revision}.items() if not isinstance(value,(list,dict))],
        'matrix':data.get('matrix') or [], 'checks':data.get('checks') or [],
        'preview':result.get('preview') or result.get('rows') or [],
        'evidence':result.get('attachments') or [],
        'protocol_tests':data.get('test_results') or [],
        'release_approvals':[dict(slot=k,**v) for k,v in (result.get('plan_approvals') or {}).items()],
        'execution_checks':structured_rows(result.get('execution') or result.get('feedback') or {}),
        'rollback_checks':structured_rows(result.get('rollback') or {}),
        'receipts':structured_rows(result.get('activation') or {}),
        'sources':structured_rows(result.get('sources') or []),
        'impact':result.get('impact',{}).get('tasks',[]) if isinstance(result.get('impact'),dict) else result.get('impact',[]),
    }
    from rehab import admin_v11_commands as C
    if hasattr(C,'datasets'):datasets.update(C.datasets(doc,A.authority(doc.module_code,company=doc.company)) or {})
    if doc.module_code in {'04','05'}:
        from rehab.admin_v11_integrations import datasets as integration_datasets
        datasets.update(integration_datasets(doc))
    return projected,datasets

def capabilities(projected,a):
    if not projected:return dict(save=True,copy=False)
    status=projected['status'];kind=projected['kind'];user=a['user'];data=projected['data']
    actual_reviewer=projected.get('reviewer')==user and user not in {projected.get('created_by'),projected.get('last_edited_by')}
    if kind=='release':actual_reviewer=user in {data.get('business_approver'),data.get('it_approver')} and user!=projected.get('created_by')
    own=projected.get('assigned_to')==user
    return dict(save=bool(projected.get('can_edit')),submit=bool(projected.get('can_edit')),
                approve=status=='Pending Review' and actual_reviewer,
                return_=status in {'Pending Review','Pending Verification'} and actual_reviewer,
                activate=status=='Approved',revoke=status in {'Approved','Active','In Progress'},
                start=status in {'Approved','Active'} and (own or not projected.get('assigned_to')),
                feedback=status=='In Progress' and own,
                verify=status=='Pending Verification' and user not in {projected.get('created_by'),projected.get('assigned_to')},
                preview=status in {'Draft','Returned'},simulate=status in {'Draft','Returned'},copy=True)

@frappe.whitelist(methods=['GET'])
def workspace(module,view,record=None,native=None,source=None,dataset='rows',mode='native',kinds=None,status=None,search='',company=None,department=None,page=1):
    spec=definition(module,view);a=A.authority(module,company=company)
    page=max(1,min(cint(page),10000));payload=dict(module=module,mode=mode,search=search,page=page,page_size=20,company=company,department=department,status=status,kinds=kinds)
    if dataset in RECORD_DATASETS:
        selected=RECORD_DATASETS[dataset]
        if any(KINDS.get(k)!=module for k in selected):A.deny('数据范围不属于当前管理功能。')
        payload.update(mode='records',kinds=selected)
    elif dataset=='events':payload['mode']='events'
    elif dataset in ALLOWED[module]:payload.update(mode='native',source=dataset)
    elif source:payload['source']=source
    listing=A.list_records(**payload)
    value=None;native_value=None;datasets={'rows':listing['rows'],dataset:listing['rows']}
    if record:
        A.identifier(record)
        doc=frappe.get_doc(RECORD,record)
        if doc.module_code!=module:A.deny('当前对象不属于本模块。')
        value,related=record_datasets(doc);datasets.update(related)
    if native:
        if record:A.deny('不能同时载入两个不同来源对象。')
        if source not in ALLOWED[module]:A.deny('当前原生对象来源无效。')
        native_value=A.detail(native,module,source)['native']
        display_users(native_value)
        datasets['context']=structured_rows(native_value)
        from rehab import admin_v11_commands as C
        if hasattr(C,'native_data'):datasets.update(C.native_data(source,native,a) or {})
        if source=='roles':datasets['matrix']=A.role_matrix(native)['permissions']
        if source=='staff':datasets['impact']=A.impact(native,company)['tasks']
    if module in {'04','05'}:
        from rehab.admin_v11_integrations import source_datasets
        datasets.update(source_datasets(module,source,native_value,company,department))
    return plain(dict(version='v11-admin',view=spec['id'],listing=listing,record=value,native=native_value,
                      datasets=datasets,capabilities=capabilities(value,a),notice=listing.get('notice'),
                      source_context=dict(record=record,native=native,source=source)))

@frappe.whitelist(methods=['POST'])
@A.atomic
def copy_version(module,name,expected_version,request_id):
    A.authority(A.section(module),True);doc=frappe.get_doc(RECORD,name,for_update=True);A.project(doc)
    if doc.module_code!=module or str(doc.modified)!=str(expected_version):frappe.throw('来源版本已变化，请重新核对。')
    data=A.parsed(doc.data_json,{})
    data['title']=str(data.get('title') or doc.title)[:125]+' · 新版本'
    data['source_record']=doc.name;data['source_version']=str(doc.modified)
    # Never carry signatures, prior approvals or output grants into a new version.
    return A.command(module,doc.kind,'save',request_id,data=data)

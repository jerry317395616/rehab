"""V11 administration read models; original sources and authority stay authoritative."""
from rehab.function_access import business_whitelist
import json
import uuid
from pathlib import Path
import frappe
from frappe.utils import cint
from rehab import admin_api as A
from rehab.admin_policy import RECORD, EVENT, COMMAND, KINDS, canonical, digest, safe_payload
from rehab.admin_sources import SOURCES, ALLOWED, display_users

RECORD_DATASETS = {
    'role_profiles': ['role_profile'], 'temporary_access': ['temporary_access'],
    'cover_access': ['cover_access'], 'grant_records': ['temporary_access','cover_access','export_permission'],
    'qualifications': ['qualification'], 'identity_corrections': ['identity'],
    'code_relations': ['code_mapping'], 'dictionary_changes': ['dictionary','dictionary_import','code_mapping'],
    'rules': ['rule'], 'connections': ['connection'], 'protocol_tests': ['protocol_test'],
    'migrations': ['migration'], 'security_checks': ['security_check'],
    'security_issues': ['security_issue'], 'remote_sessions': ['remote_session'], 'export_requests': ['export_request'],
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
    if doc.module_code in {'06','07'}:
        from rehab.admin_v11_operations import datasets as operations_datasets
        datasets.update(operations_datasets(doc))
    return projected,datasets

def capabilities(projected,a):
    if a.get('review_only'):
        permitted=bool(projected and projected.get('reviewer')==a['user'] and a['user'] not in {projected.get('created_by'),projected.get('last_edited_by')} and projected.get('status')=='Pending Review')
        return dict(save=False,submit=False,approve=permitted,return_=permitted,activate=False,assign=False,revoke=False,start=False,feedback=False,verify=False,preview=False,simulate=False,copy=False)
    if not projected:return dict(save=True,copy=False)
    status=projected['status'];kind=projected['kind'];user=a['user'];data=projected['data']
    actual_reviewer=projected.get('reviewer')==user and user not in {projected.get('created_by'),projected.get('last_edited_by')}
    if kind=='release':actual_reviewer=user in {data.get('business_approver'),data.get('it_approver')} and user!=projected.get('created_by')
    own=projected.get('assigned_to')==user
    return dict(save=bool(projected.get('can_edit')),submit=bool(projected.get('can_edit')),
                approve=status=='Pending Review' and actual_reviewer,
                return_=status in {'Pending Review','Pending Verification'} and actual_reviewer,
                activate=status=='Approved' and (projected.get('module')!='02' or a['admin']),revoke=status in {'Approved','Active','In Progress'} and (projected.get('module')!='02' or a['admin']),
                start=status in {'Approved','Active'} and (own or not projected.get('assigned_to')),
                feedback=status=='In Progress' and own,
                verify=status=='Pending Verification' and user not in {projected.get('created_by'),projected.get('assigned_to')},
                preview=status in {'Draft','Returned'},simulate=status in {'Draft','Returned'},copy=True)

@business_whitelist(methods=['GET'])
@A.validated
def workspace(module,view,record=None,native=None,source=None,dataset='rows',mode='native',kinds=None,status=None,search='',company=None,department=None,page=1,actor=None,starts_on=None,ends_on=None):
    spec=definition(module,view);a=A.authority(module,company=company)
    page=max(1,min(cint(page),10000));payload=dict(module=module,mode=mode,search=search,page=page,page_size=20,company=company,department=department,status=status,kinds=kinds)
    if isinstance(dataset,str) and dataset.startswith('rules:'):
        payload.update(mode='records',kinds=['rule'],domain=dataset.split(':',1)[1])
    elif isinstance(dataset,str) and dataset.startswith('records:'):
        selected=dataset.split(':',1)[1]
        if KINDS.get(selected)!=module:A.deny('数据范围不属于当前管理功能。')
        payload.update(mode='records',kinds=[selected])
    elif dataset in RECORD_DATASETS:
        selected=RECORD_DATASETS[dataset]
        if any(KINDS.get(k)!=module for k in selected):A.deny('数据范围不属于当前管理功能。')
        payload.update(mode='records',kinds=selected)
    elif dataset=='events':payload['mode']='events'
    elif dataset in ALLOWED[module]:payload.update(mode='native',source=dataset)
    elif source:payload['source']=source
    if a.get('review_only'):
        if native:A.deny('审核岗位不能浏览原生权限目录。')
        payload.update(mode='records');payload.pop('source',None)
    if module=='06' and payload.get('source') in {'admin_events','audit_outputs'} and payload['mode']=='native':
        from rehab.admin_v11_audit import listing as audit_listing
        listing=audit_listing(payload['source'],search,page,20,company,department,status,actor,starts_on,ends_on)
    else:listing=A.list_records(**payload,actor=actor,starts_on=starts_on,ends_on=ends_on)
    enrich_listing(listing,module)
    value=None;native_value=None;datasets={'rows':listing['rows'],dataset:listing['rows']}
    if record:
        A.identifier(record)
        doc=frappe.get_doc(RECORD,record)
        if doc.module_code!=module:A.deny('当前对象不属于本模块。')
        value,related=record_datasets(doc);datasets.update(related)
    if native:
        if record:A.deny('不能同时载入两个不同来源对象。')
        if source not in ALLOWED[module]:A.deny('当前原生对象来源无效。')
        if source in {'admin_events','audit_outputs'}:
            from rehab.admin_v11_audit import read as read_audit,datasets as audit_datasets
            native_value=read_audit(source,native)
            datasets.update(audit_datasets(source,native))
        else:native_value=A.detail(native,module,source)['native']
        display_users(native_value)
        datasets['context']=structured_rows(native_value)
        from rehab import admin_v11_commands as C
        if module in {'01','02','03'} and hasattr(C,'native_data'):datasets.update(C.native_data(source,native,a) or {})
        if source=='roles':datasets['matrix']=[dict(**row,doctype=row['parent']) for row in A.role_matrix(native)['permissions']]
        if source=='staff':datasets['impact']=A.impact(native,company)['tasks']
        if source=='activity_logs':
            from rehab.admin_v11_audit import datasets as audit_datasets
            datasets.update(audit_datasets(source,native))
            native_value.update(source_name=native,event_time=native_value.get('creation'),actor_name=native_value.get('user_name'))
    if module in {'04','05'}:
        from rehab.admin_v11_integrations import source_datasets
        datasets.update(source_datasets(module,source,native_value,company,department))
    caps=capabilities(value,a)
    from rehab.admin_demo_scope import demo_company, project_datasets
    if value and demo_company(value['company']):
        project_datasets(value,datasets)
        caps.update(activate=False,assign=False,revoke=False)
        if value['kind']=='rule' and value['data'].get('domain')=='筛查':caps.update(submit=False,approve=False)
    return plain(dict(version='v11-admin',view=spec['id'],listing=listing,record=value,native=native_value,
                      datasets=datasets,capabilities=caps,notice=listing.get('notice'),
                      source_context=dict(record=record,native=native,source=source)))


def enrich_listing(listing,module):
    """Only selected, authorized rows are enriched; never return the full draft payload."""
    allowed={'domain','scope','system','position','output_type','operation','source_system','target_doctype','severity'}
    for row in listing['rows']:
        if row.get('kind') in KINDS:
            if row.get('_source') and row['_source']!=RECORD:continue
            value=A.project(frappe.get_doc(RECORD,row['name']))
            row['_source']=RECORD
            for key in allowed:
                item=value['data'].get(key)
                if isinstance(item,(str,int,float,bool)):row[key]=item
            row['responsibility']=value.get('assigned_to_name') or ''
            if value.get('runtime_status'):row['runtime_status']=value['runtime_status']
            continue
        if module=='01' and row.get('_source')=='Healthcare Practitioner':
            doc=frappe.get_doc('Healthcare Practitioner',row['name']);doc.check_permission('read')
            employee=doc.get('employee')
            if employee and frappe.has_permission('Employee','read',doc=employee):
                row['position']=frappe.db.get_value('Employee',employee,'designation') or ''
            if doc.get('user_id') and frappe.has_permission('Rehab Therapy Team','read'):
                teams=frappe.get_list('Rehab Therapy Team',filters={'enabled':1},fields=['name','team_name'],page_length=501)
                permitted={team.name:team.team_name for team in teams}
                if permitted:
                    from frappe.utils import today
                    members=frappe.get_all('Rehab Therapy Team Member',filters={'parent':['in',list(permitted)],'therapist':doc.user_id,'valid_from':['<=',today()]},or_filters=[['valid_to','is','not set'],['valid_to','>=',today()]],fields=['parent'],limit_page_length=501)
                    row['team_name']='、'.join(sorted({permitted[x.parent] for x in members}))
            row['qualification_status']='按项目与执行时点核验'

@business_whitelist(methods=['POST'])
@A.atomic
def copy_version(module,name,expected_version,request_id):
    A.authority(A.section(module),True);doc=frappe.get_doc(RECORD,name,for_update=True);A.project(doc)
    if doc.module_code!=module or str(doc.modified)!=str(expected_version):frappe.throw('来源版本已变化，请重新核对。')
    data=A.parsed(doc.data_json,{})
    data['title']=str(data.get('title') or doc.title)[:125]+' · 新版本'
    data['source_record']=doc.name;data['source_version']=str(doc.modified)
    if doc.kind=='role_profile':data.pop('role_code',None)
    # Never carry signatures, prior approvals or output grants into a new version.
    return A.command(module,doc.kind,'save',request_id,data=data)


@business_whitelist(methods=['POST'])
@A.atomic
def original_request(source,name,expected_version,action,request_id,extra=None):
    """Query the exact original object; never turn transport failure into a retry."""
    a=A.authority('05',True)
    A.identifier(name)
    if source not in ALLOWED['05'] or action not in {'query_receipt','retry'}:
        A.deny('原请求的来源或操作无效。')
    try:uuid.UUID(str(request_id))
    except (ValueError,TypeError,AttributeError):frappe.throw('操作请求号无效。')
    extra=A.parsed(extra,{})
    try:safe_payload(extra)
    except ValueError as error:frappe.throw(str(error))
    from rehab.admin_v11_integrations import read_native,native_command
    # Check access and exact version even when returning a previously stored receipt.
    original=read_native(source,name,expected_version)
    if not expected_version:frappe.throw('请重新载入来源版本后处理。')
    frappe.db.sql('select name from tabUser where name=%s for update',(a['user'],))
    key=digest([a['user'],request_id])
    payload_digest=digest(dict(source=source,name=name,expected_version=expected_version,action=action,extra=extra))
    if frappe.db.exists(COMMAND,key):
        saved=frappe.get_doc(COMMAND,key)
        if saved.request_digest!=payload_digest:frappe.throw('同一请求号不能用于不同原请求或内容。')
        return A.parsed(saved.receipt_json)
    result=native_command(source,name,str(original.modified),action,extra,a)
    status='NotConfigured' if result.get('provider_status')=='NotConfigured' else 'Queried'
    receipt=dict(success=True,status=status,request_id=request_id,
        original_context=dict(source=source,name=name,version=str(original.modified)),
        message=result.get('notice') or '已核对原请求，未新建业务操作。',result=result)
    A.save_doc(frappe.get_doc(dict(doctype=COMMAND,name=key,actor=a['user'],request_id=request_id,
        request_digest=payload_digest,receipt_json=canonical(receipt))))
    return plain(receipt)

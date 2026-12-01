from rehab.function_access import business_whitelist
import csv,io,json,traceback,uuid
import frappe
from frappe.utils import now_datetime
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.permissions import is_manager
from rehab.knowledge_permissions import reviewer
from rehab.knowledge_rules import confirmation,text
from rehab.protocol_api import actor_lock,checked,request_key,version
from rehab.protocol_permissions import fields_allowed
from rehab.screening_api import atomic
from rehab.screening_rules import canonical,screening_operation
from rehab.quality_permissions import reader,writer,scope
from rehab.quality_case_rules import CASE
from rehab.quality_catalog import VARIABLES
from rehab.quality_data_rules import LEDGER,DATASET,EVENT,RESOURCES,resource_content,period,new_data,snapshot_digest,ready,report_content
from rehab.quality_data_permissions import permission

RESOURCE_FIELDS=['name','company','period_start','period_end','basis','status','created_by','last_edited_by','reviewer','reviewed_by','reviewed_at','review_note','correction_of','content_digest','modified']
DATA_FIELDS=['name','company','department','period_start','period_end','mode','actor','status','review_status','reviewer','reviewed_by','reviewed_at','review_note','resource_ledger','coverage_reference','requested_at','finished_at','data_digest','error_note','modified']

def access():
    if not reader():frappe.throw('仅授权质控人员可以访问资源及冻结队列。',frappe.PermissionError)

def save(doc):
    with screening_operation('quality-data'):doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc

def read(dt,name,lock=False):
    access();name=checked(text,name,'编号',140);doc=frappe.get_doc(dt,name,for_update=lock);doc.check_permission('read')
    required=set(RESOURCE_FIELDS if dt==LEDGER else DATA_FIELDS)|({'content_json'} if dt==LEDGER else set())
    if not permission(doc,'read') or not fields_allowed(dt,required):frappe.throw('缺少记录或其完整字段、原始来源的当前读取权限。',frappe.PermissionError)
    return doc

def event(doc,action,reason):save(frappe.get_doc(dict(doctype=EVENT,reference_type=doc.doctype,reference_name=doc.name,actor=frappe.session.user,action=action,reason=reason,event_time=now_datetime(),digest=doc.get('content_digest') or doc.get('data_digest'))))

def assign_resource(doc,value):
    c=checked(resource_content,value);doc.content_json=canonical(c);doc.content_digest=digest(c);doc.period_start=c['start'];doc.period_end=c['end'];doc.basis=c['basis']

@business_whitelist()
def get_options(company=None):
    access();people=[]
    if company and not _visible_link('Company',company):frappe.throw('无权读取所选机构。',frappe.PermissionError)
    if company and writer():
        for row in frappe.get_all('User',filters={'enabled':1,'user_type':'System User'},fields=['name','full_name'],limit_page_length=5000):
            if reviewer(row.name) and _visible_link('Company',company,row.name):people.append(row)
    return dict(companies=frappe.get_list('Company',fields=['name'],limit_page_length=500),variables=VARIABLES,resource_fields=RESOURCES,can_resources=bool(is_manager() and writer()),can_request=writer(),reviewers=people)

@business_whitelist()
def get_resource(name):
    doc=read(LEDGER,name);own=doc.created_by==frappe.session.user or is_manager()
    return dict(resource={k:doc.get(k) for k in RESOURCE_FIELDS},content=json.loads(doc.content_json),
        can_edit=doc.status=='Draft' and writer() and is_manager() and own,can_recall=doc.status=='In Review' and writer() and own,
        can_review=doc.status=='In Review' and doc.reviewer==frappe.session.user and reviewer() and frappe.session.user not in (doc.created_by,doc.last_edited_by),
        can_withdraw=doc.status=='Verified' and writer() and (own or doc.reviewed_by==frappe.session.user),can_copy=bool(is_manager() and writer() and doc.status in ('Verified','Superseded','Withdrawn')))

@business_whitelist()
def get_resources(company=None,page=1):
    access();page=checked(int,page)
    if not 1<=page<=10000:frappe.throw('页码无效。')
    rows=frappe.get_list(LEDGER,filters={'company':company} if company else {},fields=RESOURCE_FIELDS,order_by='period_end desc,creation desc',limit_start=(page-1)*20,limit_page_length=21)
    return dict(resources=rows[:20],page=page,has_more=len(rows)>20)

@business_whitelist(methods=['POST'])
@atomic
def create_resource(company,content,request_id,correction_of=None):
    access()
    if not writer() or not is_manager() or not _visible_link('Company',company):frappe.throw('须由授权管理者维护机构期间资源台账。',frappe.PermissionError)
    actor_lock();c=checked(resource_content,content);key=request_key('quality-resources',request_id);payload=digest([company,c,correction_of])
    old=frappe.db.get_value(LEDGER,{'request_key':key},['name','request_digest'],as_dict=True)
    if old:
        if old.request_digest!=payload:frappe.throw('该请求编号已用于其他资源量。')
        return get_resource(old.name)
    if correction_of:
        old=read(LEDGER,correction_of);before=json.loads(old.content_json)
        if old.company!=company or old.status not in ('Verified','Superseded','Withdrawn') or any(before[k]!=c[k] for k in ('start','end','basis')):frappe.throw('修订只能引用同机构、期间和口径的归档资源版。')
    doc=frappe.get_doc(dict(doctype=LEDGER,company=company,status='Draft',created_by=frappe.session.user,last_edited_by=frappe.session.user,correction_of=correction_of,request_key=key,request_digest=payload))
    assign_resource(doc,c);save(doc);event(doc,'Created','建立期间资源台账；不根据排班或系统账号推测注册医护人数。');return get_resource(doc.name)

@business_whitelist(methods=['POST'])
@atomic
def update_resource(name,expected_modified,content):
    actor_lock();doc=read(LEDGER,name,True);version(doc,expected_modified)
    if not get_resource(name)['can_edit']:frappe.throw('当前资源版不能编辑。',frappe.PermissionError)
    c=checked(resource_content,content)
    if doc.correction_of:
        before=json.loads(read(LEDGER,doc.correction_of).content_json)
        if any(before[k]!=c[k] for k in ('start','end','basis')):frappe.throw('修订不能改变资源期间和口径。')
    assign_resource(doc,c);doc.last_edited_by=frappe.session.user;save(doc);event(doc,'Edited','更新未提交资源台账。');return get_resource(name)

@business_whitelist(methods=['POST'])
@atomic
def change_resource(name,expected_modified,action,reason,assigned_reviewer=None,confirmed=False):
    actor_lock();doc=read(LEDGER,name,True);version(doc,expected_modified);reason=checked(text,reason,'核验说明',2000);caps=get_resource(name)
    if action=='submit' and caps['can_edit']:
        if any(r['value'] is None for r in json.loads(doc.content_json)['variables'].values()):frappe.throw('资源量须完整，不能把未知替代为零。')
        if assigned_reviewer in (doc.created_by,doc.last_edited_by) or not reviewer(assigned_reviewer) or not _visible_link(LEDGER,name,assigned_reviewer):frappe.throw('须指定独立且具有当前范围权限的临床审核人。')
        doc.status='In Review';doc.reviewer=assigned_reviewer;doc.review_requested_at=now_datetime();doc.review_cycle=uuid.uuid4().hex
    elif action in ('verify','return') and caps['can_review']:
        if action=='verify':
            if not checked(confirmation,confirmed,'同期床位和人员资质来源'):frappe.throw('须核对床位口径、注册与专门从业医师、护士及治疗师的期间来源。')
            c=json.loads(doc.content_json);key=digest([doc.company,c['start'],c['end'],c['basis']]);frappe.db.sql('select name from tabCompany where name=%s for update nowait',(doc.company,))
            old=frappe.db.get_value(LEDGER,{'active_key':key},'name')
            if old:
                if old!=doc.correction_of:frappe.throw('同期间及口径已有有效台账，须从原版修订。')
                previous=read(LEDGER,old,True);previous.status='Superseded';previous.active_key=None;save(previous);event(previous,'Superseded','经独立核验的新资源版已发布。')
            doc.status='Verified';doc.active_key=key;doc.reviewed_by=frappe.session.user;doc.reviewed_at=now_datetime()
        else:doc.status='Draft';doc.reviewer=None
    elif action=='recall' and caps['can_recall']:doc.status='Draft';doc.reviewer=None
    elif action=='withdraw' and caps['can_withdraw']:doc.status='Withdrawn';doc.active_key=None
    else:frappe.throw('当前状态或权限不允许此资源操作。',frappe.PermissionError)
    doc.review_note=reason;save(doc);event(doc,action,reason);return get_resource(name)

@business_whitelist(methods=['POST'])
@atomic
def request_dataset(company,start,end,mode,department=None,resource_ledger=None,coverage_reference='',request_id=None):
    access();checked(period,start,end)
    if not writer() or not scope(company,department):frappe.throw('无权请求该机构或科室的数据集。',frappe.PermissionError)
    if mode not in ('Admissions','Discharges'):frappe.throw('队列口径无效。')
    coverage_reference=checked(text,coverage_reference,'全院台账覆盖核对依据',1500,False)
    if resource_ledger:
        ledger=read(LEDGER,resource_ledger)
        if ledger.company!=company or str(ledger.period_start)!=start or str(ledger.period_end)!=end or ledger.status!='Verified':frappe.throw('须引用同机构及完全相同期间的有效核验资源台账。')
    actor_lock();key=request_key('quality-dataset',request_id);payload=digest([company,start,end,mode,department or '',resource_ledger,coverage_reference]);prior=frappe.db.get_value(DATASET,{'request_key':key},['name','request_digest'],as_dict=True)
    if prior:
        if prior.request_digest!=payload:frappe.throw('该采集请求已用于其他范围或来源。')
        return get_dataset(prior.name)
    doc=save(frappe.get_doc(dict(doctype=DATASET,company=company,department=department,period_start=start,period_end=end,mode=mode,actor=frappe.session.user,status='Queued',review_status='Draft',resource_ledger=resource_ledger,coverage_reference=coverage_reference,requested_at=now_datetime(),refs_json=canonical(dict(admissions=[],cases=[])),request_key=key,request_digest=payload)))
    if frappe.conf.get('disable_async'):build_dataset(doc.name)
    else:frappe.enqueue('rehab.quality_data_api.build_dataset',name=doc.name,queue=frappe.conf.get('rehab_quality_queue') or 'long',timeout=1800,enqueue_after_commit=True,job_id='rehab-quality-data-'+doc.name)
    return get_dataset(doc.name)

def build_dataset(name):
    from rehab import quality_case_api as cases
    from rehab.quality_data_sources import population,snapshots,active_cases
    original=frappe.session.user;doc=frappe.get_doc(DATASET,name,for_update=True)
    if doc.status!='Queued':return
    point='quality_dataset_build';frappe.db.savepoint(point)
    try:
        frappe.set_user(doc.actor);read(DATASET,name);at=now_datetime();start=str(doc.period_start);end=str(doc.period_end)
        visible=population(doc.company,start,end,doc.mode,doc.department,at);raw=population(doc.company,start,end,doc.mode,doc.department,at,visible=False)
        native=snapshots(visible);active=active_cases(list(native));rows=[];refs=dict(admissions=[],cases=[])
        for n,s in native.items():
            row=dict(admission=n,patient=s['patient'],admission_snapshot=s,values={},case_snapshot=None,source_stale=False)
            if n in active:
                case=cases.read(active[n].name);stale=not cases.current(case);row['source_stale']=stale
                row['case_snapshot']=dict(name=case.name,content_digest=case.content_digest,source_digest=case.source_digest,content=json.loads(case.content_json),source=json.loads(case.source_json),values=json.loads(case.result_json))
                if not stale:row['values']=json.loads(case.result_json)
                refs['cases'].append(dict(name=case.name,patient=case.patient,company=case.company))
            rows.append(row);refs['admissions'].append({k:s[k] for k in ('name','patient','company','department')})
        resource=None
        if doc.resource_ledger:
            ledger=read(LEDGER,doc.resource_ledger)
            if ledger.status!='Verified' or ledger.company!=doc.company or str(ledger.period_start)!=start or str(ledger.period_end)!=end:frappe.throw('资源台账在采集期间失效。')
            resource={**json.loads(ledger.content_json),'name':ledger.name,'content_digest':ledger.content_digest,'reviewed_by':ledger.reviewed_by,'reviewed_at':str(ledger.reviewed_at)}
        data=new_data(doc.company,start,end,doc.mode,doc.department,at,rows,resource,doc.coverage_reference,raw==len(visible))
        doc.data_json=canonical(data);doc.refs_json=canonical(refs);doc.data_digest=snapshot_digest(data,refs)
        if len(doc.data_json.encode())>25*1024*1024:frappe.throw('数据集超过25 MiB，请缩小期间或科室。')
        doc.status='Completed';doc.finished_at=now_datetime();save(doc)
        if not permission(doc,'read'):frappe.throw('采集期间原始来源权限发生变化。',frappe.PermissionError)
        event(doc,'Captured','冻结完整可见队列与病例版本；完整采集不代表全院覆盖已核验。')
    except Exception as error:
        frappe.db.rollback(save_point=point);doc=frappe.get_doc(DATASET,name,for_update=True)
        frappe.log_error(title='Rehab quality dataset failed',message=type(error).__name__+'\n'+''.join(traceback.format_tb(error.__traceback__)))
        doc.status='Failed';doc.finished_at=now_datetime();doc.error_note='采集未完成，请核对病例、资源及原始权限后重新请求。';save(doc)
    finally:frappe.set_user(original)

def data_of(doc):
    if doc.status!='Completed':frappe.throw('队列尚未完整采集。')
    data=json.loads(doc.data_json)
    if snapshot_digest(data,json.loads(doc.refs_json))!=doc.data_digest:frappe.throw('冻结数据集摘要不一致。')
    return data

@business_whitelist()
def get_dataset(name,page=1):
    doc=read(DATASET,name);page=checked(int,page)
    if not 1<=page<=10000:frappe.throw('页码无效。')
    out=dict(dataset={k:doc.get(k) for k in DATA_FIELDS},page=page,has_more=False,rows=[],summary=None,ready=False)
    if doc.status=='Completed':
        data=data_of(doc);out.update(rows=data['rows'][(page-1)*30:page*30],has_more=len(data['rows'])>page*30,summary=data['summary'],complete_scope=data['complete_scope'],as_of=data['as_of'],ready=ready(data))
    elif doc.status=='Queued':
        from frappe.utils.background_jobs import get_job_status
        status=get_job_status('rehab-quality-data-'+doc.name);out['worker_status']=str(status.value if hasattr(status,'value') else status or 'Not yet queued or unavailable')
    own=doc.actor==frappe.session.user or is_manager();out.update(can_submit=bool(own and writer() and doc.status=='Completed' and doc.review_status in ('Draft','Returned') and out['ready']),
        can_review=doc.status=='Completed' and doc.review_status=='In Review' and doc.reviewer==frappe.session.user and reviewer() and doc.actor!=frappe.session.user,
        can_recall=doc.review_status=='In Review' and writer() and own,can_withdraw=doc.review_status=='Approved' and writer() and (own or doc.reviewed_by==frappe.session.user))
    return out

@business_whitelist(methods=['POST'])
def missing_operands(name,operand,page=1):
    from rehab.quality_data_rules import missing_operand_rows
    doc=read(DATASET,name);data=data_of(doc);page=checked(int,page)
    result=checked(missing_operand_rows,data['rows'],operand,page)
    if result['patient_count']!=data['summary']['variables'][operand]['unknown']:
        frappe.throw('冻结数据集的缺失明细与汇总不一致，须重新采集核对。')
    return dict(**result,data_digest=doc.data_digest,as_of=data['as_of'])


@business_whitelist()
def get_datasets(company=None,page=1):
    access();page=checked(int,page)
    if not 1<=page<=10000:frappe.throw('页码无效。')
    rows=frappe.get_list(DATASET,filters={'company':company} if company else {},fields=DATA_FIELDS,order_by='creation desc',limit_start=(page-1)*20,limit_page_length=21)
    return dict(datasets=rows[:20],page=page,has_more=len(rows)>20)

@business_whitelist(methods=['POST'])
def check_dataset(name):
    from rehab.quality_data_sources import source_state
    doc=read(DATASET,name);data=data_of(doc);state=source_state(doc,data)
    return dict(name=name,state=state,data_digest=doc.data_digest,checked_at=str(now_datetime()),ready=ready(data) and state=='Current')

def require_ready(name):
    doc=read(DATASET,name);data=data_of(doc)
    if doc.review_status!='Approved' or not ready(data) or check_dataset(name)['state']!='Current':frappe.throw('源数据集尚未核验完整或原始依据已变化，请重新采集、审核。')
    return doc,data

@business_whitelist(methods=['POST'])
@atomic
def change_dataset(name,expected_modified,action,reason,assigned_reviewer=None,coverage_confirmed=False,definitions_confirmed=False):
    actor_lock();doc=read(DATASET,name,True);version(doc,expected_modified);reason=checked(text,reason,'数据集核验说明',2000);caps=get_dataset(name);data=data_of(doc)
    if action=='submit' and caps['can_submit']:
        if assigned_reviewer==doc.actor or not reviewer(assigned_reviewer) or not _visible_link(DATASET,name,assigned_reviewer):frappe.throw('须指定独立且可读取全队列来源的临床审核人。')
        if not check_dataset(name)['ready']:frappe.throw('来源已变化或仍有缺失，不能提交完整数据集。')
        doc.review_status='In Review';doc.reviewer=assigned_reviewer;doc.review_requested_at=now_datetime();doc.review_cycle=uuid.uuid4().hex
    elif action in ('approve','return') and caps['can_review']:
        if action=='approve':
            if not checked(confirmation,coverage_confirmed,'全院覆盖与资源台账') or not checked(confirmation,definitions_confirmed,'队列、编码及临床判据适用性') or not check_dataset(name)['ready']:frappe.throw('须核对全院台账覆盖、资源期间、病例判据、队列口径和全部当前来源。')
            doc.review_status='Approved';doc.reviewed_by=frappe.session.user;doc.reviewed_at=now_datetime()
        else:doc.review_status='Returned';doc.reviewer=None
    elif action=='recall' and caps['can_recall']:doc.review_status='Draft';doc.reviewer=None
    elif action=='withdraw' and caps['can_withdraw']:doc.review_status='Withdrawn'
    else:frappe.throw('当前状态或权限不允许此数据集操作。',frappe.PermissionError)
    doc.review_note=reason;save(doc);event(doc,action,reason);return get_dataset(name)

@business_whitelist()
def get_history(reference_type,name):
    if reference_type not in (LEDGER,DATASET):frappe.throw('记录类型无效。')
    read(reference_type,name);return frappe.get_list(EVENT,filters={'reference_type':reference_type,'reference_name':name},fields=['actor','action','reason','event_time','digest'],order_by='creation desc',limit_page_length=100)

@business_whitelist(methods=['POST'])
def export_dataset_page(name,page=1):
    if not all(frappe.has_permission(dt,'export') for dt in ('Patient','Inpatient Record')):frappe.throw('台账须有原生患者和住院导出权限。',frappe.PermissionError)
    result=get_dataset(name,page);doc=result['dataset']
    if doc['status']!='Completed':frappe.throw('采集尚未完成。')
    stream=io.StringIO(newline='');out=csv.writer(stream)
    if int(page)==1:out.writerow(['数据集','摘要','患者','住院号','采集科室','病例版','病例来源过期','病例结果JSON'])
    for r in result['rows']:
        cells=[name,doc['data_digest'],r['patient'],r['admission'],r['admission_snapshot']['department'],(r['case_snapshot'] or {}).get('name',''),r['source_stale'],canonical(r['values'])]
        out.writerow(["'"+str(x) if str(x).lstrip().startswith(('=','+','-','@','\t','\r')) else str(x) for x in cells])
    return dict(content=stream.getvalue(),data_digest=doc['data_digest'],has_more=result['has_more'],admissions=result['summary']['admissions'])

@business_whitelist(methods=['POST'])
@atomic
def create_report_from_dataset(name,request_id,correction_of=None,operand_mapping=None):
    from rehab import quality_api as qa
    from rehab.quality_rules import REPORT
    access()
    if not writer():frappe.throw('审计只读账号不能建立报表。',frappe.PermissionError)
    actor_lock();dataset,data=require_ready(name);key=request_key('quality-source-report',request_id);payload=digest([name,correction_of,operand_mapping] if operand_mapping else [name,correction_of])
    prior=frappe.db.get_value(REPORT,{'request_key':key},['name','request_digest'],as_dict=True)
    if prior:
        if prior.request_digest!=payload:frappe.throw('该请求编号已用于其他来源。')
        return qa.get_report(prior.name)
    mapping_doc=None;catalog_doc=None;definition=data['definition'];mapping_value=None
    if operand_mapping:
        from rehab.quality_mapping_api import require_usable
        from rehab.quality_mapping_rules import mapped_report_content
        mapping_doc,catalog_doc,definition,mapping_value=require_usable(operand_mapping,dataset.company,str(dataset.period_start),str(dataset.period_end),data,True)
        content=checked(mapped_report_content,data,name,dataset.data_digest,mapping_doc.name,mapping_value,catalog_doc.name,definition)
    else:content=report_content(data,name,dataset.data_digest)
    if correction_of:
        original=qa.read(REPORT,correction_of);before=json.loads(original.content_json)
        if not original.source_dataset or original.company!=dataset.company or original.status not in ('Approved','Superseded','Withdrawn') or (original.operand_mapping or '')!=(operand_mapping or '') or any(before[k]!=content[k] for k in ('start','end','scope','basis','catalog_version')):frappe.throw('须使用同机构、期间、映射及口径的新冻结数据集修订原来源报表。')
    doc=frappe.get_doc(dict(doctype=REPORT,company=dataset.company,department=None,status='Draft',created_by=frappe.session.user,last_edited_by=frappe.session.user,
        source_dataset=name,correction_of=correction_of,catalog=catalog_doc.name if catalog_doc else None,operand_mapping=mapping_doc.name if mapping_doc else None,
        mapping_json=canonical(mapping_value) if mapping_value else None,mapping_digest=digest(mapping_value) if mapping_value else None,
        definition_json=canonical(definition),definition_digest=digest(definition),request_key=key,request_digest=payload))
    qa.assign_content(doc,content);qa.save(doc);qa.event(doc,'Created','从核验冻结数据集及已审核映射建立，原始量不可手工覆盖。' if mapping_doc else '从核验冻结数据集建立，原始量不可手工覆盖。');return qa.get_report(doc.name)

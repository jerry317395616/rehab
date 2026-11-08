"""Actual-date ledger, independently reviewed amendments and authorized output."""
import base64,csv,html,io,json
from collections import Counter
from urllib.parse import quote
import frappe
from frappe.utils import now_datetime,nowdate,getdate,get_datetime
from rehab import treatment_v9_store as S,execution_api as E,treatment_workstation_api as W
from rehab.assessment_rules import digest
from rehab.patient_portal_rules import canonical
from rehab.protocol_api import version
from rehab.treatment_v9_rules import text,quantity,independent_review,export_fields

ACTIONS={'record_revision_save','record_revision_submit','record_revision_review','record_export','record_signature_request'}
LABELS={'name':'执行编号','task':'原任务编号','patient':'患者编码','patient_name':'患者姓名','encounter':'本次就诊','episode':'康复疗程',
        'therapy_type':'治疗项目','actor_name':'实际执行人','status':'实际执行状态','actual_start':'实际开始','actual_end':'实际结束',
        'recorded_at':'录入时间','amount':'实际量','unit':'单位','result':'实际结果','reaction':'患者反应','reason':'未完成原因'}

def source_record(doc):
    """A named independent reviewer may read only the explicitly assigned original."""
    task=frappe.get_doc('Rehab Treatment Task',doc.source_name)
    order=frappe.get_doc('Rehab Order',task.rehab_order)
    if frappe.session.user not in (doc.author,doc.reviewer):return S.source('Rehab Treatment Task',task.name)
    from rehab.interruption_api import base
    if not base(task,order):S.deny('原患者、医嘱或治疗字段授权已变化。')
    if frappe.session.user==doc.reviewer and not S.clinical():S.deny('当前复核岗位授权已变化。')
    from rehab.treatment_hold_rules import order_encounter
    key=order_encounter(order);S.context(task.patient,key,doc.patient_episode)
    return task,order,key

def optional(fn):
    messages=list(getattr(frappe.local,'message_log',[]) or [])
    try:return fn()
    except frappe.PermissionError:return None
    finally:frappe.local.message_log=messages

def facts(task):
    _,order,key=S.source('Rehab Treatment Task',task.name)
    run=E.by_task(task)
    value=S.plain(E.public(run)) if run else None
    records=[]
    from rehab.care_api import read_record
    from rehab.care_workbench_api import BODY
    from rehab.project_tcm import snapshot_label
    if S.V.P.allowed('Rehab Clinical Record',BODY):
        names=frappe.get_list('Rehab Clinical Record',filters={'treatment_task':task.name},pluck='name',limit_page_length=101,order_by='creation,name')
        if len(names)>100:frappe.throw('本任务临床记录过多，请按原始编号核对。')
        for name in names:
            r=optional(lambda:read_record(name))
            if r:records.append(dict(name=r.name,status=r.status,revision=r.get('revision') or 1,actual_start=str(r.actual_start) if r.actual_start else None,
                actual_end=str(r.actual_end) if r.actual_end else None,outcome=r.outcome,recorded_by_name=W.staff_name(r.recorded_by),recorded_at=str(r.creation),modified=str(r.modified),
                tcm=snapshot_label(json.loads(r.schema_snapshot),r.company) if r.kind=='TCM' else None))
    # Legacy records remain available as historical original sources. Their presence never fabricates an online check.
    if not value and records:
        r=next((r for r in records if r['status']=='Submitted'),records[0])
        value=dict(name=r['name'],status=r['status'],actual_start=r['actual_start'],actual_end=r['actual_end'],recorded_at=r['recorded_at'],
                   actor_name=r['recorded_by_name'],amount=None,unit=None,result=r['outcome'],source='Rehab Clinical Record',online_identity_verified=False)
    if not value and task.get('therapy_session'):
        original=optional(lambda:S.V.P.readable_document('Therapy Session',task.therapy_session))
        required={'start_date','start_time','duration','practitioner','rehab_treatment_task','patient','company','therapy_type','rehab_order','docstatus'}
        if original and S.V.P.allowed('Therapy Session',required):
            if any(original.get(k)!=task.get(k) for k in ('patient','company','therapy_type','rehab_order')) or original.rehab_treatment_task!=task.name:S.deny('原治疗记录关联不一致。')
            from datetime import timedelta
            start=get_datetime(str(original.start_date)+' '+str(original.start_time))
            actor=S.V.quietly(lambda:S.V.P.readable_document('Healthcare Practitioner',original.practitioner))
            value=dict(name=original.name,status='Submitted' if original.docstatus==1 else 'Draft',actual_start=str(start),actual_end=str(start+timedelta(minutes=float(original.duration or 0))),
                recorded_at=str(original.creation),actor_name=actor.practitioner_name if actor and S.V.P.allowed('Healthcare Practitioner',{'practitioner_name'}) else '姓名待核对',
                amount=None,unit=None,result='原生治疗记录，实际项目量未结构化登记',source='Therapy Session',online_identity_verified=False)
            records.append(dict(name=original.name,status=value['status'],revision=1,source='Therapy Session'))
    return order,key,run,value,records

def candidate_tasks(filters):
    start=str(getdate(filters.get('starts_on') or filters.get('date') or nowdate()))
    end=str(getdate(filters.get('ends_on') or start))
    if end<start or (getdate(end)-getdate(start)).days>365:frappe.throw('请选择不超过366天的台账日期范围。')
    basis=filters.get('time_basis','actual')
    if basis not in ('actual','recorded'):frappe.throw('统计时间口径无效。')
    low=start+' 00:00:00';high=end+' 23:59:59.999999';names=set()
    for dt,field,key in [('Rehab Treatment Execution','actual_start' if basis=='actual' else 'recorded_at','treatment_task'),
                         ('Rehab Clinical Record','actual_start' if basis=='actual' else 'creation','treatment_task'),
                         ('Therapy Session','start_date' if basis=='actual' else 'creation','rehab_treatment_task')]:
        criteria={field:['between',[start,end] if dt=='Therapy Session' and basis=='actual' else [low,high]]}
        for f in ('patient','company'):
            if filters.get(f):criteria[f]=S.V.ident(filters[f])
        rows=frappe.get_all(dt,filters=criteria,pluck=key,limit_page_length=2001)
        if len(rows)>2000:frappe.throw('执行来源超过2000条，请缩小日期或患者范围。')
        names.update(n for n in rows if n)
    criteria={'starts_at':['between',[low,high]],'status':['in',['Not Completed','Cancelled']]}
    if filters.get('patient'):criteria['patient']=filters['patient']
    rows=frappe.get_list('Rehab Treatment Task',filters=criteria,pluck='name',limit_page_length=2001)
    if len(rows)>2000:frappe.throw('未完成任务过多，请缩小日期范围。')
    names.update(rows)
    return names,start,end,basis

def ledger(filters):
    names,start,end,basis=candidate_tasks(filters);rows=[]
    episode_orders=None
    if filters.get('patient_episode'):
        if not filters.get('patient') or not filters.get('encounter'):frappe.throw('按疗程查询须明确患者与本次就诊。')
        from rehab.patient_episode_api import selected_sources
        episode_orders=selected_sources(filters['patient_episode'],filters['patient'],filters['encounter'])['sources']['orders']
    term=S.rule(text,filters.get('search',''),'检索词',False,100).casefold()
    actor_term=S.rule(text,filters.get('actor_search',''),'执行人',False,80).casefold()
    therapy_term=S.rule(text,filters.get('therapy_search',''),'治疗项目',False,100).casefold()
    for name in sorted(names):
        task=optional(lambda:S.scheduling._read(name))
        if not task:continue
        value=optional(lambda:facts(task))
        if value is None:continue
        order,key,run,actual,records=value
        if filters.get('encounter') and key!=filters['encounter'] or episode_orders is not None and task.rehab_order not in episode_orders:continue
        if filters.get('company') and task.company!=filters['company']:continue
        if filters.get('therapy_type') and task.therapy_type!=filters['therapy_type']:continue
        if therapy_term and therapy_term not in task.therapy_type.casefold():continue
        if actor_term and actor_term not in str((actual or {}).get('actor_name') or W.staff_name(task.assigned_to)).casefold():continue
        if filters.get('status') and (actual or {}).get('status',task.status)!=filters['status']:continue
        if actual:
            date=(actual.get('actual_start') if basis=='actual' else actual.get('recorded_at')) or ''
            if not start<=str(date)[:10]<=end:continue
        reason=task.get('close_reason') or ''
        if run and run.status=='Interrupted':
            from rehab.interruption_api import get_state
            interrupted=optional(lambda:get_state(task.name))
            reason=(interrupted or {}).get('handoff',{}).get('reason') if (interrupted or {}).get('handoff') else ''
        row=dict(name=task.name,task=task.name,execution=(actual or {}).get('name'),patient=task.patient,patient_name=task.patient_name,
                 encounter=key,encounter_key=key,episode=run.episode if run else '',therapy_type=task.therapy_type,company=task.company,
                 status=(actual or {}).get('status') or task.status,reason=reason or ('原因缺失待补齐' if task.status=='Not Completed' or run and run.status=='Interrupted' else ''),task_status=task.status,
                 **{k:(actual or {}).get(k) for k in ('actual_start','actual_end','recorded_at','amount','unit','actor_name','result','reaction')})
        if term and term not in ' '.join(str(row.get(k) or '') for k in ('patient','patient_name','name','execution')).casefold():continue
        row['source_stamp']=digest([str(task.modified),str(run.modified) if run else '',
                                    [{k:v for k,v in record.items() if k!='tcm'} for record in records]])
        row['tcm']=record_tcm(records)
        rows.append(row)
    return sorted(rows,key=lambda r:(r.get('actual_start') or '',r['name']),reverse=True)


def record_tcm(records):
    return next((r['tcm'] for status in ('Submitted','Draft') for r in records
                 if r['status']==status and r.get('tcm')),None)

def queue(filters,page):
    view=filters.get('view','all')
    if view=='revisions':
        rows=S.records(['RecordAmendment','LateEntry'],filters,limit=2000)['rows']
        start=str(getdate(filters.get('starts_on') or filters.get('date') or nowdate()));end=str(getdate(filters.get('ends_on') or start))
        if end<start or (getdate(end)-getdate(start)).days>365:frappe.throw('请选择不超过366天的台账日期范围。')
        basis=filters.get('time_basis','actual')
        if basis not in ('actual','recorded'):frappe.throw('统计时间口径无效。')
        term=S.rule(text,filters.get('search',''),'检索词',False,100).casefold()
        actor_term=S.rule(text,filters.get('actor_search',''),'执行人',False,80).casefold()
        therapy_term=S.rule(text,filters.get('therapy_search',''),'治疗项目',False,100).casefold()
        selected=[]
        for row in rows:
            original,_,_=source_record(S.read(row['name']));content=row['content']
            actual=content.get('actual_start') or content.get('occurred_at')
            at=actual if basis=='actual' else row['creation']
            if not at or not start<=str(at)[:10]<=end:continue
            if actor_term and actor_term not in row.get('author_name','').casefold():continue
            if therapy_term and therapy_term not in original.therapy_type.casefold():continue
            if filters.get('therapy_type') and original.therapy_type!=filters['therapy_type']:continue
            if term and term not in ' '.join(str(row.get(k) or '') for k in ('patient','patient_name','name','source_name')).casefold():continue
            row.update(record=row['name'],name=row['source_name'],task=row['source_name'],therapy_type=original.therapy_type,
                actual_start=actual,actual_end=content.get('actual_end'),recorded_at=row['creation'],actor_name=row['author_name'],amount=content.get('amount'),unit=content.get('unit'))
            selected.append(row)
        return dict(rows=selected[(page-1)*20:page*20],total=len(selected),page=page,has_more=page*20<len(selected),time_basis='补记按实际发生日期或录入日期分别查询，原执行不重复计数。')
    if view not in ('all','ledger','history','incomplete'):frappe.throw('执行台账视图无效。')
    rows=ledger(filters)
    incomplete=[r for r in rows if r['status']=='Interrupted' or r['task_status']=='Not Completed']
    groups=Counter(r['reason'] for r in incomplete)
    if view=='incomplete':rows=incomplete
    if filters.get('reason'):rows=[r for r in rows if r['reason']==filters['reason']]
    return dict(rows=rows[(page-1)*20:page*20],total=len(rows),page=page,has_more=page*20<len(rows),
        summary=[dict(name=k,reason=k,count=v) for k,v in groups.items()],incomplete_count=len(incomplete),
        time_basis='按'+('实际发生日期' if filters.get('time_basis','actual')=='actual' else '录入日期')+'统计；取消预约不计实际未治疗，缺失原因单列。')

def detail(name):
    supplemental=None
    if frappe.db.exists(S.RECORD,{'name':name,'kind':['in',['RecordAmendment','LateEntry']]}):
        supplemental=S.read(name);name=supplemental.source_name
        task,order,_=source_record(supplemental)
        from rehab.transfer_rules import source_scope
        with source_scope(frappe.session.user,task.patient,task.company,order.name,[task.name]):return detail(name)
    value=W.get_task(name);task=S.scheduling._read(name)
    order,key,run,actual,records=facts(task)
    value['task']['assigned_to_name']=value['responsible_name']
    value['order']=S.order_header(order)
    timeline=[]
    def event(title,at,actor='',reference=''):
        if at:timeline.append(dict(title=title,event_time=str(at),actor_name=W.staff_name(actor) if actor else '',name=reference))
    event('预约保存',task.creation,task.scheduled_by,task.name);event('本人领取任务',task.accepted_at,task.accepted_by)
    if run:
        for label,field in [('实际开始','actual_start'),('开始录入','recorded_at'),('实际结束','actual_end'),('结束录入','ended_recorded_at')]:event(label,run.get(field),run.actor,run.name)
    for r in records:event('原始临床文书录入',r.get('recorded_at'),reference=r['name'])
    revisions=S.records(['RecordAmendment','LateEntry'],{'source_doctype':'Rehab Treatment Task','source_name':name},limit=100)['rows']
    for row in revisions:
        doc=S.read(row['name']);row['events']=S.history(doc);row['can_edit']=doc.author==frappe.session.user and doc.status in ('Draft','Returned');row['can_review']=doc.reviewer==frappe.session.user and S.clinical() and doc.status=='Pending Review'
        row['impact']=dict(rows=[dict(name='原始执行',current='原值持续保留',after='独立补记版本'),dict(name='费用',current='原流水持续保留',after='待费用岗位核对' if row['content'].get('correct_amount') else '不改动')])
        event('补记录入',doc.creation,doc.author,doc.name);event('专业复核',doc.reviewed_at,doc.reviewer,doc.name)
    documents=None
    if run and run.status=='Ended':
        from rehab.execution_document_api import get_state
        documents=optional(lambda:get_state(name))
    receipts=[dict(kind='execution',title='实际执行',name=(actual or {}).get('name'),status=(actual or {}).get('status') or '尚无执行',occurred_at=(actual or {}).get('actual_end'),received_at=(actual or {}).get('recorded_at'))]
    for kind,title in [('signature','本人签署与验签'),('archive','医院正式归档'),('fee','HIS费用回执')]:
        receipts.append(dict(kind=kind,title=title,name=None,status='待核实',occurred_at=None,received_at=None))
    from rehab.treatment_v9_fees import current
    intent=current(name)
    if intent:receipts.append(dict(kind='local_fee_intent',title='本地费用核对意图（未计费）',name=intent['name'],status=intent['status'],occurred_at=intent['content']['actual_end'],received_at=intent['creation']))
    if documents:
        doc=documents.get('document')
        if doc:receipts[1].update(name=doc['name'],status='已采集未验签' if doc.get('parties') and any(p.get('captured_at') for p in doc['parties']) else '待本人签署')
        for bill in documents.get('local_bills',[]):receipts.append(dict(kind='local_bill',title='本地费用来源',name=bill.get('name'),status=bill.get('status') or '可调阅原单',occurred_at=bill.get('posting_date')))
    result=dict(value)
    result.update(execution=actual,records=records,record_tcm=record_tcm(records),timeline=sorted(timeline,key=lambda x:x['event_time']),receipts=receipts,revisions=revisions,
                  encounter_key=key,patient_episode=run.episode if run else value.get('episode'),reason=task.close_reason,documents=documents,
                  time_basis='实际、录入、复核、签署及接收时间分别保存，默认按实际开始日期统计。')
    return result

def export_rights(rows):
    if not rows:frappe.throw('当前范围无可导出的原执行记录。')
    for row in rows:
        S.source('Rehab Treatment Task',row['task'])
        visit='Inpatient Record' if row['encounter'].startswith('ip:') else 'Patient Encounter'
        if not frappe.has_permission('Patient','export',doc=row['patient']) or not frappe.has_permission(visit,'export',doc=row['encounter'][3:]):S.deny('导出需具备患者与本次就诊的原生导出权限。')

def export_preview(data):
    fields=S.rule(export_fields,data.get('fields'));filters=S.rule(S.object_value,data.get('filters',{}));rows=ledger(filters)
    if filters.get('view')=='revisions':frappe.throw('补记版本须在补记详情调阅，执行台账导出请选择执行或未完成范围。')
    if filters.get('view')=='incomplete':rows=[r for r in rows if r['status']=='Interrupted' or r['task_status']=='Not Completed']
    if filters.get('reason'):rows=[r for r in rows if r['reason']==filters['reason']]
    if len(rows)>1000:frappe.throw('单次导出最多1000条，请缩小日期范围。')
    export_rights(rows);mask=data.get('mask','code_only')
    if mask not in ('code_only','full'):frappe.throw('导出身份显示方式无效。')
    token=digest([rows,fields,filters,mask])
    return rows,fields,filters,mask,token

def preview(action,data):
    if action=='export':
        rows,fields,filters,mask,token=export_preview(data)
        return dict(token=token,total=len(rows),rows=[dict(name='执行台账',current=len(rows),after='字段：'+ '、'.join(LABELS[f] for f in fields))],filters=filters,mask=mask,
                    message='固定本次来源版本和筛选条件；下载时重新核验权限，不包含签名原件或敏感附件。')
    if action in ('revision','record_revision'):
        if data.get('name'):
            doc=S.read(data['name']);task,order,key=source_record(doc);value=data.get('content') or json.loads(doc.content_json)
        else:task,order,key=S.source('Rehab Treatment Task',data['task']);value=data.get('content') or {}
        return dict(token=revision_token(task,value),rows=[dict(name=task.name,current=task.status,after='独立补记与复核，原始执行和费用持续保留')])
    frappe.throw('台账预览操作无效。')

def clinical_stamp(task):
    run=E.by_task(task)
    records=frappe.get_all('Rehab Clinical Record',filters={'treatment_task':task.name},fields=['name','modified','status'],order_by='name',limit_page_length=101)
    sessions=frappe.get_all('Therapy Session',filters={'rehab_treatment_task':task.name},fields=['name','modified','docstatus'],order_by='name',limit_page_length=101)
    if len(records)>100 or len(sessions)>100:frappe.throw('原执行版本过多，请按原文书申请核对。')
    return digest(S.plain([task.name,str(task.modified),str(run.modified) if run else '',records,sessions]))

def revision_token(task,value):
    fields=('reason','facts','occurred_at','supplement','correct_amount','amount','unit','actual_start','actual_end','result','reaction','entry_reason')
    normalized={k:str(value[k]).strip() if k=='amount' or isinstance(value[k],str) else value[k] for k in fields if k in value}
    return digest([clinical_stamp(task),normalized])

def revision_content(data,task):
    raw=S.rule(S.object_value,data.get('content',{}))
    if set(raw)-{'reason','facts','occurred_at','supplement','correct_amount','amount','unit'}:frappe.throw('补记内容含不支持的字段。')
    value={k:S.rule(text,raw.get(k,''),label,False,8000) for k,label in [('reason','补记原因'),('facts','原发生事实'),('supplement','补记内容'),('occurred_at','实际发生时间')]}
    if value['occurred_at'] and get_datetime(value['occurred_at'])>now_datetime():frappe.throw('补记实际发生时间不能晚于当前时间。')
    value['correct_amount']=raw.get('correct_amount') is True
    if value['correct_amount']:value['amount'],value['unit']=S.rule(quantity,raw.get('amount'),raw.get('unit'))
    run=E.by_task(task);value['original']=S.plain(E.public(run)) if run else {'task':task.name,'status':task.status}
    value['original_task_modified']=str(task.modified);value['recorded_at']=str(now_datetime());value['billing_review']='Required' if value['correct_amount'] else 'Not Requested'
    value['source_stamp']=clinical_stamp(task)
    value['signature_verified']=False
    return value

def command(action,data,request):
    if action=='record_revision_save':
        task,order,key=S.source('Rehab Treatment Task',data['task'])
        if task.assigned_to!=frappe.session.user or 'Rehab Therapist' not in S.roles():S.deny('执行补记须由原责任治疗师本人填写。')
        run=E.by_task(task,True)
        if not run and not task.therapy_session and not frappe.db.exists('Rehab Clinical Record',{'treatment_task':task.name,'status':'Submitted'}):frappe.throw('尚无原执行事实，请使用独立跨日补录入口。')
        if run and run.status=='Running':frappe.throw('执行仍在进行中，请按实际观察和结束流程办理。')
        value=revision_content(data,task)
        if data.get('name'):
            doc=S.read(data['name'],True,'RecordAmendment')
            if doc.author!=frappe.session.user or doc.source_name!=task.name:S.deny()
            S.edit(doc,data['expected_modified'],value)
        else:
            previous=frappe.get_all(S.RECORD,filters={'kind':'RecordAmendment','source_name':task.name},pluck='name',order_by='creation desc',limit_page_length=1)
            doc=S.create('RecordAmendment','执行文书补记与修订',value,task.company,task.patient,key,run.episode if run else '',
                         'Rehab Treatment Task',task.name,previous=previous[0] if previous else None)
        return S.public(doc),S.refs_for(doc),dict(patient=doc.patient,encounter=doc.encounter_key)
    if action in ('record_revision_submit','record_revision_review','record_signature_request'):
        doc=S.read(data['name'],True)
        if doc.kind not in ('RecordAmendment','LateEntry'):frappe.throw('请选择执行补记或补录版本。')
        version(doc,data['expected_modified']);value=json.loads(doc.content_json)
        task,_,_=source_record(doc)
        if action!='record_signature_request':
            if value.get('source_stamp') and value['source_stamp']!=clinical_stamp(task):frappe.throw('原执行或文书版本已变化，请重新核对原始事实并建立修订。',frappe.TimestampMismatchError)
            if data.get('token')!=revision_token(task,value):frappe.throw('原执行或本次拟修订内容已变化，请重新预览。',frappe.TimestampMismatchError)
        if action=='record_revision_submit':
            if doc.author!=frappe.session.user or doc.status not in ('Draft','Returned'):S.deny()
            if doc.kind=='LateEntry':frappe.throw('退回的跨日补录请返回原治疗任务，按补录入口核对后重新提交新版本。')
            for field,label in [('reason','补记原因'),('facts','原发生事实'),('supplement','补记内容'),('occurred_at','实际发生时间')]:S.rule(text,value.get(field),label,True,8000)
            S.staff(data['reviewer'],doc.patient,doc.encounter_key,doc.company,professional=True)
            if data['reviewer']==doc.author:frappe.throw('请选择另一位专业医师复核。')
            doc.reviewer=data['reviewer'];doc.status='Pending Review';doc.submitted_at=now_datetime();S.save(doc,'Revision Submitted')
            S.notify(doc,doc.reviewer,'执行补记待专业复核')
        elif action=='record_revision_review':
            if not S.clinical():S.deny()
            S.rule(independent_review,doc.author,doc.reviewer,frappe.session.user,doc.status)
            note=S.rule(text,data.get('note'),'专业复核意见',True,4000)
            if data.get('decision') not in ('approve','return'):frappe.throw('请选择通过或退回。')
            doc.status='Pending Signature' if data['decision']=='approve' else 'Returned';doc.reviewed_at=now_datetime();S.save(doc,'Review Approved' if data['decision']=='approve' else 'Review Returned',note)
            S.notify(doc,doc.author,'执行补记复核结果已保存')
        else:
            if doc.status!='Pending Signature' or frappe.session.user not in (doc.author,doc.reviewer):S.deny()
            return dict(name=doc.name,status='Not Configured',verified=False,message='医院CA未接通，补记继续待本人签署；原执行、原签名和费用未改写。'),S.refs_for(doc),{}
        return S.public(doc),S.refs_for(doc),dict(patient=doc.patient,encounter=doc.encounter_key)
    if action=='record_export':
        rows,fields,filters,mask,token=export_preview(data)
        if token!=data.get('token'):frappe.throw('导出来源或筛选范围已变化，请重新预览。',frappe.TimestampMismatchError)
        purpose=S.rule(text,data.get('purpose'),'导出用途',True,2000)
        company=rows[0]['company']
        value=dict(rows=rows,fields=fields,filters=filters,mask=mask,purpose=purpose,mode='export',generated_at=str(now_datetime()),
                   native_refs=[dict(doctype='Rehab Treatment Task',name=r['task']) for r in rows])
        doc=S.create('Output','执行台账授权导出',value,company)
        out=io.StringIO(newline='');writer=csv.writer(out)
        writer.writerow(['康复执行台账','统计口径：'+filters.get('time_basis','actual'),'生成时间：'+value['generated_at']]);writer.writerow([LABELS[f] for f in fields])
        for row in rows:
            writer.writerow([csv_cell('已隐去姓名' if f=='patient_name' and mask=='code_only' else row.get(f)) for f in fields])
        return prepare_output(doc,'\ufeff'+out.getvalue(),'csv')
    frappe.throw('执行记录操作无效。')

def csv_cell(value):
    value='' if value is None else str(value)
    return "'"+value if value[:1] in ('=','+','-','@','\t','\r','\n') else value

def prepare_output(doc,body,format='pdf'):
    if format not in ('pdf','html','csv'):frappe.throw('输出格式无效。')
    if format=='pdf':
        from frappe.utils.pdf import get_pdf
        payload=get_pdf(body,options={'disable-javascript':None})
        if not payload.startswith(b'%PDF-'):frappe.throw('输出未生成有效PDF。')
    else:payload=body.encode('utf-8')
    # Supply original bytes to the current File ingestion API. The legacy
    # save_file helper writes then re-reads text, which can remove CSV's BOM.
    with S.controlled():
        file=frappe.get_doc(dict(doctype='File',file_name='rehab-treatment-'+doc.name+'.'+format,
            content=payload,is_private=1,attached_to_doctype=S.RECORD,attached_to_name=doc.name)).insert(ignore_permissions=True)
    value=json.loads(doc.content_json);value.update(file=file.name,file_url=file.file_url,file_digest=digest(base64.b64encode(payload).decode()),format=format)
    S.edit(doc,str(doc.modified),value,'Output Generated');doc.status='Prepared';S.save(doc,'Output Prepared')
    return dict(name=doc.name,status=doc.status,download_url='/api/method/rehab.treatment_v9_records.download?name='+quote(doc.name),
                message='已生成本次范围的受控文件；实际下载时将再次核验原始来源授权。'),S.refs_for(doc),{}

@frappe.whitelist(methods=['GET'])
def download(name,display='attachment'):
    S.access();doc=S.read(name,kind='Output');value=json.loads(doc.content_json)
    if value.get('mode')=='export':export_rights(value['rows'])
    elif value.get('mode')=='nursing_print':
        from rehab.treatment_v9_nursing import print_rights
        print_rights(doc)
    elif value.get('mode')=='nursing_sheet_print':
        from rehab.nursing_sheet import read_output
        read_output(doc,printing=True)
    else:S.deny('输出的授权类别无效。')
    if display not in ('attachment','inline') or display=='inline' and (value.get('mode')!='nursing_sheet_print' or value['format']!='html'):frappe.throw('输出展示方式无效。')
    file=frappe.get_doc('File',value['file'])
    if not file.is_private or file.attached_to_doctype!=S.RECORD or file.attached_to_name!=doc.name or file.file_url!=value['file_url']:S.deny()
    from pathlib import Path
    physical=Path(file.get_full_path()).resolve()
    directory=Path(frappe.get_site_path('private','files')).resolve()
    if not physical.is_relative_to(directory):S.deny('输出文件不在本院私有文件目录。')
    # File.get_content normalizes textual newlines. The digest binds the exact
    # originally generated bytes, including CSV BOM and CRLF record separators.
    content=physical.read_bytes()
    if digest(base64.b64encode(content).decode())!=value['file_digest']:frappe.throw('输出文件摘要校验失败。')
    S.log(doc,'Output Downloaded','重新核验本人及原始患者、就诊和来源权限后下载。');frappe.db.commit()
    frappe.local.response.update(filename='rehab-treatment-'+doc.name+'.'+value['format'],filecontent=content,type='download',display_content_as=display)

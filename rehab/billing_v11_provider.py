"""Durable HIS requests. No configured adapter means no external transmission."""
import frappe
from frappe.utils import now_datetime
from rehab import billing_v11_store as S
from rehab.billing_v11_rules import receipt as validate_receipt,TERMINAL
from rehab.assessment_rules import digest

def provider(company=None):
    from rehab.demo_adapter_scope import configuration
    if configuration(company):
        from rehab.demo_his_provider import DemoHISProvider,ENTRY
        if not frappe.db.table_exists(ENTRY):frappe.throw('本地演示流水结构尚未迁移完成。')
        return DemoHISProvider(company)
    names=frappe.get_hooks('rehab_billing_provider') or []
    if len(names)>1:frappe.throw('费用接口存在多个适配器，须先明确唯一业务来源。')
    return frappe.get_attr(names[0])() if names else None

def status(company=None):
    service=provider(company);scope=getattr(service,'scope','Clinical') if service else 'Unconfigured'
    return dict(his='Ready' if service else 'Not Configured',scope=scope,message='【演示】本地沙盒流水，不代表医院 HIS 入账。' if scope=='Demonstration' else '' if service else '医院HIS费用接口尚未接通；未发送请求。')

def queue_name(company):
    from rehab.demo_adapter_scope import configuration
    if configuration(company) and frappe.conf.get('rehab_demo_billing_queue'):return frappe.conf.rehab_demo_billing_queue
    return frappe.conf.get('rehab_billing_queue') or 'default'

def outbox_retry():
    from rq import Retry
    # dispatch checks Prepared before doing any I/O. An attempted/unknown or
    # terminal request is never resent by a retried worker job.
    return Retry(max=3,interval=[1,3,5])

def lock_business(name):
    identity=frappe.db.get_value(S.RECORD,name,['kind','source_name'],as_dict=True)
    if identity and identity.kind=='Refund':S.read(identity.source_name,True,'Fee')
    return S.read(name,True)

def unsent_request(doc,lock=False):
    """Prove this exact blocked request never crossed the external-I/O marker."""
    value=S.value(doc);name=value.get('request_name')
    result=dict(verified=False,request_name=name,reason=value.get('dispatch_blocker') or '未找到可核对的发送前阻断证据。')
    if doc.kind not in ('Fee','Refund') or doc.status!='Blocked' or not name:return result
    req=S.read(name,lock);body=S.value(req)
    expected_kind='RefundRequest' if doc.kind=='Refund' else 'FeeRequest'
    if req.kind!=expected_kind or req.source_name!=doc.name or req.status!='Blocked' or body.get('operation')!=('refund' if doc.kind=='Refund' else 'charge'):
        result['reason']='原请求类别、关联或状态不符合未发送恢复条件。';return result
    if 'response' in body or not body.get('dispatch_blocker') or not body.get('actor') or body.get('actor')!=req.author:
        result['reason']='原请求已有响应或缺少完整发送前阻断身份，不能按从未发送恢复。';return result
    events=frappe.db.sql('select action,actor,after_digest from `tabRehab Billing Workspace Event` where record=%s order by creation,name limit 501 lock in share mode',(req.name,),as_dict=True)
    receipts=frappe.db.sql("select name from `tabRehab Billing Workspace` where source_doctype=%s and source_name=%s and kind='FeeReceipt' limit 1 lock in share mode",(S.RECORD,req.name))
    if len(events)>500 or receipts or any(row.action=='Dispatch Started' for row in events):
        result['reason']='原请求已有发送尝试、回执或超出完整在线审计范围，禁止恢复发送。';return result
    if not any(row.action=='Dispatch Prerequisite Changed' and row.actor==body['actor'] and row.after_digest==req.content_digest for row in events):
        result['reason']='没有与当前原请求封存摘要一致的发送前置阻断事件。';return result
    result.update(verified=True,reason=body['dispatch_blocker']);return result

def resume(doc):
    """Explicit recovery of an unchanged, proven never-sent request only."""
    doc=lock_business(doc.name);proof=unsent_request(doc,True)
    if not proof['verified']:frappe.throw(proof['reason'])
    req=S.read(proof['request_name'],True);body=S.value(req);value=S.value(doc);payload=body['payload'];actor=body['actor']
    capability='refund_review' if doc.kind=='Refund' else 'compensation' if value.get('correction') else 'billing'
    S.policy.require(capability,doc.company,doc.department or '',actor)
    if doc.patient:S.staff(actor,doc.patient,doc.encounter_key,doc.company)
    if any(str(payload.get(key))!=str(value.get(key)) for key in ('execution','quantity','amount','currency')):
        frappe.throw('原请求数量、金额或执行与封存业务不一致，不能更换原请求内容。')
    if doc.kind=='Fee':
        S.policy.require('billing',doc.company,doc.department or '')
        if payload.get('fee')!=doc.name or payload.get('source_digest')!=value.get('expected_digest') or payload.get('catalog')!=value.get('mapping'):frappe.throw('原请求与原计费封存摘要或目录不一致。')
        from rehab.billing_v11_billing import verify_fee
        verify_fee(doc)
    else:
        if frappe.session.user!=doc.reviewer or value.get('reviewed_by')!=doc.reviewer or actor!=doc.reviewer or doc.author==doc.reviewer or not doc.reviewed_at:
            S.deny('仅原指定审批本人可沿原审批依据恢复未发送冲正。')
        if payload.get('fee')!=doc.source_name or payload.get('refund')!=doc.name or payload.get('original_receipt')!=value.get('original_receipt'):frappe.throw('原冲正请求与原费用、原审批回执不一致。')
        from rehab.billing_v11_reconciliation import check_refund
        check_refund(doc)
    if not provider(doc.company):return dict(name=doc.name,request_name=req.name,status='Blocked',sent=False,unsent_request=proof,message='已确认原请求从未发送；HIS仍未接通，保留原阻断及原审批。')
    # Only statuses change. Blocked body/payload remains frozen, including its
    # original blocker. The original actor and audit ancestry remain intact.
    req.status='Prepared';S.save(req,'Unsent Request Resumed','原阻断：'+proof['reason']+'；重新核对原封存来源后恢复同一从未发送的请求。')
    doc.status='Pending Receipt';S.save(doc,'Unsent Business Resumed','原阻断：'+proof['reason']+'；原请求标识与正文不变，等待后台再次逐项核对。')
    frappe.enqueue('rehab.billing_v11_provider.dispatch',request_name=req.name,actor=actor,queue=queue_name(doc.company),enqueue_after_commit=True,job_id='rehab-bill-'+req.name+'-resume-'+frappe.generate_hash(length=8),rq_retry=outbox_retry())
    return dict(name=doc.name,request_name=req.name,status='Prepared',sent=False,resumed=True,message='同一未发送请求已恢复排队；原阻断证据、正文及审批均保留。')

def prepare(doc,operation,payload,request):
    service=provider(doc.company)
    if not service:return dict(name=doc.name,status='Not Configured',sent=False,message='HIS费用接口尚未接通，本次未发送费用或冲正。')
    kind='FeeRequest' if operation=='charge' else 'RefundRequest'
    existing=[r['name'] for r in S.complete([kind],{'source_name':doc.name})]
    if len(existing)>100:frappe.throw('请求历史超出在线范围，请按原流水审计。')
    for name in existing:
        old=S.read(name);body=S.value(old)
        if old.status not in ('Failed','Not Posted'):return dict(name=doc.name,request_name=name,status=old.status,sent=old.status!='Prepared',already_exists=True)
    child=S.child(doc,kind,'HIS计费请求' if operation=='charge' else 'HIS冲正请求',dict(operation=operation,payload=payload,client_request=request,actor=frappe.session.user),status='Prepared')
    value=S.value(child);value['payload']['request']=child.name
    S.update(child,value,'Prepared','Request Prepared')
    S.update(doc,dict(S.value(doc),request_name=child.name),'Pending Receipt','Request Queued')
    frappe.enqueue('rehab.billing_v11_provider.dispatch',request_name=child.name,actor=frappe.session.user,queue=queue_name(doc.company),enqueue_after_commit=True,job_id='rehab-bill-'+child.name,rq_retry=outbox_retry())
    return dict(name=doc.name,request_name=child.name,status='Prepared',sent=False,message='原请求已登记；后台发送后等待HIS最终业务回执。')

def apply(req,response):
    doc=lock_business(req.source_name);req=S.read(req.name,True);body=S.value(req);operation=body['operation'];payload=body['payload'];raw=response
    try:state=validate_receipt(payload,response,operation)
    except ValueError as e:response=dict(status='Unknown',message=str(e));state='Unknown'
    receipt_key=digest([req.name,response])
    old=frappe.db.sql('select name from `tabRehab Billing Workspace` where identity_key=%s lock in share mode',('receipt:'+receipt_key,))
    if old:S.log(req,'Duplicate Receipt Received','重复回执未增加费用或退费。')
    else:S.child(req,'FeeReceipt','HIS原始业务回执',dict(response=response,raw_response=raw,request=req.name,received_at=str(now_datetime())),status='Completed',identity_key='receipt:'+receipt_key)
    final_conflict=req.status in TERMINAL and state!=req.status
    superseded=S.value(doc).get('request_name')!=req.name
    if final_conflict or superseded:
        S.log(req,'Conflicting Receipt Rejected','旧请求或相互冲突的最终回执已保留，未覆盖当前业务结果。')
        key='receipt-conflict:'+req.name
        if not frappe.db.exists(S.RECORD,{'identity_key':key}):S.child(doc,'Difference','HIS回执冲突待核查',dict(fee=doc.name,kinds=['Receipt Conflict'],local=[dict(request=req.name,status=req.status)],external=[response],reason='旧请求晚到或终态冲突；须核查原始流水。'),status='Open',identity_key=key)
        return dict(accepted=False,conflict=True,status='Conflict')
    updated=dict(body,response=response)
    # Final success is immutable; duplicate receipt only appends receiving evidence.
    if req.status not in TERMINAL:S.update(req,updated,state,'Provider Result')
    target=dict(S.value(doc),result=response)
    if doc.status not in TERMINAL:S.update(doc,target,state,'Business Result')
    return dict(accepted=True,conflict=False,status=state)

def dispatch(request_name,actor):
    """Worker only. Persist Sending before I/O; a crash is queried, never resent."""
    frappe.set_user(actor)
    parent=frappe.db.get_value(S.RECORD,request_name,'source_name');doc=lock_business(parent);req=S.read(request_name,True);body=S.value(req)
    if req.source_name!=doc.name:frappe.throw('原请求父业务发生变化。')
    if req.status!='Prepared':return
    capability='refund_review' if body['operation']=='refund' else 'compensation' if S.value(doc).get('correction') else 'billing'
    S.policy.require(capability,doc.company,doc.department or '')
    service=provider(doc.company)
    if not service:S.log(req,'Adapter Unavailable','保持未发送请求，待接口恢复后由原作业重试。');frappe.db.commit();return
    try:
        if body['operation']=='charge':
            from rehab.billing_v11_billing import verify_fee
            verify_fee(doc)
        else:
            from rehab.billing_v11_reconciliation import check_refund
            check_refund(doc)
    except frappe.ValidationError as error:
        S.update(req,dict(body,dispatch_blocker=str(error)),'Blocked','Dispatch Prerequisite Changed',str(error))
        S.update(doc,dict(S.value(doc),dispatch_blocker=str(error)),'Blocked','Not Sent',str(error))
        frappe.db.commit();return
    S.update(req,body,'Unknown','Dispatch Started');frappe.db.commit()
    try:response=getattr(service,'send_charge' if body['operation']=='charge' else 'send_refund')(body['payload'])
    except Exception:
        frappe.log_error(title='HIS request result requires reconciliation');response=dict(status='Unknown',message='发送结果未知，请查询原流水。')
    doc=lock_business(parent);req=S.read(request_name,True);apply(req,response);frappe.db.commit()

def recover_prepared():
    """Recover only durable, never-attempted outbox entries after an enqueue outage."""
    if frappe.conf.get('maintenance_mode') or frappe.conf.get('pause_scheduler') or not frappe.db.table_exists(S.RECORD):return
    rows=frappe.get_all(S.RECORD,filters={'kind':['in',['FeeRequest','RefundRequest']],'status':'Prepared'},fields=['name','author','company'],limit_page_length=1000,order_by='creation')
    for row in rows:
        frappe.enqueue('rehab.billing_v11_provider.dispatch',request_name=row.name,actor=row.author,queue=queue_name(row.company),enqueue_after_commit=True,job_id='rehab-bill-'+row.name,rq_retry=outbox_retry())

def query(doc):
    doc=lock_business(doc.name)
    name=S.value(doc).get('request_name')
    if not name:frappe.throw('本业务没有已发送的原请求。')
    req=S.read(name,True);body=S.value(req)
    if req.status=='Blocked' or doc.status=='Blocked':
        proof=unsent_request(doc)
        return dict(name=doc.name,request_name=name,status='Blocked',verified=False,sent=False if proof['verified'] else None,unsent_request=proof,message=('已核实原请求从未发送；' if proof['verified'] else '无法证明原请求从未发送，禁止恢复；')+proof['reason'])
    if req.status in ('Posted','Reversed'):S.log(req,'Final Result Read');return dict(name=doc.name,request_name=name,status=req.status,verified=True)
    if req.status=='Prepared':return dict(name=doc.name,request_name=name,status='Prepared',message='请求尚未发送，请等待原后台任务。')
    service=provider(doc.company)
    if not service:return dict(name=doc.name,status='Not Configured',verified=False,message='HIS未接通，原请求结果仍待核实。')
    try:response=service.query(body['payload'])
    except Exception:response=dict(status='Unknown',message='查询结果未知，保留原请求。')
    result=apply(req,response)
    return dict(name=doc.name,request_name=name,status=result['status'],verified=result['accepted'] and result['status'] in TERMINAL)

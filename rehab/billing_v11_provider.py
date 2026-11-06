"""Durable HIS requests. No configured adapter means no external transmission."""
import frappe
from frappe.utils import now_datetime
from rehab import billing_v11_store as S
from rehab.billing_v11_rules import receipt as validate_receipt,TERMINAL
from rehab.assessment_rules import digest

def provider():
    names=frappe.get_hooks('rehab_billing_provider') or []
    if len(names)>1:frappe.throw('费用接口存在多个适配器，须先明确唯一业务来源。')
    return frappe.get_attr(names[0])() if names else None

def status():return dict(his='Ready' if provider() else 'Not Configured',message='' if provider() else '医院HIS费用接口尚未接通；未发送请求。')

def lock_business(name):
    identity=frappe.db.get_value(S.RECORD,name,['kind','source_name'],as_dict=True)
    if identity and identity.kind=='Refund':S.read(identity.source_name,True,'Fee')
    return S.read(name,True)

def prepare(doc,operation,payload,request):
    service=provider()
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
    frappe.enqueue('rehab.billing_v11_provider.dispatch',request_name=child.name,actor=frappe.session.user,queue=frappe.conf.get('rehab_billing_queue') or 'default',enqueue_after_commit=True,job_id='rehab-bill-'+child.name)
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
    service=provider()
    if not service:S.log(req,'Adapter Unavailable','保持未发送请求，待接口恢复后由原作业重试。');frappe.db.commit();return
    try:
        if body['operation']=='charge':
            from rehab.billing_v11_billing import verify_fee
            verify_fee(doc)
        else:
            from rehab.billing_v11_reconciliation import check_refund
            check_refund(doc)
    except frappe.ValidationError as error:
        S.update(req,dict(body,dispatch_blocker=str(error)),'Blocked','Dispatch Prerequisite Changed')
        S.update(doc,dict(S.value(doc),dispatch_blocker=str(error)),'Blocked','Not Sent')
        frappe.db.commit();return
    S.update(req,body,'Unknown','Dispatch Started');frappe.db.commit()
    try:response=getattr(service,'send_charge' if body['operation']=='charge' else 'send_refund')(body['payload'])
    except Exception:
        frappe.log_error(title='HIS request result requires reconciliation');response=dict(status='Unknown',message='发送结果未知，请查询原流水。')
    doc=lock_business(parent);req=S.read(request_name,True);apply(req,response);frappe.db.commit()

def recover_prepared():
    """Recover only durable, never-attempted outbox entries after an enqueue outage."""
    if frappe.conf.get('maintenance_mode') or frappe.conf.get('pause_scheduler') or not frappe.db.table_exists(S.RECORD):return
    rows=frappe.get_all(S.RECORD,filters={'kind':['in',['FeeRequest','RefundRequest']],'status':'Prepared'},fields=['name','author'],limit_page_length=1000,order_by='creation')
    for row in rows:
        frappe.enqueue('rehab.billing_v11_provider.dispatch',request_name=row.name,actor=row.author,queue=frappe.conf.get('rehab_billing_queue') or 'default',enqueue_after_commit=True,job_id='rehab-bill-'+row.name)

def query(doc):
    doc=lock_business(doc.name)
    name=S.value(doc).get('request_name')
    if not name:frappe.throw('本业务没有已发送的原请求。')
    req=S.read(name,True);body=S.value(req)
    if req.status in ('Posted','Reversed'):S.log(req,'Final Result Read');return dict(name=doc.name,request_name=name,status=req.status,verified=True)
    if req.status=='Prepared':return dict(name=doc.name,request_name=name,status='Prepared',message='请求尚未发送，请等待原后台任务。')
    service=provider()
    if not service:return dict(name=doc.name,status='Not Configured',verified=False,message='HIS未接通，原请求结果仍待核实。')
    try:response=service.query(body['payload'])
    except Exception:response=dict(status='Unknown',message='查询结果未知，保留原请求。')
    result=apply(req,response)
    return dict(name=doc.name,request_name=name,status=result['status'],verified=result['accepted'] and result['status'] in TERMINAL)

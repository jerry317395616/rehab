"""Private application context for a reviewed Held-to-Held price revision."""
import json
from contextlib import contextmanager
from contextvars import ContextVar
import frappe
from rehab.patient_portal_rules import canonical,digest

REQUEST='Rehab Insurance Repricing'
_applying=ContextVar('rehab_insurance_repricing_application',default=None)


@contextmanager
def applying(request,reservation,content,amount):
    from rehab.insurance_reservation_models import state
    token=_applying.set(dict(request=request.name,reservation=reservation.name,before=state(reservation),content=canonical(content),amount=str(amount)))
    try:yield
    finally:_applying.reset(token)


def allowed(old,new):
    p=_applying.get()
    if not p or not old or p['reservation']!=new.name:return False
    from rehab.insurance_reservation_models import state,STATE_FIELDS
    if old.status!='Held' or new.status!='Held' or state(old)!=p['before']:frappe.throw('重新核价必须沿用未结转预留的实际原版本。')
    if any(str(old.get(k))!=str(new.get(k)) for k in STATE_FIELDS if k not in ('coverage_amount','revision','content_digest')):frappe.throw('重新核价不能更换任务、保障来源、计量、币种、原预留人或收费绑定。')
    if str(new.coverage_amount)!=p['amount'] or new.content_json!=p['content']:frappe.throw('重新核价金额或封存内容与独立审核不一致。')
    before=json.loads(old.content_json);after=json.loads(new.content_json);before['pricing']=after['pricing']
    if before!=after:frappe.throw('重新核价只可更新原生计价依据，原始任务、就诊及预留依据必须保留。')
    return True


def check_event(doc,value):
    if doc.action!='Reprice':return
    p=_applying.get()
    if not p or doc.reservation!=p['reservation'] or value['before']!=p['before'] or canonical(value['content'])!=p['content']:frappe.throw('重新核价回执缺少同一独立审核事务的真实依据。')


def validate_request(doc):
    from rehab.screening_rules import operation
    if doc.docstatus or operation()!='insurance-repricing':frappe.throw('重新核价申请只能由受控入口维护。',frappe.PermissionError)
    value=json.loads(doc.content_json)
    if canonical(value)!=doc.content_json or digest(value)!=doc.content_digest or value['task']!=doc.task or value['reservation']!=doc.reservation or value['requester']!=doc.requester or value['reviewer']!=doc.reviewer or value['reason']!=doc.reason:frappe.throw('重新核价申请的冻结依据不一致。')
    old=doc.get_doc_before_save()
    if not old:
        if doc.status!='Pending Review' or doc.requester!=frappe.session.user or doc.requester==doc.reviewer or any(doc.get(k) for k in ('reviewed_by','reviewed_at','review_note','resolution_json','resolution_digest')):frappe.throw('重新核价须先建立独立审核申请。')
        return
    mutable={'status','reviewed_by','reviewed_at','review_note','resolution_json','resolution_digest'}
    if any(old.get(df.fieldname)!=doc.get(df.fieldname) for df in doc.meta.fields if df.fieldname not in mutable):frappe.throw('已提交重新核价申请的原始依据不能改写。')
    if old.status!='Pending Review' or doc.status not in ('Approved','Rejected') or frappe.session.user!=doc.reviewer or doc.reviewed_by!=frappe.session.user or doc.requester==doc.reviewed_by or not doc.review_note or not doc.reviewed_at:frappe.throw('须由指定的另一名独立审核人处理尚未解决的核价申请。')
    result=json.loads(doc.resolution_json)
    if canonical(result)!=doc.resolution_json or digest(result)!=doc.resolution_digest or result['request_digest']!=doc.content_digest or result['decision']!=doc.status or (result['reason'],result['reviewer'],result['reviewed_at'])!=(doc.review_note,doc.reviewed_by,str(doc.reviewed_at)):frappe.throw('重新核价审核回执摘要不一致。')
    if doc.status=='Approved':
        from rehab.insurance_reservation import by_task
        r=by_task(doc.task)
        if result['reservation_after']!=r.state_digest or r.revision!=int(value['revision'])+1 or r.status!='Held':frappe.throw('核价批准须对应同一事务中已保存的实际预留变更。')

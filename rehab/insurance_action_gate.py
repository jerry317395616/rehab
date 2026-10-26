"""Atomic business hooks. No commit, no authorization override, no client flags."""
from contextvars import ContextVar
from contextlib import contextmanager
import uuid
import frappe
from frappe.utils import now_datetime
from rehab.insurance_action_sources import collect_action,collect_batch,control,_identity
from rehab.insurance_action_rules import TYPES
from rehab.screening_api import atomic
from rehab.screening_rules import screening_operation
from rehab.patient_portal_rules import canonical,digest

_transaction=ContextVar('rehab_insurance_action_transaction',default=None)
_batch=ContextVar('rehab_insurance_action_batch',default=None)
_nursing=ContextVar('rehab_insurance_action_nursing',default=None)


@contextmanager
def transaction():
    if _transaction.get() is not None:yield;return
    token=_transaction.set(dict(nonce=uuid.uuid4().hex,pending={}))
    try:yield
    finally:_transaction.reset(token)


def persist(result,request_key,request_digest):
    v=result['value'];intent=v['intent'];d=frappe.get_doc(dict(doctype=TYPES['check'],company=v['company'],patient=v['patient'],actor=frappe.session.user,event_time=now_datetime(),fingerprint=result['fingerprint'],source_type=intent['doctype'],source_name=intent['name'],stage=v['stage'],status=v['result']['status'],control=v['control']['name'],payload_json=canonical(v),payload_digest=digest(v),request_key=request_key,request_digest=request_digest))
    if len(d.payload_json.encode())>16*1024*1024:frappe.throw('完整实时核验回执超出在线范围，不能截断后放行。')
    with screening_operation('insurance-action'):d.insert(ignore_permissions=True)
    return d


@contextmanager
def batch(documents):
    with transaction():
        compiled=collect_batch(documents);token=_batch.set(compiled)
        try:yield
        finally:_batch.reset(token)


def applies(doc):
    if doc.doctype=='Rehab Clinical Record':return doc.status in ('Draft','Submitted') and not doc.is_new()
    if doc.doctype=='Rehab Nursing Task':return doc.status=='Completed'
    if doc.doctype=='Rehab Order':return doc.status in ('Pending Review','Awaiting Signature','Authorized')
    if doc.doctype=='Rehab Treatment Task':return doc.status in ('Scheduled','Accepted','Completed')
    if doc.doctype=='Therapy Session':return doc.docstatus!=2
    return doc.docstatus!=2 and not doc.get('is_return')


def gate(doc,method=None):
    if not applies(doc):return
    cfg=control(doc.company)
    if not cfg or cfg.mode!='Required':return
    if doc.doctype=='Rehab Nursing Task':
        proof=_nursing.get();state=_transaction.get()
        if not proof or not state or proof['doc_id']!=id(doc) or proof['actor']!=frappe.session.user or proof['control']!=cfg.name or digest(_identity(doc))!=digest(proof['expected']):frappe.throw('护理完成须与同一事务内已通过校验的实际护理归档一致，不能单独标记完成。')
        state['pending'][id(doc)]=dict(proof['receipt']);return
    compiled=_batch.get()
    if compiled is not None:
        result=compiled.get(digest(_identity(doc)))
        if result is None or result['value']['actor']!=frappe.session.user or result['value']['control']['name']!=cfg.name or result['value']['clock'][:10]!=str(frappe.utils.today()):frappe.throw('实际保存内容、人员、日期或配置与整批核验不一致，不能沿用批次结果。')
    else:result=collect_action(doc,cfg)
    if result is None:return
    state=_transaction.get()
    if state is None:frappe.throw('实时医保校验必须位于实际保存事务中，请通过原业务保存入口操作。')
    v=result['value'];status=v['result']['status'];fingerprint=result['fingerprint'];ack=None
    if status not in ('Pass','Risk','Self Pay'):frappe.throw('本次医保配置条件未通过或来源尚不完整，请先完成实时医保预核验并联系核对岗位处理。')
    if status=='Risk':
        rows=frappe.db.sql('select c.name,a.name as acknowledgement from `tabRehab Insurance Action Check` c join `tabRehab Insurance Action Ack` a on a.insurance_check=c.name and a.actor=c.actor and a.fingerprint=c.fingerprint where c.actor=%s and c.fingerprint=%s and c.status=%s order by a.creation desc,c.name limit 1 lock in share mode',(frappe.session.user,fingerprint,'Risk'),as_dict=True)
        if not rows:frappe.throw('本次存在医保提示级风险，须先预核验并由本人确认本次完整风险；旧来源或其他人员的确认不能沿用。')
        check=rows[0].name;ack=rows[0].acknowledgement
    else:
        key=digest([state['nonce'],frappe.session.user,fingerprint]);existing=frappe.db.get_value(TYPES['check'],{'request_key':key},'name');check=existing or persist(result,key,digest([fingerprint,'actual-native-save'])).name
    state['pending'][id(doc)]=dict(company=v['company'],patient=v['patient'],fingerprint=fingerprint,insurance_check=check,acknowledgement=ack,_nursing_completion=v['intent'].get('nursing_completion'),_control=cfg.name)


def finalize(doc):
    state=_transaction.get();pending=state['pending'].pop(id(doc),None)
    if pending is None:return
    target=pending.pop('_nursing_completion',None);cfg=pending.pop('_control',None)
    # Link validation runs only after the actual native row exists. This is
    # still inside the enclosing native save's rollback boundary, not a commit.
    key=digest([state['nonce'],doc.doctype,doc.name,pending['fingerprint']])
    if not frappe.db.exists(TYPES['use'],{'identity_key':key}):
        with screening_operation('insurance-action'):frappe.get_doc(dict(doctype=TYPES['use'],**pending,actor=frappe.session.user,event_time=now_datetime(),source_type=doc.doctype,source_name=doc.name,identity_key=key)).insert(ignore_permissions=True)
    if target and doc.doctype=='Rehab Clinical Record' and doc.docstatus==1 and doc.status=='Submitted' and doc.kind=='Nursing':state.setdefault('care_receipts',{})[id(doc)]=dict(receipt=pending,expected=target,control=cfg,record_name=doc.name,content_digest=doc.content_digest)


@contextmanager
def nursing_execution(record,nursing):
    cfg=control(nursing.company)
    if not cfg or cfg.mode!='Required':yield;return
    state=_transaction.get();proof=(state or {}).get('care_receipts',{}).get(id(record))
    if not proof or record.name!=proof['record_name'] or record.content_digest!=proof['content_digest'] or record.nursing_task!=nursing.name or record.recorded_by!=frappe.session.user:frappe.throw('缺少本次真实护理归档的原子校验凭据，不能更新护理完成状态。')
    token=_nursing.set(dict(proof,doc_id=id(nursing),actor=frappe.session.user))
    try:yield
    finally:_nursing.reset(token)


class InsuranceActionAtomicMixin:
    def _insurance_save(self,method,args,kwargs):
        with transaction():
            state=_transaction.get();state['pending'].pop(id(self),None);state.setdefault('care_receipts',{}).pop(id(self),None)
            def run():
                try:
                    result=method(*args,**kwargs);finalize(self);return result
                except Exception:
                    state['pending'].pop(id(self),None);state['care_receipts'].pop(id(self),None);raise
            return atomic(run)()
    def _save(self,*a,**kw):
        return self._insurance_save(super(InsuranceActionAtomicMixin,self)._save,a,kw)
    def insert(self,*a,**kw):
        return self._insurance_save(super(InsuranceActionAtomicMixin,self).insert,a,kw)

"""Private funding gate; financial proof never grants medical or native authority."""
import json
from functools import wraps
import frappe
from frappe.utils import today
from rehab.screening_api import atomic
from rehab.protocol_api import checked
from rehab.insurance_current import current_sources,read_doc,verify_evidence,remember_selection
from rehab.patient_portal_rules import digest
from rehab.funding_rules import TYPES,order_snapshot,compatible,in_period


def current(fn):
    @wraps(fn)
    def call(*a,**kw):
        with current_sources():return fn(*a,**kw)
    return call


def _control(company):
    if not frappe.db.table_exists(TYPES['control']):
        if frappe.db.exists('DocType',TYPES['control']):frappe.throw('支付管控结构缺失，须修复迁移后再处理。')
        return None
    # Shared current lock permits concurrent clinical actions. Administration
    # takes the same company row exclusively before any version can activate.
    frappe.db.sql('select name from tabCompany where name=%s lock in share mode nowait',(company,))
    from rehab.funding_sources import lookup
    with current_sources():
        d=lookup('control',{'company':company},today(),optional=True,record=False)
        if d:verify_evidence(json.loads(d.source_json)['evidence'],today())
        return d


def check(order,on):
    control=_control(order.company)
    if not frappe.db.table_exists(TYPES['binding']):return None
    from rehab.funding_sources import lookup
    with current_sources():
        b=lookup('binding',{'rehab_order':order.name},str(on)[:10],optional=True)
        if not b:
            if control and control.mode=='Required':frappe.throw('本机构已启用支付分类强制核对；须先由核对岗位明确关联本次就诊及医保或自费分类。')
            return None
        source=json.loads(b.source_json);v=json.loads(b.content_json)
        if source['info']['order']!=order_snapshot(order):frappe.throw('医嘱的支付归属、项目或期间已变化，须重新核对支付关联。')
        checked(in_period,v,on);verify_evidence(source['evidence'],str(on)[:10])
        case=read_doc('Rehab Insurance Case',b.insurance_case);cv=json.loads(case.content_json)
        checked(compatible,order_snapshot(order),cv);checked(in_period,cv,on)
        if b.mode!=source['info']['mode'] or b.mode!=cv['mode']:frappe.throw('本次支付分类与冻结来源不一致。')
        return dict(mode=b.mode,insurance_case=b.insurance_case,binding=b.name,episode=source['info']['episode'])


def order_gate(doc,method=None):
    if doc.status in ('Pending Review','Awaiting Signature','Authorized'):
        check(doc,max(str(doc.start_date or today()),today()))


@current
def task_gate(task):
    order=read_doc('Rehab Order',task.rehab_order)
    if (order.company,order.patient,order.therapy_type)!=(task.company,task.patient,task.therapy_type):frappe.throw('实际任务与原医嘱支付归属不一致。')
    return check(order,str(task.starts_at)[:10])


@current
def session_gate(doc,method=None):
    if doc.get('rehab_treatment_task'):
        task=read_doc('Rehab Treatment Task',doc.rehab_treatment_task);result=task_gate(task)
        if result and result['episode']['episode_type']=='Patient Appointment' and doc.get('appointment') and result['episode']['episode']!=doc.appointment:frappe.throw('原生治疗预约与已核对支付就诊不一致。')
        return
    order=read_doc('Rehab Order',doc.rehab_order)
    if check(order,str(doc.get('start_date') or today())):frappe.throw('已关联支付分类的治疗须使用唯一实际治疗任务，不能省略排程来源。')


@current
def invoice_gate(doc,method=None):
    # Original source/quantity/chronology credit guards run first. A verified
    # financial reversal does not create new treatment or a new payment route.
    if doc.get('is_return'):return
    from rehab.insurance_posting_rules import stored
    for row in doc.get('items') or []:
        session=read_doc('Therapy Session',row.reference_dn) if row.get('reference_dt')=='Therapy Session' and row.get('reference_dn') else None
        name=row.get('rehab_order') or (session.rehab_order if session else None)
        if not name:continue
        order=read_doc('Rehab Order',name);on=str(session.start_date) if session else str(doc.posting_date or today());result=check(order,on)
        if not result:continue
        if not session or not session.get('rehab_treatment_task'):frappe.throw('启用支付关联的康复收费须引用原生已提交的实际任务执行，不能按计划或项目直接收费。')
        task=read_doc('Rehab Treatment Task',session.rehab_treatment_task)
        if task.status!='Completed' or task.therapy_session!=session.name or session.docstatus!=1:frappe.throw('支付关联收费须对应真实已完成任务及已提交治疗。')
        if result['mode']=='Self Pay':
            if any(row.get(k) for k in ('insurance_coverage','insurance_payor','patient_insurance_policy')) or stored(row.get('insurance_coverage_amount') or 0) or stored(row.get('coverage_percentage') or 0):frappe.throw('已核对自费分类不能携带医保保障或医保承担金额。')
        else:
            from rehab.insurance_reservation import by_task,assert_task
            r=by_task(task.name)
            if not r or r.insurance_case!=result['insurance_case'] or row.get('insurance_coverage')!=r.coverage:frappe.throw('医保收费须沿用本次已核对分类的实际额度预留或已发生服务分配。')
            assert_task(task)


class FundingAtomicMixin:
    def _save(self,*a,**kw):return atomic(lambda:super(FundingAtomicMixin,self)._save(*a,**kw))()
    def insert(self,*a,**kw):return atomic(lambda:super(FundingAtomicMixin,self).insert(*a,**kw))()

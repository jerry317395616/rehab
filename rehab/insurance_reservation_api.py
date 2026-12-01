"""Finance-scoped holds; the separate clinical projection reveals no money."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.utils import now_datetime
from rehab.screening_api import atomic
from rehab.protocol_api import actor_lock,checked,version
from rehab.protocol_permissions import fields_allowed
from rehab.patient_portal_rules import text,consent,page
from rehab.permissions import is_manager
from rehab.insurance_sources import require_staff,own_fields,deny
from rehab.insurance_coverage_api import read as read_link
from rehab.insurance_current import current_sources,read_doc
from rehab.insurance_ledger_sources import read_pool
from rehab.insurance_reservation_rules import RESERVATION,EVENT,TASK_FIELDS
from rehab.insurance_pricing import native_quote
from rehab.insurance_reservation_models import STATE_FIELDS,state
from rehab.insurance_reservation import by_task,holds,pool_budget,raw_pool,resolve_link,snapshot,persist,assert_task
from rehab.insurance_coverage_sources import read_native

FULL=set(STATE_FIELDS)|{'name','modified','content_json','content_digest','state_digest'}


def task_read(name,lock=False):
    from rehab.scheduling_api import _read,task_permission
    require_staff();name=checked(text,name,'实际治疗任务编号');_read(name)
    if not fields_allowed('Rehab Treatment Task',set(TASK_FIELDS)|{'status'}):deny()
    if lock:
        original=frappe.get_doc('Rehab Treatment Task',name)
        frappe.db.sql('select name from `tabRehab Order` where name=%s for update nowait',(original.rehab_order,))
    d=frappe.get_doc('Rehab Treatment Task',name,for_update=lock)
    if not task_permission(d,'read'):deny()
    return d


def manager():
    require_staff()
    if not is_manager():deny('仅具备实际财务来源权限的康复管理岗位可预留或释放额度。')


def project(d):
    if not own_fields(RESERVATION,FULL):deny()
    read_native('Patient Insurance Coverage',d.coverage)
    read_link(d.coverage_link)
    content=json.loads(d.content_json)
    return {**{k:d.get(k) for k in sorted(FULL-{'content_json','content_digest','state_digest'})},'allocation_basis':content.get('allocation_basis','Before Treatment'),'allocation_approval':content.get('allocation_approval')}


@business_whitelist(methods=['POST'])
def get_reservation(task):
    t=task_read(task);d=by_task(task)
    if not d:return dict(reservation=None,medical_policy_authorized=False,clinical_execution_authorized=False)
    unrecorded=not frappe.db.exists('Therapy Session',{'rehab_treatment_task':t.name,'docstatus':['!=',2]})
    return dict(reservation=project(d),can_release=is_manager() and d.status=='Held' and t.status!='Completed' and unrecorded,medical_policy_authorized=False,clinical_execution_authorized=False)


@business_whitelist(methods=['POST'])
def get_clinical_status(task):
    # Assignees can check their own task's finance gate without native insurance
    # amounts, identifiers, private evidence, or another task's information.
    d=task_read(task)
    if not own_fields(RESERVATION,{'task','status'}):deny()
    r=by_task(d.name);valid=False
    if r and r.status=='Held':
        try:assert_task(d);valid=True
        except frappe.ValidationError:valid=False
    return dict(task=d.name,reservation_status=r.status if r else None,current_hold_verified=valid,medical_policy_authorized=False,clinical_execution_authorized=False)


@business_whitelist(methods=['POST'])
@atomic
def reserve(task,expected_task_modified,coverage_link,reason,confirmed=False):
    actor_lock();manager();checked(consent,confirmed);reason=checked(text,reason,'本任务采用此就诊及医保项目保障的实际依据',2000)
    task=task_read(task,True);version(task,expected_task_modified)
    if task.status not in ('Scheduled','Accepted'):frappe.throw('只可在实际治疗记录建立前，为未关闭任务预留额度。')
    from rehab.prescription_policy import assert_unrecorded
    assert_unrecorded(task)
    if not own_fields(RESERVATION,FULL) or not own_fields(EVENT,{'reservation','task','company','patient','action','revision','event_key','actor','event_time','payload_json','payload_digest'}):deny()
    coverage_link=checked(text,coverage_link,'实际已核对项目保障关联')
    old=by_task(task.name)
    with current_sources() as evidence:
        link,value,stable,policy=resolve_link(coverage_link,task)
        from rehab.funding_guard import task_gate
        funding=task_gate(task)
        if funding and (funding['mode']!='Insured' or funding['insurance_case']!=link.insurance_case):frappe.throw('本任务的已核对支付分类与所选医保保障不一致，不能省略或换用本次就诊。')
        # All hold, invoice and cancellation paths acquire this same native row.
        source=read_native('Patient Insurance Coverage',value['coverage'],current=True)
        if old and old.coverage!=source['name']:
            # Release must occur in its original pool before choosing another.
            if old.status!='Released':frappe.throw('原保障池尚有有效预留或收费，不能直接换池。')
        before,rows=read_pool(value,current=True)
        if not before['reconciled']:frappe.throw('当前共享池收费台账与计数不一致，不能预留。')
        pricing=native_quote(source,value['billing_uom'],value['currency'])
        amount=dict(qty=pricing['row']['qty'],coverage_amount=pricing['row']['insurance_coverage_amount'])
        old=by_task(task.name,True)
        if old and old.status=='Settled':frappe.throw('任务已结转实际收费，不能再次预留。')
        if old and old.status=='Held':
            previous=json.loads(old.content_json)
            if old.coverage_link!=link.name or previous['task']!=snapshot(task) or previous['reason']!=reason:frappe.throw('本任务已有不同的有效预留，请查看或按真实依据释放后重新核对。')
            assert_task(task);return dict(reservation=project(old),already_held=True,medical_policy_authorized=False,clinical_execution_authorized=False)
        proposed=dict(name=old.name if old else '__new__'+task.name,task=task.name,**amount)
        pool_budget(source,[*holds(source['name']),proposed])
        content=dict(schema='rehab-insurance-reservation-v2',task=snapshot(task),stable=stable,evidence=evidence,pricing=pricing,reason=reason,episode={k:json.loads(read_doc('Rehab Insurance Case',link.insurance_case).content_json)[k] for k in ('episode_type','episode')})
        before_state=state(old) if old else None
        d=old or frappe.get_doc(dict(doctype=RESERVATION,task=task.name,company=task.company,patient=task.patient,rehab_order=task.rehab_order,revision=0))
        d.update(dict(insurance_case=link.insurance_case,coverage_link=link.name,coverage=source['name'],**amount,currency=value['currency'],billing_uom=value['billing_uom'],created_by=frappe.session.user,created_at=now_datetime()))
        persist(d,'Held','Hold',reason,content=content,event_before=before_state)
        return dict(reservation=project(d),already_held=False,medical_policy_authorized=False,clinical_execution_authorized=False)


@business_whitelist(methods=['POST'])
@atomic
def release(task,expected_modified,reason,confirmed=False):
    actor_lock();manager();checked(consent,confirmed);reason=checked(text,reason,'释放本任务未治疗预留的真实依据',2000);task=task_read(task,True)
    from rehab.prescription_policy import assert_unrecorded
    assert_unrecorded(task)
    if task.status=='Completed':frappe.throw('实际治疗已完成，未收费预留必须保留至真实收费或正式处理，不能直接释放。')
    d=by_task(task.name)
    if not d:frappe.throw('本任务没有医保预留。')
    project(d);raw_pool(d.coverage);d=by_task(task.name,True);version(d,expected_modified)
    if d.status!='Held':frappe.throw('仅尚未结转收费的有效预留可释放。')
    persist(d,'Released','Release',reason);return dict(reservation=project(d))


@business_whitelist(methods=['POST'])
def get_history(task,page_number=1):
    task_read(task);d=by_task(task);p=checked(page,page_number)
    if not d:frappe.throw('本任务没有医保预留。')
    project(d)
    if not own_fields(EVENT,{'reservation','task','action','revision','actor','event_time','payload_json','payload_digest'}):deny()
    from rehab.patient_portal_rules import digest,canonical
    rows=frappe.get_all(EVENT,filters={'reservation':d.name},fields=['name','action','revision','actor','event_time','payload_json','payload_digest'],order_by='revision desc',limit_start=(p-1)*20,limit_page_length=21)
    result=[]
    for r in rows[:20]:
        value=json.loads(r.payload_json)
        if canonical(value)!=r.payload_json or digest(value)!=r.payload_digest:frappe.throw('原始预留回执摘要不一致。')
        result.append(dict(name=r.name,action=r.action,revision=r.revision,actor=r.actor,event_time=r.event_time,before=value['before'],after=value['after'],reason=value['reason']))
    return dict(events=result,page=p,has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
@atomic
def get_pool(coverage_link):
    with current_sources():
        from rehab.insurance_coverage_sources import collect
        from rehab.patient_portal_rules import digest
        original=read_link(coverage_link);d=read_doc('Rehab Insurance Coverage Link',original.name);value=json.loads(d.content_json)
        stable,_,_=collect(value)
        if d.status!='Verified' or digest(stable)!=d.source_digest:frappe.throw('项目关联或固定原生来源已变化，不能据此确认可预留空间。')
        source=read_native('Patient Insurance Coverage',d.coverage,current=True)
        ledger,_=read_pool(value,current=True)
        if not ledger['reconciled']:frappe.throw('实际收费台账不一致，不能确认扣除预留后的余额。')
        return dict(pool=d.coverage,**pool_budget(source),currency=d.currency,billing_uom=d.billing_uom,medical_policy_authorized=False,clinical_execution_authorized=False)


@business_whitelist(methods=['POST'])
def search_tasks(coverage_link,search='',page_number=1):
    d=read_link(coverage_link);p=checked(page,page_number);fields={'name','starts_at','ends_at','assigned_to','status','modified','company','patient','therapy_type'}
    if not fields_allowed('Rehab Treatment Task',fields):deny()
    filters={'company':d.company,'patient':d.patient,'therapy_type':d.therapy_type}
    if search:filters['name']=['like','%'+checked(text,search,'任务编号检索',100)+'%']
    rows=frappe.get_list('Rehab Treatment Task',filters=filters,fields=sorted(fields),order_by='starts_at desc,name desc',limit_start=(p-1)*20,limit_page_length=21)
    return dict(tasks=rows[:20],page=p,has_more=len(rows)>20,can_reserve=is_manager())

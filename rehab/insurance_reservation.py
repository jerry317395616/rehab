"""Shared-pool holds attached to actual tasks, settled only by real invoices."""
import json
import frappe
from frappe.utils import now_datetime,get_datetime,today
from rehab.insurance_current import current_sources,read_doc,read_all,remember_selection,verify_evidence
from rehab.insurance_coverage_sources import collect,read_native,FIELDS,NUMBERS
from rehab.insurance_coverage_rules import normalize_link,family
from rehab.insurance_case_rules import select_version
from rehab.insurance_reservation_rules import RESERVATION,EVENT,MAX_HOLDS,TASK_FIELDS,capacity
from rehab.insurance_reservation_models import state
from rehab.insurance_posting_rules import COUNTERS,stored
from rehab.patient_portal_rules import canonical,digest
from rehab.screening_rules import screening_operation
from rehab.protocol_api import checked


def snapshot(task):return {k:str(task.get(k)) if task.get(k) is not None else None for k in TASK_FIELDS}


def by_task(name,lock=False):
    rows=frappe.db.sql('select name from `tab'+RESERVATION+'` where task=%s'+(' for update nowait' if lock else ' lock in share mode'),(name,))
    if len(rows)>1:frappe.throw('同一实际任务存在重复医保预留，须先核对。')
    if not rows:return None
    d=frappe.get_doc(RESERVATION,rows[0][0],for_update=lock)
    # Always use a current record, even after an RR snapshot began.
    if not lock:
        with current_sources():d=read_doc(RESERVATION,rows[0][0])
    checked_record(d);return d


def checked_record(d):
    if digest(state(d))!=d.state_digest or digest(json.loads(d.content_json))!=d.content_digest or canonical(json.loads(d.content_json))!=d.content_json:frappe.throw('实际医保预留摘要不一致，不能继续操作。')
    return d


def holds(pool):
    rows=frappe.db.sql('select name,task,qty,coverage_amount from `tab'+RESERVATION+"` where coverage=%s and status='Held' order by name limit "+str(MAX_HOLDS+1)+' for update nowait',(pool,),as_dict=True)
    if len(rows)>MAX_HOLDS:frappe.throw('预留超过完整在线核对范围，不能按部分记录使用额度。')
    return rows


def raw_pool(pool):
    select=','.join(('cast(`'+k+'` as char)' if k in NUMBERS else '`'+k+'`')+' as `'+k+'`' for k in sorted(FIELDS['Patient Insurance Coverage']))
    rows=frappe.db.sql('select '+select+' from `tabPatient Insurance Coverage` where name=%s for update nowait',(pool,),as_dict=True)
    if len(rows)!=1 or rows[0].docstatus!=1:frappe.throw('原预留的实际保障单已失效，须先核对。')
    return {k:str(v) if v is not None else None for k,v in rows[0].items()}


def pool_budget(source,rows=None):return checked(capacity,{k:source[k] for k in COUNTERS},holds(source['name']) if rows is None else rows)


def persist(d,target,action,reason,invoice=None,line=None,content=None,event_before=None):
    old=event_before if event_before is not None else state(d) if not d.is_new() else None
    if content is not None:
        d.content_json=canonical(content);d.content_digest=digest(content)
    d.status=target;d.revision=int(d.revision or 0)+1;d.invoice=invoice;d.invoice_line=line;d.state_digest=digest(state(d))
    with screening_operation('insurance-reservation'):
        d.insert(ignore_permissions=True) if d.is_new() else d.save(ignore_permissions=True)
        value=dict(schema='rehab-insurance-reservation-event-v1',before=old,after=state(d),reason=reason,content=json.loads(d.content_json),medical_policy_authorized=False,clinical_execution_authorized=False)
        frappe.get_doc(dict(doctype=EVENT,reservation=d.name,task=d.task,company=d.company,patient=d.patient,action=action,revision=d.revision,event_key=digest([d.name,int(d.revision)]),actor=frappe.session.user,event_time=now_datetime(),payload_json=canonical(value),payload_digest=digest(value))).insert(ignore_permissions=True)
    return d


def resolve_link(name,task):
    from rehab.insurance_coverage_api import HEADERS,COMMON
    from rehab.insurance_sources import own_fields,deny
    from rehab.insurance_coverage_rules import LINK
    if not own_fields(LINK,HEADERS|COMMON):deny()
    d=read_doc(LINK,name);value=checked(normalize_link,d.content_json);service=str(task.starts_at)[:10]
    if (d.company,d.patient,d.therapy_type)!=(task.company,task.patient,task.therapy_type):frappe.throw('项目保障关联不属于当前任务的患者、机构或项目。')
    rows=read_all(LINK,filters={'family':d.family},fields=['name','version','status','valid_from','valid_to','reviewed_at'],limit_page_length=10001)
    if len(rows)>10000:frappe.throw('项目保障版本超过完整核对范围。')
    selected=checked(select_version,rows,service,today(),accepted='Verified')
    stable,live,policy=collect(value,active=True,service_on=service)
    if selected['name']!=d.name or d.status!='Verified' or digest(stable)!=d.source_digest:frappe.throw('须选择实际服务日最新且来源一致的已核对项目保障关联。')
    # A native inpatient order already has an explicit episode anchor.
    case=read_doc('Rehab Insurance Case',d.insurance_case);case_value=json.loads(case.content_json)
    order=frappe.get_doc('Rehab Order',task.rehab_order,for_update=True)
    from rehab.state import STRUCTURED_CONTENT_SCHEMAS
    if order.get('content_schema') not in STRUCTURED_CONTENT_SCHEMAS:frappe.throw('须使用冻结实际治疗任务的结构化医嘱，不能猜测历史医嘱的计费单位。')
    from rehab.insurance_sources import native
    if native('Company',task.company)['default_currency']!=value['currency']:frappe.throw('当前尚无已核对的外币保险转账适配，不能预留将无法结转的币种。')
    if case_value['episode_type']=='Inpatient Record' and (order.care_setting not in ('Inpatient','Bedside') or order.get('inpatient_record')!=case_value['episode']):frappe.throw('任务医嘱与医保分类不是同一次实际住院。')
    if case_value['episode_type']!='Inpatient Record' and (order.care_setting!='Outpatient' or order.get('inpatient_record')):frappe.throw('不能将门诊支付就诊用于住院或床旁治疗任务。')
    if case_value['episode_type']!='Inpatient Record' and order.get('patient_encounter') and order.patient_encounter!=case_value['episode']:frappe.throw('任务医嘱与医保分类不是同一次门诊接诊。')
    if order.care_setting in ('Inpatient','Bedside') and not order.get('inpatient_record'):frappe.throw('住院治疗任务缺少实际住院关联，不能猜测支付就诊。')
    remember_selection(LINK,d)
    return d,value,stable,policy


def assert_task(task):
    """Clinical projection is boolean only: no native finance access is granted."""
    from rehab.funding_guard import task_gate
    funding=task_gate(task)
    d=by_task(task.name)
    if funding and funding['mode']=='Self Pay':
        if d and d.status!='Released':frappe.throw('当前自费分类与未结转或已收费医保记录冲突，须先处理原财务记录。')
        return
    if funding and (not d or d.insurance_case!=funding['insurance_case']):frappe.throw('本机构医保任务须先完成与本次支付分类一致的额度预留或已发生服务分配。')
    if not d:return
    if d.status!='Held' or snapshot(task)!=json.loads(d.content_json)['task']:frappe.throw('本任务尚无与当前排程一致的有效医保额度预留，须先重新核对。')
    value=json.loads(d.content_json);source=raw_pool(d.coverage)
    verify_evidence(value['evidence'],str(task.starts_at)[:10]);pool_budget(source)
    from rehab.insurance_pricing import verify_hold_pricing
    verify_hold_pricing(d,source)


def task_change(doc,method=None):
    if doc.status in ('Scheduled','Accepted','Completed'):
        from rehab.funding_guard import task_gate
        task_gate(doc)
    old=doc.get_doc_before_save()
    if not old:return
    d=by_task(doc.name)
    if not d:return
    if doc.status in ('Accepted','Completed'):assert_task(doc)
    changed=snapshot(old)!=snapshot(doc)
    if d.status=='Held' and (changed or doc.status in ('Cancelled','Not Completed')):
        raw_pool(d.coverage);d=by_task(doc.name,True)
        persist(d,'Released','Release','随实际治疗任务改期、转派或未治疗关闭释放；原任务事件保留临床操作依据。')


def session_gate(doc,method=None):
    from rehab.funding_guard import session_gate as funding_session
    funding_session(doc,method)
    if not doc.get('rehab_treatment_task'):return
    task=frappe.get_doc('Rehab Treatment Task',doc.rehab_treatment_task,for_update=True)
    assert_task(task)
    d=by_task(task.name)
    if d and doc.get('appointment'):
        episode=json.loads(d.content_json)['episode']
        if episode['episode_type']=='Patient Appointment' and doc.appointment!=episode['episode']:frappe.throw('实际治疗预约与本任务已明确的医保支付就诊不一致。')


def candidate_pools(document):
    names={r.get('reference_dn') for r in document.get('items') or [] if r.get('reference_dt')=='Therapy Session' and r.get('reference_dn')}
    if not names:return set()
    rows=frappe.db.sql('select distinct r.coverage from `tab'+RESERVATION+'` r join `tabTherapy Session` s on s.rehab_treatment_task=r.task where s.name in %s lock in share mode',(tuple(sorted(names)),))
    return {r[0] for r in rows}


def prepare_posting(ctx):
    changes=[];seen=set()
    for row in ctx.rows:
        if row['reference_dt']!='Therapy Session' or not row['reference_dn']:continue
        sessions=frappe.db.sql('select rehab_treatment_task from `tabTherapy Session` where name=%s lock in share mode',(row['reference_dn'],))
        if not sessions or not sessions[0][0]:continue
        d=by_task(sessions[0][0],True)
        if not d:continue
        if row['insurance_coverage']!=d.coverage or row['uom']!=d.billing_uom or ctx.header['currency']!=d.currency:frappe.throw('收费不能省略或更换实际治疗任务已预留的保障池、单位或币种。')
        if ctx.header['is_return']=='1':continue
        if d.name in seen:frappe.throw('同一医保预留不能重复结转收费。')
        seen.add(d.name)
        if checked(stored,row['qty'])!=checked(stored,d.qty) or checked(stored,row['insurance_coverage_amount'])!=checked(stored,d.coverage_amount):frappe.throw('实际收费数量或医保金额与任务预留不一致，须先处理真实来源差异。')
        if ctx.action=='Submit':
            if d.status!='Held':frappe.throw('实际治疗任务缺少可结转的有效医保预留。')
            task=frappe.get_doc('Rehab Treatment Task',d.task,for_update=True);assert_task(task)
            changes.append((d,'Settled','Settle',row['name']))
        else:
            if d.status!='Settled' or (d.invoice,d.invoice_line)!=(ctx.document.name,row['name']):frappe.throw('取消收费与本任务原结转的实际发票明细不一致。')
            changes.append((d,'Held','Restore',row['name']))
    for name,pool in ctx.pools.items():
        values={r.name:dict(r) for r in holds(name)}
        for d,target,action,line in changes:
            if d.coverage!=name:continue
            if target=='Settled':values.pop(d.name,None)
            else:values[d.name]=dict(name=d.name,task=d.task,qty=d.qty,coverage_amount=d.coverage_amount)
        source={**pool['before'],**pool['expected']};checked(capacity,source,list(values.values()))
    ctx.reservation_changes=changes


def apply_posting(ctx):
    for d,target,action,line in getattr(ctx,'reservation_changes',[]):
        persist(d,target,action,'随真实原生发票提交结转预留。' if target=='Settled' else '随原生收费取消恢复未计费治疗额度预留。',ctx.document.name if target=='Settled' else None,line if target=='Settled' else None)


def protect_pool(doc,method=None):
    if not holds(doc.name):return
    if method=='before_cancel' or doc.docstatus==2:frappe.throw('保障池尚有未计费的治疗额度预留，须先处理真实任务，不能直接作废保障单。')
    old=doc.get_doc_before_save()
    if old:
        from rehab.insurance_coverage_sources import MUTABLE
        fields=FIELDS['Patient Insurance Coverage']-MUTABLE-{'name'}
        if any(str(old.get(k) or '')!=str(doc.get(k) or '') for k in fields):frappe.throw('保障池尚有有效预留，不能改写其数量、价格、支付来源或有效期间。')


class TaskReservationMixin:
    def _save(self,*args,**kwargs):
        from rehab.screening_api import atomic
        return atomic(lambda:super(TaskReservationMixin,self)._save(*args,**kwargs))()

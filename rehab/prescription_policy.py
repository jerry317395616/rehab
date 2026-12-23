"""One clinical reservation ledger, serialized by the existing order lock."""
from datetime import timedelta
import frappe
from frappe.utils import get_datetime,getdate
from rehab.state import STRUCTURED_CONTENT_SCHEMAS
from rehab.prescription_rules import FrequencyViolation,normalize,canonical,safety_error,validate_occurrences
from rehab.scheduling_writes import controlled_write

TASK='Rehab Treatment Task'


def rules(order):
    if order.get('content_schema') not in STRUCTURED_CONTENT_SCHEMAS:
        if order.get('prescription_json'):frappe.throw('历史签署版本不能补写结构化治疗规则。')
        return None
    try:
        if order.get('status') not in (None,'','Draft'):
            from rehab.state import content_digest
            if order.get('order_digest')!=content_digest(order):frappe.throw('结构化规则与已提交医嘱摘要不一致。')
        value=normalize(order.get('prescription_json'))
        if canonical(value)!=order.get('prescription_json'):frappe.throw('结构化治疗规则不是冻结的规范版本。')
        error=safety_error(value)
        if error:frappe.throw(error)
        return value
    except ValueError as error:frappe.throw(str(error))


def validate(order,rows):
    value=rules(order)
    if value:
        try:validate_occurrences(value,rows,getdate(order.start_date),int(order.sessions_planned))
        except FrequencyViolation as error:
            from rehab.schedule_conflict_details import FrequencyConflict
            frappe.throw(str(error),FrequencyConflict)
        except ValueError as error:frappe.throw(str(error))


class Ledger:
    def __init__(self,order,lock=False):
        self.order=order;self.rules=rules(order);self.tasks=[];self.sessions=[];self.periods={}
        if not self.rules:return
        from rehab import execution_history as history
        from rehab.execution_rules import RUN
        suffix=' for update nowait' if lock else ''
        self.tasks=history.select(TASK,history.TASK_FIELDS,"rehab_order=%s and status in ('Scheduled','Accepted','Completed')",(order.name,),lock)
        self.sessions=history.select('Therapy Session','name,rehab_order,patient,company,therapy_type,docstatus,start_date,start_time,duration,rehab_treatment_task','rehab_order=%s and docstatus!=2',(order.name,),lock)
        runs=history.select(RUN,history.RUN_FIELDS,'rehab_order=%s',(order.name,),lock)
        tasks={r.name:r for r in self.tasks}
        extra={r.treatment_task for r in runs}|{r.rehab_treatment_task for r in self.sessions if r.rehab_treatment_task}
        tasks.update({r.name:r for r in history.task_rows(extra-set(tasks),lock)})
        if not extra.issubset(tasks):frappe.throw('实际记录缺少关联治疗任务，须核对来源。')
        all_runs={r.name:r for r in runs}
        all_runs.update({r.name:r for r in history.by_tasks(tasks,lock)})
        self.tasks=list(tasks.values());self.periods=history.periods(tasks,list(all_runs.values()))
        from rehab.interruption_api import reviewed_sources
        self.interruption_reviews=reviewed_sources(list(all_runs.values()),lock)
        if len(self.tasks)>history.MAX or len(all_runs)>history.MAX:frappe.throw('医嘱执行历史范围过大，不能截断。')
        for row in [*self.tasks,*self.sessions]:
            if row.rehab_order!=order.name or any(row.get(k)!=order.get(k) for k in ('patient','company','therapy_type')):
                frappe.throw('实际历史与医嘱来源不一致，请先核对。')

    def occurrences(self,exclude_tasks=(),exclude_session=None):
        from rehab.execution_history import checked
        from rehab.execution_history_rules import native_interval,match_native,instant
        from rehab.execution_rules import SCHEMA
        excluded=set([exclude_tasks] if isinstance(exclude_tasks,str) else (exclude_tasks or []));tasks={r.name:r for r in self.tasks}
        sessions={r.name:r for r in self.sessions if r.name!=exclude_session};by_task={}
        for session in sessions.values():
            if session.rehab_treatment_task:
                if session.rehab_treatment_task in by_task:frappe.throw('同一治疗任务存在多份未撤销治疗记录，须核对后继续。')
                by_task[session.rehab_treatment_task]=session
        result=[];used=set()
        for name,task in tasks.items():
            session=by_task.get(name) or sessions.get(task.therapy_session)
            period=self.periods.get(name)
            if task.status not in ('Scheduled','Accepted','Completed') and not period:
                if session:frappe.throw('已关闭任务仍有实际记录来源待核对。')
                continue
            if task.status=='Completed' and not session:frappe.throw('已完成任务缺少有效提交的治疗记录。')
            start,end=checked(instant,task.starts_at),checked(instant,task.ends_at)
            if end<=start:frappe.throw('原治疗任务缺少有效计划时段，须先核对来源。')
            if session:
                if task.get('execution_schema')==SCHEMA and not period:frappe.throw('本版实际治疗缺少对应的现场执行流水，请核对原始来源。')
                if session.rehab_treatment_task!=name:frappe.throw('任务与原生实际记录的冻结关联不一致。')
                a,b=checked(native_interval,session)
                if period:checked(match_native,period,session)
                elif a<start or b>end:frappe.throw('原生实际记录超出排定时段，请核对原始来源。')
                used.add(session.name)
                if task.status=='Completed' and session.docstatus!=1:frappe.throw('已完成任务缺少有效提交的治疗记录。')
                if session.docstatus==1:start,end=a,b
            if name in excluded:continue
            if period:start,end=period['start'],period['end']
            result.append({'key':name,'start':start,'end':end,'equipment':bool(task.equipment),
                'source':period['source'] if period else 'native-session' if session and session.docstatus==1 else 'reservation',
                'open':period['open'] if period else False,'interrupted':period['interrupted'] if period else False,
                'interruption_review':getattr(self,'interruption_reviews',{}).get(name),
                'actual_end':period['actual_end'] if period else end if session and session.docstatus==1 else None})
        for session in sessions.values():
            if session.name in used or session.rehab_treatment_task in excluded:continue
            if not session.start_date or session.start_time is None or not session.duration:frappe.throw('已登记治疗记录缺少完整时段，不能判定结构化频次。')
            if session.rehab_treatment_task:frappe.throw('原生实际记录与任务关联缺失，不能按独立记录重复计数。')
            start,end=checked(native_interval,session)
            result.append({'key':'session_'+session.name,'start':start,'end':end,
                'equipment':bool(next((r.equipment for r in self.tasks if r.name==session.rehab_treatment_task),False))})
        return result


def assert_slot(order,start,end,equipment=None,exclude=None,lock=False):
    ledger=Ledger(order,lock)
    if ledger.rules:validate(order,[*ledger.occurrences(exclude),{'key':'proposed','start':get_datetime(start),'end':get_datetime(end),'equipment':bool(equipment)}])
    from rehab.cross_order_runtime import assert_order_slot
    assert_order_slot(order,start,end,exclude_tasks=exclude,lock=lock)


def assert_plan(order,assignments,lock=False):
    ledger=Ledger(order,lock)
    if ledger.rules:validate(order,[*ledger.occurrences(),*[{'key':r['job'],'start':get_datetime(r['starts_at']),'end':get_datetime(r['ends_at']),'equipment':bool(r.get('equipment'))} for r in assignments]])


def assert_task(task,start=None,end=None,lock=True):
    order=frappe.get_doc('Rehab Order',task.rehab_order)
    if lock:order=frappe.get_doc('Rehab Order',task.rehab_order,for_update=True)
    assert_slot(order,start or task.starts_at,end or task.ends_at,task.equipment,task.name,lock)


def assert_unrecorded(task):
    from rehab.execution_api import assert_unstarted
    assert_unstarted(task)
    if task.get('therapy_session'):frappe.throw('任务已关联原生治疗记录，不能改期、转派或登记关闭。')
    if frappe.db.sql('select name from `tabTherapy Session` where rehab_treatment_task=%s and docstatus!=2 limit 1 for update',(task.name,)):
        frappe.throw('任务已有未撤销的原生治疗记录，不能改期、转派或登记关闭；请先处理真实治疗记录。')


@controlled_write
def assert_clinical_record(task,start,end):
    """Apply the same signed dose and current shift to the real specialty form."""
    order=frappe.get_doc('Rehab Order',task.rehab_order,for_update=True)
    if not rules(order):
        assert_task(task,start,end,True)
        return
    start,end=get_datetime(start),get_datetime(end)
    if not task.accepted_at or get_datetime(task.accepted_at)>start:frappe.throw('专项实际开始时间不能早于本任务接单时间。')
    from rehab.scheduling_api import _therapist
    _therapist(task.assigned_to,order)
    if not frappe.db.sql("select name from `tabRehab Staff Shift` where therapist=%s and company=%s and department=%s and therapy_type=%s and enabled=1 and coalesce(credential_reference,'')!='' and coalesce(verified_by,'')!='' and starts_at<=%s and ends_at>=%s limit 1 for update nowait",(task.assigned_to,order.company,order.clinical_department,order.therapy_type,start,end)):frappe.throw('专项实际时段缺少同机构、科室和项目的已核验资质班次。')
    assert_task(task,start,end,True)


@controlled_write
def assert_session(doc,order):
    if not rules(order):return
    if not doc.get('start_date') or doc.get('start_time') is None or not doc.get('duration'):frappe.throw('结构化医嘱治疗记录须提供完整实际时段。')
    start=get_datetime(str(doc.start_date)+' '+str(doc.start_time));end=start+timedelta(minutes=float(doc.duration))
    user=frappe.db.get_value('Healthcare Practitioner',doc.practitioner,'user_id') if doc.practitioner else None
    rows=frappe.db.sql("select name from `tabRehab Treatment Task` where rehab_order=%s and patient=%s and assigned_to=%s and status='Accepted' and starts_at<=%s and ends_at>=%s order by name limit 2 for update nowait",(order.name,doc.patient,user or '',start,end),as_dict=True)
    extended = not rows and bool(doc.get('rehab_treatment_task'))
    if extended:
        rows = frappe.db.sql(
            "select name from `tabRehab Treatment Task` where name=%s and rehab_order=%s and patient=%s "
            "and assigned_to=%s and status='Accepted' and starts_at<=%s and ends_at>%s and ends_at<%s for update nowait",
            (doc.rehab_treatment_task, order.name, doc.patient, user or '', start, start, end), as_dict=True)
    if len(rows)!=1:frappe.throw('新版本医嘱须先接单，并在对应任务时段内登记治疗记录。')
    task=frappe.get_doc(TASK,rows[0].name,for_update=True);task.check_permission('read')
    from rehab.execution_api import require_run
    run = require_run(task,ended=True,start=start,end=end,writer=True)
    if extended:
        from rehab.execution_history_rules import matches_checked_extension
        if not matches_checked_extension(task, run, doc, rules(order), frappe.utils.now_datetime()):
            frappe.throw('实际时段超出预约，且与开始时核验的完整执行时段不一致，请核对执行流水。')
    if not task.accepted_at or get_datetime(task.accepted_at)>start:frappe.throw('实际治疗开始时间不能早于此任务的接单时间。')
    from rehab.scheduling_api import _therapist
    _therapist(task.assigned_to,order)
    if not frappe.db.sql("select name from `tabRehab Staff Shift` where therapist=%s and company=%s and department=%s and therapy_type=%s and enabled=1 and coalesce(credential_reference,'')!='' and coalesce(verified_by,'')!='' and starts_at<=%s and ends_at>=%s limit 1 for update nowait",
            (task.assigned_to,order.company,order.clinical_department,order.therapy_type,start,end)):
        frappe.throw('实际治疗时段缺少覆盖此机构、科室和项目的已核验资质班次。')
    if doc.get('rehab_treatment_task') and doc.rehab_treatment_task!=task.name:frappe.throw('治疗记录绑定任务与当前接单任务不一致。')
    if not doc.is_new() and not doc.get('rehab_treatment_task'):frappe.throw('既有未绑定记录不能补写为新任务的实际执行。')
    doc.rehab_treatment_task=task.name
    others=frappe.db.sql('select name from `tabTherapy Session` where rehab_treatment_task=%s and docstatus!=2 and name!=%s limit 1 for update nowait',(task.name,doc.name or ''))
    if others:frappe.throw('每个治疗任务只能关联一份未撤销的原生治疗记录。')
    ledger=Ledger(order,True)
    validate(order,[*ledger.occurrences(task.name,doc.name),{'key':doc.name or 'actual','start':start,'end':end,'equipment':bool(task.equipment)}])
    from rehab.cross_order_runtime import assert_order_slot
    assert_order_slot(order,start,end,exclude_tasks=task.name,exclude_session=doc.name,lock=True)


def microseconds(value,anchor):
    delta=value-anchor
    return delta.days*86400000000+delta.seconds*1000000+delta.microseconds


def solver_constraints(order,ledger,anchor,end):
    """Anonymous exact-integer constraints; no clinical text or absolute dates."""
    value=ledger.rules
    if not value:return None
    rows=ledger.occurrences();validate(order,rows)
    margin=timedelta(days=value['period_days'],minutes=value['gap_minutes']+720)
    return {'schema':'rehab-prescription-model-v1','period_kind':value['period_kind'],'period_days':value['period_days'],'period_limit':value['period_limit'],
        'anchor_phase_days':(anchor.date()-getdate(order.start_date)).days%value['period_days'],'gap_minutes':value['gap_minutes'],
        'history':[{'start_us':microseconds(r['start'],anchor),'end_us':microseconds(r['end'],anchor)} for r in rows if r['end']>anchor-margin and r['start']<end+margin]}


def assert_charge(invoice,row,order):
    @controlled_write
    def check():
        if not rules(order):return
        if row.get('reference_dt')!='Therapy Session' or not row.get('reference_dn'):
            frappe.throw('结构化医嘱收费须引用对应的已提交实际治疗记录，不能按计划或项目预收费。')
        frappe.db.sql('select name from `tabTherapy Session` where name=%s for update nowait',(row.reference_dn,))
        session=frappe.get_doc('Therapy Session',row.reference_dn,for_update=True)
        if session.get('rehab_treatment_task'):frappe.db.sql('select name from `tabRehab Treatment Task` where name=%s for update nowait',(session.rehab_treatment_task,))
        task=frappe.get_doc(TASK,session.rehab_treatment_task,for_update=True) if session.get('rehab_treatment_task') else None
        if session.docstatus!=1 or session.rehab_order!=order.name or not task or task.status!='Completed' or task.therapy_session!=session.name or any(task.get(k)!=order.get(k) for k in ('patient','company','therapy_type')) or task.rehab_order!=order.name:
            frappe.throw('收费前须完成该任务的实际治疗记录提交及任务闭环。')
        if invoice.get('is_return'):return
        from decimal import Decimal
        from rehab.charge_billing import line_for
        mapped = line_for(order,row)
        if not mapped and Decimal(str(row.get('qty') or 0))!=1:frappe.throw('当前结构化治疗以一次实际治疗为一个收费单位，收费数量须为 1。')
        duplicates=[r for r in invoice.get('items',[]) if r.get('reference_dt')=='Therapy Session' and r.get('reference_dn')==session.name]
        if mapped:
            keys = [line_for(order,entry)['key'] for entry in duplicates]
            if len(keys)!=len(set(keys)):frappe.throw('同一份实际治疗记录的同一收费明细不能重复收费。')
        elif len(duplicates)!=1:frappe.throw('同一份实际治疗记录不能在同一发票中重复收费。')
        if frappe.db.sql("select i.name from `tabSales Invoice Item` i join `tabSales Invoice` p on p.name=i.parent where i.reference_dt='Therapy Session' and i.reference_dn=%s and i.docstatus!=2 and p.docstatus!=2 and coalesce(p.is_return,0)=0 and i.parent!=%s limit 1 for update nowait",(session.name,invoice.name or '')):
            frappe.throw('此治疗记录已有未撤销的收费或待提交收费，不能重复收费。')
    return check()

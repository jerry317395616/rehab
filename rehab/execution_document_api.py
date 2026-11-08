"""Read exact execution, document and local billing evidence independently."""
import json
import frappe
from rehab.execution_rules import RUN
from rehab.execution_api import _read
from rehab.consent_sources import source, filtered_read
from rehab.consent_rules import CASE, SIGNATURE, PARTIES
from rehab.execution_document_rules import capture_rows, binding_state
from rehab.protocol_permissions import fields_allowed
from rehab.screening_api import atomic


def native_records(task, run):
    from rehab.assessment_api import _visible_link
    from rehab.execution_history_rules import native_interval, match_native, run_period
    from frappe.utils import now_datetime
    fields = {'patient', 'company', 'therapy_type', 'rehab_order', 'rehab_treatment_task',
              'practitioner', 'start_date', 'start_time', 'duration', 'docstatus'}
    if not fields_allowed('Therapy Session', fields):
        return []
    names = frappe.get_all('Therapy Session', filters={'rehab_treatment_task': task.name,
        'docstatus': ['!=', 2]}, pluck='name', limit_page_length=3)
    result = []
    period = run_period(task, run, now_datetime())
    for name in names:
        if not _visible_link('Therapy Session', name):
            continue
        doc = frappe.get_doc('Therapy Session', name)
        doc.check_permission('read')
        if (any(doc.get(k) != task.get(k) for k in ('patient', 'company', 'therapy_type', 'rehab_order'))
                or not fields_allowed('Healthcare Practitioner', {'user_id'})
                or not _visible_link('Healthcare Practitioner', doc.practitioner)
                or frappe.db.get_value('Healthcare Practitioner', doc.practitioner, 'user_id') != run.actor):
            continue
        try:
            native_interval(doc)
            match_native(period, doc)
        except ValueError:
            continue
        result.append(dict(name=name, docstatus=doc.docstatus,
            status='已提交原生记录' if doc.docstatus == 1 else '原生记录草稿'))
    return result


def local_bills(task, records):
    """A local submitted invoice is never labeled a successful HIS receipt."""
    if not records or not fields_allowed('Sales Invoice', {'patient', 'company', 'status', 'items', 'docstatus'}):
        return []
    levels = set(frappe.get_meta('Sales Invoice').get_permlevel_access(permission_type='read', user=frappe.session.user))
    if frappe.session.user != 'Administrator' and any(frappe.get_meta('Sales Invoice Item').get_field(k).permlevel not in levels
            for k in ('reference_dt', 'reference_dn')):
        return []
    rows = frappe.get_all('Sales Invoice Item', filters={'reference_dt': 'Therapy Session',
        'reference_dn': ['in', [r['name'] for r in records]], 'parenttype': 'Sales Invoice', 'parentfield': 'items'},
        pluck='parent', limit_page_length=101)
    if len(rows) > 100:
        frappe.throw('关联收费单过多，请到计费工作台按原治疗记录核对。')
    return frappe.get_list('Sales Invoice', filters={'name': ['in', rows or ['__none__']],
        'patient': task.patient, 'company': task.company}, fields=['name', 'docstatus', 'status'],
        order_by='creation desc', limit_page_length=100)


def document(case):
    from rehab.consent_api import staff_case
    case, snapshot, fresh, party = staff_case(case.name)
    rows = frappe.get_all(SIGNATURE, filters={'consent_case': case.name},
        fields=['name', 'consent_case', 'party', 'actor', 'actor_name', 'captured_at',
            'snapshot_digest', 'capture_json', 'capture_digest', 'signature_verified'],
        order_by='creation,name', limit_page_length=5)
    try:
        for row in rows:
            row['capture'] = json.loads(row.pop('capture_json'))
        captures = capture_rows(case, snapshot, rows)
    except (ValueError, TypeError) as error:
        frappe.throw(str(error))
    from rehab.integrations import document_verification
    verification=document_verification(case,snapshot,fresh)
    parties = []
    for role, person in snapshot['participants'].items():
        capture = next((r for r in captures if r['party'] == role), None)
        parties.append(dict(party=role, role=PARTIES[role], name=person['name'],
            status=('已拒绝' if capture['decision'] == 'Decline' else verification['label'] if verification.get('verified') else '已采集，未验签') if capture else '待本人采集',
            method=({'Typed': '本人姓名确认', 'Handwritten': '本人手写采集'}.get(capture['method'], '待采集')) if capture else '待本人选择',
            captured_at=capture['captured_at'] if capture else None,
            own=bool(person['user'] == frappe.session.user), verified=bool(verification.get('verified'))))
    return dict(name=case.name, title=snapshot['title'], version=snapshot['version'], patient_name=snapshot['patient_name'],
        snapshot_digest=case.snapshot_digest, source_digest=case.source_digest,
        status=case.status, fresh=fresh, body=snapshot['body'], source=snapshot['source'],
        issued_at=case.issued_at, parties=parties, current_party=party,
        can_open=True, verified=bool(verification.get('verified')),verification=verification,provider_status=verification['provider_status'])


@frappe.whitelist(methods=['POST'])
def get_state(name):
    task, order, run = _read(name)
    if not run or run.status != 'Ended':
        frappe.throw('请先保存本次实际结束；中断记录须按异常交接处理。')
    run, snapshot = source(RUN, run.name, frappe.session.user)
    names = frappe.get_all(CASE, filters={'source_doctype': RUN, 'source_name': run.name},
        fields=['name', 'status'], order_by='creation desc,name desc', limit_page_length=101)
    if len(names) > 100:
        frappe.throw('本次执行文书版本过多，请在文书中心核对；不能截断版本后继续。')
    active = [r for r in names if r.status in ('Open', 'Collected')]
    chosen = active[0] if len(active) == 1 else names[0] if not active and names else None
    current = filtered_read(lambda: document(chosen)) if chosen else None
    from rehab.consent_api import can_issue
    from rehab.treatment_workstation_api import staff_name
    records = native_records(task, run)
    bills = local_bills(task, records)
    legacy = frappe.db.exists(CASE, {'source_doctype': 'Rehab Treatment Task', 'source_name': task.name,
        'status': ['in', ['Open', 'Collected']]})
    binding_status = binding_state(len(active), bool(legacy), bool(chosen), current)
    can_create = bool(not active and not legacy and can_issue(RUN, run))
    reason = ('本次执行存在多份在用文书，请到文书中心核对。' if len(active) > 1 else
        '原任务已有旧版待签文书，请到文书中心核对，不能重复发出。' if legacy else
        '原文书需要独立权限或来源核对。' if chosen and not current else
        '文书来源或本人授权已变化，请核对原版本。' if current and not current['fresh'] else
        'CA服务尚未接入；本人采集保持未验证，不能作为已签文书或收费依据。')
    can_result=bool(len(active)==1 and not legacy and current and current.get('fresh') and current.get('verified'))
    if can_result:reason=current['verification']['label']
    return dict(source=snapshot, actor_name=staff_name(run.actor), document=current, binding_status=binding_status,
        can_create=can_create, can_result=can_result, reason=reason,
        native_records=records, local_bills=bills,
        archive=dict(status='Unverified', label='尚无可核对的归档回执', receipt=None),
        fee=dict(status='Unverified', label='已找到可调阅本地收费单' if bills else '费用结果待独立核对',
            his_receipt=None),
        provider_status=current.get('provider_status','NotConfigured') if current else 'NotConfigured',
        note='实际结束、本人采集、验签、归档及收费回执分别核对；打开页面不新增执行或费用。')


@frappe.whitelist(methods=['POST'])
@atomic
def register_native(name,expected_modified,therapy_plan=None,confirmed=False):
    """Materialize the signed actual run, never a second or planned execution."""
    from decimal import Decimal
    from frappe.utils import get_datetime
    from rehab.execution_api import _own,require_run
    from rehab.integrations import assert_execution_document
    from rehab.protocol_api import actor_lock,checked
    from rehab.patient_portal_rules import consent
    from rehab.execution_history_rules import native_interval,match_native,run_period
    from rehab import scheduling_api
    actor_lock();checked(consent,confirmed)
    task,order,run=_read(name,True);_own(task,run)
    if task.status!='Completed' and str(task.modified)!=str(get_datetime(expected_modified)):frappe.throw('原任务已变化，请先刷新。',frappe.TimestampMismatchError)
    run=require_run(task,ended=True,writer=True)
    verification=assert_execution_document(task,run)
    from rehab.prescription_policy import assert_task
    assert_task(task,start=run.actual_start,end=run.actual_end,lock=True)
    people=frappe.get_all('Healthcare Practitioner',filters={'user_id':run.actor,'status':'Active'},pluck='name',limit_page_length=2)
    visible=frappe.get_list('Healthcare Practitioner',filters={'user_id':run.actor,'status':'Active'},pluck='name',limit_page_length=2)
    if len(people)!=1 or people!=visible:frappe.throw('须核对唯一且当前可读取的实际执行医务人员。')
    # Marley Therapy Plan is normally non-submittable. Respect its native
    # lifecycle rather than demanding an impossible docstatus=1.
    submitted=bool(frappe.get_meta('Therapy Plan').is_submittable)
    plans=frappe.get_list('Therapy Plan',filters={'rehab_order':order.name,'patient':task.patient,'company':task.company,
        'docstatus':1 if submitted else 0,'status':['!=','Cancelled']},pluck='name',limit_page_length=101)
    if therapy_plan:
        if therapy_plan not in plans:frappe.throw('请选择本医嘱本患者且原生状态有效的治疗计划。')
    elif len(plans)==1:therapy_plan=plans[0]
    else:frappe.throw('须明确选择本医嘱本患者的一份有效治疗计划。')
    plan=frappe.get_doc('Therapy Plan',therapy_plan,for_update=True);plan.check_permission('read')
    if (plan.patient,plan.company,plan.rehab_order,plan.docstatus)!=(task.patient,task.company,order.name,1 if submitted else 0) or plan.status=='Cancelled':frappe.throw('原生治疗计划已变化，请重新核对。')
    if not any(row.therapy_type==task.therapy_type and int(row.no_of_sessions or 0)>0 for row in plan.therapy_plan_details):frappe.throw('原生治疗计划没有本次治疗项目及有效次数。')
    rows=frappe.db.sql('select name from `tabTherapy Session` where rehab_treatment_task=%s and docstatus!=2 order by name limit 2 for update',(task.name,),pluck=True)
    if len(rows)>1:frappe.throw('本次执行已有多份原生记录，须先核查，不能重复归集。')
    if rows:
        session=frappe.get_doc('Therapy Session',rows[0]);session.check_permission('read')
        if session.docstatus!=1:frappe.throw('本次执行已有原生草稿，请先核对该原记录。')
    else:
        start,end=get_datetime(run.actual_start),get_datetime(run.actual_end)
        delta=end-start;microseconds=delta.days*86400000000+delta.seconds*1000000+delta.microseconds
        session=frappe.get_doc(dict(doctype='Therapy Session',patient=task.patient,company=task.company,rehab_order=order.name,rehab_treatment_task=task.name,
            therapy_plan=therapy_plan,therapy_type=task.therapy_type,practitioner=people[0],start_date=str(start.date()),start_time=str(start.time()),duration=Decimal(microseconds)/Decimal(60000000)))
        session.insert();session.submit()
    if (session.patient,session.company,session.rehab_order,session.rehab_treatment_task,session.therapy_type,session.practitioner,session.therapy_plan)!=(task.patient,task.company,order.name,task.name,task.therapy_type,people[0],therapy_plan):frappe.throw('原生记录与本次执行的患者、项目、人员、计划或原医嘱不一致。')
    period=run_period(task,run,frappe.utils.now_datetime())
    checked(native_interval,session);checked(match_native,period,session)
    task.reload()
    if task.status!='Completed':scheduling_api.change_task(task.name,'complete',str(task.modified),therapy_session=session.name)
    elif task.therapy_session!=session.name:frappe.throw('已完成任务的原生记录关联不一致。')
    return dict(name=task.name,therapy_session=session.name,status='Completed',verification_scope=verification['scope'],billing_created=False,
        message='【演示】已按原执行、本人采集及本地软件证明归集原生记录；未新增费用。' if verification['scope']=='Demonstration' else '已按原执行及有效签署归集原生治疗记录；未新增费用。')

"""Live responsibility, eligibility and transfer for the V15 workbench."""
from datetime import timedelta

import frappe
from frappe.utils import get_datetime, getdate, now_datetime

from rehab import assessment_api as A, scheduling_api as T, workbench_v15_store as S
from rehab.assessment_rules import ACTIVE_STATES, assessment_operation
from rehab.protocol_permissions import fields_allowed

ASSESSMENT = A.TASK
TREATMENT = T.TASK
NURSING = 'Rehab Nursing Task'
REVIEW = 'Rehab Order'
RF=('patient','patient_name','company','clinical_department','clinical_reviewer','requested_by',
    'status','therapy_type','inpatient_record','patient_encounter','submitted_at','modified','creation')
AF = ('patient','patient_name','company','department','assigned_to','assigned_role','assigned_by',
      'due_date','status','stage','care_setting','inpatient_record','patient_encounter',
      'submitted_at','submitted_by','modified','creation','docstatus','template_name_snapshot')
TF = ('patient','patient_name','company','department','assigned_to','scheduled_by','starts_at',
      'ends_at','status','therapy_type','equipment','room','rehab_order','modified','creation')
NF = ('patient','patient_name','company','department','assigned_to','assigned_by','due_at',
      'status','therapy_type','rehab_order','modified','creation')
LIVE = {'Assigned','In Progress','Scheduled','Accepted','Verified','Mismatch','Pending Review'}
SOURCES = {'assessment':(ASSESSMENT,AF),'treatment':(TREATMENT,TF),'nursing':(NURSING,NF),'review':(REVIEW,RF)}


def username(user):
    return frappe.db.get_value('User', user, 'full_name') or user if user else ''


def source(kind, name, lock=False):
    S.text(name, '原任务编号')
    if kind == 'assessment':
        dt, fields = ASSESSMENT, AF
        doc = A._read_task(name, lock)
    elif kind == 'treatment':
        dt, fields = TREATMENT, TF
        doc = T._read(name)
        if lock:
            doc = frappe.get_doc(dt, name, for_update=True)
            if not T.task_permission(doc):
                S.deny()
    elif kind == 'nursing':
        from rehab import nursing_api as N
        dt, fields = NURSING, NF
        doc = N.read_task(name)
        if lock:
            doc = frappe.get_doc(dt,name,for_update=True)
            if not N.task_permission(doc):
                S.deny()
    elif kind == 'review':
        dt,fields=REVIEW,RF
        doc=frappe.get_doc(dt,name,for_update=lock);doc.check_permission('read')
    else:
        S.deny()
    department=doc.get('department') or doc.get('clinical_department')
    if not fields_allowed(dt, set(fields)) or not S.scope(doc.company, department, applicable=dt):
        S.deny()
    return doc


def order_for(doc):
    order = T._order(doc.rehab_order)
    if (order.patient, order.company, order.clinical_department) != (doc.patient, doc.company, doc.department):
        S.deny('治疗任务与原医嘱的患者、机构或科室不一致。')
    return order


def encounter(doc):
    if doc.doctype == ASSESSMENT:
        return ('ip:'+doc.inpatient_record if doc.inpatient_record else
                'pe:'+doc.patient_encounter if doc.patient_encounter else '')
    from rehab.treatment_hold_rules import order_encounter
    if doc.doctype == REVIEW:return order_encounter(doc) or ''
    return order_encounter(order_for(doc)) or ''


def episode(doc, visit):
    from rehab.patient_episode_api import read_episode
    section, name = ('assessments', doc.name) if doc.doctype == ASSESSMENT else ('orders', doc.name if doc.doctype==REVIEW else doc.rehab_order)
    linked = frappe.get_all('Rehab Patient Episode Link', filters=dict(section=section, source_name=name,
                patient=doc.patient, company=doc.company, status='Active'), pluck='episode', limit_page_length=21)
    for label in linked if len(linked) <= 20 else ():
        value = S.checked(read_episode, label)
        if value and value[0].encounter_key == visit and value[0].status == 'Active':
            return label
    return ''


def location(doc, visit):
    if doc.doctype == TREATMENT and doc.room and A._visible_link('Rehab Resource', doc.room):
        return frappe.db.get_value('Rehab Resource', doc.room, 'resource_name') or doc.room
    if visit.startswith('ip:'):
        from rehab.inpatient_context import current_admission
        current = current_admission(doc.patient, doc.company, visit[3:])
        return current.get('bed_name') if current['state'] == 'current' else '住院'
    return '住院' if visit.startswith('ip:') else '门诊' if visit.startswith('pe:') else '待核对'


def active_visit(doc, require_bound=True):
    visit = encounter(doc)
    if not visit:
        if require_bound:
            frappe.throw('原任务没有已核对的就诊，暂不能床旁办理。')
        return ''
    if visit.startswith('ip:'):
        record = frappe.get_doc('Inpatient Record', visit[3:])
        if record.docstatus == 2 or record.status not in ('Admitted','Discharge Scheduled') or (
            record.patient, record.company, record.name) != (
                doc.patient, doc.company, frappe.db.get_value('Patient', doc.patient, 'inpatient_record')):
            frappe.throw('患者已出院或就诊已变更，请核对原任务。')
    elif visit.startswith('pe:'):
        record = frappe.get_doc('Patient Encounter', visit[3:])
        if record.docstatus == 2 or (record.patient, record.company) != (doc.patient, doc.company):
            frappe.throw('关联门诊就诊已作废或身份已变更。')
    else:
        frappe.throw('无法确认原任务的就诊来源。')
    return visit


def device_issue(doc, at=None, lock=False):
    if doc.doctype != TREATMENT or not doc.equipment or doc.status not in ('Scheduled','Accepted'):
        return None
    if frappe.db.exists('Rehab Treatment Execution', {'treatment_task': doc.name}):
        return None
    from rehab.operations_v13_equipment import stopped
    if not frappe.db.exists('Rehab Resource', doc.equipment):
        return None
    res = frappe.get_doc('Rehab Resource', doc.equipment)
    if (res.company,res.department)!=(doc.company,doc.department):
        return None
    if not stopped(res,lock=lock):
        return None
    work = frappe.get_all('Rehab Operations Workspace', filters=dict(kind='WorkOrder', source_name=res.name,
                        company=doc.company, department=doc.department), fields=['name','status','content_json'],
                        order_by='creation desc', limit_page_length=30)
    holds = set(frappe.get_all('Rehab Equipment Hold',filters={'resource':res.name,'status':'Open'},
                               pluck='name',limit_page_length=100))
    for row in work:
        value = frappe.parse_json(row.content_json)
        if value.get('hold') in holds:
            return dict(device=res.name, label=res.resource_name, work_order=row.name, hold=value['hold'])
    return dict(device=res.name, label=res.resource_name, work_order='', hold='')


def serialize(doc, verbose=False, compact=False, queue_projection=False):
    if compact or queue_projection:
        kind={ASSESSMENT:'assessment',TREATMENT:'treatment',NURSING:'nursing',REVIEW:'review'}[doc.doctype]
        actor=doc.clinical_reviewer if doc.doctype==REVIEW else doc.assigned_to
        value=dict(kind=kind,name=doc.name,patient=doc.patient,patient_name=doc.patient_name,
            company=doc.company,department=doc.get('department') or doc.get('clinical_department'),
            actor=actor,actor_name=username(actor),status=doc.status,
            label=doc.get('template_name_snapshot') or doc.get('therapy_type') or kind)
        if queue_projection:
            at=str(doc.creation)[:10] if kind=='review' else str(doc.due_date) if kind=='assessment' else str(doc.due_at if kind=='nursing' else doc.starts_at)
            due='' if kind=='review' else str(doc.due_date)+' 23:59:59' if kind=='assessment' else str(doc.due_at if kind=='nursing' else doc.ends_at)
            value.update(at=at,due=due,version=str(doc.modified),created=str(doc.creation),
                route={'review':'/03/04','assessment':'/03/01','nursing':'/04/05','treatment':'/04/03'}[kind],
                issue=device_issue(doc),care=doc.get('care_setting') or '')
        return value
    if doc.doctype==REVIEW:
        visit=encounter(doc)
        result=dict(kind='review',name=doc.name,patient=doc.patient,patient_name=doc.patient_name,
            encounter=visit,episode=episode(doc,visit) if visit else '',company=doc.company,department=doc.clinical_department,
            location=location(doc,visit),actor=doc.clinical_reviewer,actor_name=username(doc.clinical_reviewer),
            status=doc.status,due='',at=str(doc.creation)[:10],version=str(doc.modified),created=str(doc.creation),overdue=False,
            label='临床签收 · '+doc.therapy_type,issue=None,route='/03/04',care='Inpatient' if visit.startswith('ip:') else 'Outpatient' if visit.startswith('pe:') else '')
        if verbose:result.update(can_start=doc.clinical_reviewer==frappe.session.user and doc.status=='Pending Review' and 'Rehab Clinical Reviewer' in S.roles(),
            can_transfer=False,history=[dict(at=str(doc.creation),label='原医嘱建立',actor=username(doc.requested_by)),dict(at=str(doc.submitted_at),label='提交临床签收',actor=username(doc.requested_by))])
        return result
    assess = doc.doctype == ASSESSMENT
    nursing = doc.doctype == NURSING
    visit = encounter(doc)
    due = (str(doc.due_date)+' 23:59:59') if assess else str(doc.due_at if nursing else doc.ends_at)
    at = str(doc.due_date) if assess else str(doc.due_at if nursing else doc.starts_at)
    try:
        overdue = doc.status in LIVE and get_datetime(due) < now_datetime()
    except (ValueError, TypeError):
        overdue = False
    result = dict(kind='assessment' if assess else 'nursing' if nursing else 'treatment', name=doc.name, patient=doc.patient,
                  patient_name=doc.patient_name, encounter=visit, episode=episode(doc, visit) if visit else '',
                  company=doc.company, department=doc.department, location=location(doc, visit),
                  actor=doc.assigned_to, actor_name=username(doc.assigned_to), status=doc.status, due=due,
                  at=at, version=str(doc.modified), created=str(doc.creation), overdue=overdue,
                  label=(doc.template_name_snapshot or {'Initial':'初期评估','Interim':'阶段评估','Final':'末期评估'}.get(doc.stage,'康复评估'))
                        if assess else ('护理核验 · ' if nursing else '')+doc.therapy_type,
                  issue=device_issue(doc), route='/03/01' if assess else '/04/05' if nursing else '/04/03',
                  care='Inpatient' if visit.startswith('ip:') else 'Outpatient' if visit.startswith('pe:') else '')
    if verbose:
        result['can_start'] = doc.assigned_to == frappe.session.user and doc.status in LIVE and (
            not assess or doc.assigned_role in S.roles())
        result['can_transfer'] = assess and doc.status in ACTIVE_STATES and can_assign(doc)
        result['history'] = [dict(at=str(doc.creation), label='原业务建立',
                                  actor=username(doc.assigned_by if assess or nursing else doc.scheduled_by))]
        for r in reversed(S.rows('assessment_transfer', {'source':doc.name}, limit=100)) if assess else ():
            if frappe.session.user not in (r.principal, S.body(r)['from'], S.body(r)['sender']) and not A._can_assign():
                continue
            result['history'].append(dict(at=str(r.creation), label='提交转交申请', actor=username(S.body(r)['sender'])))
            if r.state == 'Accepted':
                result['history'].append(dict(at=str(r.modified), label='接收任务', actor=username(r.principal)))
            elif r.state == 'Superseded':
                result['history'].append(dict(at=str(r.modified), label='旧版本转交已失效', actor=username(r.principal)))
        if assess and doc.submitted_at:
            result['history'].append(dict(at=str(doc.submitted_at),label='原评估已提交',actor=username(doc.get('submitted_by'))))
    return result


def can_assign(doc):
    user = frappe.session.user
    return user != 'Administrator' and (
        bool(S.roles() & {'Rehab Manager','Rehab Physician'}) or (doc.assigned_to == user and S.authorized(S.ASSIGN)))


def verify(doc, user, bedside=False):
    if doc.doctype==REVIEW:
        if bedside or doc.clinical_reviewer!=user or doc.status!='Pending Review' or 'Rehab Clinical Reviewer' not in S.roles(user):S.deny('原签收事项已变更或当前临床签收岗位已撤回。')
        active_visit(doc,require_bound=False)
        from rehab.state import content_digest
        if doc.order_digest!=content_digest(doc):frappe.throw('原医嘱内容摘要已变化，请核对来源。')
        return
    if doc.assigned_to != user or doc.status not in LIVE:
        S.deny('原任务已变更归属或关闭，请刷新。')
    visit = active_visit(doc, require_bound=bedside)
    if doc.doctype == ASSESSMENT:
        if doc.assigned_role not in S.roles(user):
            S.deny()
        from rehab.assessment_context import validate_binding
        validate_binding(doc.patient, doc.company, doc.care_setting, doc.inpatient_record,
                         doc.patient_encounter, user=user, assigning=True, assigned_role=doc.assigned_role)
        if bedside and not episode(doc, visit):
            frappe.throw('原任务尚未关联当前康复疗程，请先核对疗程。')
    else:
        from rehab.treatment_hold_api import assert_allowed
        assert_allowed(order_for(doc), user, doc.get('treatment_task') or doc.name, lock=False)
        if device_issue(doc,lock=True):
            frappe.throw('设备停机，未开始预约须先改约。')


def list_native(kind, filters, queue_projection=False):
    dt, fields = SOURCES[kind]
    rows = S.visible_rows(dt, filters, fields)
    result = []
    for row in rows:
        doc = S.checked(source, kind, row.name)
        if not doc:
            continue
        item = S.checked(serialize, doc, queue_projection=queue_projection)
        if item is None and not queue_projection:
            # A readable task remains in the queue when an older linked visit
            # or order no longer permits clinical-context expansion. Do not
            # silently change source counts; drilldowns still recheck access.
            item = serialize(doc, queue_projection=True)
            item.update(encounter='',episode='',location='待核对',context_unavailable=True,
                        can_start=False,can_transfer=False)
        if item:
            result.append(item)
    return result


def mine(day, role):
    user = frappe.session.user
    if role not in S.roles() & S.PERSONAL:
        S.deny('当前岗位未授权。')
    if role == 'Rehab Therapist':
        kinds = ['assessment','treatment']
    elif role == 'Rehab Nurse':
        kinds = ['assessment','nursing']
    elif role == 'Rehab Physician':
        kinds = ['assessment']
    elif role == 'Rehab Clinical Reviewer':
        kinds = ['review']
    else:
        kinds = []
    rows, unavailable = [], []
    for kind in kinds:
        filters = dict(assigned_to=user, status=['!=','Cancelled'])
        if kind == 'review':
            filters=dict(clinical_reviewer=user,status=['in',['Pending Review','Awaiting Signature','Authorized','Rejected']],creation=['<',str(getdate(day)+timedelta(days=1))+' 00:00:00'])
        elif kind == 'assessment':
            filters.update(assigned_role=role, due_date=['<=',day])
        elif kind == 'nursing':
            filters.update(due_at=['<',str(getdate(day)+timedelta(days=1))+' 00:00:00'])
        else:
            filters.update(starts_at=['<',str(getdate(day)+timedelta(days=1))+' 00:00:00'])
        values = S.checked(list_native, kind, filters)
        if values is None:
            unavailable.append(kind)
        else:
            rows += values
    return rows, unavailable


def treatment_handoffs(company, department):
    from rehab.transfer_api import inbox
    result = []
    for row in (inbox().get('rows') or []):
        doc = S.checked(source,'treatment',row['source_task'])
        # The pending receiver's task may only be visible through the native
        # handoff read scope. Show the validated handoff link without a raw task.
        if not doc:
            from rehab.transfer_api import read
            native = S.checked(read,row['name'])
            doc = native[2] if native else None
        if not doc or not S.scope(doc.company,doc.department,applicable=TREATMENT):
            continue
        if (company and doc.company!=company) or (department and doc.department!=department):
            continue
        result.append(dict(name=row['name'],task=doc.name,label=doc.therapy_type,receiver=row['receiver_name'],company=doc.company,department=doc.department,
                           patient=doc.patient,encounter=row['encounter_key'],episode=row['episode'],
                           state=row['handoff_status']))
    return result


def pending(doc):
    return [r for r in S.rows('assessment_transfer', {'source':doc.name,'state':'Pending'}, limit=100)
            if S.body(r)['version']==str(doc.modified)]


def eligible(doc, user):
    from rehab.assessment_context import validate_binding
    if user == doc.assigned_to or doc.assigned_role not in S.roles(user) or not S.scope(doc.company, doc.department, user, ASSESSMENT):
        S.deny('接收人未获本次机构与科室授权。')
    A._assignee(user, doc.assigned_role, doc.patient, doc.company)
    validate_binding(doc.patient, doc.company, doc.care_setting, doc.inpatient_record, doc.patient_encounter,
                     user=user, assigning=True, assigned_role=doc.assigned_role)
    if not fields_allowed(ASSESSMENT, set(AF), user) or not A._scoring_fields_allowed(user):
        S.deny('接收人没有原评估表及必要字段权限。')


def transfer_preview(name, expected, receiver=None, lock=False, search=''):
    doc = source('assessment', name, lock)
    S.exact_version(doc.modified, expected)
    if not can_assign(doc) or doc.status not in ACTIVE_STATES or doc.docstatus:
        S.deny('当前岗位不能转交该任务。')
    active_visit(doc, require_bound=False)
    if pending(doc):
        frappe.throw('本任务已有等待接收的转交。')
    if receiver:
        eligible(doc, receiver)
        return doc
    search = S.text(search, '接收人搜索', 100, required=False)
    if len(search)<2:
        return []
    like = '%'+search.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
    users = frappe.db.sql('''select distinct u.name,u.full_name from tabUser u where (exists (select 1 from `tabHas Role` r where r.parent=u.name and r.parenttype='User' and r.role=%s)
        or exists (select 1 from `tabRehab Individual Authorization` g where g.account=u.name and g.function_key=%s and g.enabled=1 and (g.valid_until is null or g.valid_until>=%s))) and u.enabled=1
        and u.user_type='System User' and u.name!=%s and (u.name like %s or u.full_name like %s)
        order by u.full_name,u.name limit 81''',(doc.assigned_role,doc.assigned_role,frappe.utils.today(),doc.assigned_to,like,like),as_dict=True)
    if len(users)>80:
        frappe.throw('匹配人员过多，请输入更具体的姓名或账号。')
    result = []
    for row in users:
        user = row.name
        def check():
            eligible(doc,user)
            return True
        if S.checked(check):
            result.append(dict(value=user,label=row.full_name or user))
    return sorted(result,key=lambda r:r['label'])


def transfer_view(name,compact=False):
    doc = S.find(name,'assessment_transfer')
    if not doc:
        S.deny()
    details = S.body(doc)
    user = frappe.session.user
    if not S.scope(doc.company, doc.department) or user not in (details['from'], details['sender'], doc.principal):
        S.deny()
    current = frappe.get_doc(ASSESSMENT, doc.source)
    if (current.patient, current.company, current.department) != (details['patient'],doc.company,doc.department):
        S.deny()
    if doc.principal == user and doc.state == 'Pending':
        eligible(current,user)
    else:
        A._check_links(current.patient,current.company)
        if not fields_allowed(ASSESSMENT,set(AF)):
            S.deny()
    return dict(name=doc.name, task=serialize(current,compact=compact), state=doc.state, at=str(doc.creation),
                changed_at=str(doc.modified), sender=username(details['sender']), from_name=username(details['from']),
                receiver=username(doc.principal), reason=details['reason'], version=details['version'],
                changed=str(current.modified)!=details['version'], can_receive=user==doc.principal and doc.state=='Pending')


def accept_transfer(name, expected):
    doc = S.find(name,'assessment_transfer')
    if not doc or doc.principal != frappe.session.user or doc.state != 'Pending':
        S.deny('此交接已处理或未分配给本人。')
    task = frappe.get_doc(ASSESSMENT, doc.source, for_update=True)
    doc = S.find(name,'assessment_transfer',True)
    if doc.state != 'Pending':
        S.deny('此交接已处理。')
    details = S.body(doc)
    S.exact_version(task.modified, details['version'])
    S.exact_version(task.modified, expected)
    if task.status not in ACTIVE_STATES or task.docstatus or task.assigned_to != details['from'] or (
        task.patient, task.company, task.department) != (details['patient'],doc.company,doc.department):
        S.deny()
    active_visit(task,require_bound=False)
    eligible(task,doc.principal)
    task.assigned_to = doc.principal
    with assessment_operation('receive_workbench_transfer'):
        task.save(ignore_permissions=True)
    S.save('assessment_transfer', name, principal=doc.principal, company=doc.company,
           department=doc.department, source=doc.source, data=details, state='Accepted')
    return dict(name=name, task=task.name, state='Accepted', changed_at=str(now_datetime()))

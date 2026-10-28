"""Permission-scoped patient queues, identity and history for the assessment workbench."""
import frappe
from frappe.utils import nowdate, now_datetime, get_system_timezone
from rehab import assessment_api as A
from rehab.assessment_rules import ACTIVE_STATES, STAGES
from rehab.inpatient_context import readable_document, current_admission

PAGE_SIZE = 20
QUEUE_FIELDS = {'patient', 'patient_name', 'company', 'department', 'assigned_to', 'assigned_by',
                'assessment_template', 'stage', 'due_date', 'status', 'docstatus', 'submitted_at'}
DETAIL_FIELDS = {*QUEUE_FIELDS, 'responses', 'template_digest', 'total_score', 'conclusion',
                 'recommendations', 'inpatient_record', 'patient_encounter', 'assessed_at','scoring_profile_json'}


def allowed(dt, fields):
    from rehab.protocol_permissions import fields_allowed
    return bool(frappe.has_permission(dt, 'read') and fields_allowed(dt, fields))


def access(detail=False):
    A._require_access()
    if not allowed(A.TASK, DETAIL_FIELDS if detail else QUEUE_FIELDS) or not allowed('Patient', {'patient_name'}):
        A._deny('当前账号未获授权读取评估工作台所需的患者或评估字段。')
    if detail and frappe.session.user != 'Administrator':
        from frappe.model import get_permitted_fields
        fields = set(get_permitted_fields('Rehab Assessment Score', parenttype=A.TASK, permission_type='read'))
        if not (set(A.SCORE_FIELDS) - {'idx'}).issubset(fields):
            A._deny('当前账号未获授权读取评分项目。')


def text(value, label, maximum=140):
    return A._rule(A.validate_note, value or '', label, maximum=maximum)


def page_number(value):
    value = A._rule(A.integer, value, '页码')
    if not 1 <= value <= 10000:
        frappe.throw('页码须为 1 至 10000。')
    return value


def base_filters(scope='visible', patient='', company='', department='', stage=''):
    if scope not in ('visible', 'mine', 'dispatched'):
        frappe.throw('评估任务范围无效。')
    filters = {}
    if scope == 'mine': filters['assigned_to'] = frappe.session.user
    if scope == 'dispatched': filters['assigned_by'] = frappe.session.user
    for key, value in (('patient', patient), ('company', company), ('department', department)):
        if value:
            value = text(value, key)
            dt = {'patient': 'Patient', 'company': 'Company', 'department': 'Medical Department'}[key]
            if not A._visible_link(dt, value): A._deny('没有所选患者、机构或科室的读取权限。')
            filters[key] = value
    if stage:
        if stage not in STAGES: frappe.throw('评估阶段无效。')
        filters['stage'] = stage
    return filters


def view_filters(view):
    day = nowdate()
    if view == 'pending': return {'status': ['in', list(ACTIVE_STATES)], 'docstatus': 0}
    if view == 'today': return {**view_filters('pending'), 'due_date': day}
    if view == 'overdue': return {**view_filters('pending'), 'due_date': ['<', day]}
    if view == 'progress': return {'status': 'In Progress', 'docstatus': 0}
    if view == 'completed': return {'status': 'Completed', 'docstatus': 1, 'submitted_at': ['between', [day+' 00:00:00', day+' 23:59:59.999999']]}
    if view == 'all': return {}
    frappe.throw('评估待办类别无效。')


def query(fields, filters, search='', **kwargs):
    result = frappe.get_list(A.TASK, fields=fields, filters=filters, run=False, **kwargs)
    if search:
        from rehab.patient_center_api import literal
        p, t = frappe.qb.DocType('Patient'), frappe.qb.DocType(A.TASK)
        patients = frappe.get_list('Patient', fields=['name'], run=False, limit_page_length=0, order_by=None)
        condition = p.name.like(literal(search)) | p.patient_name.like(literal(search))
        if frappe.get_meta('Patient').has_field('rehab_name_search'):
            condition |= p.rehab_name_search.like(literal(search.lower().replace(' ', '')))
        patients = patients.where(condition)
        result = result.where(t.patient.isin(patients) | t.name.like(literal(search)) | t.assessment_template.like(literal(search)))
    return result.run(as_dict=True)


@frappe.whitelist()
def get_queue(search='', view='pending', scope='visible', patient='', company='', department='', stage='', page=1):
    access(); page = page_number(page); search = text(search, '检索词', 100)
    base = base_filters(scope, patient, company, department, stage)
    counts = {}
    for key in ('pending', 'today', 'progress', 'overdue', 'completed'):
        rows = query([{'COUNT': 'name', 'as': 'total'}], {**base, **view_filters(key)}, search, order_by=None, limit_page_length=0)
        counts[key] = int(rows[0].total) if rows else 0
    filters = {**base, **view_filters(view)}
    grouped = query(['patient', {'COUNT': 'name', 'as': 'task_count'}, {'MIN': 'due_date', 'as': 'first_due'}], filters,
                    search, group_by='patient', order_by='first_due asc, patient asc',
                    start=(page-1)*PAGE_SIZE, limit_page_length=PAGE_SIZE)
    # Count distinct patients with a grouped subquery; COUNT API differs across Frappe versions.
    all_groups = query(['patient'], filters, search, group_by='patient', order_by=None, limit_page_length=0)
    total = len(all_groups)
    names = [r.patient for r in grouped]
    people = {r.name: r.patient_name for r in frappe.get_list('Patient', filters={'name': ['in', names]},
              fields=['name', 'patient_name'], limit_page_length=0)} if names else {}
    for row in grouped:
        row['patient_name'] = people.get(row.patient, '患者姓名不可用')
        row['task_count'] = int(row.task_count)
    return dict(patients=grouped, total=total, counts=counts, page=page, page_size=PAGE_SIZE,
                has_more=page*PAGE_SIZE < total, date=nowdate(), timezone=get_system_timezone(),
                can_assign=A._can_assign(), default_scope='visible' if A._can_assign() or 'Rehab Auditor' in frappe.get_roles() else 'mine')


@frappe.whitelist()
def get_tasks(patient, search='', view='pending', scope='visible', company='', department='', stage='', page=1):
    access(); page = page_number(page)
    filters = {**base_filters(scope, patient, company, department, stage), **view_filters(view)}
    fields = [f for f in A.LIST_FIELDS if f in QUEUE_FIELDS or f in ('name', 'modified')]
    rows = query(fields, filters, text(search, '检索词', 100), order_by='due_date asc, name asc',
                 start=(page-1)*PAGE_SIZE, limit_page_length=PAGE_SIZE+1)
    return dict(tasks=rows[:PAGE_SIZE], page=page, has_more=len(rows)>PAGE_SIZE)


def identity(task):
    from rehab.patient_center_api import age
    person = readable_document('Patient', task.patient)
    if not person or not person.get('patient_name'): A._deny('患者身份信息不可读取。')
    result = dict(name=person.name, patient_name=person.patient_name, sex=person.get('sex'),
                  dob=person.get('dob'), age=age(person.get('dob')), episode=None,
                  scope_label='未关联就诊 · 患者级评估', bed=None)
    ip, pe = task.get('inpatient_record'), task.get('patient_encounter')
    if ip:
        result['scope_label'] = '关联住院信息不可读取'
        if allowed('Inpatient Record', {'patient', 'company', 'status', 'admitted_datetime', 'discharge_datetime', 'medical_department'}):
            record = readable_document('Inpatient Record', ip)
            if record and record.patient == task.patient and record.company == task.company:
                result.update(episode=dict(kind='Inpatient Record', name=record.name, status=record.status,
                    department=record.medical_department, starts_at=record.admitted_datetime, ends_at=record.discharge_datetime), scope_label='本次住院')
                occupancy = current_admission(task.patient, task.company, ip)
                if occupancy['state'] == 'current': result['bed'] = occupancy.get('bed_name')
                elif occupancy['state'] == 'closed': result['bed'] = '历史住院，当前床位不适用'
    if pe:
        result['scope_label'] = '关联门诊信息不可读取'
        if allowed('Patient Encounter', {'patient', 'company', 'encounter_date', 'medical_department'}):
            record = readable_document('Patient Encounter', pe)
            if record and record.patient == task.patient and record.company == task.company:
                result.update(episode=dict(kind='Patient Encounter', name=record.name, starts_at=record.encounter_date,
                              department=record.medical_department), scope_label='本次门诊接诊')
    return result


@frappe.whitelist()
def get_workspace(name):
    access(detail=True); doc = A._read_task(name)
    data = A._task_result(doc)
    data.update(identity=identity(doc), timezone=get_system_timezone(), now=str(now_datetime()))
    return data


@frappe.whitelist()
def get_clock():
    access()
    return dict(now=str(now_datetime()), timezone=get_system_timezone())


@frappe.whitelist()
def get_history(name, scope='episode'):
    access(detail=True); source = A._read_task(name)
    if scope not in ('episode', 'patient'): frappe.throw('历史比较范围无效。')
    filters = {'patient': source.patient, 'company': source.company, 'assessment_template': source.assessment_template,
               'status': 'Completed', 'docstatus': 1}
    linked = source.get('inpatient_record') or source.get('patient_encounter')
    if scope == 'episode':
        filters.update(inpatient_record=source.get('inpatient_record') or ['is', 'not set'],
                       patient_encounter=source.get('patient_encounter') or ['is', 'not set'])
    rows = frappe.get_list(A.TASK, filters=filters, fields=['name'], order_by='submitted_at asc, name asc', limit_page_length=501)
    if len(rows)>500: frappe.throw('历史记录超过500份，请缩小范围后查看。')
    groups = {}
    for row in rows:
        value = A._public_task(A._read_task(row.name)); fingerprint = value.get('template_digest')
        if not fingerprint: A._deny('量表版本信息不可读取。')
        group = groups.setdefault(fingerprint, dict(template_digest=fingerprint, current=fingerprint==source.template_digest,
                                  records=[], parameters=[{k:r[k] for k in ('idx','parameter')} for r in value['responses']]))
        group['records'].append({key:value.get(key) for key in ('name','stage','total_score','assessed_at','submitted_at',
            'submitted_by','conclusion','recommendations','responses','inpatient_record','patient_encounter')})
    return dict(groups=list(groups.values()), scope=scope,
                scope_label='本次就诊' if linked and scope=='episode' else '未关联就诊的患者级记录' if scope=='episode' else '该患者在本机构的全部就诊记录')


@frappe.whitelist()
def get_assignment_context(patient):
    access(); data = A.get_assignment_options(patient)
    person = readable_document('Patient', patient)
    episodes = []
    if allowed('Inpatient Record', {'patient','company','medical_department','status','admitted_datetime'}):
        for row in frappe.get_list('Inpatient Record',filters={'patient':patient,'status':['in',['Admitted','Discharge Scheduled']],'docstatus':['!=',2]},
                fields=['name','company','medical_department','admitted_datetime'],limit_page_length=100):
            if person.get('inpatient_record') == row.name:
                episodes.append(dict(key='ip:'+row.name,kind='Inpatient Record',name=row.name,company=row.company,
                    department=row.medical_department,label='住院 · '+row.name))
    if allowed('Patient Encounter', {'patient','company','medical_department','encounter_date'}):
        for row in frappe.get_list('Patient Encounter',filters={'patient':patient,'docstatus':['!=',2]},
                fields=['name','company','medical_department','encounter_date'],order_by='encounter_date desc',limit_page_length=100):
            episodes.append(dict(key='pe:'+row.name,kind='Patient Encounter',name=row.name,company=row.company,
                department=row.medical_department,label=str(row.encounter_date)+' 门诊 · '+row.name))
    data.update(episodes=episodes, patient_name=person.patient_name, timezone=get_system_timezone())
    return data


@frappe.whitelist(methods=['POST'])
def assign(patient, company, care_setting, department, stage, due_date, assignments, remarks='', request_id=None,
           inpatient_record=None, patient_encounter=None):
    access()
    if care_setting in ('Inpatient','Bedside') and not inpatient_record:
        frappe.throw('请明确选择本次在院记录后安排住院或床旁评估。')
    return A.assign_assessments(patient,company,care_setting,department,stage,due_date,assignments,remarks,
                               request_id,inpatient_record,patient_encounter)


@frappe.whitelist(methods=['POST'])
def save_draft(name,responses,conclusion='',recommendations='',expected_modified=None,assessed_at=None):
    access(detail=True)
    return A.save_assessment(name,responses,conclusion,recommendations,expected_modified,assessed_at)


@frappe.whitelist(methods=['POST'])
def submit(name,responses,conclusion='',recommendations='',expected_modified=None,assessed_at=None):
    access(detail=True)
    if not assessed_at: frappe.throw('请填写并确认实际评估时间（医院时间）。')
    return A.submit_assessment(name,responses,conclusion,recommendations,expected_modified,assessed_at)

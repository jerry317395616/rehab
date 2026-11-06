"""Six-dimension assessments, native scale tasks and distinct collaboration plans."""
from datetime import timedelta

import frappe
from frappe.utils import getdate, now_datetime, nowdate

from rehab import assessment_api as assessment, specialty_v14_store as store
from rehab.specialty_v14_configuration import CGA_DOMAINS, DIMENSION_ROLES
from rehab.specialty_v14_inputs import choose, confirm, note, obj, when
from rehab.protocol_api import version


def scope(doc):
    return {key: doc.get(key) for key in ('company', 'department', 'patient', 'encounter_key', 'episode')}


def visit_from(data):
    patient = store.patient.ident(data.get('patient'), '患者')
    encounter = store.patient.ident(data.get('encounter'), '就诊')
    episode = store.patient.ident(data.get('episode'), '疗程')
    visit = store.clinical.context(patient, encounter, episode, active=True)
    return visit, dict(company=visit.company, department=visit.medical_department, patient=patient,
                       encounter_key=encounter, episode=episode)


def assign(data, request):
    store.access('04')
    store.require_role('Rehab Physician')
    confirm(data)
    visit, context = visit_from(data)
    config = store.read(data.get('bundle'), 'CGABundle', True)
    if config.status != 'Published' or config.company != visit.company:
        store.denied('请选择本机构已审核的评估组合。')
    rules = store.value(config)
    staff = obj(data.get('assignees'), CGA_DOMAINS, CGA_DOMAINS)
    due = when(data.get('due'), '评估截止日')
    if getdate(due) < getdate(nowdate()):
        frappe.throw('评估截止日不能早于当前日期。')
    previous = store.read(data['previous'], 'CGA') if data.get('previous') else None
    if previous and any((previous.get(k) or '') != (v or '') for k, v in context.items()):
        store.denied('复评必须保留原患者、就诊和疗程。')
    keys = list(CGA_DOMAINS)
    linkage = ['cga', context['patient'], context['encounter_key'], config.name, str(getdate(due)),
               previous.name if previous else 'initial']
    existing = store.by_binding(*linkage, lock=True)
    if existing:
        return store.read(existing.name)
    assignments = [dict(template=rules['dimensions'][key], assignee=store.patient.ident(staff[key]),
                        role=DIMENSION_ROLES[key]) for key in keys]
    actual = assessment.assign_assessments(
        context['patient'], visit.company, 'Inpatient' if visit.doctype == 'Inpatient Record' else 'Outpatient',
        visit.medical_department, 'Interim' if previous else 'Initial', str(getdate(due)), assignments,
        remarks='老年综合评估：'+config.title, request_id=request,
        inpatient_record=visit.name if visit.doctype == 'Inpatient Record' else None,
        patient_encounter=visit.name if visit.doctype == 'Patient Encounter' else None)
    from rehab.patient_episode_api import add_source
    for key, row in zip(keys, actual['tasks'], strict=True):
        add_source(context['episode'], 'assessments', row['name'], store.digest([request, key]),
                   evidence='同一患者、就诊与老年综合评估组合', confirmed=True)
    values = dict(bundle=config.name, bundle_digest=config.content_digest, bundle_version=rules['version'],
                  partial_allowed=rules['partial_allowed'], due=str(getdate(due)),
                  dimensions={key: dict(task=row['name'], assignee=staff[key], note='', state='Pending')
                              for key, row in zip(keys, actual['tasks'], strict=True)})
    return store.create('CGA', '04', '老年综合评估', values, status='In Progress', binding=linkage,
                        previous_key=previous.name if previous else None, **context)


def dimension_result(doc, key, data):
    row = store.value(doc)['dimensions'][key]
    task, _, source = store.clinical_source('Rehab Assessment Task', row['task'], doc.episode or '')
    if (task.patient, source['encounter_key']) != (doc.patient, doc.encounter_key):
        store.denied()
    projection = assessment._public_task(task)
    result = dict(row, dimension=key, title=CGA_DOMAINS[key], template=task.assessment_template,
                  template_digest=task.template_digest, assessed_at=projection.get('assessed_at'))
    if task.status == 'Completed' and task.docstatus == 1:
        result.update(state='Completed', score=projection.get('total_score'))
    return result


def dimensions(doc):
    return [dimension_result(doc, key, {}) for key in CGA_DOMAINS]


def queue_states(rows):
    refs = sorted({item['task'] for row in rows for item in row['content'].get('dimensions', {}).values()} |
                  {name for row in rows for name in row['content'].get('tasks', {}).values()})
    tasks = {}
    for start in range(0, len(refs), 200):
        names = refs[start:start+200]
        found = store.patient.quietly(lambda: frappe.get_list('Rehab Assessment Task', filters={'name': ['in', names]},
            fields=['name', 'status', 'docstatus'], limit_page_length=len(names)), [])
        tasks.update((item['name'], item) for item in found)
    for row in rows:
        value = row['content']
        dimensions = list(value.get('dimensions', {}).values())
        names = [item['task'] for item in dimensions] or list(value.get('tasks', {}).values())
        actual = [tasks.get(name, {}) for name in names]
        complete = sum(item.get('status') == 'Completed' and item.get('docstatus') == 1 for item in actual)
        if names and len([item for item in actual if item]) == len(names):
            row['progress'] = f'{complete} / {len(names)}'
        if row['kind'] == 'CGAReassessment':
            row['phase'] = 'Scheduled' if complete < len(names) else 'Completed'
        elif row['status'] == 'Reviewed':
            row['phase'] = 'Reviewed'
        elif names and complete == len(names):
            row['phase'] = 'PendingReview'
        elif complete or any(item.get('status') == 'In Progress' for item in actual) or any(
                item['state'] == 'Unable' for item in dimensions):
            row['phase'] = 'In Progress'
        else:
            row['phase'] = 'PendingAssessment'
    return rows


def update_dimension(data, request):
    doc = store.read(data.get('name'), 'CGA', True)
    key = choose(data.get('dimension'), CGA_DOMAINS, '评估维度')
    item = dimension_result(doc, key, data)
    if item['assignee'] != frappe.session.user or item['state'] == 'Completed':
        store.denied('仅本维度执行人可暂存，已完成量表保留原记录。')
    store.require_role(DIMENSION_ROLES[key])
    state = choose(data.get('state'), {'Pending', 'Unable'}, '维度状态')
    content = store.value(doc)
    content['dimensions'][key].update(state=state, note=note(data.get('note'), '实际说明', required=state == 'Unable'),
                                     recorded_at=str(now_datetime()))
    return store.change(doc, data.get('modified'), content, 'CGADimensionRecorded',
                        statuses={'In Progress'})


def intervention(data, request):
    doc = store.read(data.get('name'), 'CGA', True)
    if doc.status not in {'In Progress', 'Reviewed'}:
        frappe.throw('当前评估不能创建协作。')
    version(doc, data.get('modified'))
    confirm(data)
    dimension = choose(data.get('dimension'), CGA_DOMAINS, '协作维度')
    role = choose(data.get('role'), {'Rehab Nutritionist', 'Rehab Nurse', 'Rehab Therapist', 'Rehab Physician'}, '专业岗位')
    actor = frappe.session.user
    if actor != store.value(doc)['dimensions'][dimension]['assignee']:
        store.require_role('Rehab Physician')
    assignee = store.patient.ident(data.get('assignee'), '协作人员')
    if role not in store.patient.live_roles(assignee) or not store.referral_api.enabled(assignee):
        store.denied('协作人员没有对应专业岗位。')
    store.referral_api.visit(doc.patient, doc.encounter_key, assignee, doc.company)
    for name in store.candidates(dict(kind='CGAIntervention', parent_key=doc.name,
                                      status=['in', ['Assigned', 'Received']])):
        prior = store.read(name)
        if store.value(prior)['dimension'] == dimension and store.value(prior)['role'] == role:
            return prior
    value = dict(dimension=dimension, role=role, due=when(data.get('due'), '协作截止时间', future=True),
                 instruction=note(data.get('instruction'), '协作事项'))
    row = store.create('CGAIntervention', '04', CGA_DOMAINS[dimension]+'协作', value,
                       responsible=assignee, parent_key=doc.name, status='Assigned', **scope(doc))
    store.patient.notify_user(assignee, '收到老年评估协作任务', f'/rehab/05/04?view=08&record={doc.name}',
                              row.doctype, row.name)
    return row


def feedback(data, request):
    row = store.read(data.get('name'), 'CGAIntervention', True)
    if row.responsible != frappe.session.user:
        store.denied('仅实际协作责任人可反馈。')
    value = store.value(row)
    store.require_role(value['role'])
    decision = choose(data.get('decision'), {'receive', 'complete'}, '协作办理')
    confirm(data)
    if decision == 'complete':
        value['feedback'] = note(data.get('feedback'), '协作反馈')
    return store.change(row, data.get('modified'), value, 'CGAIntervention'+decision.title(),
                        statuses={'Assigned'} if decision == 'receive' else {'Received'},
                        status='Received' if decision == 'receive' else 'Completed')


def report(data, request):
    store.require_role('Rehab Physician')
    doc = store.read(data.get('name'), 'CGA', True)
    version(doc, data.get('modified'))
    confirm(data)
    actual = dimensions(doc)
    incomplete = [row for row in actual if row['state'] != 'Completed']
    cga = store.value(doc)
    if incomplete and not cga['partial_allowed']:
        frappe.throw('本组合须完成全部维度后才能提交签署。')
    if incomplete and any(not row['note'] for row in incomplete):
        frappe.throw('部分报告须逐项说明缺项或无法评估的依据。')
    value = dict(dimensions=actual, partial=bool(incomplete), bundle_version=cga['bundle_version'],
                 conclusion=note(data.get('conclusion'), '专业结论'), recommendations=note(data.get('recommendations'), '干预意见'),
                 reviewed_at=str(now_datetime()), report_type='CGA')
    previous = store.rows(dict(kind='ClinicalReport', parent_key=doc.name))
    result = store.create('ClinicalReport', '04', '老年综合评估报告'+('（部分结果）' if incomplete else ''),
                          value, status='Ready', parent_key=doc.name,
                          previous_key=previous[0]['name'] if previous else None, **scope(doc))
    store.persist(doc, cga, 'CGAReportConfirmed', 'Reviewed')
    return result


def reassess(data, request):
    store.require_role('Rehab Physician')
    original = store.read(data.get('name'), 'CGA', True)
    version(original, data.get('modified'))
    confirm(data)
    due = when(data.get('due'), '复评日期', future=True)
    kind = choose(data.get('scope'), {'Overall', 'Cognition'}, '复评范围')
    binding = ['cga-reassessment', original.name, str(getdate(due)), kind]
    existing = store.by_binding(*binding)
    if existing:
        return store.read(existing.name)
    content = store.value(original)
    config = store.read(content['bundle'], 'CGABundle', True)
    if config.status != 'Published':
        frappe.throw('原组合版本已停用，请在选择组合页面核对当前适用版本。')
    visit = store.clinical.context(original.patient, original.encounter_key, original.episode, active=True)
    selected = ['cognition'] if kind == 'Cognition' else list(CGA_DOMAINS)
    templates = store.value(config)['dimensions']
    assignments = [dict(template=templates[key], assignee=content['dimensions'][key]['assignee'],
                        role=DIMENSION_ROLES[key]) for key in selected]
    instruction = note(data.get('note'), '复评计划说明')
    actual = assessment.assign_assessments(original.patient, visit.company,
        'Inpatient' if visit.doctype == 'Inpatient Record' else 'Outpatient',
        visit.medical_department, 'Interim', str(getdate(due)), assignments, remarks=instruction, request_id=request,
        inpatient_record=visit.name if visit.doctype == 'Inpatient Record' else None,
        patient_encounter=visit.name if visit.doctype == 'Patient Encounter' else None)
    from rehab.patient_episode_api import add_source
    for key, task in zip(selected, actual['tasks'], strict=True):
        add_source(original.episode, 'assessments', task['name'], store.digest([request, key]),
                   evidence='本次老年评估复评计划关联', confirmed=True)
    plan = store.create('CGAReassessment', '04', '老年复评计划',
                        dict(due=due, scope=kind, bundle=content['bundle'], bundle_version=content['bundle_version'], instruction=instruction,
                             tasks={key: item['name'] for key, item in zip(selected, actual['tasks'], strict=True)}),
                        status='Scheduled', parent_key=original.name, binding=binding, **scope(original))
    for item, task in zip(assignments, actual['tasks'], strict=True):
        store.patient.notify_user(item['assignee'], '收到老年综合评估复评任务',
                                  f"/rehab/03/01?task={task['name']}", plan.doctype, plan.name)
    return plan


def publish_risk(data, request):
    store.require_role('Rehab Physician')
    assessment = store.read(data.get('name'), 'CGA', True)
    version(assessment, data.get('modified'))
    confirm(data)
    dimension = choose(data.get('dimension'), CGA_DOMAINS, '风险维度')
    basis = dimension_result(assessment, dimension, {})
    result = choose(data.get('risk'), {'Precaution', 'Contraindicated', 'Clear'}, '临床风险结论')
    value = dict(dimension=dimension, result=result, note=note(data.get('note'), '风险判断与处置依据'),
                 native_assessment=basis['task'], published_at=str(now_datetime()))
    for name in store.candidates(dict(kind='CGARisk', patient=assessment.patient, encounter_key=assessment.encounter_key,
                                      status='Published')):
        old = store.read(name, 'CGARisk', True)
        if store.value(old)['dimension'] == dimension:
            store.persist(old, store.value(old), 'RiskSuperseded', 'Superseded')
    row = store.create('CGARisk', '04', CGA_DOMAINS[dimension]+'风险标签', value,
                       parent_key=assessment.name, status='Published', **scope(assessment))
    from rehab.treatment_hold_rules import order_encounter
    native_tasks = frappe.get_all('Rehab Treatment Task', filters=dict(patient=assessment.patient,
        company=assessment.company, status=['in', ['Scheduled', 'Accepted']]),
        fields=['name', 'assigned_to', 'rehab_order'], limit_page_length=501)
    if len(native_tasks) > 500:
        frappe.throw('相关执行任务过多，请先核对本次任务范围。')
    for task in native_tasks:
        order = frappe.get_doc('Rehab Order', task.rehab_order)
        if order_encounter(order) == assessment.encounter_key and task.assigned_to:
            store.patient.notify_user(task.assigned_to, '老年评估风险已更新，请重新核验现场风险',
                                      f'/rehab/04/03?task={task.name}', row.doctype, row.name)
    return row


def current_risks(patient, encounter, company):
    from rehab.specialty_v14_models import RECORD
    if not encounter or not frappe.db.table_exists(RECORD):
        return []
    rows = store.rows(dict(kind='CGARisk', patient=patient, encounter_key=encounter, company=company,
                           status='Published'), detail=True)
    return [dict(key='cga_'+item['content']['dimension'], label=item['title'],
                 result=item['content']['result'], finding=item['content']['note'],
                 version=item['content_digest']) for item in rows]


ACTIONS = {'cga_assign': assign, 'cga_dimension': update_dimension, 'cga_intervention': intervention,
           'cga_feedback': feedback, 'cga_report': report, 'cga_reassess': reassess,
           'cga_publish_risk': publish_risk}

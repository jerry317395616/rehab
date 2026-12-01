"""Staff entry points for V14. Each write is actor-bound and recoverable."""
from rehab.function_access import business_whitelist
import base64
import json

import frappe
from frappe.utils import nowdate, now_datetime, get_system_timezone

from rehab import specialty_v14_cga as cga, specialty_v14_clinical as clinical
from rehab import specialty_v14_configuration as configuration, specialty_v14_device as device
from rehab import specialty_v14_provider as provider, specialty_v14_reports as reports
from rehab import specialty_v14_research as research, specialty_v14_store as store, specialty_v14_vr as vr
from rehab.patient_v7_policy import request_id
from rehab.patient_portal_rules import page as page_number
from rehab.protocol_api import actor_lock, checked
from rehab.screening_api import atomic
from rehab.specialty_v14_inputs import choose, note, obj
from rehab.specialty_v14_models import EVENT, OPERATION

ACTIONS = {**configuration.ACTIONS, **clinical.ACTIONS, **device.ACTIONS, **research.ACTIONS,
           **reports.ACTIONS, **cga.ACTIONS, **vr.ACTIONS}


@business_whitelist(allow_guest=True, methods=['GET'])
def bootstrap():
    from rehab.operations_v13_api import bootstrap as previous
    value = previous()
    menus = store.menus()
    value['capabilities']['specialty_modules'] = menus
    value['capabilities']['read'] = value['capabilities']['read'] or bool(menus)
    return value


@business_whitelist(methods=['POST'])
def options(menu):
    store.access(menu)
    user, roles = store.staff()
    config_kinds = store.CONFIG_KINDS
    configs = store.rows(dict(kind=['in', sorted(config_kinds)], menu_code=menu, status='Published'), detail=True)
    manager = user == 'Administrator' or 'Rehab Manager' in roles
    result = dict(date=nowdate(), now=str(now_datetime()), timezone=get_system_timezone(), provider=provider.status(),
                  companies=store.patient.options_for('Company', []), configuration=configs, roles=sorted(roles),
                  can_configure=manager)
    if manager:
        result['drafts'] = store.rows(dict(kind=['in', sorted(config_kinds)], menu_code=menu, status='Draft'), detail=True)
    if menu == '01':
        from rehab.care_workbench_api import get_options
        result['categories'] = get_options()['categories']
    elif menu == '06':
        result['algorithms'] = reports.ALGORITHMS
    return result


@business_whitelist(methods=['POST'])
def points(task, kind='Body', search=''):
    from rehab.care_workbench_api import dictionary_points
    original, order, _, _ = clinical.source(dict(task=task), '01')
    from rehab.prescription_rules import normalize
    from rehab.protocol_permissions import fields_allowed
    if not fields_allowed('Rehab Order', {'prescription_json'}):
        store.denied()
    scope = normalize(order.prescription_json).get('specialty', {}).get('points', []) if order.prescription_json else []
    source = {item['point'] for item in scope}
    selected = []
    for number in range(1, 5):
        result = dictionary_points(original, search, kind, number, names=source)
        selected.extend(result['entries'])
        if not result.get('has_more'):
            break
    return store.patient.serial(dict(entries=selected, sides=scope))


@business_whitelist(methods=['POST'])
def tcm_history_record(task, name, scope='episode'):
    from rehab.care_workbench_api import get_history_record
    store.access('01')
    result = get_history_record(task, name, scope)
    link = store.by_binding('TCMRecordLink', '01', result['record']['treatment_task'])
    if link and link.status == 'Recorded':
        detail = store.patient.quietly(lambda: store.value(store.read(link.name)), {})
        if detail.get('native_record') == name:
            result['point_sides'] = [row for row in detail.get('points', []) if row['point'] in result['points']]
    return store.patient.serial(result)


def day_tasks(menu, filters):
    if menu == '01':
        from rehab.care_workbench_api import get_queue
        rows = []
        for page in range(1, 102):
            result = get_queue(date=filters.get('date'), scope=filters.get('scope') or 'visible',
                               search=filters.get('search') or '', company=filters.get('company') or '',
                               department=filters.get('department') or '', category=filters.get('category') or '', page=page)
            rows.extend(result['tasks'])
            if not result['has_more']:
                return [dict(row, doctype=clinical.TREATMENT) for row in rows]
        frappe.throw('请缩小中医任务查询范围。')
    from rehab.treatment_v9_execution import all_tasks
    configs = configuration.current(menu, filters.get('company'))
    if not configs:
        return []
    mapping = {(item['company'], item['content']['therapy_type']): item for item in configs}
    rows, _ = all_tasks(dict(date=filters.get('date'), scope=filters.get('scope') or 'visible',
                             patient=filters.get('patient')))
    result = []
    for task in rows:
        from rehab.scheduling_api import _read as read_task
        original = read_task(task['name'])
        item = mapping.get((original.company, original.therapy_type))
        if not item:
            continue
        result.append(dict(task, company=original.company, domain=item['content']['domain'], template=item['title'],
                           version=item['content']['version'], doctype=clinical.TREATMENT))
    if menu == '03':
        by_template = {(item['company'], item['content']['assessment_template']): item for item in configs
                       if item['content'].get('assessment_template')}
        if by_template:
            selected = {'assessment_template': ['in', sorted({key[1] for key in by_template})]}
            if filters.get('patient'):
                selected['patient'] = filters['patient']
            assessment_rows = frappe.get_list('Rehab Assessment Task', filters=selected,
                                             fields=['name', 'patient', 'patient_name', 'company', 'assessment_template',
                                                     'assigned_to', 'due_date', 'status'], limit_page_length=1001)
            if len(assessment_rows) > 1000:
                frappe.throw('请限定患者范围后查询舌压评估。')
            result.extend(dict(row, doctype=clinical.ASSESSMENT, domain='TonguePressure',
                               template=by_template[(row['company'], row['assessment_template'])]['title'])
                          for row in assessment_rows if (row['company'], row['assessment_template']) in by_template)
    return result


@business_whitelist(methods=['POST'])
def queue(menu, filters=None, page=1, page_size=20):
    store.access(menu)
    filters = obj(filters or {}, {'date', 'scope', 'search', 'company', 'department', 'patient', 'category', 'stage',
                                  'status', 'domain', 'project', 'kind'})
    page = checked(page_number, page)
    if str(page_size) not in {'20', '50', '100'}:
        frappe.throw('请选择有效的每页数量。')
    limit = int(page_size)
    if menu == '06':
        kind = choose(filters.get('kind') or 'Project', store.RESEARCH_KINDS, '科研列表')
        scope = {'kind': kind}
        if kind != 'Project':
            if not filters.get('project'):
                return dict(rows=[], total=0, page=page)
            project = store.project_access(filters.get('project'))
            scope['project_key'] = project.name
        rows = store.rows(scope, detail=True)
        if kind == 'Project':
            if filters.get('date'):
                from rehab.specialty_v14_inputs import when
                day = when(filters['date'], '研究日期')[:10]
                rows = [row for row in rows if research.within_period(row['content'], day)]
            if filters.get('stage'):
                lifecycle = {'active': {'Published'}, 'pending': {'Draft', 'Submitted'}, 'archived': {'Suspended'}}
                stage = choose(filters['stage'], lifecycle, '科研项目阶段')
                rows = [row for row in rows if row['status'] in lifecycle[stage]]
    elif menu == '04':
        criteria = {'kind': ['in', ['CGA', 'CGAReassessment']], 'menu_code': '04'}
        if store.nutrition_only():
            assigned = sorted({item.parent_key for item in store.nutrition_assignments()
                               if store.value(item)['role'] == 'Rehab Nutritionist'})
            if not assigned:
                return dict(rows=[], total=0, page=page)
            criteria['name'] = ['in', assigned]
        if filters.get('patient'):
            criteria['patient'] = store.patient.ident(filters['patient'])
        rows = cga.queue_states(store.rows(criteria, detail=True))
        if filters.get('stage'):
            rows = [row for row in rows if row.get('phase') == filters['stage']]
    else:
        rows = day_tasks(menu, filters)
    term = note(filters.get('search'), '检索词', required=False, limit=100).casefold()
    for key in ('status', 'domain', 'company', 'department', 'patient'):
        if filters.get(key):
            rows = [row for row in rows if row.get(key) == filters[key]]
    if term:
        rows = [row for row in rows if term in ' '.join(str(row.get(key) or '') for key in
                ('name', 'title', 'patient_name', 'patient', 'category_name', 'therapy_type', 'template',
                 'source_name', 'responsible')).casefold() or term in (row.get('content', {}).get('code') or '').casefold()]
    return store.patient.serial(dict(rows=rows[(page-1)*limit:page*limit], total=len(rows), page=page))


@business_whitelist(methods=['POST'])
def task_detail(menu, task, doctype=clinical.TREATMENT, episode='', view=''):
    original, order, scope, config = clinical.source(dict(task=task, doctype=doctype, episode=episode), menu)
    native = {}
    if doctype == clinical.TREATMENT:
        from rehab.treatment_v9_execution import detail
        native = detail(original.name, episode)
        if not episode and native.get('episode'):
            _, _, scope, config = clinical.source(dict(task=task, doctype=doctype, episode=native['episode']), menu)
    records = store.rows(dict(source_name=original.name, source_doctype=doctype, menu_code=menu), detail=True)
    result = dict(task=original.name, doctype=doctype, scope=scope, configuration=config, native=native, records=records,
                  patient_name=store.patient.P.patient_doc(original.patient).patient_name)
    if order:
        from rehab.protocol_permissions import fields_allowed
        from rehab.prescription_rules import normalize
        if order.prescription_json and fields_allowed('Rehab Order', {'prescription_json', 'order_digest'}):
            result['prescription'] = checked(normalize, order.prescription_json)
        result['order'] = dict(name=order.name, status=order.status, digest=order.order_digest)
    if menu == '01':
        from rehab.care_workbench_api import get_workspace
        result['tcm'] = get_workspace(task)
        if view == '07':
            result['tcm_vitals'] = clinical.vital_choices(scope)
        if view in ('09', '10'):
            from rehab.course_api import get_comparison, get_context, get_evaluation
            courses = get_context(order.name)['courses']
            result['tcm_courses'] = courses
            for course in courses:
                if view == '10':
                    course['comparison'] = get_comparison(course['course']['name'])
                else:
                    for row in course['evaluations']:
                        if row['status'] == 'Draft' and row['recorded_by'] == frappe.session.user:
                            row['draft'] = get_evaluation(row['name'])
            from rehab.course_rules import VITALS
            result['tcm_vitals'] = {key: f'{title}（{unit}）' for key, (title, unit) in VITALS.items()}
    return store.patient.serial(result)


@business_whitelist(methods=['POST'])
def detail(name):
    doc = store.read(name)
    criteria = {'parent_key': doc.name, 'kind': ['not in', sorted(store.INTERNAL_KINDS)]}
    if doc.kind == 'Project':
        criteria = {'project_key': doc.name, 'kind': 'Subject'}
    elif doc.kind == 'Subject':
        criteria = {'project_key': doc.project_key, 'subject_key': doc.name, 'kind': ['in', ['Consent', 'ResearchSession']]}
    result = dict(record=store.public(doc), children=store.rows(criteria, detail=True))
    if doc.kind == 'CGA' and not store.nutrition_only():
        result['dimensions'] = []
        for key, title in configuration.CGA_DOMAINS.items():
            row = store.patient.quietly(lambda: cga.dimension_result(doc, key, {}))
            result['dimensions'].append(row or dict(title=title, state='Restricted'))
    if doc.kind in device.SESSION_KINDS and doc.kind != 'VRSession':
        can_read = doc.kind != 'ResearchSession' or research.historical_access(doc, store.project_access(doc.project_key))
        result['segments'] = device.original_segments(doc.name, limit=500) if can_read else []
    if doc.kind == 'VRSession':
        tickets = store.candidates(dict(kind='PatientTicket', parent_key=doc.name, status=['in', ['Prepared', 'Understood', 'Exited']]))
        result['preparation'] = store.raw(tickets[0]).status if tickets else 'Not Issued'
    if doc.kind == 'ClinicalReport':
        current = store.value(doc)
        comparisons = []
        for item in store.rows({'kind': 'ClinicalReport', 'menu_code': doc.menu_code,
                                'patient': doc.patient, 'status': 'Ready'}, detail=True):
            if item['name'] != doc.name:
                matching, differences = reports.compatible(current, item['content'])
                comparisons.append(dict(name=item['name'], title=item['title'], method=item['content'].get('method'),
                                        status='可比' if matching else '不可直接比较', differences=differences))
        result['comparisons'] = comparisons
    return result


@business_whitelist(methods=['POST'])
def wave(name, sequence):
    doc = store.read(name)
    if doc.kind not in {'ClinicalSession', 'ResearchSession'}:
        store.denied()
    if doc.kind == 'ResearchSession':
        project = store.project_access(doc.project_key)
        if not research.historical_access(doc, project):
            store.denied('当前同意状态不允许读取历史原始信号。')
    try:
        index = int(sequence)
    except (ValueError, TypeError):
        frappe.throw('请选择实际片段。')
    parts = device.original_segments(doc.name, include_samples=True, after=index-1, limit=1, allow_more=True)
    return parts[0] if parts and parts[0]['sequence'] == index else None


@business_whitelist(methods=['POST'])
def history(name):
    doc = store.read(name)
    if doc.kind == 'CGA' and store.nutrition_only():
        store.denied()
    rows = frappe.get_all(EVENT, filters={'record': doc.name},
                          fields=['name', 'actor', 'action', 'creation', 'after_digest'],
                          order_by='creation desc', limit_page_length=200)
    return store.patient.serial(rows)


def receipt_value(row):
    doc = store.read(row.record)
    if doc.kind == 'SignatureLink':
        from rehab.document_v10_store import read
        read(store.value(doc)['document'])
    return dict(json.loads(row.receipt_json), request_id=row.request_id, found=True, operation=row.name,
                current_status=doc.status)


@business_whitelist(methods=['POST'])
def receipt(request):
    store.staff()
    request = checked(request_id, request)
    name = frappe.db.get_value(OPERATION, {'actor': frappe.session.user, 'request_id': request}, 'name')
    return receipt_value(frappe.get_doc(OPERATION, name)) if name else dict(found=False, request_id=request)


@business_whitelist(methods=['POST'])
@atomic
def command(action, request, data):
    store.staff()
    choose(action, ACTIONS, '专科办理操作')
    request = checked(request_id, request)
    values = obj(data)
    actor_lock()
    fingerprint = store.digest([action, values])
    previous = frappe.db.get_value(OPERATION, {'actor': frappe.session.user, 'request_id': request}, 'name')
    if previous:
        row = frappe.get_doc(OPERATION, previous)
        if row.request_digest != fingerprint:
            frappe.throw('同一原请求不能提交不同内容。')
        return receipt_value(row)
    result = ACTIONS[action](values, request)
    item = store.public(store.read(result.name), detail=False)
    if result.kind == 'SignatureLink':
        item['document'] = store.value(result)['document']
    saved = dict(result=item, name=result.name, status=result.status, message='本次办理已保存。')
    receipt_row = store.append(OPERATION, request_id=request, action=action, request_digest=fingerprint,
                               record=result.name, receipt_json=store.canonical(saved))
    return receipt_value(receipt_row)


@business_whitelist(methods=['POST'])
@atomic
def download(name):
    actor_lock()
    return reports.download(name)


@business_whitelist(methods=['POST'])
def consent_proof(name):
    doc = store.read(name, 'Consent')
    if not store.patient.quietly(lambda: store.project_access(doc.project_key, 'reviewer')):
        store.project_access(doc.project_key, 'custodian')
    value = store.value(doc)
    proof = store.raw(value['proof_key'], 'ConsentProof')
    if (proof.project_key, proof.subject_key) != (doc.project_key, doc.subject_key):
        store.denied()
    data = store.value(proof)
    if data['sha256'] != value['proof_sha256']:
        frappe.throw('原证据摘要不一致。')
    return dict(pdf=data['pdf'], sha256=data['sha256'])


@business_whitelist(methods=['POST'])
@atomic
def subject_identity(project, subject, purpose):
    actor_lock()
    source = store.project_access(project, 'custodian', True)
    coded = research.subject(source, subject, True)
    reason = note(purpose, '本次映射调阅用途')
    mapping = store.by_binding('identity', source.name, coded.name)
    if not mapping:
        return dict(status='Not Bound')
    value = store.value(mapping)
    store.referral_api.visit(value['patient'], value['encounter'], expected_company=source.company)
    store.append(EVENT, record=mapping.name, action='IdentityMappingRead', before_digest=mapping.content_digest,
                 after_digest=mapping.content_digest, snapshot_json=store.canonical({'purpose': reason}))
    return dict(status='Read', patient=value['patient'], encounter=value['encounter'])

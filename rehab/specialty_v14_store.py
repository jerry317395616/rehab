"""Current-source access and atomic storage for the V14 workspace."""
import json
from pathlib import Path

import frappe
from frappe.utils import get_datetime, now_datetime

from rehab import clinical_v8_store as clinical, patient_v7_api as patient, referral_api
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.patient_portal_rules import canonical
from rehab.protocol_api import version
from rehab.specialty_v14_install import RESEARCH_ROLES
from rehab.specialty_v14_models import EVENT, RECORD, controlled

CATALOG = json.loads(Path(__file__).with_name('specialty_v14_catalog.json').read_text(encoding='utf-8'))['views']
CLINICAL_MENUS = ('01', '02', '03', '04', '05')
CONFIG_KINDS = {'ClinicalConfiguration', 'DeviceConfiguration', 'CGABundle', 'VRScene', 'VRScreeningRule'}
RESEARCH_KINDS = {'Project', 'Subject', 'Consent', 'ResearchSession', 'Annotation', 'QualityReview',
                  'Analysis', 'ControlRequest', 'ExportRequest'}
INTERNAL_KINDS = {'IdentityMapping', 'PatientTicket', 'ProviderMessage', 'ConsentProof', 'ProjectProof'}
RESEARCH_PAYLOADS = {'Annotation', 'Analysis', 'QualityReview', 'DeviceEvent'}
INDEPENDENT_ROLES = {
    'reviewer': 'Rehab Research Reviewer', 'technician': 'Rehab Research Technician',
    'custodian': 'Rehab Research Custodian',
}


def denied(message='当前岗位或原始业务范围不允许此操作。'):
    frappe.throw(message, frappe.PermissionError)


def staff():
    user = frappe.session.user
    if user == 'Guest':
        frappe.throw('请先使用医院账号登录。', frappe.AuthenticationError)
    if not referral_api.enabled(user):
        denied('账号已停用或不是医院工作人员。')
    return user, patient.live_roles()


def menus(visible=True):
    user, roles = staff()
    if visible and frappe.conf.get('rehab_specialty_frontend_disabled'):
        return []
    result = list(CLINICAL_MENUS) if patient.quietly(lambda: (patient.guard(), True)[1], False) else []
    if 'Rehab Nutritionist' in roles and '04' not in result:
        result.append('04')
    if user == 'Administrator' or roles.intersection(RESEARCH_ROLES):
        result.append('06')
    return result


def access(menu):
    if menu not in menus(visible=False):
        denied()


def nutrition_only():
    _, roles = staff()
    return 'Rehab Nutritionist' in roles and not patient.quietly(lambda: (patient.guard(), True)[1], False)


def nutrition_assignments(parent=None):
    filters = {'kind': 'CGAIntervention', 'menu_code': '04', 'responsible': frappe.session.user}
    if parent:
        filters['parent_key'] = parent
    return [raw(name, 'CGAIntervention') for name in candidates(filters)]


def config_manager():
    user, roles = staff()
    if user != 'Administrator' and 'Rehab Manager' not in roles:
        denied('仅获授权的康复管理人员可维护专科配置。')


def require_role(role):
    user, roles = staff()
    if user != 'Administrator' and role not in roles:
        denied()


def raw(name, kind=None, lock=False):
    name = patient.ident(name)
    if not frappe.db.exists(RECORD, name):
        denied('指定业务当前不可读取。')
    doc = frappe.get_doc(RECORD, name, for_update=lock)
    if kind and doc.kind != kind:
        denied('指定业务当前不可读取。')
    return doc


def value(doc):
    data = json.loads(doc.content_json)
    if not isinstance(data, dict) or digest(data) != doc.content_digest:
        frappe.throw('保存的版本摘要异常，请核对原记录。')
    return data


def organization(company, department=None, user=None):
    if not company or not _visible_link('Company', company, user):
        denied()
    if department and not _visible_link('Medical Department', department, user):
        denied()


def project_access(name, purpose='read', lock=False):
    access('06')
    project = raw(name, 'Project', lock)
    organization(project.company)
    user, roles = staff()
    data = value(project)
    members = data.get('members', {})
    member = members.get(user, ())
    if purpose == 'read':
        valid = bool(member and roles.intersection(RESEARCH_ROLES)) or (
            project.status in ('Draft', 'Submitted') and project.owner_actor == user)
    elif purpose == 'manage':
        valid = project.owner_actor == user and (user == 'Administrator' or 'Rehab Researcher' in roles)
    elif purpose == 'operate':
        valid = 'operator' in member and 'Rehab Researcher' in roles
    else:
        valid = purpose in member and INDEPENDENT_ROLES.get(purpose) in roles
    if not valid:
        denied('此项目需要明确的项目授权。')
    return project


def clinical_source(doctype, name, episode='', active=False):
    """Read the actual task and its scope. Never infer a visit from a name."""
    patient.guard()
    if doctype == 'Rehab Treatment Task':
        from rehab.treatment_v9_store import source
        task, order, encounter = source(doctype, name)
    elif doctype == 'Rehab Assessment Task':
        from rehab.assessment_api import _read_task, _public_task
        from rehab.clinical_v8_assessment import encounter as encounter_of
        task = _read_task(name)
        _public_task(task)
        order = None
        encounter = encounter_of(task)
    else:
        denied('专科业务须明确关联治疗或评估任务。')
    if not encounter:
        frappe.throw('原任务缺少明确的就诊关联。')
    visit = clinical.context(task.patient, encounter, episode, active=active)
    if visit.company != task.company:
        denied()
    if episode:
        from rehab.document_v10_sources import episode_sources, linked_to_episode
        if not linked_to_episode(doctype, task.name, task.patient, encounter, visit.company,
                                 episode_sources(episode, task.patient, encounter)):
            denied('原任务未关联此疗程。')
    organization(task.company, visit.medical_department)
    scope = dict(company=task.company, department=visit.medical_department, patient=task.patient,
                 encounter_key=encounter, episode=episode, source_doctype=doctype, source_name=task.name)
    return task, order, scope


def read(name, kind=None, lock=False):
    doc = raw(name, kind, lock)
    if doc.kind in CONFIG_KINDS and doc.status != 'Published':
        config_manager()
    else:
        access(doc.menu_code)
    if doc.kind in INTERNAL_KINDS:
        denied()
    if doc.kind in CONFIG_KINDS:
        organization(doc.company, doc.department)
        return doc
    if doc.menu_code == '04' and nutrition_only():
        if doc.kind == 'CGA':
            parent = doc
            assignments = nutrition_assignments(parent.name)
        elif doc.kind == 'CGAIntervention' and doc.responsible == frappe.session.user:
            parent = raw(doc.parent_key, 'CGA')
            assignments = [doc]
        else:
            denied('当前岗位只能读取本人分派的营养协作。')
        key = ('patient', 'company', 'department', 'encounter_key', 'episode')
        if not any(value(item)['role'] == 'Rehab Nutritionist' and
                   all(item.get(field) == parent.get(field) for field in key) for item in assignments):
            denied('当前账号没有本次营养协作授权。')
        referral_api.visit(parent.patient, parent.encounter_key, expected_company=parent.company)
        organization(parent.company, parent.department)
        return doc
    if doc.kind == 'Project':
        return project_access(doc.name, lock=lock)
    if doc.project_key:
        project = project_access(doc.project_key)
        if doc.kind in RESEARCH_PAYLOADS:
            from rehab.specialty_v14_research import historical_access
            session = raw(doc.parent_key, 'ResearchSession')
            if ((session.project_key, session.subject_key) != (doc.project_key, doc.subject_key)
                    or not historical_access(session, project, 'analysis' if doc.kind == 'Analysis' else 'capture')):
                denied('当前同意状态不允许读取该科研数据。')
        if doc.kind in ('ControlRequest', 'ExportRequest'):
            user, _ = staff()
            if doc.owner_actor != user and doc.responsible != user:
                project = raw(doc.project_key, 'Project')
                for purpose in ('reviewer', 'technician', 'custodian'):
                    if patient.quietly(lambda: project_access(project.name, purpose)):
                        break
                else:
                    denied('只有申请人及项目授权审批人可以读取回执。')
        return doc
    if doc.patient:
        if doc.source_doctype:
            _, _, scope = clinical_source(doc.source_doctype, doc.source_name, doc.episode or '')
            if any((scope.get(key) or '') != (doc.get(key) or '') for key in
                   ('company', 'patient', 'encounter_key', 'episode', 'department')):
                denied()
        else:
            visit = clinical.context(doc.patient, doc.encounter_key, doc.episode or '')
            if visit.company != doc.company:
                denied()
    organization(doc.company, doc.department)
    if doc.kind == 'TCMObservation':
        vital = value(doc).get('observation', {}).get('vital')
        if vital:
            from rehab.specialty_v14_clinical import vital_reference
            vital_reference(doc, vital['name'])
    if doc.kind == 'ClinicalReport' and doc.menu_code == '04':
        for row in value(doc).get('dimensions', []):
            source, _, context = clinical_source('Rehab Assessment Task', row['task'], doc.episode or '')
            if (source.patient, context['encounter_key']) != (doc.patient, doc.encounter_key):
                denied()
    return doc


def public(doc, detail=True):
    result = {key: doc.get(key) for key in (
        'name', 'kind', 'menu_code', 'title', 'company', 'patient', 'encounter_key', 'episode',
        'source_doctype', 'source_name', 'project_key', 'subject_key', 'parent_key', 'previous_key',
        'responsible', 'status', 'content_digest', 'modified', 'creation')}
    if doc.kind in CONFIG_KINDS or doc.menu_code == '06':
        for key in ('patient', 'encounter_key', 'episode', 'source_doctype', 'source_name'):
            result[key] = None
    elif doc.patient:
        result['patient_name'] = patient.P.patient_doc(doc.patient).patient_name
    if detail:
        data = value(doc)
        if doc.kind == 'CGA' and nutrition_only():
            result['collaboration_only'] = True
            data = {'bundle_version': data['bundle_version']}
        if doc.kind == 'Project':
            data = {k: v for k, v in data.items() if k != 'members' or doc.owner_actor == frappe.session.user}
            result['responsible'] = doc.owner_actor
        if doc.kind in ('CGA', 'CGAReassessment'):
            result['responsible'] = doc.responsible or doc.owner_actor
        result['content'] = data
    return patient.serial(result)


def append(doctype, **data):
    with controlled():
        return frappe.get_doc(doctype=doctype, actor=frappe.session.user, **data).insert(ignore_permissions=True)


def persist(doc, data, action, status=None):
    before = doc.get('content_digest')
    if status is not None:
        doc.status = status
    doc.content_json = canonical(data)
    doc.content_digest = digest(data)
    with controlled():
        if doc.is_new():
            doc.insert(ignore_permissions=True)
        else:
            doc.save(ignore_permissions=True)
    append(EVENT, record=doc.name, action=action, before_digest=before, after_digest=doc.content_digest,
           snapshot_json=canonical(dict(status=doc.status, content=data)))
    return doc


def create(kind, menu, title, data, *, status='Draft', binding=None, **scope):
    # Frappe fills missing Links from the current user's defaults on insert.
    for field in ('patient', 'department', 'project_key', 'subject_key', 'parent_key', 'responsible', 'previous_key'):
        scope[field] = scope.get(field) or ''
    doc = frappe.get_doc(doctype=RECORD, kind=kind, menu_code=menu, title=title,
                         binding_key=digest(binding) if binding is not None else None,
                         owner_actor=frappe.session.user, status=status, **scope)
    return persist(doc, data, 'Created')


def by_binding(*parts, lock=False):
    name = frappe.db.get_value(RECORD, {'binding_key': digest(list(parts))}, 'name')
    return raw(name, lock=lock) if name else None


def change(doc, expected, data, action, *, statuses, status=None):
    version(doc, expected)
    if doc.status not in statuses:
        frappe.throw('当前状态不能办理该操作，请刷新后核对。')
    return persist(doc, data, action, status)


def candidates(filters, max_rows=2000):
    names = frappe.get_all(RECORD, filters=filters, pluck='name', order_by='modified desc,name',
                           limit_page_length=max_rows+1)
    if len(names) > max_rows:
        frappe.throw('记录超过完整核对范围，请缩小项目或患者范围。')
    return names


def rows(filters, detail=False):
    result = []
    for name in candidates(filters):
        doc = patient.quietly(lambda: read(name))
        if doc:
            result.append(public(doc, detail))
    return result


def live_until(end):
    return bool(end and get_datetime(end) > now_datetime())


def task_evidence(task):
    if not frappe.db.table_exists(RECORD):
        return []
    rows = frappe.get_all(RECORD, filters=dict(source_doctype='Rehab Treatment Task', source_name=task,
        kind=['in', ['SpecialtyActivity', 'TCMObservation', 'TCMEvaluation', 'ClinicalReport']],
        status=['in', ['Recorded', 'Ready']]), pluck='name', order_by='creation', limit_page_length=101)
    if len(rows) > 100:
        frappe.throw('本任务的专科证据过多，请按原始编号核对。')
    result = []
    for name in rows:
        doc = patient.quietly(lambda: read(name))
        if doc:
            data = value(doc)
            result.append(dict(name=doc.name, title=doc.title, menu=doc.menu_code, status=doc.status,
                               digest=doc.content_digest, result=data.get('result') or data.get('conclusion')
                               or data.get('observation', {}).get('reaction')))
    return result

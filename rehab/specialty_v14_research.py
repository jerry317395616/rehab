"""Coded research records with project, consent and independent approval gates."""
import base64
import binascii
from hashlib import sha256
import re

import frappe
from frappe.utils import now_datetime

from rehab import patient_v7_api as patient, referral_api
from rehab import specialty_v14_store as store
from rehab.specialty_v14_inputs import choose, code, confirm, note, number, obj, when
from rehab.specialty_v14_models import RECORD

USES = {'capture', 'analysis', 'export', 'control'}
EXPORT_FIELDS = {'signal', 'events', 'quality', 'analysis'}
MEMBER_ROLES = {'operator', *store.INDEPENDENT_ROLES}


def scope(project, subject=None, parent=None):
    return dict(company=project.company, project_key=project.name,
                subject_key=subject.name if subject else None, parent_key=parent.name if parent else None)


def independent(project, role, owner):
    store.project_access(project.name, role, lock=True)
    if owner == frappe.session.user:
        store.denied('须由独立授权人员办理。')


def project_values(data, company, owner):
    fields = {'title', 'code', 'purpose', 'protocol', 'approval_ref', 'retention', 'members', 'starts_on', 'ends_on'}
    obj(data, fields, fields)
    starts_on = when(data['starts_on'], '研究开始日期')[:10]
    ends_on = when(data['ends_on'], '研究截止日期')[:10]
    if ends_on < starts_on:
        frappe.throw('研究截止日期不能早于开始日期。')
    members = obj(data['members'])
    if len(members) > 40 or not members:
        frappe.throw('请核对项目参与人与岗位。')
    normalized = {}
    for user, roles in members.items():
        user = patient.ident(user, '项目人员')
        if not referral_api.enabled(user):
            store.denied('参与人必须使用有效的医院账号。')
        store.organization(company, user=user)
        if not isinstance(roles, list) or not roles or not all(isinstance(role, str) and role in MEMBER_ROLES for role in roles):
            frappe.throw('项目岗位无效。')
        actual = patient.live_roles(user)
        for role in set(roles):
            required = store.INDEPENDENT_ROLES.get(role, 'Rehab Researcher')
            if required not in actual:
                store.denied('参与人没有所指定的院内岗位。')
        normalized[user] = sorted(set(roles))
    if 'operator' not in normalized.get(owner, ()) or not any(user != owner and 'reviewer' in roles for user, roles in normalized.items()):
        frappe.throw('项目须明确负责人和独立专业审核人。')
    return dict(title=note(data['title'], '项目名称', limit=120), code=code(data['code'], '项目编码'),
                purpose=note(data['purpose'], '研究目的'), protocol=code(data['protocol'], '采集方案版本'),
                starts_on=starts_on, ends_on=ends_on,
                approval_ref=code(data['approval_ref'], '批准文件编号'),
                retention=choose(data['retention'], {'Restricted', 'ApprovedHistoricalRead'}, '历史资料处置'),
                members=normalized)


def save_project(data, request):
    actor, roles = store.staff()
    if 'Rehab Researcher' not in roles:
        store.denied()
    company = patient.ident(data.get('company'), '项目机构')
    store.organization(company)
    current = store.project_access(data['name'], 'manage', True) if data.get('name') else None
    details = project_values(data.get('values'), company, actor)
    if current:
        if current.company != company or store.value(current)['code'] != details['code']:
            store.denied('项目机构和编码不能修改。')
        current.title = details['title']
        original = store.value(current)
        if original['approval_ref'] == details['approval_ref'] and original.get('proof_key'):
            details.update(proof_key=original['proof_key'], proof_sha256=original['proof_sha256'])
        project = store.change(current, data.get('modified'), details, 'ProjectDraftSaved', statuses={'Draft'})
    else:
        project = store.create('Project', '06', details['title'], details, company=company,
                               binding=['project', company, details['code']])
    if data.get('proof'):
        checksum = evidence(data['proof'])
        proof = store.create('ProjectProof', '06', '项目批准证据',
                             dict(pdf=data['proof'], sha256=checksum), status='Retained', **scope(project))
        details.update(proof_key=proof.name, proof_sha256=checksum)
        store.persist(project, details, 'ProjectApprovalEvidenceAttached')
    return project


def project_transition(data, request):
    decision = choose(data.get('decision'), {'submit', 'publish', 'return', 'revise', 'suspend'}, '项目操作')
    project = store.raw(data.get('name'), 'Project', True)
    content = store.value(project)
    if decision in ('publish', 'return'):
        independent(project, 'reviewer', project.owner_actor)
    else:
        store.project_access(project.name, 'manage', True)
    confirm(data)
    before, after = {
        'submit': ('Draft', 'Submitted'), 'publish': ('Submitted', 'Published'),
        'return': ('Submitted', 'Draft'), 'revise': ('Published', 'Draft'), 'suspend': ('Published', 'Suspended'),
    }[decision]
    if decision in ('publish', 'return', 'revise', 'suspend'):
        content['decision'] = dict(actor=frappe.session.user, time=str(now_datetime()), reason=note(data.get('reason')))
    if decision == 'publish':
        if not content.get('proof_key'):
            frappe.throw('启用前须留存本版本实际批准文件。')
        if not content.get('starts_on') or (content.get('ends_on') or '') < frappe.utils.nowdate():
            frappe.throw('启用前须核对有效的研究起止日期。')
        content['protocol_digest'] = store.digest([content['protocol'], content['approval_ref'],
                                                   content['purpose'], content['retention'], content['proof_sha256'],
                                                   content['starts_on'], content['ends_on']])
    return store.change(project, data.get('modified'), content, 'Project'+decision.title(),
                        statuses={before}, status=after)


def subject(project, name, lock=False):
    doc = store.read(name, 'Subject', lock)
    if doc.project_key != project.name:
        store.denied('受试者与项目不一致。')
    return doc


def enroll(data, request):
    project = store.project_access(data.get('project'), 'operate', True)
    if project.status != 'Published':
        frappe.throw('请先启用已审核项目。')
    confirm(data)
    subject_code = code(data.get('code'), '受试者编码')
    return store.create('Subject', '06', subject_code, dict(code=subject_code), status='Enrolled',
                        binding=['subject', project.name, subject_code], **scope(project))


def bind_identity(data, request):
    project = store.project_access(data.get('project'), 'custodian', True)
    coded = subject(project, data.get('subject'), True)
    confirm(data)
    patient_id = patient.ident(data.get('patient'), '患者')
    encounter = patient.ident(data.get('encounter'), '原就诊')
    visit = referral_api.visit(patient_id, encounter, expected_company=project.company)
    if store.by_binding('identity', project.name, coded.name, lock=True):
        frappe.throw('该研究编码已关联身份映射，请按原身份核查。')
    store.create('IdentityMapping', '06', '独立身份映射',
                 dict(encounter=encounter, patient=patient_id, evidence=note(data.get('reason'), '独立映射依据')),
                 company=project.company, project_key=project.name, subject_key=coded.name,
                 department=visit.medical_department, status='Retained', binding=['identity', project.name, coded.name])
    return coded


def evidence(value):
    if not isinstance(value, str) or len(value) > 2_800_000:
        frappe.throw('请提供不超过 2 MB 的签署证据 PDF。')
    try:
        raw = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error):
        frappe.throw('签署证据无法读取。')
    if not raw.startswith(b'%PDF-') or len(raw) > 2_000_000:
        frappe.throw('签署证据须为有效 PDF。')
    return sha256(raw).hexdigest()


def save_consent(data, request):
    project = store.project_access(data.get('project'), 'custodian', True)
    person = subject(project, data.get('subject'), True)
    if project.status != 'Published':
        frappe.throw('当前项目尚未启用。')
    uses = data.get('uses')
    if not isinstance(uses, list) or not uses or not all(isinstance(use, str) and use in USES for use in uses):
        frappe.throw('请明确同意适用的实际用途。')
    identifier = code(data.get('code'), '同意书版本编号')
    proof_hash = evidence(data.get('proof'))
    expires = when(data.get('expires_at'), '同意有效期', future=True)
    proof = store.create('ConsentProof', '06', identifier, dict(pdf=data['proof'], sha256=proof_hash),
                         status='Retained', **scope(project, person))
    content = dict(code=identifier, uses=sorted(set(uses)), expires_at=expires, proof_sha256=proof_hash,
                   proof_key=proof.name, proof_type=choose(data.get('proof_type'), {'Signed', 'VerifiedElectronic'}, '证据类型'),
                   protocol_digest=store.value(project)['protocol_digest'])
    return store.create('Consent', '06', identifier, content, status='Submitted',
                        binding=['consent', project.name, person.name, identifier], **scope(project, person))


def activate_consent(data, request):
    consent = store.read(data.get('name'), 'Consent', True)
    project = store.project_access(consent.project_key, 'reviewer', True)
    independent(project, 'reviewer', consent.owner_actor)
    person = subject(project, consent.subject_key, True)
    content = store.value(consent)
    confirm(data)
    if project.status != 'Published' or not store.live_until(content['expires_at']) or (
        store.value(project)['protocol_digest'] != content['protocol_digest']
    ):
        frappe.throw('同意期限或方案版本已变化，请重新核验。')
    proof = store.raw(content['proof_key'], 'ConsentProof')
    if (proof.project_key, proof.subject_key, store.value(proof)['sha256']) != (
        project.name, person.name, content['proof_sha256']
    ):
        store.denied('同意证据归属不一致。')
    for name in store.candidates({'kind': 'Consent', 'subject_key': person.name, 'status': 'Active'}):
        prior = store.raw(name, 'Consent', True)
        store.persist(prior, store.value(prior), 'ConsentSuperseded', 'Superseded')
    content['reviewed_at'] = str(now_datetime())
    content['reviewed_by'] = frappe.session.user
    return store.change(consent, data.get('modified'), content, 'ConsentActivated',
                        statuses={'Submitted'}, status='Active')


def within_period(value, day):
    return (value.get('starts_on') or '0001-01-01') <= day <= (value.get('ends_on') or '9999-12-31')


def active_consent(project, subject_name, use):
    if project.status != 'Published' or not within_period(store.value(project), frappe.utils.nowdate()):
        frappe.throw('当前研究方案未启用或超出批准的研究期限。')
    names = store.candidates({'kind': 'Consent', 'project_key': project.name,
                              'subject_key': subject_name, 'status': 'Active'}, max_rows=10)
    if len(names) != 1:
        frappe.throw('当前受试者缺少唯一有效同意。')
    consent = store.raw(names[0], 'Consent', True)
    content = store.value(consent)
    if not store.live_until(content['expires_at']) or use not in content['uses'] or (
        content['protocol_digest'] != store.value(project)['protocol_digest']
    ):
        frappe.throw('同意的用途、期限或方案版本不满足本次办理。')
    return consent


def historical_access(session, project, use='capture'):
    from rehab.specialty_v14_device import FINAL_STATES
    consent = store.raw(store.value(session)['consent_key'], 'Consent')
    if (consent.project_key, consent.subject_key) != (project.name, session.subject_key):
        return False
    value = store.value(consent)
    protocol = store.value(project)
    if use not in value['uses']:
        return False
    if (project.status == 'Published' and within_period(protocol, frappe.utils.nowdate())
            and consent.status == 'Active' and store.live_until(value['expires_at'])
            and value['protocol_digest'] == protocol.get('protocol_digest')):
        return True
    return protocol['retention'] == 'ApprovedHistoricalRead' and session.status in FINAL_STATES


def withdraw(data, request):
    consent = store.read(data.get('name'), 'Consent', True)
    project = store.project_access(consent.project_key, 'operate', True)
    subject(project, consent.subject_key, True)
    confirm(data)
    at = when(data.get('occurred_at'), '实际撤回时间', milliseconds=True)
    if frappe.utils.get_datetime(at) > now_datetime():
        frappe.throw('撤回时间不能晚于当前时间。')
    content = store.value(consent)
    content['withdrawal'] = dict(time=at, registered_at=str(now_datetime()), reason=note(data.get('reason')),
                                 retention=store.value(project)['retention'])
    return store.change(consent, data.get('modified'), content, 'ConsentWithdrawn',
                        statuses={'Active', 'Submitted', 'Superseded'}, status='Withdrawn')


def session(data, purpose=None, lock=True):
    row = store.read(data.get('name'), 'ResearchSession', lock)
    project = store.project_access(row.project_key, 'operate' if lock else 'read', lock)
    person = subject(project, row.subject_key, lock)
    if purpose:
        consent = active_consent(project, person.name, purpose)
        if store.value(row)['consent_key'] != consent.name:
            frappe.throw('该会话的同意版本已变化，须重新核验。')
    return row, project, person


def prepare(data, request):
    from rehab.specialty_v14_device import capability
    project = store.project_access(data.get('project'), 'operate', True)
    person = subject(project, data.get('subject'), True)
    consent = active_consent(project, person.name, 'capture')
    if store.candidates({'kind': 'ResearchSession', 'project_key': project.name, 'subject_key': person.name,
                         'status': ['in', ['Prepared', 'Capturing']]}, max_rows=10):
        frappe.throw('该受试者有未结束的采集会话，请继续办理原会话。')
    device = capability(data.get('device'), project.company, '06')
    confirm(data)
    drift = number(data.get('clock_offset_ms'), '时钟偏差')
    if abs(drift) > store.value(device)['max_clock_offset_ms']:
        frappe.throw('时钟偏差超出已审核范围。')
    quality = note(data.get('quality_evidence'), '信号质量核验证据')
    stamp = when(data.get('synchronized_at'), '时钟核对时间', milliseconds=True)
    if frappe.utils.get_datetime(stamp) > now_datetime():
        frappe.throw('时钟核对时间不能晚于当前时间。')
    return store.create('ResearchSession', '06', '脑机接口采集会话',
                        dict(device=device.name, device_digest=device.content_digest, protocol=store.value(project)['protocol'],
                             consent_key=consent.name, offset_ms=drift, synchronized_at=stamp,
                             quality_evidence=quality), status='Prepared', **scope(project, person))


def annotate(data, request):
    row, project, person = session(data, 'capture')
    if row.status != 'Capturing':
        frappe.throw('历史会话只读，人工标注须来自正在采集的会话。')
    at = when(data.get('occurred_at'), '事件时间', milliseconds=True)
    if not frappe.utils.get_datetime(store.value(row)['started_at']) <= frappe.utils.get_datetime(at) <= now_datetime():
        frappe.throw('人工事件须处于本次采集时间范围。')
    prior = store.read(data['previous'], 'Annotation') if data.get('previous') else None
    if prior and (prior.parent_key != row.name or prior.owner_actor != frappe.session.user):
        store.denied('仅本人可在同一会话追加人工标注修订。')
    content = dict(time=at, event=code(data.get('event'), '事件类型'), origin='Manual',
                   note=note(data.get('note'), required=False),
                   reason=note(data.get('reason'), '修订原因', required=bool(prior)))
    return store.create('Annotation', '06', '人工事件', content, status='Recorded',
                        previous_key=prior.name if prior else None, **scope(project, person, row))


def quality(data, request):
    from rehab.specialty_v14_device import original_segments
    row, project, person = session(data, 'capture')
    if row.status not in {'Stopped', 'Interrupted'}:
        frappe.throw('先停止本次采集，再确认异常及排除片段。')
    original = {part['external_key'] for part in original_segments(row.name)}
    excluded = data.get('excluded', [])
    if not isinstance(excluded, list) or not all(isinstance(item, str) and item in original for item in excluded):
        frappe.throw('排除清单包含非本会话原始片段。')
    value = dict(excluded=sorted(set(excluded)), missing=note(data.get('missing'), '缺段说明', required=False),
                 clock_issue=note(data.get('clock_issue'), '时钟异常', required=False),
                 reason=note(data.get('reason'), '质量复核依据'))
    confirm(data)
    return store.create('QualityReview', '06', '采集质量复核', value, status='Recorded',
                        **scope(project, person, row))


def request_delivery(data, request, kind):
    use = 'control' if kind == 'ControlRequest' else 'export'
    row, project, person = session(data, use)
    confirm(data)
    until = when(data.get('expires_at'), '用途期限', future=True)
    consent = active_consent(project, person.name, use)
    if frappe.utils.get_datetime(until) > frappe.utils.get_datetime(store.value(consent)['expires_at']):
        frappe.throw('申请期限不能超出有效同意。')
    value = dict(expires_at=until, purpose=note(data.get('purpose'), '申请用途'),
                 consent_key=consent.name, session_digest=row.content_digest)
    if use == 'control':
        from rehab.specialty_v14_device import capability
        config = capability(store.value(row)['device'], project.company, '06')
        config_value = store.value(config)
        value['operation'] = choose(data.get('operation'), set(config_value.get('control_modes', [])), '控制范围')
        value['test_evidence'] = note(data.get('test_evidence'), '联动测试证据')
        value['device_digest'] = config.content_digest
    else:
        if row.status not in {'Stopped', 'Interrupted'}:
            frappe.throw('待采集结束后再申请导出。')
        requested = data.get('fields')
        if not isinstance(requested, list) or not requested or not all(isinstance(field, str) and field in EXPORT_FIELDS for field in requested):
            frappe.throw('请选择明确的导出文件范围。')
        value['recipient'] = note(data.get('recipient'), '接收范围', limit=200)
        value['fields'] = sorted(set(requested))
        value['manifest'] = store.candidates({'parent_key': row.name, 'kind': ['in', ['Analysis', 'QualityReview', 'Annotation', 'DeviceEvent']]})
        from rehab.specialty_v14_device import original_segments
        value['segment_digests'] = [part['payload_digest'] for part in original_segments(row.name, limit=500)]
    return store.create(kind, '06', '设备控制授权申请' if use == 'control' else '科研导出申请',
                        value, status='PendingReview', **scope(project, person, row))


def review_delivery(data, request):
    item = store.read(data.get('name'), lock=True)
    if item.kind not in {'ControlRequest', 'ExportRequest'}:
        store.denied()
    project = store.project_access(item.project_key, lock=True)
    value = store.value(item)
    stage = choose(data.get('stage'), {'approve', 'verify', 'reject'}, '审批操作')
    role = 'technician' if stage == 'verify' else 'reviewer'
    independent(project, role, item.owner_actor)
    if stage == 'verify' and value.get('approved_by') == frappe.session.user:
        store.denied('技术核验须由另一名获授权人员完成。')
    if stage != 'reject':
        use = 'control' if item.kind == 'ControlRequest' else 'export'
        consent = active_consent(project, item.subject_key, use)
        if consent.name != value['consent_key'] or not store.live_until(value['expires_at']):
            frappe.throw('申请时的同意或有效期已变化。')
    confirm(data)
    value[stage+'_note'] = note(data.get('reason'))
    value[{'approve': 'approved_by', 'verify': 'verified_by', 'reject': 'rejected_by'}[stage]] = frappe.session.user
    return store.change(item, data.get('modified'), value, 'Request'+stage.title(),
                        statuses={'PendingTechnical'} if stage == 'verify' else {'PendingReview'},
                        status={'approve': 'PendingTechnical', 'verify': 'Approved', 'reject': 'Rejected'}[stage])


def perform_control(data, request):
    from rehab.specialty_v14_device import adapter_request, availability, capability
    grant = store.read(data.get('name'), 'ControlRequest', True)
    project = store.project_access(grant.project_key, 'operate', True)
    value = store.value(grant)
    consent = active_consent(project, grant.subject_key, 'control')
    if (grant.status != 'Approved' or grant.owner_actor != frappe.session.user or
        consent.name != value['consent_key'] or not store.live_until(value['expires_at'])):
        store.denied('该会话没有当前有效的控制授权。')
    row = store.read(grant.parent_key, 'ResearchSession', True)
    if row.status != 'Capturing':
        frappe.throw('仅本次正在采集的会话可办理获准联动。')
    config = capability(store.value(row)['device'], project.company, '06', lock=True)
    if config.content_digest != value['device_digest']:
        frappe.throw('设备协议已变化，须重新授权。')
    confirm(data)
    availability(config, lock=True)
    adapter_request(row, 'research_control', request,
                    dict(control_grant=grant.name, control_mode=value['operation']))
    return grant


ACTIONS = {
    'project_save': save_project, 'project_transition': project_transition, 'subject_enroll': enroll,
    'subject_identity_bind': bind_identity,
    'consent_save': save_consent, 'consent_activate': activate_consent, 'consent_withdraw': withdraw,
    'research_prepare': prepare, 'research_annotate': annotate, 'research_quality': quality,
    'control_request': lambda data, request: request_delivery(data, request, 'ControlRequest'),
    'export_request': lambda data, request: request_delivery(data, request, 'ExportRequest'),
    'research_review': review_delivery, 'research_control': perform_control,
}

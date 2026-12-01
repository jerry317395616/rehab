"""VR clinical state and a dedicated patient preparation terminal."""
from rehab.function_access import business_whitelist
from datetime import timedelta
import secrets

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils import get_datetime, now_datetime

from rehab import specialty_v14_clinical as clinical, specialty_v14_device as device, specialty_v14_store as store
from rehab.prescription_rules import normalize
from rehab.protocol_api import actor_lock, version
from rehab.screening_api import atomic
from rehab.specialty_v14_inputs import choose, confirm, note, number, obj


def screening(data, request):
    task, order, scope, config = clinical.source(data, '05', True, True)
    rule = store.read(data.get('rule'), 'VRScreeningRule', True)
    if rule.status != 'Published' or rule.company != task.company:
        store.denied('请选择已审核的筛查规则。')
    items = store.value(rule)['items']
    values = obj(data.get('results'), items, items)
    for answer in values.values():
        choose(answer, {'Passed', 'Blocked', 'Unknown'}, '筛查结论')
    passed = all(answer == 'Passed' for answer in values.values())
    confirm(data)
    content = dict(rule=rule.name, rule_digest=rule.content_digest, order_digest=order.order_digest,
                   results=values, note=note(data.get('note'), '实际筛查说明'), checked_at=str(now_datetime()))
    if not passed:
        receiver = store.clinical.staff(data.get('doctor'), task.patient, scope['encounter_key'], task.company, True)
        content['doctor'] = receiver
        content['arrangement'] = note(data.get('arrangement'), '延期与复核安排')
    row = store.create('VRScreening', '05', 'VR训练前适用性筛查', content, status='Passed' if passed else 'Blocked',
                       **scope)
    if not passed:
        store.patient.notify_user(receiver, 'VR训练前筛查待复核', f'/rehab/05/05?view=03&record={row.name}', row.doctype, row.name)
    return row


def prescribed(scene, difficulty, order, config):
    values = store.value(scene)
    choose(difficulty, values['difficulties'], '审核难度')
    prescription = normalize(order.prescription_json)
    if dict(scene=scene.name, difficulty=difficulty) not in prescription.get('specialty', {}).get('vr_scenes', []):
        frappe.throw('本次场景和难度必须在已签处方范围内。')
    if values['max_duration_seconds'] > prescription['duration_max']*60:
        frappe.throw('场景时长上限超出本次处方。')
    if store.value(config)['resource'] not in {item['resource'] for item in prescription['specialty']['device_modes']}:
        frappe.throw('设备未纳入本次处方。')
    return values


def prepare(data, request):
    task, order, scope, _ = clinical.source(data, '05', True, True)
    screen = store.read(data.get('screening'), 'VRScreening', True)
    recent = store.candidates(dict(kind='VRScreening', source_name=task.name), max_rows=1000)
    if screen.status != 'Passed' or screen.source_name != task.name or (screen.episode or '') != scope['episode'] or (
        not recent or recent[0] != screen.name or store.value(screen)['order_digest'] != order.order_digest
    ):
        frappe.throw('请使用当前任务最近一次通过的筛查。')
    if store.candidates(dict(kind='VRSession', source_name=task.name, status=['in', ['Prepared', 'Running']])):
        frappe.throw('原任务已有未结束会话。')
    scene = store.read(data.get('scene'), 'VRScene', True)
    if scene.status != 'Published' or scene.company != task.company:
        store.denied()
    config = device.capability(store.value(scene)['device'], task.company, '05', lock=True)
    if store.value(config)['resource'] != task.get('equipment'):
        frappe.throw('设备须与本次原任务排定设备一致。')
    values = prescribed(scene, data.get('difficulty'), order, config)
    device.availability(config, lock=True)
    confirm(data)
    content = dict(scene=scene.name, scene_digest=scene.content_digest, difficulty=data['difficulty'],
                   protocol=values['version'], screening=screen.name, device=config.name,
                   device_digest=config.content_digest, order_digest=order.order_digest,
                   max_duration_seconds=values['max_duration_seconds'],
                   position=note(data.get('position'), '本次适用体位'),
                   local_stop=note(data.get('local_stop'), '本地停止功能核对记录'))
    return store.create('VRSession', '05', 'VR认知训练准备', content, status='Prepared', **scope)


@business_whitelist(methods=['POST'])
@atomic
def issue_terminal(name, modified):
    actor_lock()
    doc = device.get_session({'name': name})
    version(doc, modified)
    if doc.kind != 'VRSession' or doc.status != 'Prepared':
        frappe.throw('当前状态不能打开患者准备终端。')
    for name in store.candidates(dict(kind='PatientTicket', parent_key=doc.name, status=['in', ['Prepared', 'Understood']])):
        prior = store.raw(name, 'PatientTicket', True)
        store.persist(prior, store.value(prior), 'Replaced', 'Closed')
    token = secrets.token_urlsafe(32)
    content = dict(expires_at=str(now_datetime()+timedelta(minutes=15)), scene=store.value(doc)['scene'])
    store.create('PatientTicket', '05', '患者准备终端', content, company=doc.company, parent_key=doc.name,
                 status='Prepared', binding=['terminal', token])
    return dict(url='/rehab/vr-prepare#'+token)


@business_whitelist(allow_guest=True, methods=['POST'])
@rate_limit(limit=40, seconds=60, user_based=False, ip_based=True)
@atomic
def terminal(token, action='read'):
    token = note(token, '准备会话', limit=60)
    choose(action, {'read', 'understand', 'exit'}, '患者端操作')
    # Lock the parent before the ticket, matching the staff start transaction.
    grant = store.by_binding('terminal', token)
    if not grant or grant.kind != 'PatientTicket':
        return dict(status='Closed')
    doc = store.raw(grant.parent_key, 'VRSession', True)
    grant = store.raw(grant.name, 'PatientTicket', True)
    value = store.value(grant)
    if doc.status != 'Prepared' or not store.live_until(value['expires_at']) or grant.status not in {'Prepared', 'Understood'}:
        return dict(status='Closed')
    if action == 'exit':
        value['exited_at'] = str(now_datetime())
        store.persist(grant, value, 'PatientExitedPreparation', 'Exited')
        return dict(status='Exited')
    if action == 'understand' and grant.status == 'Prepared':
        value['understood_at'] = str(now_datetime())
        store.persist(grant, value, 'PatientUnderstood', 'Understood')
    scene = store.raw(value['scene'], 'VRScene')
    preview = store.value(scene)
    return dict(status=grant.status, scene=scene.title, steps=preview['steps'],
                understood_at=value.get('understood_at'), prompt=preview.get('prompt') or '',
                preview_items=preview.get('preview_items', []))


def start(data, request):
    doc = device.get_session(data)
    if doc.kind != 'VRSession' or doc.status != 'Prepared':
        frappe.throw('当前没有可开始的准备会话。')
    version(doc, data.get('modified'))
    task, order, _, _ = clinical.source(dict(task=doc.source_name, episode=doc.episode), '05', True, True)
    confirm(data)
    content = store.value(doc)
    config = device.capability(content['device'], doc.company, '05', lock=True)
    scene = store.read(content['scene'], 'VRScene', True)
    if (scene.status, scene.content_digest, order.order_digest, config.content_digest) != (
        'Published', content['scene_digest'], content['order_digest'], content['device_digest']
    ):
        frappe.throw('场景、处方或设备版本已变化，请重新准备。')
    prescribed(scene, content['difficulty'], order, config)
    device.availability(config, lock=True)
    tickets = store.candidates(dict(kind='PatientTicket', parent_key=doc.name, status='Understood'))
    if len(tickets) != 1 or not store.live_until(store.value(store.raw(tickets[0], 'PatientTicket', True))['expires_at']):
        frappe.throw('当前患者尚未完成本次指引确认。')
    return device.adapter_request(doc, 'vr_start', request, dict(scene=scene.name, difficulty=content['difficulty'],
                                  max_duration_seconds=content['max_duration_seconds']))


def round_record(data, request):
    row = device.get_session(data)
    if row.kind != 'VRSession' or row.status != 'Running':
        frappe.throw('仅正在训练的会话可记录轮次。')
    value = store.value(row)
    if (now_datetime()-get_datetime(value['started_at'])).total_seconds() >= value['max_duration_seconds']:
        frappe.throw('已到本次时长上限，请核对现场停止。')
    order = number(data.get('round'), '实际轮次', 1, 10000, True)
    result = choose(data.get('result'), {'Correct', 'Incorrect', 'Unable'}, '反馈结果')
    reaction = data.get('reaction_ms')
    if reaction is not None:
        number(reaction, '实际反应时间', 0)
    content = dict(round=order, result=result, reaction_ms=reaction, difficulty=value['difficulty'],
                   source='Manual', observation=note(data.get('note'), required=False))
    return store.create('VRRound', '05', '实际训练轮次', content, parent_key=row.name,
                        status='Recorded', binding=['vr-round', row.name, order],
                        **{key: row.get(key) for key in (
                            'patient', 'company', 'department', 'encounter_key', 'episode', 'source_doctype', 'source_name')})


def adjust(data, request):
    doc = device.get_session(data)
    if doc.kind != 'VRSession' or doc.status != 'Running':
        frappe.throw('当前会话不能调整难度。')
    version(doc, data.get('modified'))
    _, order, _, _ = clinical.source(dict(task=doc.source_name, episode=doc.episode), '05', True, True)
    value = store.value(doc)
    config = device.capability(value['device'], doc.company, '05', lock=True)
    scene = store.read(value['scene'], 'VRScene', True)
    if order.order_digest != value['order_digest'] or config.content_digest != value['device_digest'] or scene.status != 'Published':
        frappe.throw('处方或设备配置已变化。')
    prescribed(scene, data.get('difficulty'), order, config)
    confirm(data)
    rounds = store.rows(dict(kind='VRRound', parent_key=doc.name), detail=True)
    next_round = max((row['content']['round'] for row in rounds), default=0)+1
    change = dict(difficulty=data['difficulty'], effective_round=next_round, reason=note(data.get('reason')))
    return device.adapter_request(doc, 'vr_adjust', request, change)


def stop(data, request):
    doc = device.get_session(data)
    if doc.kind != 'VRSession' or doc.status != 'Running':
        frappe.throw('当前没有正在进行的VR训练。')
    version(doc, data.get('modified'))
    confirm(data)
    state = choose(data.get('result'), {'Completed', 'Interrupted'}, '现场训练结果')
    value = store.value(doc)
    value['stop_observation'] = note(data.get('note'), '现场观察')
    value['interruption'] = state == 'Interrupted'
    store.persist(doc, value, 'VRLocalStopObserved')
    return device.adapter_request(doc, 'vr_stop', request)


ACTIONS = {'vr_screening': screening, 'vr_prepare': prepare, 'vr_start': start, 'vr_round': round_record,
           'vr_adjust': adjust, 'vr_stop': stop}

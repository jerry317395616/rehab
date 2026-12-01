"""Versioned equipment protocols and collection with isolation before clinical reference."""
from rehab.function_access import business_whitelist
from decimal import Decimal, InvalidOperation

import frappe
from frappe.utils import get_datetime, now_datetime

from rehab import operations_v13_equipment as E
from rehab import operations_v13_store as S
from rehab.assessment_rules import digest
from rehab.equipment_availability import availability
from rehab.operations_v13_metrics import execution, TASK
from rehab.referral_api import visit
from rehab.treatment_hold_rules import order_encounter

PROTOCOL = '10/03'
UNITS = {'duration': {'s': Decimal(1), 'min': Decimal(60)}, 'repetitions': {'次': Decimal(1)}}


def hardware(device):
    intake = frappe.db.get_value(S.RECORD, {'kind': 'Intake', 'source_name': device.name}, 'name')
    if not intake:
        frappe.throw('原设备缺少可核对的厂家、型号、固件及唯一设备标识，请先完成台账登记。')
    doc = frappe.get_doc(S.RECORD, intake)
    return S.value(doc)


def mappings(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= 20:
        frappe.throw('须逐项登记字段及源单位。')
    result = {}
    for row in raw:
        if not isinstance(row, dict):
            frappe.throw('字段映射格式无效。')
        key = S.text(row.get('source'), '源字段', 80)
        target, unit = row.get('target'), row.get('unit')
        if target not in UNITS or unit not in UNITS[target] or key in result or target in {x['target'] for x in result.values()}:
            frappe.throw('目标字段不能重复，且必须提供有明确定义的源单位。')
        result[key] = dict(target=target, unit=unit, output_unit='s' if target == 'duration' else '次')
    return result


def mapped(mapping, sample):
    if not isinstance(sample, dict) or set(sample) != set(mapping):
        raise ValueError('源字段不完整或超出已验证映射。')
    result = {}
    for field, item in mapping.items():
        source = sample[field]
        if not isinstance(source, dict) or source.get('unit') != item['unit']:
            raise ValueError(f'{field} 单位缺失或与已发布映射不一致。')
        raw = source.get('value')
        if type(raw) not in (int, str) or len(str(raw)) > 35:
            raise ValueError(f'{field} 数值不明确。')
        try:
            number = Decimal(raw)
            if not number.is_finite() or number < 0 or number > 864000:
                raise ValueError(f'{field} 数值超出验证范围。')
            value = number * UNITS[item['target']][item['unit']]
        except InvalidOperation as error:
            raise ValueError(f'{field} 不是有效十进制值。') from error
        if item['target'] == 'repetitions' and value != value.to_integral_value():
            raise ValueError('完成次数须为整数。')
        result[item['target']] = dict(value=str(value), unit=item['output_unit'])
    return result


def draft(args):
    S.require(*E.ENGINEER)
    device = E.device(args['device'], PROTOCOL, True)
    info = hardware(device)
    name = S.text(args.get('version'), '协议版本', 80)
    previous = args.get('original')
    if previous:
        original = S.read(PROTOCOL, previous, 'Protocol')
        if original.source_name != device.name:
            frappe.throw('新版本必须沿用原设备。')
    body = dict(version=name, vendor=info['vendor'], model=info['model'], firmware=info['firmware'],
                identifier=info['identifier'], documentation=S.text(args.get('documentation'), '厂家接口与授权依据', 2000),
                mapping=mappings(args.get('mapping')), original=previous, capability='read-only')
    key = digest(['Protocol', device.name, name.casefold()])
    if frappe.db.exists(S.RECORD, {'identity_key': key}):
        frappe.throw('该设备已有同编号协议版本，请使用新的版本号。')
    return S.public(S.create('Protocol', f'{device.resource_name} {name}', device.company, device.department,
                             'Draft', body, E.RESOURCE, device.name, key=key))


def verify(args):
    S.require(*E.ENGINEER)
    doc = S.read(PROTOCOL, args['name'], 'Protocol', True)
    body = S.value(doc)
    sample = args.get('sample')
    if sample is None and isinstance(args.get('measurements'), list):
        items = args['measurements']
        sample = {item['source']: dict(unit=item['unit'], value=item['value']) for item in items}
        if len(sample) != len(items):
            frappe.throw('同一原始字段不能重复录入。')
    try:
        if args.get('firmware') != body['firmware'] or args.get('version') != body['version']:
            raise ValueError('固件或协议版本与本次待验版本不一致。')
        output = mapped(body['mapping'], sample)
        status, reason = 'Passed', ''
    except ValueError as error:
        status, reason, output = 'Failed', str(error), None
    result = dict(protocol=doc.name, protocol_digest=doc.content_digest, verified_at=str(now_datetime()),
                  source=S.text(args.get('evidence'), '独立设备样本依据', 2000), sample=sample,
                  mapped=output, reason=reason)
    return S.public(S.create('Verification', '协议样本验证', doc.company, doc.department, status, result,
                             E.RESOURCE, doc.source_name))


def submit(args):
    S.require(*E.ENGINEER)
    doc = S.read(PROTOCOL, args['name'], 'Protocol', True)
    S.state(doc, 'Draft', 'Returned')
    S.version(doc, args.get('modified'))
    if doc.author != frappe.session.user:
        S.deny()
    evidence = S.read(PROTOCOL, args['verification'], 'Verification')
    checked = S.value(evidence)
    if evidence.status != 'Passed' or checked['protocol'] != doc.name or checked['protocol_digest'] != doc.content_digest:
        frappe.throw('须采用当前协议正文的独立样本验证结果。')
    body = S.value(doc)
    body['verification'] = evidence.name
    doc.reviewer = S.reviewer(args.get('reviewer'), PROTOCOL, doc.company, doc.department, *E.ENGINEER)
    return S.public(S.update(doc, 'Pending Review', body, '提交协议审核'))


def publish(args):
    prior = S.read(PROTOCOL, args['name'], 'Protocol')
    device = E.device(prior.source_name, PROTOCOL, True)
    doc = S.read(PROTOCOL, prior.name, 'Protocol', True)
    S.state(doc, 'Pending Review')
    S.version(doc, args.get('modified'))
    S.reviewed_by(doc, *E.ENGINEER)
    result, note = E.decision(args)
    body = S.value(doc)
    if result == 'Approve':
        info = hardware(device)
        if any(info[k] != body[k] for k in ('model','firmware','identifier','vendor')):
            frappe.throw('设备身份或固件已变化，请重新验证。')
        prior_names = frappe.db.sql(f"""select name from `tab{S.RECORD}`
            where kind='Protocol' and status='Published' and source_name=%s order by name for update""", device.name)
        for (name,) in prior_names:
            old = S.read(PROTOCOL, name, 'Protocol', True)
            S.update(old, 'Superseded', S.value(old), '新版本生效', doc.name)
        body['published_at'] = str(now_datetime())
    body['review_note'] = note
    return S.public(S.update(doc, 'Published' if result == 'Approve' else 'Returned', body, '协议审核', note))


def binding(device, args, lock=False):
    from rehab.patient_episode_api import read_episode
    task = S.native(TASK, args['task'], ('patient','company','department','rehab_order','equipment','status',
                                       'starts_at','ends_at','assigned_to'), lock)
    if (task.company, task.department, task.equipment) != (device.company, device.department, device.name):
        frappe.throw('所选任务的机构、科室或设备与原排程不一致。')
    order = S.native('Rehab Order', task.rehab_order, ('patient','company','patient_encounter','inpatient_record'))
    encounter = order_encounter(order)
    visit(task.patient, encounter, expected_company=task.company)
    episode, _, _ = read_episode(args['episode'])
    if (episode.company, episode.patient, episode.encounter_key) != (task.company, task.patient, encounter):
        frappe.throw('所选疗程与原任务患者、就诊不一致。')
    expected = dict(patient=task.patient, encounter=encounter, episode=episode.name, task=task.name)
    hooks = frappe.get_hooks('rehab_v13_device_identity_reader') or []
    if len(hooks) != 1:
        frappe.throw('设备身份适配尚未配置，无法从设备独立核验原始身份。')
    reference = S.text(args.get('identity_receipt'), '设备侧原身份回执', 140)
    payload = frappe.get_attr(hooks[0])(device.name, reference)
    if not isinstance(payload, dict) or payload.get('device') != device.name or payload.get('verified') is not True:
        frappe.throw('设备身份回执未通过独立核验。')
    actual = {key: S.text(payload.get(key), '设备来源 '+key, 140) for key in expected}
    return task, expected, actual


def bind(args):
    S.require('Rehab Therapist')
    device = E.device(args['device'], PROTOCOL, True)
    task, expected, actual = binding(device, args, True)
    if task.assigned_to != frappe.session.user:
        S.deny('仅当前治疗任务责任人可建立采集会话。')
    if expected != actual:
        body = dict(task=task.name, expected=expected, reported=actual, reason='设备来源与任务身份不一致。')
        return S.public(S.create('Isolation', '采集绑定身份差异', device.company, device.department, 'Isolated',
                                 body, E.RESOURCE, device.name))
    if args.get('confirmed') is not True or task.status not in ('Scheduled','Accepted'):
        frappe.throw('须逐项确认未关闭任务和当前身份。')
    protocol = S.read(PROTOCOL, args['protocol'], 'Protocol', True)
    S.state(protocol, 'Published')
    if protocol.source_name != device.name:
        frappe.throw('采集协议不属于本设备。')
    if not availability(device, task.starts_at, task.ends_at, lock=True)['available']:
        frappe.throw('设备当前没有原排程时段的使用资格。')
    previous = frappe.db.get_value(S.RECORD, {'identity_key': digest(['OpenCollection', device.name])}, 'name')
    if previous:
        frappe.throw('设备存在尚未结束的采集会话。')
    body = dict(expected, protocol=protocol.name, protocol_version=S.value(protocol)['version'],
                firmware=S.value(protocol)['firmware'], mapping=S.value(protocol)['mapping'],
                protocol_digest=protocol.content_digest, opened_at=str(now_datetime()), access='read-only',
                identity_receipt=args['identity_receipt'])
    return S.public(S.create('Collection', '设备只读采集会话', device.company, device.department, 'Collecting',
                             body, E.RESOURCE, device.name, key=digest(['OpenCollection', device.name])))


def collection_access(doc):
    from rehab.patient_episode_api import read_episode
    body = S.value(doc)
    task = S.native(TASK, body['task'], ('company','department','patient','rehab_order','equipment'))
    if (task.company, task.department, task.patient, task.equipment) != (doc.company, doc.department, body['patient'], doc.source_name):
        S.deny('原会话与治疗任务身份已经变化。')
    visit(body['patient'], body['encounter'], expected_company=doc.company)
    episode, _, _ = read_episode(body['episode'])
    if (episode.company, episode.patient, episode.encounter_key) != (doc.company, body['patient'], body['encounter']):
        S.deny('原采集疗程与当前就诊身份不一致。')
    return body


def end(args):
    doc = S.read(PROTOCOL, args['name'], 'Collection', True)
    S.version(doc, args.get('modified'))
    S.state(doc, 'Collecting')
    if frappe.session.user != doc.author or args.get('confirmed') is not True:
        S.deny('须由原操作人确认只结束数据接收。')
    body = collection_access(doc)
    doc.identity_key = None
    return S.public(S.update(doc, 'Ended', dict(body, ended_at=str(now_datetime())), '结束接收'))


def packet(session, raw):
    body = collection_access(session)
    if not isinstance(raw, dict):
        frappe.throw('原始设备回传格式无效。')
    identity = S.text(raw.get('id'), '设备原始记录号', 140)
    key = digest(['Packet', session.source_name, identity])
    previous = frappe.db.sql(f'select name from `tab{S.RECORD}` where identity_key=%s for update', key)
    if previous:
        existing = S.read(PROTOCOL, previous[0][0], 'Packet')
        saved = S.value(existing)
        if saved['raw_digest'] == digest(raw) and saved['collection'] == session.name:
            return dict(name=existing.name, status=existing.status, reused=True)
        conflict = S.create('Isolation', '重复原始编号正文冲突', session.company, session.department, 'Isolated',
                            dict(collection=session.name, raw=raw, reason='同一原始编号的内容或会话不同。', original=existing.name),
                            E.RESOURCE, session.source_name)
        return dict(name=conflict.name, status='Isolated', reused=False)
    try:
        if any(raw.get(k) != body[k] for k in ('patient','encounter','episode','task','firmware','protocol_version')):
            raise ValueError('设备身份、任务或版本与原采集会话不一致。')
        captured = get_datetime(S.text(raw.get('captured_at'), '设备原采集时间', 40))
        if captured.tzinfo or not get_datetime(body['opened_at']) <= captured <= get_datetime(body.get('ended_at') or now_datetime()):
            raise ValueError('设备采集时间超出原会话窗口。')
        result = mapped(body['mapping'], raw.get('measurements'))
        status, reason = 'Received', ''
    except (ValueError, frappe.ValidationError) as error:
        result, status, reason = None, 'Isolated', str(error)
    doc = S.create('Packet', '设备回传 '+identity, session.company, session.department, status,
                   dict(collection=session.name, raw=raw, raw_digest=digest(raw), received_at=str(now_datetime()),
                        normalized=result, reason=reason), E.RESOURCE, session.source_name, key=key)
    return dict(name=doc.name, status=doc.status, reused=False)


@business_whitelist(methods=['POST'])
def receive(device, collection, records, mode='live'):
    """Only the installed vendor verifier can attest the batch; browser input is never trusted."""
    S.require('Rehab Device Gateway')
    source = E.device(device, PROTOCOL, True)
    session = S.read(PROTOCOL, collection, 'Collection', True)
    if session.source_name != source.name:
        S.deny()
    handlers = frappe.get_hooks('rehab_v13_device_batch_verifier') or []
    if len(handlers) != 1:
        frappe.throw('设备接入适配及签名验证尚未配置。')
    records = frappe.parse_json(records)
    if not isinstance(records, list) or not 1 <= len(records) <= 100 or len(S.json_text(records)) > 250000:
        frappe.throw('批次须包含 1 至 100 项，且不超过 250 KB。')
    # The installed verifier checks credentials, signatures and device identity
    # against the actual request and must return the exact attested records.
    verified = frappe.get_attr(handlers[0])(source.name, session.name, records)
    if verified != records:
        S.deny('设备批次未通过原厂适配签名验证。')
    if mode == 'offline':
        key = digest(['OfflineBatch', source.name, session.name, records])
        prior = frappe.db.sql(f'select name from `tab{S.RECORD}` where identity_key=%s for update', key)
        if prior:
            existing = S.read(PROTOCOL, prior[0][0], 'OfflineBatch')
            return dict(name=existing.name, status=existing.status, reused=True)
        batch = S.create('OfflineBatch', '原设备离线缓存待补传', source.company, source.department, 'Queued',
                         dict(collection=session.name, records=records, received_at=str(now_datetime()),
                              count=len(records), original_digest=digest(records)), E.RESOURCE, source.name, key=key)
        return dict(name=batch.name, status=batch.status, reused=False)
    if mode != 'live':
        frappe.throw('接收模式无效。')
    if session.status != 'Collecting':
        frappe.throw('原会话已结束，历史缓存须通过离线补传核对。')
    return dict(rows=apply_packets(source, session, records))


def apply_packets(source, session, records):
    results = []
    for index, raw in enumerate(records):
        mark = 'v13_packet_' + str(index)
        frappe.db.savepoint(mark)
        try:
            results.append(dict(index=index, **packet(session, raw)))
        except (frappe.ValidationError, ValueError):
            frappe.db.rollback(save_point=mark)
            original = S.create('Isolation', '无法接收的原始设备数据', source.company, source.department,
                                'Isolated', dict(collection=session.name, raw=raw, reason='原始编号或回传格式无效。'),
                                E.RESOURCE, source.name)
            results.append(dict(index=index, name=original.name, status='Isolated', reused=False))
    return results


def replay_offline(args):
    S.require(*E.ENGINEER)
    prior = S.read(PROTOCOL, args['name'], 'OfflineBatch')
    source = E.device(prior.source_name, PROTOCOL, True)
    batch = S.read(PROTOCOL, prior.name, 'OfflineBatch', True)
    S.version(batch, args.get('modified'))
    S.state(batch, 'Queued')
    body = S.value(batch)
    session = S.read(PROTOCOL, body['collection'], 'Collection', True)
    collection_access(session)
    if session.source_name != source.name or body['original_digest'] != digest(body['records']):
        frappe.throw('原补传设备、会话或封存内容不一致。')
    if args.get('confirmed') is not True:
        frappe.throw('请确认沿原封存会话逐项补传。')
    rows = apply_packets(source, session, body['records'])
    body.update(results=rows, replayed_at=str(now_datetime()))
    status = 'Partial' if any(row['status']=='Isolated' for row in rows) else 'Complete'
    S.update(batch, status, body, '原封存缓存逐条补传')
    return dict(S.public(batch, body=False), content=authorized(batch))


def link_report(args):
    S.require('Rehab Therapist')
    doc = S.read(PROTOCOL, args['name'], 'Packet', True)
    S.state(doc, 'Received')
    S.version(doc, args.get('modified'))
    body = S.value(doc)
    session = S.read(PROTOCOL, body['collection'], 'Collection')
    session_value = collection_access(session)
    run, task = execution(args['execution'])
    if (session.author != frappe.session.user or run.treatment_task != session_value['task'] or
            (run.patient, run.encounter_key, run.episode, task.equipment) !=
            (session_value['patient'], session_value['encounter'], session_value['episode'], doc.source_name)):
        S.deny('报告须与原患者、就诊、疗程、设备和执行一致。')
    if args.get('confirmed') is not True:
        frappe.throw('请核对原始设备结果与临床记录后确认关联。')
    body.update(execution=run.name, linked_at=str(now_datetime()), linked_by=frappe.session.user)
    return S.public(S.update(doc, 'Linked', body, '关联原临床执行'))


def isolate(args):
    doc = S.read(PROTOCOL, args['name'], 'Packet', True)
    S.state(doc, 'Received', 'Linked')
    S.version(doc, args.get('modified'))
    S.require(*E.ENGINEER, 'Rehab Therapist')
    body = S.value(doc)
    collection_access(S.read(PROTOCOL, body['collection'], 'Collection'))
    reason = S.text(args.get('reason'), '隔离及重新核验依据', 2000)
    return S.public(S.update(doc, 'Isolated', dict(body, reason=reason), '原报告隔离', reason))


def review_isolation(args):
    S.require(*E.ENGINEER, 'Rehab Therapist')
    doc = S.read(PROTOCOL, args['name'], lock=True)
    if doc.kind not in ('Packet','Isolation') or doc.status != 'Isolated':
        frappe.throw('须选择原异常隔离记录。')
    S.version(doc, args.get('modified'))
    body = S.value(doc)
    authorized(doc)
    note = S.text(args.get('reason'), '原身份差异与来源修正依据', 2000)
    changes = body.setdefault('checks', [])
    changes.append(dict(actor=frappe.session.user, at=str(now_datetime()), reason=note))
    S.update(doc,'Isolated',body,'记录来源核查，原数据仍隔离',note)
    return dict(S.public(doc,body=False),content=authorized(doc))


def authorized(doc):
    body = S.value(doc)
    if doc.kind == 'Collection':
        return collection_access(doc)
    if body.get('collection'):
        collection_access(S.read(PROTOCOL, body['collection'], 'Collection'))
    elif body.get('task'):
        task = S.native(TASK, body['task'], ('patient','company','department'))
        if task.company != doc.company or task.department != doc.department:
            S.deny()
    if body.get('execution'):
        execution(body['execution'])
    if doc.kind in ('Packet','Isolation') and isinstance(body.get('raw'), dict):
        body = dict(body, raw={k: body['raw'].get(k) for k in ('id','captured_at','protocol_version','firmware')})
    if body.get('reported') and not S._visible_link('Patient', body['reported'].get('patient')):
        body = dict(body, reported={'status':'设备侧身份超出当前授权范围'})
    if doc.kind == 'OfflineBatch':
        body = {key:value for key,value in body.items() if key != 'records'}
    return body


def control_request(args):
    S.require(*E.ENGINEER)
    device = E.device(args['device'], PROTOCOL, True)
    protocol = S.read(PROTOCOL, args['protocol'], 'Protocol', True)
    S.state(protocol, 'Published')
    if protocol.source_name != device.name:
        frappe.throw('控制申请须明确同一设备的有效协议。')
    reviewer = S.reviewer(args.get('reviewer'), PROTOCOL, device.company, device.department, 'Rehab Manager')
    body = dict(protocol=protocol.name, capability=S.text(args.get('capability'), '申请能力', 140),
                vendor_support=S.text(args.get('vendor_support'), '厂家明确支持依据', 2000),
                safety_basis=S.text(args.get('safety_basis'), '独立急停及本体保护验证依据', 2000),
                request_scope=S.text(args.get('request_scope'), '操作对象及使用范围', 2000))
    return S.public(S.create('Control', device.resource_name+' 控制能力验证', device.company, device.department,
                             'Pending Review', body, E.RESOURCE, device.name, reviewer))


def control_review(args):
    doc = S.read(PROTOCOL, args['name'], 'Control', True)
    S.state(doc, 'Pending Review')
    S.version(doc, args.get('modified'))
    S.reviewed_by(doc, 'Rehab Manager')
    result, note = E.decision(args)
    body = S.value(doc)
    if result == 'Return':
        return S.public(S.update(doc, 'Returned', dict(body, reason=note), '控制验证退回', note))
    protocol = S.read(PROTOCOL, body['protocol'], 'Protocol', True)
    S.state(protocol, 'Published')
    hooks = frappe.get_hooks('rehab_v13_control_verifier') or []
    if len(hooks) != 1:
        frappe.throw('独立设备控制验证适配未配置，不能启用控制。')
    evidence = frappe.get_attr(hooks[0])(doc.source_name, protocol.name, body)
    if not isinstance(evidence, dict) or evidence.get('verified') is not True or not evidence.get('receipt'):
        frappe.throw('厂家范围或设备保护验证未取得有效回执。')
    body.update(review_note=note, verification_receipt=S.text(evidence['receipt'], '验证回执', 140),
                verified_at=str(now_datetime()))
    return S.public(S.update(doc, 'Approved', body, '设备控制范围独立授权', note))

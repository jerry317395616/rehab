"""Session binding, original signal segments and real adapter receipts."""
from datetime import timedelta
import json

import frappe
from frappe.utils import get_datetime, now_datetime

from rehab import specialty_v14_provider as provider, specialty_v14_store as store
from rehab.assessment_rules import digest
from rehab.patient_portal_rules import canonical
from rehab.patient_v7_api import ident
from rehab.protocol_api import version
from rehab.specialty_v14_inputs import choose, code, confirm, note, number, obj, when
from rehab.specialty_v14_models import SEGMENT

SESSION_KINDS = {'ClinicalSession', 'ResearchSession', 'VRSession'}
CAPTURE_STATES = {'Capturing', 'Running'}
FINAL_STATES = {'Stopped', 'Interrupted'}


def capability(name, company, menu, lock=False):
    doc = store.raw(name, 'DeviceConfiguration', lock)
    if (doc.status, doc.company, doc.menu_code) != ('Published', company, menu):
        store.denied('设备协议必须是同机构、本专科已审核的有效版本。')
    config = store.value(doc)
    resource = frappe.get_doc('Rehab Resource', config['resource'], for_update=lock)
    if resource.company != company or not resource.enabled or resource.resource_type != 'Equipment':
        frappe.throw('设备资源已停用或与配置不一致。')
    return doc


def availability(config, lock=False):
    from rehab.equipment_availability import availability as check
    resource = frappe.get_doc('Rehab Resource', store.value(config)['resource'], for_update=lock)
    now = now_datetime()
    result = check(resource, now, now+timedelta(minutes=1), lock=lock)
    if not result['available']:
        frappe.throw('设备当前不可用。'+ '；'.join(result.get('reasons', ())))


def get_session(data, purpose=None, lock=True):
    doc = store.read(data.get('name'), lock=lock)
    if doc.kind not in SESSION_KINDS:
        store.denied()
    if doc.kind == 'ResearchSession':
        from rehab.specialty_v14_research import session
        return session(data, purpose, lock)[0]
    if lock:
        task, _, _ = store.clinical_source(doc.source_doctype, doc.source_name, doc.episode or '')
        if doc.owner_actor != frappe.session.user or (
            task.get('assigned_to') and task.assigned_to != frappe.session.user
        ):
            store.denied('仅本次会话的实际负责人可办理。')
    return doc


def session_binding(doc, value):
    return dict(session=doc.name, device=value['device'], device_digest=value.get('device_digest'),
                protocol=value.get('protocol'), mode=value.get('mode'),
                subject=doc.subject_key or None, source=doc.source_name or None)


def adapter_request(doc, operation, request, extra=None):
    value = store.value(doc)
    binding = {**session_binding(doc, value), **(extra or {})}
    # One unfinished request per session and operation. Query the original key
    # after a timeout or missing reply so an unknown start cannot be duplicated.
    ids = store.candidates({'kind': 'ProviderMessage', 'parent_key': doc.name,
                            'title': operation, 'status': ['in', ['Accepted', 'Unknown']]})
    if ids:
        frappe.throw('请先查询该会话的原设备请求回执。')
    key = digest([doc.name, operation, request])
    receipt = provider.result(operation, key, binding)
    store.create('ProviderMessage', doc.menu_code, operation,
                 dict(binding=binding, receipt=receipt, request_key=key), parent_key=doc.name,
                 company=doc.company, status=receipt['status'], binding=['provider', key])
    return apply_reply(doc, value, operation, receipt, binding)


def apply_reply(doc, value, operation, receipt, binding):
    status = doc.status
    value['last_request'] = dict(operation=operation, status=receipt['status'],
                                 provider_ref=receipt.get('provider_ref'), request_key=receipt['request_key'])
    if receipt['status'] == 'Succeeded':
        if operation in ('capture_start', 'vr_start'):
            value['started_at'] = receipt['occurred_at']
            status = 'Running' if operation == 'vr_start' else 'Capturing'
        elif operation in ('capture_stop', 'vr_stop'):
            value['capture_ended_at'] = receipt['occurred_at']
            if operation == 'vr_stop' and receipt.get('device_stopped') is not True:
                frappe.throw('回执未证实设备停止。')
            if operation == 'vr_stop':
                value['device_stopped_at'] = receipt['occurred_at']
            status = 'Interrupted' if value.get('interruption') else 'Stopped'
        elif operation == 'vr_adjust':
            if receipt.get('effective_round') != binding['effective_round']:
                frappe.throw('难度回执的生效轮次与原请求不一致。')
            value['last_adjustment_receipt'] = receipt
            value['difficulty'] = binding['difficulty']
    return store.persist(doc, value, 'Device'+operation, status)


def query_adapter(data, request):
    doc = get_session(data)
    version(doc, data.get('modified'))
    key = store.value(doc).get('last_request', {}).get('request_key')
    message = store.by_binding('provider', key, lock=True) if key else None
    if not message or message.parent_key != doc.name or message.status not in {'Accepted', 'Unknown'}:
        return doc
    value = store.value(message)
    receipt = provider.result(message.title, value['request_key'], value['binding'], query=True)
    value['receipt'] = receipt
    store.persist(message, value, 'ProviderQueried', receipt['status'])
    return apply_reply(doc, store.value(doc), message.title, receipt, value['binding'])


def begin(data, request):
    doc = get_session(data, 'capture')
    if doc.kind == 'VRSession' or doc.status != 'Prepared':
        frappe.throw('当前会话不能开始只读采集。')
    version(doc, data.get('modified'))
    confirm(data)
    config = capability(store.value(doc)['device'], doc.company, doc.menu_code, lock=True)
    if config.content_digest != store.value(doc)['device_digest']:
        frappe.throw('设备配置已变化，请重新绑定。')
    availability(config, lock=True)
    if doc.kind == 'ClinicalSession':
        from rehab.specialty_v14_clinical import source
        task, order, _, _ = source(dict(task=doc.source_name, episode=doc.episode, doctype=doc.source_doctype),
                                   doc.menu_code, write=True, gate=True)
        if order and order.order_digest != store.value(doc)['order_digest']:
            frappe.throw('原处方版本已变化。')
    return adapter_request(doc, 'capture_start', request)


def stop(data, request):
    # Stopping remains available after consent expiry or withdrawal.
    doc = get_session(data)
    if doc.kind == 'VRSession' or doc.status != 'Capturing':
        frappe.throw('当前没有正在采集的会话。')
    version(doc, data.get('modified'))
    return adapter_request(doc, 'capture_stop', request)


def append_segment(doc, item):
    config = capability(store.value(doc)['device'], doc.company, doc.menu_code)
    settings = store.value(config)
    obj(item, {'key', 'sequence', 'captured_at', 'unit', 'channels', 'sample_rate'},
        {'key', 'sequence', 'captured_at', 'unit', 'channels', 'sample_rate'})
    key = code(item['key'], '原始片段号')
    sequence = number(item['sequence'], '片段序号', 1, 10000000, integer=True)
    captured = when(item['captured_at'], '原始采集时间', milliseconds=True)
    if get_datetime(captured) > now_datetime():
        frappe.throw('设备采集时间不能晚于当前时间。')
    unit = choose(item['unit'], settings['units'], '采集单位')
    rate = number(item['sample_rate'], '采样率', 1, settings['max_sample_rate'], integer=True)
    channels = obj(item['channels'])
    if not 1 <= len(channels) <= 16:
        frappe.throw('通道数量无效。')
    lengths = set()
    for label, points in channels.items():
        code(label, '采集通道')
        if not isinstance(points, list) or not 1 <= len(points) <= 10000:
            frappe.throw('采样点数量无效。')
        lengths.add(len(points))
        for point in points:
            number(point, '采样值', -1e100, 1e100)
    if len(lengths) != 1:
        frappe.throw('同片段各通道的采样点数必须一致。')
    data = dict(channels=channels, sample_rate=rate, captured_at=captured, unit=unit,
                sequence=sequence, key=key)
    checksum = digest(data)
    previous = frappe.db.get_value(SEGMENT, {'record': doc.name, 'external_key': key},
                                   ['payload_digest', 'name'], as_dict=True)
    if previous:
        if previous.payload_digest != checksum:
            frappe.throw('同一原始片段号不能覆盖已有数据。')
        return previous.name
    row = store.append(SEGMENT, record=doc.name, external_key=key, sequence=sequence,
                       capture_time=captured, unit=unit, payload_digest=checksum, payload_json=canonical(data))
    return row.name


def original_segments(name, include_samples=False, limit=1000, after=0, allow_more=False):
    selected = ['name', 'sequence', 'external_key', 'capture_time', 'creation', 'unit', 'payload_digest']
    rows = frappe.get_all(SEGMENT, filters={'record': name, 'sequence': ['>', after]},
                          fields=selected+(['payload_json'] if include_samples else []),
                          order_by='sequence asc', limit_page_length=limit+1)
    if len(rows) > limit and not allow_more:
        frappe.throw('原始片段超过本次读取范围，请限定片段位置。')
    rows = rows[:limit]
    for row in rows:
        if include_samples:
            values = json.loads(row.pop('payload_json'))
            if digest(values) != row.payload_digest:
                frappe.throw('原始片段摘要不一致。')
            row['samples'] = values
    return store.patient.serial(rows)


def import_segments(data, request):
    doc = get_session(data, 'capture')
    version(doc, data.get('modified'))
    if doc.status not in {'Prepared', 'Capturing', 'Stopped', 'Interrupted'} or doc.kind == 'VRSession':
        frappe.throw('当前会话不能接收采集文件。')
    confirm(data)
    batch = obj(data.get('report'), {'binding', 'segments', 'ended_at'}, {'binding', 'segments'})
    cfg = capability(store.value(doc)['device'], doc.company, doc.menu_code)
    expected = dict(session=doc.name, resource=store.value(cfg)['resource'], subject=doc.subject_key or '',
                    task=doc.source_name or '', patient=doc.patient or '', encounter=doc.encounter_key or '')
    if batch['binding'] != expected:
        # Foreign identifiers and payload are never exposed in the current
        # patient or project screen. The digest permits device-side tracing.
        return store.create('ReportConflict', doc.menu_code, '设备报告归属冲突',
                            dict(original_digest=digest(batch), reason='原始归属与本次会话不一致'),
                            company=doc.company, project_key=doc.project_key, subject_key=doc.subject_key,
                            parent_key=doc.name, patient=doc.patient, encounter_key=doc.encounter_key,
                            department=doc.department, episode=doc.episode, source_doctype=doc.source_doctype,
                            source_name=doc.source_name, status='Quarantined')
    segments = batch['segments']
    if not isinstance(segments, list) or not 1 <= len(segments) <= 20:
        frappe.throw('每次须提交 1 至 20 个原始片段。')
    for part in segments:
        append_segment(doc, part)
    content = store.value(doc)
    content['last_import_digest'] = digest(batch)
    content['last_import_at'] = str(now_datetime())
    status = doc.status
    if batch.get('ended_at'):
        if doc.status != 'Prepared' or content.get('last_request', {}).get('status') in {'Accepted', 'Unknown'}:
            frappe.throw('有在线采集请求的会话须查询原设备结束回执。')
        ended = when(batch['ended_at'], '原文件采集结束时间', milliseconds=True)
        original = original_segments(doc.name, limit=500)
        if not original or not max(get_datetime(part['capture_time']) for part in original) <= get_datetime(ended) <= now_datetime():
            frappe.throw('原文件结束时间与实际片段不一致。')
        content.update(capture_ended_at=ended, completion_source='OriginalFile')
        status = 'Stopped'
    return store.persist(doc, content, 'OriginalSegmentsImported', status)


def sync_data(data, request):
    doc = get_session(data, 'capture')
    if doc.kind == 'VRSession' or doc.status != 'Capturing':
        frappe.throw('当前没有正在进行的只读采集。')
    value = store.value(doc)
    config = capability(value['device'], doc.company, doc.menu_code)
    if config.content_digest != value['device_digest']:
        frappe.throw('设备版本已变化，请核对原采集会话。')
    previous = frappe.db.get_value(SEGMENT, {'record': doc.name}, 'sequence', order_by='sequence desc') or 0
    binding = session_binding(doc, value)
    result = provider.pull(binding, previous)
    for part in result['segments']:
        append_segment(doc, part)
    for event in result['events']:
        obj(event, {'id', 'type', 'occurred_at'}, {'id', 'type', 'occurred_at'})
        identity = code(event['id'], '设备事件编号')
        payload = dict(origin='Device', event=code(event['type'], '设备事件类型'),
                       time=when(event['occurred_at'], '设备原始时刻', milliseconds=True))
        prior = store.by_binding('device-event', doc.name, identity, lock=True)
        if prior:
            if store.value(prior) != payload:
                frappe.throw('不能覆盖已保存的原始设备事件。')
            continue
        store.create('DeviceEvent', doc.menu_code, '原始设备事件', payload, status='Recorded',
                     parent_key=doc.name, binding=['device-event', doc.name, identity],
                     **{key: doc.get(key) for key in ('project_key', 'subject_key', 'patient', 'company',
                                                     'department', 'encounter_key', 'episode', 'source_doctype', 'source_name')})
    value['link'] = result['link']
    if result['segments']:
        value['last_data_at'] = max(part['captured_at'] for part in result['segments'])
    return store.persist(doc, value, 'DeviceReadOnlyDataReceived')


ACTIONS = {'capture_start': begin, 'capture_stop': stop, 'device_receipt': query_adapter,
           'signal_import': import_segments, 'signal_sync': sync_data}

"""Original-input reports, comparable-method filtering and controlled research export."""
import io
import json
import math
from zipfile import ZipFile, ZIP_DEFLATED

import frappe
from frappe.utils import now_datetime

from rehab import specialty_v14_device as device, specialty_v14_research as research, specialty_v14_store as store
from rehab.protocol_api import version
from rehab.specialty_v14_inputs import choose, confirm, note
from rehab.specialty_v14_models import EVENT, SEGMENT

ALGORITHMS = {
    'SignalStats-1': 'RawUnitStatistics-1',
    'Spectrum-1': 'Hann256-1',
}


def usable_segments(row, excluded):
    parts = device.original_segments(row.name, include_samples=True, limit=500)
    if not isinstance(excluded, list) or not all(isinstance(key, str) for key in excluded):
        frappe.throw('片段复核范围无效。')
    keys = {part['external_key'] for part in parts}
    if not set(excluded).issubset(keys):
        frappe.throw('排除项不属于本次原始记录。')
    usable = [part for part in parts if part['external_key'] not in excluded]
    if not usable:
        frappe.throw('缺少经确认的有效原始片段。')
    return parts, usable


def signal_statistics(parts):
    combined = {}
    for part in parts:
        for channel, samples in part['samples']['channels'].items():
            key = (channel, part['unit'], part['samples']['sample_rate'])
            value = combined.setdefault(key, dict(count=0, total=0., squares=0., peak=None))
            value['count'] += len(samples)
            value['total'] += math.fsum(samples)
            value['squares'] += math.fsum(sample*sample for sample in samples)
            peak = max(samples)
            value['peak'] = max(peak, value['peak']) if value['peak'] is not None else peak
    return [dict(channel=key[0], unit=key[1], sample_rate=key[2], count=value['count'],
                 mean=value['total']/value['count'], rms=math.sqrt(value['squares']/value['count']),
                 peak=value['peak']) for key, value in combined.items()]


def signal_spectrum(parts):
    """One-sided periodogram for complete windows, preserving each unit and rate."""
    size = 256
    window = [0.5 - 0.5*math.cos(2*math.pi*i/(size-1)) for i in range(size)]
    window_energy = math.fsum(item*item for item in window)
    spectrum = []
    for part in parts:
        rate = part['samples']['sample_rate']
        for channel, samples in part['samples']['channels'].items():
            if len(samples) < size:
                spectrum.append(dict(channel=channel, segment=part['external_key'], state='Insufficient',
                                     observed_samples=len(samples), minimum_samples=size))
                continue
            values = samples[:size]
            average = math.fsum(values)/size
            tapered = [(value-average)*weight for value, weight in zip(values, window, strict=True)]
            points = []
            for k in range(size//2+1):
                phase = 2*math.pi*k/size
                re = math.fsum(value*math.cos(phase*i) for i, value in enumerate(tapered))
                im = math.fsum(value*math.sin(phase*i) for i, value in enumerate(tapered))
                power = (re*re+im*im)/(rate*window_energy)
                points.append(dict(frequency_hz=k*rate/size, power=power if k in (0, size//2) else 2*power))
            spectrum.append(dict(channel=channel, segment=part['external_key'], unit=part['unit']+'²/Hz',
                                 sample_rate=rate, state='Computed', points=points))
    if not any(item['state'] == 'Computed' for item in spectrum):
        frappe.throw('有效片段长度不足，无法按本算法生成频谱。')
    return spectrum


def clinical_report(data, request):
    row = device.get_session(data)
    if row.kind not in {'ClinicalSession', 'VRSession'} or row.status != 'Stopped':
        frappe.throw('须先核对本次实际结束回执。')
    version(row, data.get('modified'))
    confirm(data)
    values = store.value(row)
    content = dict(report_type=values.get('domain', 'VR'), method=values.get('method'),
                   protocol=values.get('protocol'), device_digest=values.get('device_digest'),
                   session=row.name, reviewed_at=str(now_datetime()),
                   conclusion=note(data.get('conclusion'), '专业结论'),
                   reaction=note(data.get('reaction'), '患者实际反应'))
    if row.kind == 'VRSession':
        rounds = store.rows(dict(kind='VRRound', parent_key=row.name), detail=True)
        if not rounds or not values.get('device_stopped_at'):
            frappe.throw('尚缺实际训练轮次或设备停止证据。')
        content.update(scene_digest=values['scene_digest'], position=values['position'],
                       rounds=[item['content'] for item in rounds], mcid='未配置适用的临床重要变化阈值')
    else:
        annotations = store.rows({'kind': 'ClinicalSegmentQuality', 'parent_key': row.name}, detail=True)
        latest = {}
        for annotation in annotations:
            latest.setdefault(annotation['content']['segment'], annotation)
        excluded = [key for key, item in latest.items() if item['content']['disposition'] == 'Excluded']
        parts, usable = usable_segments(row, excluded)
        content.update(inputs=[dict(key=part['external_key'], digest=part['payload_digest']) for part in parts],
                       excluded=excluded, statistics=signal_statistics(usable),
                       exclusions=[latest[key]['content'] for key in excluded])
    previous = store.rows(dict(kind='ClinicalReport', parent_key=row.name))
    return store.create('ClinicalReport', row.menu_code, '专科结果报告', content,
                        status='Draft', parent_key=row.name, previous_key=previous[0]['name'] if previous else None,
                        **{key: row.get(key) for key in ('company', 'department', 'patient', 'encounter_key',
                                                       'episode', 'source_doctype', 'source_name')})


def tcm_summary(data, request):
    from rehab.course_api import _read, get_comparison
    from rehab.specialty_v14_clinical import source
    task, order, scope, _ = source(data, '01')
    store.require_role('Rehab Physician')
    confirm(data)
    course = _read(store.patient.ident(data.get('course'), '原中医疗程'))
    if (course.patient, course.company, course.rehab_order) != (task.patient, task.company, order.name):
        store.denied('治疗小结须关联同一患者及原中医疗程。')
    points = get_comparison(course.name)['points']
    if not points:
        frappe.throw('原疗程尚无已归档的节点依据。')
    content = dict(report_type='TCMSummary', course=course.name, nodes=points,
                   conclusion=note(data.get('conclusion'), '医师小结'),
                   recommendations=note(data.get('recommendations'), '后续意见', required=False))
    return store.create('ClinicalReport', '01', '中医治疗小结', content, **scope)


def review_report(data, request):
    store.require_role('Rehab Physician')
    doc = store.read(data.get('name'), 'ClinicalReport', True)
    confirm(data)
    if doc.owner_actor == frappe.session.user:
        store.denied('请由独立授权医师完成专业复核。')
    values = store.value(doc)
    values['professional_review'] = dict(actor=frappe.session.user, at=str(now_datetime()),
                                         note=note(data.get('review'), '专业复核意见'))
    return store.change(doc, data.get('modified'), values, 'ClinicalReportReviewed',
                        statuses={'Draft'}, status='Ready')


def clinical_quality(data, request):
    row = device.get_session(data)
    if row.kind != 'ClinicalSession':
        store.denied()
    confirm(data)
    name = store.patient.ident(data.get('segment'), '原始片段')
    parts = device.original_segments(row.name, limit=500)
    if name not in {part['external_key'] for part in parts}:
        store.denied('原始片段与本次会话不一致。')
    value = dict(segment=name, disposition=choose(data.get('disposition'), {'Included', 'Excluded'}, '片段质量结论'),
                 reason=note(data.get('reason'), '专业判断与排除依据'))
    return store.create('ClinicalSegmentQuality', row.menu_code, '原始片段质量标注', value,
                        status='Recorded', parent_key=row.name,
                        **{key: row.get(key) for key in ('company', 'department', 'patient', 'encounter_key',
                                                       'episode', 'source_doctype', 'source_name')})


def signature_prepare(data, request):
    from rehab.document_v10_api import command
    from rehab.document_v10_sources import read_source
    doc = store.read(data.get('name'), 'ClinicalReport', True)
    version(doc, data.get('modified'))
    confirm(data)
    source = read_source(doc.doctype, doc.name, episode=doc.episode or '', ready=True)
    result = command('document_freeze', request, dict(
        source=dict(doctype=doc.doctype, name=doc.name), episode=doc.episode or '',
        expected_digest=source['digest']))
    return store.create('SignatureLink', doc.menu_code, '报告签署关联', dict(document=result['result']['name']),
                        status='Recorded', parent_key=doc.name,
                        **{key: doc.get(key) for key in ('company', 'department', 'patient', 'encounter_key',
                                                       'episode', 'source_doctype', 'source_name')})


def execution_signature_prepare(data, request):
    from rehab.document_v10_api import command
    from rehab.document_v10_sources import read_source
    from rehab.specialty_v14_clinical import source
    menu = choose(data.get('menu'), {'01', '02', '03', '05'}, '专科菜单')
    task, _, scope, _ = source(data, menu)
    confirm(data)
    document = read_source(task.doctype, task.name, episode=scope['episode'], ready=True)
    result = command('document_freeze', request, dict(
        source=dict(doctype=task.doctype, name=task.name), episode=scope['episode'],
        expected_digest=document['digest']))
    return store.create('SignatureLink', menu, '原治疗执行签署关联',
                        dict(document=result['result']['name']), status='Recorded', **scope)


def compatible(current, prior):
    keys = ('report_type', 'method', 'protocol', 'device_digest', 'scene_digest', 'position', 'bundle_version')
    reasons = [key for key in keys if current.get(key) != prior.get(key)]
    units = lambda item: {(value['channel'], value['unit'], value['sample_rate']) for value in item.get('statistics', [])}
    if units(current) != units(prior):
        reasons.append('unit')
    if current.get('partial') or prior.get('partial'):
        reasons.append('partial')
    return not reasons, reasons


def analyze(data, request):
    row, project, person = research.session(data, 'analysis')
    if row.status not in {'Stopped', 'Interrupted'}:
        frappe.throw('须先停止采集并完成质量复核。')
    confirm(data)
    quality = store.read(data.get('quality'), 'QualityReview')
    if quality.parent_key != row.name:
        store.denied()
    algorithm = choose(data.get('algorithm'), ALGORITHMS, '算法版本')
    params = choose(data.get('configuration'), {ALGORITHMS[algorithm]}, '配置版本')
    report, valid = usable_segments(row, store.value(quality)['excluded'])
    prior = store.read(data['previous'], 'Analysis') if data.get('previous') else None
    if prior and prior.parent_key != row.name:
        store.denied()
    if algorithm == 'Spectrum-1' and len(valid) > 20:
        frappe.throw('请将本次频谱分析限定到不超过20个有效原始片段。')
    output = signal_spectrum(valid) if algorithm == 'Spectrum-1' else signal_statistics(valid)
    value = dict(algorithm=algorithm, configuration=params, purpose=note(data.get('purpose'), '分析用途'),
                 input_digest=store.digest([part['payload_digest'] for part in report]),
                 quality=quality.name, quality_digest=quality.content_digest, output=output,
                 excluded=store.value(quality)['excluded'], missing=store.value(quality)['missing'])
    return store.create('Analysis', '06', '科研分析报告', value, status='Recorded',
                        previous_key=prior.name if prior else None, **research.scope(project, person, row))


def download(name):
    doc = store.read(name, 'ExportRequest', True)
    project = store.project_access(doc.project_key, 'operate', True)
    if doc.status != 'Approved' or doc.owner_actor != frappe.session.user:
        store.denied('仅已完成独立审核和技术核验的原申请人可领取。')
    data = store.value(doc)
    consent = research.active_consent(project, doc.subject_key, 'export')
    if consent.name != data['consent_key'] or not store.live_until(data['expires_at']):
        frappe.throw('导出授权已失效。')
    row = store.read(doc.parent_key, 'ResearchSession', True)
    if row.content_digest != data['session_digest']:
        frappe.throw('会话已发生变化，请重新申请该范围。')
    person = research.subject(project, doc.subject_key)
    output = dict(project=store.value(project)['code'], subject=store.value(person)['code'],
                  session=row.name, purpose=data['purpose'], fields=data['fields'])
    pack = io.BytesIO()
    with ZipFile(pack, mode='w', compression=ZIP_DEFLATED) as archive:
        archive.writestr('manifest.json', json.dumps(output, ensure_ascii=False))
        if 'signal' in data['fields']:
            parts = device.original_segments(row.name, include_samples=True, limit=500)
            if [part['payload_digest'] for part in parts] != data['segment_digests']:
                frappe.throw('原始数据范围已变化，请重新审批。')
            archive.writestr('signal.json', json.dumps([part['samples'] for part in parts], ensure_ascii=False))
        for label, kind in [('events', 'Annotation'), ('quality', 'QualityReview'), ('analysis', 'Analysis')]:
            if label not in data['fields']:
                continue
            values = []
            for key in data['manifest']:
                item = store.read(key)
                if item.parent_key != row.name:
                    store.denied()
                if item.kind == kind or (label == 'events' and item.kind == 'DeviceEvent'):
                    values.append(store.value(item))
            archive.writestr(label+'.json', json.dumps(values, ensure_ascii=False))
    store.append(EVENT, record=doc.name, action='ResearchExportDownloaded', before_digest=doc.content_digest,
                 after_digest=doc.content_digest, snapshot_json=store.canonical(output))
    frappe.local.response.update(type='download', filename=f'research-{doc.name}.zip',
                                 filecontent=pack.getvalue(), content_type='application/zip')


ACTIONS = {'clinical_report': clinical_report, 'tcm_summary': tcm_summary, 'clinical_report_review': review_report,
           'clinical_quality': clinical_quality, 'signature_prepare': signature_prepare,
           'execution_signature_prepare': execution_signature_prepare, 'research_analyze': analyze}

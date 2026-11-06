"""Synthetic acceptance on the V14 QA clone, with no clinical start or vendor calls."""
import json
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import frappe
import rehab
from frappe.utils import now_datetime

from rehab import document_v10_store as documents, specialty_v14_api as api, specialty_v14_store as store
from rehab.document_v10_sources import read_source, source_options

OPS = Path('/home/zyd/frappe/operations/rehab-v14-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(OPS / 'candidate')
FIXTURE = OPS.parent / 'rehab-discharge-20261102' / 'v9-treatment-fixture.json'
TREATMENT = 'Rehab Treatment Task'

def login(user):
    frappe.set_user(user)
    frappe.local.session.data.csrf_token = 'isolated-qa-v14-specialty-capture'

def execute(action, **values):
    return api.command(action, str(uuid4()), values)['result']

def run():
    f = json.loads(FIXTURE.read_text())
    assert frappe.db.get_value('Patient', f['patient'], 'patient_name').startswith('【演示】')
    doctor = f['users']['doctor']['user']
    therapist = f['users']['therapist']['user']
    login('Administrator')
    candidates = frappe.get_all(TREATMENT, filters={'patient': f['patient'], 'assigned_to': therapist},
                                fields=['name'], limit_page_length=100)
    login(therapist)
    for item in candidates:
        try:
            task, order, scope = store.clinical_source(TREATMENT, item.name, f['episode'])
            break
        except (frappe.PermissionError, frappe.ValidationError):
            frappe.clear_messages()
    else:
        raise AssertionError('No scoped synthetic source task')
    login('Administrator')
    resource = frappe.get_doc(dict(doctype='Rehab Resource', resource_name='【演示】V14离线设备 '+uuid4().hex[:8],
        resource_type='Equipment', company=scope['company'], department=scope['department'],
        enabled=1)).insert(ignore_permissions=True)
    for menu, domain, unit in [('02', 'PT', 'N'), ('03', 'TonguePressure', 'kPa')]:
        login('Administrator')
        method = 'QA-' + domain
        config = store.create('ClinicalConfiguration', menu, '【演示】隔离采集配置', dict(
            therapy_type=task.therapy_type, domain=domain, methods=[method], version='QA-1',
            instructions='隔离验收'), company=scope['company'], status='Published')
        device = store.create('DeviceConfiguration', menu, '【演示】隔离设备协议', dict(
            resource=resource.name, version='QA-1', modes=['ReadOnly'], units=[unit], max_sample_rate=512,
            max_clock_offset_ms=10, approval='隔离验收'), company=scope['company'], status='Published')
        login(therapist)
        native = api.task_detail(menu, task.name, episode=scope['episode'])
        assert native['scope']['patient'] == f['patient'] and native['configuration']['name'] == config.name
        # Seed only the input boundary. Start and clinical authorization are separate tests.
        session = store.create('ClinicalSession', menu, '【演示】隔离采集会话', dict(
            device=device.name, device_digest=device.content_digest, protocol='QA-1',
            mode='ReadOnly', domain=domain, method=method), status='Prepared', **scope)
        at = lambda minutes: (now_datetime()-timedelta(minutes=minutes)).isoformat(sep=' ', timespec='milliseconds')
        base = dict(session=session.name, resource=resource.name, subject='', task=task.name,
                    patient=scope['patient'], encounter=scope['encounter_key'])
        batch = dict(binding=base, segments=[
            dict(key='QA-DROP', sequence=1, captured_at=at(3), unit=unit, sample_rate=128, channels={'CH1':[90, 91]}),
            dict(key='QA-KEEP', sequence=2, captured_at=at(2), unit=unit, sample_rate=128, channels={'CH1':[2, 4, 6]})],
            ended_at=at(1))
        imported = execute('signal_import', name=session.name, modified=str(session.modified), report=batch, confirmed=True)
        assert imported['status'] == 'Stopped'
        execute('clinical_quality', name=session.name, segment='QA-DROP', disposition='Excluded', reason='隔离排除',
                confirmed=True)
        report = execute('clinical_report', name=session.name, modified=imported['modified'], conclusion='隔离专业报告',
                         reaction='隔离验收', confirmed=True)
        body = api.detail(report['name'])['record']['content']
        assert body['statistics'][0]['mean'] == 4 and body['excluded'] == ['QA-DROP']
        assert {value['key'] for value in body['inputs']} == {'QA-KEEP','QA-DROP'}
        try:
            execute('clinical_report_review', name=report['name'], modified=report['modified'],
                    confirmed=True, review='自审必须拒绝')
        except frappe.PermissionError:
            frappe.clear_messages()
        else:
            raise AssertionError('Self review allowed')
        login(doctor)
        report = execute('clinical_report_review', name=report['name'], modified=report['modified'],
                         confirmed=True, review='隔离独立复核')
        source = read_source(store.RECORD, report['name'], episode=scope['episode'], ready=True)
        assert source['patient'] == f['patient'] and source['ready'] and len(source['required_signers']) == 2
        assert any(item['doctype'] == store.RECORD and item['name'] == report['name'] for item in
                   source_options(f['patient'], scope['encounter_key'], scope['episode']))
        payload = dict(name=report['name'], modified=report['modified'], confirmed=True)
        request = str(uuid4())
        frozen = api.command('signature_prepare', request, payload)
        assert api.command('signature_prepare', request, payload) == frozen
        indexed = documents.read(frozen['result']['document'])
        assert indexed.source_name == report['name'] and documents.value(indexed)['source_digest'] == source['digest']
        print('PASS', domain, 'scoped file, quality exclusion, independent review and actual V10 freeze', flush=True)

frappe.init('test_rehab_v14_20261106')
frappe.connect()
try:
    assert frappe.conf.db_name == 'test_rehab_v14_20261106'
    assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
    run()
finally:
    frappe.db.rollback()
    frappe.destroy()


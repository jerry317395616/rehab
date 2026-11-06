"""Exercise actual Frappe records in the isolated V14 site only."""
from datetime import timedelta
from pathlib import Path
import base64
import json
import io
import math
import secrets
import sys
from uuid import uuid4
from zipfile import ZipFile

import frappe
import rehab
from frappe.utils import now_datetime

OPS = Path('/home/zyd/frappe/operations/rehab-v14-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(OPS / 'candidate')


def login(user):
    frappe.set_user(user)
    frappe.local.session.data.csrf_token = 'specialty-v14-qa'


def cmd(action, **values):
    from rehab.specialty_v14_api import command
    request = str(uuid4())
    result = command(action, request, values)
    assert result['found'] and result['request_id'] == request
    return result['result']


def denied(fn):
    try:
        fn()
    except (frappe.PermissionError, frappe.ValidationError):
        frappe.clear_messages()
    else:
        raise AssertionError('Expected the operation to be denied')


def run():
    from rehab import specialty_v14_api as api, specialty_v14_store as store
    from rehab.specialty_v14_models import RECORD
    login('Administrator')
    for menu in store.CLINICAL_MENUS + ('06',):
        assert api.options(menu)['provider'] == 'Not Configured'
        assert 'rows' in api.queue(menu)
    print('PASS six source-authorized queues and unconfigured adapter', flush=True)
    candidates = frappe.get_all('Company', pluck='name')
    assert candidates
    company = candidates[0]
    prefix = secrets.token_hex(4)
    people = {}
    for key, role in [('operator', 'Rehab Researcher'), ('reviewer', 'Rehab Research Reviewer'),
                      ('technician', 'Rehab Research Technician'), ('custodian', 'Rehab Research Custodian'),
                      ('outsider', 'Rehab Researcher')]:
        name = f'qa_v14_{prefix}_{key}@example.invalid'
        doc = frappe.get_doc(doctype='User', email=name, first_name='【演示】V14 '+key,
                             enabled=1, user_type='System User', send_welcome_email=0,
                             roles=[dict(role=role), dict(role='Accounts User')])
        doc.insert(ignore_permissions=True)
        people[key] = doc.name
    frappe.clear_cache()
    proof = base64.b64encode(b'%PDF-1.4\n% isolated V14 research verification evidence\n%%EOF\n').decode()
    members = {user: [key] for key, user in people.items() if key != 'outsider'}
    login(people['operator'])
    assert api.bootstrap()['capabilities']['specialty_modules'] == ['06']
    project_data = dict(company=company, values=dict(title='【演示】隔离科研验收', code='QA-'+prefix,
                        purpose='隔离软件验收', protocol='QA-PROTOCOL-1', approval_ref='QA-APPROVAL',
                        starts_on=now_datetime().date().isoformat(),
                        ends_on=(now_datetime()+timedelta(days=3)).date().isoformat(),
                        retention='Restricted', members=members), proof=proof)
    request = str(uuid4())
    created = api.command('project_save', request, project_data)
    project = created['name']
    assert api.command('project_save', request, project_data)['name'] == project
    denied(lambda: api.command('project_save', request, dict(project_data, proof='different')))
    assert api.receipt(request)['name'] == project
    denied(lambda: cmd('project_transition', name=project, modified=created['result']['modified'],
                       confirmed=True, decision='publish', reason='self'))
    item = cmd('project_transition', name=project, modified=created['result']['modified'], confirmed=True, decision='submit')
    login(people['reviewer'])
    assert not api.receipt(request)['found']
    assert cmd('project_transition', name=project, modified=item['modified'], confirmed=True,
               decision='publish', reason='隔离独立核验')['status'] == 'Published'
    login(people['outsider'])
    denied(lambda: api.detail(project))
    assert not api.queue('06', {'search': prefix})['rows']
    print('PASS project roles, independent approval, idempotent commands and scoped receipts', flush=True)

    login(people['operator'])
    assert [row['name'] for row in api.queue('06', {'search': 'QA-'+prefix, 'stage': 'active'})['rows']] == [project]
    assert not api.queue('06', {'search': 'QA-'+prefix, 'stage': 'archived'})['rows']
    person = cmd('subject_enroll', project=project, code='SUB-QA-1', confirmed=True)
    assert person['patient'] in (None, '')
    denied(lambda: api.queue('01'))
    denied(lambda: cmd('consent_save', project=project, subject=person['name'], code='QA-C1', proof=proof,
                       expires_at=str(now_datetime()+timedelta(days=2)), proof_type='Signed', uses=['capture']))
    login(people['custodian'])
    consent = cmd('consent_save', project=project, subject=person['name'], code='QA-C1', proof=proof,
                  expires_at=str(now_datetime()+timedelta(days=2)), proof_type='Signed',
                  uses=['capture', 'analysis', 'export'])
    login(people['reviewer'])
    assert api.consent_proof(consent['name'])['pdf'] == proof
    consent = cmd('consent_activate', name=consent['name'], modified=consent['modified'], confirmed=True)
    login(people['operator'])
    denied(lambda: api.consent_proof(consent['name']))
    assert api.detail(person['name'])['record']['patient'] in (None, '')
    try:
        frappe.get_doc(RECORD, project).check_permission('read')
    except frappe.PermissionError:
        frappe.clear_messages()
    else:
        raise AssertionError('Generic private record read succeeded')
    login('Administrator')
    resource_name = frappe.db.get_value('Rehab Resource', {'company': company, 'resource_type': 'Equipment', 'enabled': 1}, 'name')
    if not resource_name:
        department = frappe.db.get_value('Medical Department', {}, 'name')
        resource_name = frappe.get_doc(doctype='Rehab Resource', resource_name='【演示】V14 只读采集',
            company=company, department=department, resource_type='Equipment', enabled=1).insert(ignore_permissions=True).name
    # This is an isolated offline import. No provider or device is configured.
    equipment = store.create('DeviceConfiguration', '06', '【演示】离线验证协议', dict(
        version='QA-PROTOCOL', resource=resource_name, modes=['ReadOnly'], units=['uV'], control_modes=[],
        max_sample_rate=512, max_clock_offset_ms=20, approval='隔离验收',
    ), status='Published', company=company)
    login(people['operator'])
    now = now_datetime()
    at = lambda value: value.isoformat(sep=' ', timespec='milliseconds')
    session = cmd('research_prepare', project=project, subject=person['name'], device=equipment.name,
                  clock_offset_ms=1, synchronized_at=at(now-timedelta(minutes=3)),
                  quality_evidence='隔离验收时钟与信号', confirmed=True)
    unchanged = cmd('capture_start', name=session['name'], modified=session['modified'], confirmed=True)
    assert unchanged['status'] == 'Prepared'
    full = api.detail(session['name'])['record']
    assert full['content']['last_request']['status'] == 'Not Configured'
    binding = dict(session=session['name'], resource=resource_name, subject=person['name'], task='', patient='', encounter='')
    sample = dict(key='QA-SEG-1', sequence=1, captured_at=at(now-timedelta(minutes=2)), unit='uV',
                  channels={'CH1': [1, 2, 3]}, sample_rate=128)
    bad = cmd('signal_import', name=session['name'], modified=unchanged['modified'], confirmed=True,
              report=dict(binding=dict(binding, patient='WRONG'), segments=[sample]))
    assert bad['status'] == 'Quarantined'
    assert not api.detail(session['name'])['segments']
    session = cmd('signal_import', name=session['name'], modified=unchanged['modified'], confirmed=True,
                  report=dict(binding=binding, segments=[sample], ended_at=at(now-timedelta(minutes=1))))
    assert session['status'] == 'Stopped'
    assert api.wave(session['name'], 1)['samples']['channels']['CH1'] == [1, 2, 3]
    quality = cmd('research_quality', name=session['name'], confirmed=True, reason='原片段无排除项', excluded=[])
    analysis = cmd('research_analyze', name=session['name'], quality=quality['name'],
                   algorithm='SignalStats-1', configuration='RawUnitStatistics-1', confirmed=True, purpose='QA')
    assert api.detail(analysis['name'])['record']['content']['output'][0]['mean'] == 2
    from rehab.specialty_v14_reports import signal_spectrum
    wave = [math.sin(2*math.pi*16*i/128) for i in range(256)]
    spectrum = signal_spectrum([dict(external_key='QA-SPECTRUM', unit='uV',
        samples=dict(channels={'CH1': wave}, sample_rate=128))])
    assert max(spectrum[0]['points'], key=lambda value: value['power'])['frequency_hz'] == 16
    apply = cmd('export_request', name=session['name'], fields=['signal', 'analysis'], recipient='隔离验收',
                purpose='QA', expires_at=at(now+timedelta(days=1)), confirmed=True)
    denied(lambda: api.download(apply['name']))
    login(people['reviewer'])
    apply = cmd('research_review', name=apply['name'], modified=apply['modified'], stage='approve',
                reason='独立专业审查', confirmed=True)
    denied(lambda: cmd('research_review', name=apply['name'], modified=apply['modified'], stage='verify',
                       reason='角色不匹配', confirmed=True))
    login(people['technician'])
    apply = cmd('research_review', name=apply['name'], modified=apply['modified'], stage='verify',
                reason='独立技术核验', confirmed=True)
    login(people['operator'])
    api.download(apply['name'])
    with ZipFile(io.BytesIO(frappe.local.response['filecontent'])) as pack:
        assert set(pack.namelist()) == {'manifest.json', 'signal.json', 'analysis.json'}
        manifest = json.loads(pack.read('manifest.json'))
        assert manifest['subject'] == 'SUB-QA-1' and 'patient' not in manifest
    print('PASS unconfigured start, original signal, ownership conflict, versioned analysis and approved ZIP', flush=True)
    expired = (now_datetime()-timedelta(minutes=1)).isoformat(sep=' ', timespec='milliseconds')
    result = cmd('consent_withdraw', name=consent['name'], modified=consent['modified'],
                 occurred_at=expired, confirmed=True, reason='【演示】登记撤回')
    assert result['status'] == 'Withdrawn'
    from rehab.specialty_v14_research import active_consent
    denied(lambda: active_consent(store.project_access(project), person['name'], 'capture'))
    denied(lambda: api.download(apply['name']))
    denied(lambda: api.wave(session['name'], 1))
    denied(lambda: api.detail(analysis['name']))
    denied(lambda: api.detail(quality['name']))
    assert not api.detail(session['name'])['segments']
    assert api.detail(apply['name'])['record']['status'] == 'Approved'
    print('PASS coded subjects, protected consent evidence and effective withdrawal', flush=True)


if __name__ == '__main__':
    frappe.init('test_rehab_v14_20261106')
    frappe.connect()
    try:
        assert frappe.conf.db_name == 'test_rehab_v14_20261106'
        assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
        if sys.argv[1:] == ['--prepare-browser']:
            login('Administrator')
            fixture = json.loads((OPS.parent / 'rehab-discharge-20261102' / 'v9-treatment-fixture.json').read_text())
            doctor = frappe.get_doc('User', fixture['users']['doctor']['user'])
            assert doctor.enabled and doctor.name != 'Administrator'
            doctor.add_roles('Rehab Researcher')
            frappe.db.commit()
            frappe.clear_cache()
            print('V14_QA_BROWSER_ACTOR_READY')
        else:
            assert not sys.argv[1:]
            run()
            print('V14_RESEARCH_QA_PASSED')
    finally:
        frappe.db.rollback()
        frappe.destroy()

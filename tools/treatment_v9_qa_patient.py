"""Real HTTP patient -> caregiver -> isolated kiosk acceptance; synthetic QA only.

Credentials stay in a 0600 fixture. No production site, identity, execution or
signature is modified. Original patient portal bindings are restored at the end.
"""
import html
import json
import os
import re
import secrets
import subprocess
import traceback
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import frappe
import rehab
import requests
from frappe.utils import nowdate, now_datetime, add_days

O = Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
assert Path(rehab.__file__).resolve().is_relative_to(O / 'v6-candidate')
frappe.init('test_rehab_outday_20261101')
frappe.connect()
checks, failures = [], []
stage = 'isolated fixture setup'
access = None
old_user = None
changed_binding = False
fixture = {}


def yes(label, value=True):
    assert value, label
    checks.append(label)
    print('PASS', label, flush=True)


def safe_error(response):
    """Diagnose real HTTP failures without identifiers, secrets or traceback bodies."""
    try:
        body = response.json()
    except ValueError:
        return 'status=' + str(response.status_code) + ' non-JSON authentication response'
    values = []
    if isinstance(body.get('message'), str): values.append(body['message'])
    try:
        for item in json.loads(body.get('_server_messages') or '[]'):
            item = json.loads(item) if isinstance(item, str) else item
            values.append(str(item.get('message', '')))
    except (ValueError, TypeError, AttributeError): pass
    text = re.sub(r'<[^>]+>', '', ' '.join(values))
    text = re.sub(r'[^\s<>"\']+@[^\s<>"\']+', '[account]', text)
    text = re.sub(r'[A-Za-z0-9_-]{20,}', '[identifier]', text)
    text = re.sub(r'https?://\S+', '[url]', text)
    return 'status=' + str(response.status_code) + ' type=' + str(body.get('exc_type')) + ' message=' + text[:500]


class HTTP:
    def __init__(self, credential, route):
        self.session = requests.Session()
        self.base = 'http://127.0.0.1:18095'
        response = self.session.post(self.base + '/api/method/login', data={
            'usr': credential['user'], 'pwd': credential['password']}, timeout=25)
        assert response.status_code == 200, 'QA HTTP login rejected: ' + safe_error(response)
        page = self.session.get(self.base + route, timeout=25)
        assert page.status_code == 200, 'QA authorized shell rejected: ' + safe_error(page)
        match = re.search(r'<meta\s+name="(?:frappe-)?csrf-token"\s+content="([^"]+)"', page.text)
        assert match, 'Authorized shell must deliver session CSRF token'
        self.session.headers['X-Frappe-CSRF-Token'] = html.unescape(match[1])

    def request(self, method, values=None, denied=False):
        frappe.db.rollback()  # See the committed HTTP transaction; never hold a source row lock.
        # Match the real frontend's JSON request: clinical consent is boolean,
        # never the truthy form string "1".
        response = self.session.post(self.base + '/api/method/' + method, json=values or {}, timeout=30)
        body = response.json()
        if denied:
            assert response.status_code in (403, 417), 'Expected guard/workflow denial: ' + method + ' status=' + str(response.status_code)
            assert body.get('exc_type') in ('PermissionError', 'ValidationError', 'TimestampMismatchError'), 'Unexpected denial type: ' + str(body.get('exc_type'))
            return True
        assert response.status_code == 200, 'HTTP failure: ' + method + ' ' + safe_error(response)
        return body.get('message')

    def resource_denied(self, doctype, name):
        response = self.session.get(self.base + '/api/resource/' + requests.utils.quote(doctype, safe='') + '/' + requests.utils.quote(name, safe=''), timeout=25)
        assert response.status_code == 403, 'Generic resource route did not deny'
        return True


try:
    assert frappe.conf.db_name == 'test_rehab_outday_20261101' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import patient_portal_api as P, kiosk_api as K, treatment_v9_patient as D, scheduling_api as T
    from rehab.patient_portal_rules import ROLE as PATIENT_ROLE
    from rehab.kiosk_rules import ROLE as TERMINAL_ROLE
    from rehab.assessment_rules import digest
    from frappe.utils.password import update_password

    f = json.loads((O / 'v9-treatment-fixture.json').read_text())
    suffix = uuid4().hex[:8]
    fixture = dict(prefix='QA-V9-DELEGATION-' + suffix, users={}, patient=f['patient'], company=f['company'])
    frappe.set_user('Administrator')
    frappe.local.session.data.csrf_token = 'isolated-v9-patient-qa'
    assert frappe.db.get_value('Patient', f['patient'], 'patient_name').startswith('【演示】')
    assert now_datetime().hour < 22, 'Run current-day fixture before 22:00 site time'

    def user(key, label, role):
        name = 'qa_v9_arrival_' + key + '_' + suffix + '@example.invalid'
        password = secrets.token_urlsafe(30)
        frappe.get_doc(dict(doctype='User', email=name, first_name=label, enabled=1, user_type='Website User',
                            send_welcome_email=0, roles=[dict(role=role)])).insert(ignore_permissions=True)
        update_password(name, password, logout_all_sessions=True)
        fixture['users'][key] = dict(user=name, password=password)
        return name

    patient_user = user('patient', '【演示】V9本人', PATIENT_ROLE)
    caregiver = user('caregiver', '【演示】V9受托照护者', PATIENT_ROLE)
    other = user('other', '【演示】V9无授权照护者', PATIENT_ROLE)
    terminal = user('terminal', '【演示】V9代办核验终端', TERMINAL_ROLE)
    terminal_other = user('terminal_other', '【演示】V9其他核验终端', TERMINAL_ROLE)
    # Existing QA consent, if present, cannot silently change to another identity.
    old_user = frappe.db.get_value('Patient', f['patient'], 'user_id')
    fixture['previous_patient_user'] = old_user
    prior = frappe.get_all('Rehab Patient Access', filters={'patient': f['patient'], 'status': ['in', ['Active', 'Pending Consent']]}, pluck='name')
    assert not prior, 'Original QA patient has active portal consent; use a fresh QA clinical fixture instead of replacing it'
    person = frappe.get_doc('Patient', f['patient'])
    person.user_id = patient_user
    person.save(ignore_permissions=True)
    changed_binding = True
    doctor = f['users']['doctor']['user']
    grant = P.create_access(f['patient'], f['company'], patient_user, doctor, add_days(nowdate(), 1),
                            '【演示】隔离验收的唯一患者身份绑定，非真实患者授权', uuid4().hex, True)['access']
    access = grant['name']
    fixture['access'] = access
    stations = []
    for who, title in ((terminal, '【演示】V9指定终端 '+suffix), (terminal_other, '【演示】V9其他终端 '+suffix)):
        station = K.register_station(dict(title=title, company=f['company'], kiosk_user=who,
                                          location=title + '位置', expires_on=add_days(nowdate(), 1)), uuid4().hex, True)['station']
        stations.append(station['name'])
        if who == terminal:fixture['station_label'] = station['title'] + ' · ' + station['location']
    fixture['station'], fixture['other_station'] = stations
    frappe.set_user(doctor)
    order = T._order(f['v9_order'])
    base_task = frappe.get_doc(T.TASK, f['v9_browser_task'])
    now = now_datetime().replace(microsecond=0)
    tasks = []
    for offset in (0, 30):
        start = now + timedelta(minutes=2 + offset)
        end = start + timedelta(minutes=25)
        task = frappe.get_doc(dict(doctype=T.TASK, rehab_order=order.name, patient=order.patient, patient_name=order.patient_name,
            company=order.company, department=order.clinical_department, therapy_type=order.therapy_type, assigned_to=base_task.assigned_to,
            scheduled_by=doctor, starts_at=start, ends_at=end, room=base_task.room, status='Scheduled',
            clinical_notes_snapshot=order.clinical_notes, notes='【演示】代办行政到达验收基线，不代表资源验证或实际治疗',
            risk_acknowledged_by=doctor, risk_acknowledged_at=now, request_key=digest([suffix, offset]), request_payload_digest=digest([suffix, 'task', offset])))
        tasks.append(T._save(task, 'schedule')['name'])
    fixture['task'], fixture['other_task'] = tasks
    frappe.db.commit()
    frappe.set_user('Administrator')
    frappe.clear_cache()
    os.umask(0o077)
    (O / 'v9-patient-arrival-fixture.json').write_text(json.dumps(fixture, ensure_ascii=False))
    (O / 'v9-patient-arrival-fixture.json').chmod(0o600)

    stage = 'real portal and terminal HTTP sessions'
    patient = HTTP(fixture['users']['patient'], '/rehab/my-visit')
    care = HTTP(fixture['users']['caregiver'], '/rehab/my-visit')
    outsider = HTTP(fixture['users']['other'], '/rehab/my-visit')
    kiosk = HTTP(fixture['users']['terminal'], '/rehab/checkin-terminal')
    wrong_kiosk = HTTP(fixture['users']['terminal_other'], '/rehab/checkin-terminal')
    patient.request('rehab.patient_portal_api.accept_consent', dict(name=access, consent_digest=grant['consent_digest'], confirmed=True))
    yes('real patient explicitly accepts original hospital authorization')
    yes('dedicated terminal HTTP shell and status available', kiosk.request('rehab.treatment_v9_checkin.kiosk_status')['location'])
    for role, client in (('patient',patient), ('caregiver',care), ('kiosk',kiosk)):
        yes('HTTP generic document API blocked for ' + role,
            client.request('frappe.client.get', dict(doctype='Patient', name=f['patient']), denied=True))
        yes('HTTP generic resource route blocked for ' + role, client.resource_denied('Patient', f['patient']))
        yes('HTTP staff clinical command blocked for ' + role, client.request('rehab.treatment_v9_api.queue', dict(menu='03', filters={}), denied=True))

    stage = 'explicit bounded patient delegation through HTTP'
    expires = str(frappe.db.get_value(T.TASK, tasks[0], 'ends_at'))
    values = dict(name=access, treatment_task=tasks[0], station=stations[0], caregiver=caregiver, expires_at=expires)
    preview = patient.request('rehab.treatment_v9_patient.preview_delegation', values)
    yes('patient sees actual caregiver name and exact task before authorization', preview['caregiver_name'] == '【演示】V9受托照护者' and preview['task']['name'] == tasks[0])
    request_id = uuid4().hex
    data = dict(values, preview_digest=preview['preview_digest'], request_id=request_id, confirmed=True)
    delegation = patient.request('rehab.treatment_v9_patient.create_delegation', data)
    fixture['delegation'] = delegation['name']
    yes('same patient create request returns original delegation', patient.request('rehab.treatment_v9_patient.create_delegation', data)['name'] == delegation['name'])
    yes('changed task cannot replay original consent', patient.request('rehab.treatment_v9_patient.create_delegation', dict(data, treatment_task=tasks[1]), denied=True))
    yes('caregiver cannot acquire patient ownership semantics', care.request('rehab.arrival_pass_api.get_options', dict(name=access), denied=True))
    yes('different caregiver cannot issue delegated code', outsider.request('rehab.treatment_v9_patient.create_pass', dict(name=delegation['name'], request_id=uuid4().hex, confirmed=True), denied=True))
    portal = care.request('rehab.treatment_v9_patient.get_portal')
    yes('caregiver list discloses only explicit delegation identity', [r['name'] for r in portal['delegations']] == [delegation['name']])
    exact = care.request('rehab.treatment_v9_patient.get_options', dict(name=delegation['name'], delegated=True))
    yes('delegated options are exactly one task and one station', [r['name'] for r in exact['tasks']] == [tasks[0]] and [r['name'] for r in exact['stations']] == [stations[0]])

    stage = 'caregiver QR to actual terminal receipt'
    code_request = dict(name=delegation['name'], request_id=uuid4().hex, confirmed=True)
    issued = care.request('rehab.treatment_v9_patient.create_pass', code_request)
    yes('HTTP response returns short-lived QR without raw medical data', issued['qr_image'].startswith('data:image/png;base64,') and 0 < issued['valid_for_seconds'] <= 120 and 'value' not in issued)
    yes('repeated code creation reuses original pass', care.request('rehab.treatment_v9_patient.create_pass', code_request)['name'] == issued['name'])
    doc = frappe.get_doc('Rehab Arrival Delegation', issued['name'])
    value = D._pass_value(doc)  # Inspect only the isolated issued record to scan its identical HMAC payload.
    yes('token retains actual caregiver creator', doc.created_by == caregiver and doc.patient_user == patient_user)
    yes('wrong terminal cannot use same QR', wrong_kiosk.request('rehab.treatment_v9_checkin.kiosk_preview', dict(value=value), denied=True))
    changed = value[:-1] + ('A' if value[-1] != 'A' else 'B')
    yes('tampered HMAC cannot resolve a pass', kiosk.request('rehab.treatment_v9_checkin.kiosk_preview', dict(value=changed), denied=True))
    yes('caregiver cannot call terminal processor route', care.request('rehab.treatment_v9_checkin.kiosk_preview', dict(value=value), denied=True))
    scanned = kiosk.request('rehab.treatment_v9_checkin.kiosk_preview', dict(value=value))
    yes('terminal displays explicit actual caregiver identity', scanned['identity'] == 'Caregiver' and scanned['caregiver_name'] == '【演示】V9受托照护者' and scanned['ready'])
    payload = dict(value=value, preview_digest=scanned['preview_digest'], request_id=uuid4().hex, confirmed=True)
    yes('changed preview cannot authorize a different scope', kiosk.request('rehab.treatment_v9_checkin.kiosk_confirm', dict(payload, preview_digest='changed'), denied=True))
    arrived = kiosk.request('rehab.treatment_v9_checkin.kiosk_confirm', payload)
    number = arrived['arrival']['queue_number']
    yes('actual terminal creates administrative arrival and queue number', bool(number) and arrived['arrival']['status'] == 'Waiting' and arrived['reused'] is False)
    yes('same request returns original queue number', kiosk.request('rehab.treatment_v9_checkin.kiosk_confirm', payload)['arrival']['queue_number'] == number)
    yes('new request on same delegated pass deduplicates arrival', kiosk.request('rehab.treatment_v9_checkin.kiosk_confirm', dict(payload, request_id=uuid4().hex))['arrival']['queue_number'] == number)
    help_request = dict(request_id=str(uuid4()))
    help_receipt = kiosk.request('rehab.treatment_v9_checkin.kiosk_help', help_request)
    yes('actual dedicated terminal can request administrative help', bool(help_receipt['service_number']) and help_receipt['arrival_changed'] is False)
    yes('terminal help replay preserves original service number', kiosk.request('rehab.treatment_v9_checkin.kiosk_help', help_request)['service_number'] == help_receipt['service_number'])
    yes('terminal help preserves original arrival and queue number', kiosk.request('rehab.treatment_v9_checkin.kiosk_preview', dict(value=value))['arrival']['queue_number'] == number)
    yes('no treatment or clinical signature is fabricated', frappe.db.get_value(T.TASK, tasks[0], 'status') == 'Scheduled' and not frappe.db.exists('Rehab Treatment Execution', {'treatment_task': tasks[0]}))
    events = frappe.get_all('Rehab Arrival Delegation Event', filters={'reference': issued['name']}, fields=['actor', 'action'])
    yes('append-only private history names actual caregiver and terminal', any(r.actor == caregiver and r.action == 'Pass Issued' for r in events) and any(r.actor == terminal and r.action == 'Pass Redeemed' for r in events))
    yes('used pass is no longer active on mobile', care.request('rehab.treatment_v9_patient.pass_state', dict(name=issued['name']))['active'] is False)
    own_task = None
    for page in range(1, 102):
        own_page = patient.request('rehab.treatment_v9_patient.get_options', dict(name=access, page=page, terminal_page=1))
        own_task = next((r for r in own_page['tasks'] if r['name'] == tasks[0]), None)
        if own_task or not own_page.get('has_more'):break
    yes('own patient sees same delegated administrative queue through live scoped pagination',
        own_task and own_task['arrival']['queue_number'] == number and own_task['arrival']['status'] == 'Waiting')

    stage = 'revocation and current source invalidation'
    # A fresh second task provides independently revocable administrative scope.
    values2 = dict(values, treatment_task=tasks[1], expires_at=str(frappe.db.get_value(T.TASK, tasks[1], 'ends_at')))
    preview2 = patient.request('rehab.treatment_v9_patient.preview_delegation', values2)
    delegation2 = patient.request('rehab.treatment_v9_patient.create_delegation', dict(values2, preview_digest=preview2['preview_digest'], request_id=uuid4().hex, confirmed=True))
    issued2 = care.request('rehab.treatment_v9_patient.create_pass', dict(name=delegation2['name'], request_id=uuid4().hex, confirmed=True))
    value2 = D._pass_value(frappe.get_doc('Rehab Arrival Delegation', issued2['name']))
    if os.environ.get('REHAB_V9_PATIENT_BROWSER') == '1':
        stage = 'live independent patient caregiver terminal display UI'
        script = O / 'treatment_v9_patient_browser.cjs'
        browser_input = dict(fixture, value=value2, patient_name=frappe.db.get_value('Patient', f['patient'], 'patient_name'),
                             doctor=f['users']['doctor'], queue_number=number,
                             task_starts=str(frappe.db.get_value(T.TASK, tasks[1], 'starts_at')),
                             task_ends=str(frappe.db.get_value(T.TASK, tasks[1], 'ends_at')))
        frappe.db.rollback()
        result = subprocess.run(['node', str(script)], input=json.dumps(browser_input, ensure_ascii=False), text=True, timeout=240)
        assert result.returncode == 0, 'Independent arrival surface browser acceptance failed'
        yes('real standalone arrival surfaces pass browser acceptance')
        # The UI generated a fresh pass; reissue explicitly for subsequent revoke tests.
        issued2 = care.request('rehab.treatment_v9_patient.create_pass', dict(name=delegation2['name'], request_id=uuid4().hex, confirmed=True))
        value2 = D._pass_value(frappe.get_doc('Rehab Arrival Delegation', issued2['name']))
        stage = 'revocation and current source invalidation'
    yes('caregiver cannot revoke on behalf of patient', care.request('rehab.treatment_v9_patient.revoke_delegation', dict(name=delegation2['name'], expected_modified=delegation2['modified'], reason='wrong actor'), denied=True))
    patient.request('rehab.treatment_v9_patient.revoke_delegation', dict(name=delegation2['name'], expected_modified=delegation2['modified'], reason='【演示】本人撤回未使用的代办授权'))
    yes('patient withdrawal immediately invalidates existing terminal QR', kiosk.request('rehab.treatment_v9_checkin.kiosk_preview', dict(value=value2), denied=True))
    yes('withdrawal immediately hides caregiver pass', care.request('rehab.treatment_v9_patient.pass_state', dict(name=issued2['name']), denied=True))
    # Reauthorizing is explicit and creates a fresh immutable record.
    preview3 = patient.request('rehab.treatment_v9_patient.preview_delegation', values2)
    delegation3 = patient.request('rehab.treatment_v9_patient.create_delegation', dict(values2, preview_digest=preview3['preview_digest'], request_id=uuid4().hex, confirmed=True))
    issued3 = care.request('rehab.treatment_v9_patient.create_pass', dict(name=delegation3['name'], request_id=uuid4().hex, confirmed=True))
    value3 = D._pass_value(frappe.get_doc('Rehab Arrival Delegation', issued3['name']))
    frappe.db.set_value('User', caregiver, 'enabled', 0)
    frappe.db.commit();frappe.clear_cache(user=caregiver)
    try:
        yes('disabled caregiver immediately invalidates terminal QR', kiosk.request('rehab.treatment_v9_checkin.kiosk_preview', dict(value=value3), denied=True))
    finally:
        frappe.db.set_value('User', caregiver, 'enabled', 1)
        frappe.db.commit();frappe.clear_cache(user=caregiver)
    yes('restored enabled account requires still-live exact scope', kiosk.request('rehab.treatment_v9_checkin.kiosk_preview', dict(value=value3))['ready'])
    # This is an isolated source-version change, not a claimed successful reschedule.
    frappe.db.set_value(T.TASK, tasks[1], 'notes', '【演示】预约来源版本改变，旧同意不得复用')
    frappe.db.commit()
    yes('changed task source invalidates previously minted QR', kiosk.request('rehab.treatment_v9_checkin.kiosk_preview', dict(value=value3), denied=True))
    yes('changed task cannot silently widen current delegation', care.request('rehab.treatment_v9_patient.get_options', dict(name=delegation3['name'], delegated=True), denied=True))
    for role, client in (('patient',patient), ('caregiver',care), ('kiosk',kiosk)):
        yes('generic private delegation HTTP read denied for '+role, client.resource_denied('Rehab Arrival Delegation', delegation['name']))
    staff = HTTP(f['users']['doctor'], '/rehab/04/01')
    yes('clinical staff generic private delegation read denied', staff.request('frappe.client.get', dict(doctype='Rehab Arrival Delegation', name=delegation['name']), denied=True))
    event_name = frappe.db.get_value('Rehab Arrival Delegation Event', {'reference': issued['name']}, 'name')
    yes('clinical staff generic private event read denied', staff.request('frappe.client.get', dict(doctype='Rehab Arrival Delegation Event', name=event_name), denied=True))
except Exception:
    failures.append(stage)
    traceback.print_exc()
finally:
    try:
        frappe.db.rollback()
        frappe.set_user('Administrator')
        if access and frappe.db.exists('Rehab Patient Access', access):
            current = frappe.get_doc('Rehab Patient Access', access)
            if current.status != 'Revoked':
                P.revoke_by_hospital(access, str(current.modified), '【演示】隔离HTTP核验完成，收回临时本人服务授权')
        if changed_binding:
            person = frappe.get_doc('Patient', fixture['patient'])
            person.user_id = old_user
            person.save(ignore_permissions=True)
        frappe.db.commit()
    except Exception:
        failures.append('restore isolated original patient binding')
        frappe.db.rollback()
        traceback.print_exc()
    os.umask(0o077)
    (O / 'v9-patient-arrival-results.json').write_text(json.dumps(dict(checks=checks, failures=failures), ensure_ascii=False))
    (O / 'v9-patient-arrival-results.json').chmod(0o600)
    print('RESULT', len(checks), 'passed', len(failures), 'failed', flush=True)
    frappe.destroy()
if failures:
    raise SystemExit(1)

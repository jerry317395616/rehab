"""Exercise six native scale tasks and patient-only VR preparation in V14 QA."""
from datetime import timedelta
import json
import os
from pathlib import Path
import sys
from urllib.parse import urlparse
from uuid import uuid4

import frappe
import rehab
from frappe.utils import now_datetime

OPS = Path('/home/zyd/frappe/operations/rehab-v14-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(OPS / 'candidate')


def login(user):
    frappe.set_user(user)
    frappe.local.session.data.csrf_token = 'v14-clinical-qa'


def run():
    from rehab import assessment_api, specialty_v14_api as api, specialty_v14_store as store, specialty_v14_vr as vr
    from rehab.specialty_v14_configuration import CGA_DOMAINS, DIMENSION_ROLES
    data = json.loads((OPS.parent / 'rehab-discharge-20261102' / 'v9-treatment-fixture.json').read_text())
    user = data['users']['doctor']['user']
    login(user)
    visit = store.clinical.context(data['patient'], data['encounter'], data['episode'], active=True)
    allowed = assessment_api.get_assignment_options(data['patient'])
    selectors = {}
    assigned = {}
    for key, role in DIMENSION_ROLES.items():
        staff = next(person['name'] for person in allowed['assignees'] if person['role'] == role and
                     store.patient.quietly(lambda person=person: store.referral_api.visit(
                         data['patient'], data['encounter'], person['name'], visit.company)))
        assigned[key] = staff
        selectors[key] = next(option['name'] for option in allowed['templates'] if option['name'] not in selectors.values()
            and not frappe.db.exists('Rehab Assessment Task', {'patient': data['patient'], 'assigned_to': staff,
                'assessment_template': option['name'], 'status': ['in', ['Assigned', 'In Progress']]}))
    assert set(selectors) == set(CGA_DOMAINS)
    bundle = store.create('CGABundle', '04', '【演示】V14六维度验收', dict(version='QA-CGA',
        dimensions=selectors, partial_allowed=False, interval_days=7, conditions='隔离视觉与功能验收',
        approval='隔离验收配置'), status='Published', company=visit.company)
    payload = dict(patient=data['patient'], encounter=data['encounter'], episode=data['episode'], bundle=bundle.name,
                   due=(now_datetime()+timedelta(days=2)).date().isoformat(), assignees=assigned, confirmed=True)
    request = str(uuid4())
    result = api.command('cga_assign', request, payload)
    assert api.command('cga_assign', request, payload)['name'] == result['name']
    cga = api.detail(result['name'])
    assert len(cga['dimensions']) == 6 and all(item['state'] == 'Pending' and 'score' not in item for item in cga['dimensions'])
    pending_rows = api.queue('04', {'patient': data['patient'], 'stage': 'PendingAssessment'})['rows']
    assert next(item for item in pending_rows if item['name'] == result['name'])['progress'] == '0 / 6'
    login(assigned['cognition'])
    changed = api.command('cga_dimension', str(uuid4()), dict(name=result['name'], modified=cga['record']['modified'],
        dimension='cognition', state='Unable', note='【演示】无法评估原因验收'))
    login(user)
    detail = api.detail(result['name'])
    assert changed['found'] and next(item for item in detail['dimensions'] if item['dimension'] == 'cognition')['state'] == 'Unable'
    try:
        api.command('cga_report', str(uuid4()), dict(name=result['name'], modified=detail['record']['modified'],
                    confirmed=True, conclusion='隔离验收', recommendations='隔离验收'))
    except frappe.ValidationError:
        frappe.clear_messages()
    else:
        raise AssertionError('Incomplete CGA produced a signable report')
    due = (now_datetime()+timedelta(days=7)).isoformat(sep=' ', timespec='seconds')
    plan = api.command('cga_reassess', str(uuid4()), dict(name=result['name'], modified=detail['record']['modified'],
        confirmed=True, due=due, scope='Cognition', note='隔离复评计划'))
    pending = api.detail(plan['name'])['record']['content']['tasks']
    assert list(pending) == ['cognition'] and frappe.db.get_value('Rehab Assessment Task', pending['cognition'], 'status') == 'Assigned'
    scheduled_rows = api.queue('04', {'patient': data['patient'], 'stage': 'Scheduled'})['rows']
    assert next(item for item in scheduled_rows if item['name'] == plan['name'])['progress'] == '0 / 1'
    print('PASS CGA six original tasks, exact-replay protection, unable vs zero, report gate and separate reassessment', flush=True)

    if '--prepare-visual' not in sys.argv:
        from frappe.permissions import add_permission
        login('Administrator')
        role = 'QA V14 Nutrition Source Reader'
        frappe.get_doc(dict(doctype='Role', role_name=role, desk_access=1)).insert(ignore_permissions=True)
        for doctype in ('Patient', 'Company', 'Medical Department', visit.doctype):
            add_permission(doctype, role, 0, 'read')
        nutrition = frappe.get_doc(dict(doctype='User', email=f'qa-v14-nutrition-{uuid4().hex[:8]}@example.invalid',
            first_name='【演示】V14营养协作', user_type='System User', enabled=1, send_welcome_email=0,
            roles=[dict(role='Rehab Nutritionist'), dict(role=role)])).insert(ignore_permissions=True)
        login(nutrition.name)
        assert api.bootstrap()['capabilities']['specialty_modules'] == ['04']
        assert not api.queue('04')['rows']
        login(user)
        collaboration = api.command('cga_intervention', str(uuid4()), dict(name=result['name'],
            modified=api.detail(result['name'])['record']['modified'], confirmed=True, dimension='nutrition',
            role='Rehab Nutritionist', assignee=nutrition.name, due=due, instruction='隔离营养协作验收'))['result']
        login(nutrition.name)
        limited = api.detail(result['name'])
        assert limited['record']['collaboration_only'] and 'dimensions' not in limited
        assert {item['kind'] for item in limited['children']} == {'CGAIntervention'}
        assert [item['name'] for item in api.queue('04')['rows']] == [result['name']]
        for decision, status in [('receive', 'Received'), ('complete', 'Completed')]:
            collaboration = api.command('cga_feedback', str(uuid4()), dict(name=collaboration['name'],
                modified=collaboration['modified'], confirmed=True, decision=decision, feedback='隔离核验'))['result']
            assert collaboration['status'] == status
        print('PASS nutrition-only assignment, minimized view and scoped feedback', flush=True)

    login('Administrator')
    original = next(task for task in frappe.get_all('Rehab Treatment Task', filters={'patient': data['patient']},
        fields=['name','assigned_to'], limit_page_length=200) if task.assigned_to and store.referral_api.enabled(task.assigned_to))
    login(original.assigned_to)
    task, order, scope = store.clinical_source('Rehab Treatment Task', original.name)
    scene = store.create('VRScene', '05', '【演示】本次准备指引', dict(
        steps=['请等待现场治疗师'], prompt='【演示】请按提示选择已审核物品',
        preview_items=[dict(label='水杯', icon='Cup'), dict(label='毛巾', icon='Towel'), dict(label='钥匙', icon='Key')],
    ), company=scope['company'], status='Published')
    assert not frappe.db.get_value(store.RECORD, scene.name, 'patient')
    session = store.create('VRSession', '05', '【演示】终端权限验收', dict(scene=scene.name), status='Prepared', **scope)
    ticket = vr.issue_terminal(session.name, str(session.modified))
    key = urlparse(ticket['url']).fragment
    login('Guest')
    first = vr.terminal(key)
    assert first['status'] == 'Prepared' and set(first) == {'status','scene','steps','understood_at','prompt','preview_items'}
    assert vr.terminal(key, 'understand')['status'] == 'Understood'
    assert store.raw(session.name).status == 'Prepared'
    assert vr.terminal(key, 'exit') == {'status':'Exited'}
    assert vr.terminal(key) == {'status':'Closed'}
    print('PASS VR understanding and exit stay separate from equipment start', flush=True)
    if sys.argv[1:] == ['--prepare-visual']:
        login(original.assigned_to)
        visual = store.create('VRSession', '05', '【演示】终端截图验收', dict(scene=scene.name), status='Prepared', **scope)
        ticket = vr.issue_terminal(visual.name, str(visual.modified))
        frappe.db.commit()
        os.umask(0o077)
        (OPS / 'visual-fixtures.json').write_text(json.dumps(dict(cga=result['name'], terminal=ticket['url'])), encoding='utf-8')
        print('V14_QA_VISUAL_FIXTURES_READY')


if __name__ == '__main__':
    frappe.init('test_rehab_v14_20261106')
    frappe.connect()
    try:
        assert frappe.conf.db_name == 'test_rehab_v14_20261106'
        assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
        run()
        print('V14_CLINICAL_QA_PASSED')
    finally:
        frappe.db.rollback()
        frappe.destroy()

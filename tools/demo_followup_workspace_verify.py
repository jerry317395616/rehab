"""Read-only acceptance of persisted, explicitly fictional follow-up data."""
import argparse
from collections import Counter
import json
from pathlib import Path

import frappe


def run():
    from rehab import followup_workspace_api as API
    from demo_followup_workspace_seed import COMPANY, DATASET

    state = json.loads(Path(frappe.get_site_path(
        'private/files/rehab-demo-followup-workspace', DATASET + '-state.json'
    )).read_text())
    assert state['site'] == frappe.local.site and state['dataset'] == DATASET
    totals = {}
    for actor, user in (('administrator', 'Administrator'), ('manager', state['users']['manager'])):
        frappe.set_user(user)
        totals[actor] = {}
        for view in ('plans', 'admissions', 'templates', 'tasks', 'records', 'commands'):
            page = API.queue(view, {'company': COMPANY}, 1)
            rows = page.get('rows', page.get('plans', page.get('admissions', [])))
            assert page['total'] >= 50 and len(rows) == 30, (actor, view)
            assert all(row.get('company') == COMPANY for row in rows), (actor, view, 'scope')
            totals[actor][view] = page['total']
    frappe.set_user('Administrator')
    groups = {}
    objects = state['objects']
    for prefix, dt in (
        ('template-', 'Rehab Followup Template'), ('draft-template-', 'Rehab Followup Template'),
        ('draft-plan-', 'Rehab Followup Plan'), ('active-plan-', 'Rehab Followup Plan'),
        ('completed-record-', 'Rehab Followup Record'),
        ('unanswered-record-', 'Rehab Followup Record'), ('editable-record-', 'Rehab Followup Record'),
    ):
        names = [value for key, value in objects.items() if key.startswith(prefix)]
        rows = frappe.get_all(dt, filters={'name': ['in', names]}, fields=['name', 'company', 'status'], limit_page_length=0)
        assert len(names) == len(rows) == 60 and all(row.company == COMPANY for row in rows), prefix
        groups[prefix.rstrip('-')] = dict(Counter(row.status for row in rows))
    sources = frappe.get_all('Inpatient Record', filters={'name': ['in', state['admissions']]},
        fields=['name', 'company', 'patient', 'status', 'admitted_datetime', 'discharge_datetime'], limit_page_length=0)
    assert len(sources) == 60 and len({row.patient for row in sources}) == 60
    assert all(row.company == COMPANY and row.status == 'Discharged' and row.admitted_datetime
               and row.discharge_datetime and row.admitted_datetime <= row.discharge_datetime for row in sources)
    names = [value for key, value in objects.items() if key.startswith(('completed-record-', 'unanswered-record-'))]
    records = frappe.get_all('Rehab Followup Record', filters={'name': ['in', names]},
        fields=['name', 'status', 'record_json', 'signature_status'], limit_page_length=0)
    assert len(records) == 120
    outcomes = Counter()
    for row in records:
        value = json.loads(row.record_json)
        assert row.status == 'Submitted' and row.signature_status == 'Not Connected'
        assert '【演示】' in value['summary']
        if value['outcome'] == 'NoAnswer':
            assert value['identity_confirmed'] is False and all(
                answer in (None, '') for answer in value['answers'].values()
            )
        elif value['outcome'] == 'Completed':
            assert value['answers']['qsoftware_yes'] is False
        else:
            raise AssertionError('Unexpected software scenario')
        outcomes[value['outcome']] += 1
    assert outcomes == {'NoAnswer': 60, 'Completed': 60}
    return dict(passed=True, site=frappe.local.site, demonstration=True, company=COMPANY,
        minimum_directory_count=50, native_page_size=30, totals=totals, seeded_groups=groups,
        intact_discharged_sources=60, archived_software_outcomes=dict(outcomes),
        actual_patient_contact=False, hospital_ca_connected=False, read_only=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--site', required=True, choices=['test_rehab_adminv11_20261106', 'rehab.myyr.top'])
    args = parser.parse_args()
    frappe.init(args.site)
    frappe.connect()
    try:
        frappe.set_user('Administrator')
        print(json.dumps(run(), ensure_ascii=False), flush=True)
    finally:
        frappe.db.rollback()
        frappe.destroy()

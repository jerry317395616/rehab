"""Check migrated metadata on an exact isolated or production site."""
import argparse
import json
from pathlib import Path

import frappe
import rehab

parser = argparse.ArgumentParser()
parser.add_argument('site', choices=('rehab.myyr.top', 'test_rehab_release_v15_20261106', 'test_rehab_adminv11_20261106'))
parser.add_argument('source')
args = parser.parse_args()
assert Path(rehab.__file__).resolve().is_relative_to(Path(args.source).resolve())
frappe.init(args.site)
frappe.connect()
try:
    if args.site == 'rehab.myyr.top':
        assert frappe.conf.db_name == 'rehab_20261022'
    else:
        assert frappe.conf.db_name == args.site and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import operations_v13_store as op, specialty_v14_models as sp, workbench_v15_store as wb
    from rehab.education_rules import ASSIGNMENT,CONSENT,EVENT
    from rehab.followup_bank_permissions import QUESTION,QUESTIONNAIRE,EVENT as BANK_EVENT,ITEM
    expected = (op.RECORD, op.EVENT, op.RECEIPT, *sp.PRIVATE_TYPES, wb.ENTRY,ASSIGNMENT,CONSENT,EVENT,
                QUESTION,QUESTIONNAIRE,BANK_EVENT,ITEM,'Rehab Followup Disease')
    assert all(frappe.db.table_exists(dt) for dt in expected)
    from rehab.specialty_v14_install import RESEARCH_ROLES, SPECIALTY_ROLES
    assert all(frappe.db.exists('Role', r) for r in (*RESEARCH_ROLES, *SPECIALTY_ROLES,
        wb.OPS, wb.ASSIGN, 'Rehab Workbench Summary', 'Rehab Operations Analyst', 'Rehab Equipment Operator'))
    assert 'rehab.operations_v13_metrics.recover_reports' in json.dumps(frappe.get_hooks('scheduler_events'))
    assert frappe.db.exists('Sidebar','Rehab')
    assert frappe.conf.get('rehab_discipline_operations_enabled')
    frappe.set_user('Administrator')
    frappe.local.session.data.csrf_token = 'cli-integration-check'
    from rehab.workbench_v15_api import bootstrap
    value = bootstrap()['capabilities']
    assert 'rehab-followup-bank' in value['desk_pages']
    assert frappe.db.exists('Page','rehab-followup-bank')
    for key, expected_menus in {
        'workbench_modules':['01','02','03'],
        'specialty_modules':['01','02','03','04','05','06'],
        'operations_modules':['01','02','03','04'],
        'equipment_modules':['01','02','03'],
        'billing_modules':['01','02','03','04'],
    }.items():
        assert set(value.get(key, [])) == set(expected_menus), key
    if args.site == 'test_rehab_release_v15_20261106':
        # Separate financial and research permissions are not implied by the
        # synthetic user's clinical-management role.
        user=frappe.get_doc('User','v15_manager@example.invalid')
        assert user.full_name.startswith('【演示】')
        user.add_roles('Rehab Billing Clerk','Rehab Researcher')
        frappe.db.commit()
    print(json.dumps(dict(tables=len(expected),routes={k:v for k,v in value.items() if k in
        ('workbench_modules','specialty_modules','operations_modules','equipment_modules','billing_modules')})))
finally:
    frappe.db.rollback()
    frappe.destroy()

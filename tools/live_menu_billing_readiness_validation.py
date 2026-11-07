"""Readiness is authorized source data, never synthetic fees or receipts."""
import argparse,json
from pathlib import Path
import frappe

parser=argparse.ArgumentParser()
parser.add_argument('--site',choices=['rehab.myyr.top','test_rehab_adminv11_20261106'],required=True)
args=parser.parse_args();frappe.init(args.site);frappe.connect()
try:
    from rehab import billing_v11_api as B
    company='【演示】康复业务中心'
    frappe.set_user('Administrator')
    before=frappe.db.count('Rehab Billing Workspace')
    totals={}
    for menu in ('01','02','03','04'):
        value=B.readiness(menu,company)
        assert value['total']>=50 and value['readiness_only']
        assert len(value['rows'])==20
        assert all(not any(key in row for key in ('amount','rate','price','receipt')) for row in value['rows'])
        second=B.readiness(menu,company,2)
        assert not {row['name'] for row in value['rows']}.intersection(row['name'] for row in second['rows'])
        totals[menu]=value['total']
    assert before==frappe.db.count('Rehab Billing Workspace')
    manifest=json.loads(Path('/tmp/REHAB_MENU_DATA_20261107_V1-'+args.site+'.json').read_text())['objects']
    frappe.set_user(manifest['teaching-actor-0']['name'])
    try:B.readiness('01',company)
    except frappe.PermissionError:frappe.clear_messages()
    else:raise AssertionError('Clinical role without financial access read billing readiness')
    frappe.set_user(manifest['patient-0-portal-user']['name'])
    try:B.readiness('03',company)
    except (frappe.PermissionError,frappe.AuthenticationError):frappe.clear_messages()
    else:raise AssertionError('Patient read staff finance sources')
    frappe.set_user('Guest')
    try:B.readiness('01',company)
    except (frappe.PermissionError,frappe.AuthenticationError):frappe.clear_messages()
    else:raise AssertionError('Guest read readiness')
    print(json.dumps(dict(passed=True,authorized_sources=totals,billing_records_unchanged=True,
        no_prices_or_financial_receipts_in_source_rows=True,clinical_role_without_finance_blocked=True,
        patient_blocked=True,guest_blocked=True),ensure_ascii=False))
finally:
    frappe.db.rollback();frappe.destroy()

"""Actual read-only range validation; malformed filters must never broaden a list."""
import json
from datetime import timedelta
from pathlib import Path
import frappe,rehab
from frappe.utils import getdate,nowdate

O=Path('/home/zyd/frappe/operations/rehab-v10-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(O/'candidate')
frappe.init('test_rehab_v10_20261106');frappe.connect();checks=[]
try:
    assert frappe.conf.db_name=='test_rehab_v10_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import document_v10_api as A
    f=json.loads(Path('/home/zyd/frappe/operations/rehab-discharge-20261102/v9-treatment-fixture.json').read_text())
    frappe.set_user('Administrator');frappe.local.session.data.csrf_token='v10-date-read-only'
    scope=dict(patient=f['patient'],encounter=f['encounter']);today=nowdate()
    invalid=[('start-only',dict(starts_on=today)),('end-only',dict(ends_on=today)),('reversed',dict(starts_on=str(getdate(today)+timedelta(days=1)),ends_on=today)),('mixed-single-and-range',dict(date=today,starts_on=today,ends_on=today))]
    for label,filters in invalid:
        try:A.queue('01',dict(scope,**filters),1)
        except frappe.ValidationError:frappe.clear_messages();checks.append(label+' rejected');print('PASS '+checks[-1],flush=True)
        else:raise AssertionError(label+' silently accepted')
    single=A.queue('01',dict(scope,date=today),1,100)
    assert single['rows'] and all(str(row['modified']).startswith(today) for row in single['rows'])
    checks.append('single day filters actual modification date');print('PASS '+checks[-1],flush=True)
    ranged=A.queue('01',dict(scope,starts_on=today,ends_on=today),1,100)
    assert ranged['total']==single['total'] and [row['name'] for row in ranged['rows']]==[row['name'] for row in single['rows']]
    checks.append('explicit same-day range returns the same authorized records');print('PASS '+checks[-1],flush=True)
    (O/'v10-date-filter-results.json').write_text(json.dumps(dict(checks=checks,failures=[])))
    print('V10_DATE_FILTER_CHECKS '+str(len(checks)),flush=True)
finally:frappe.db.rollback();frappe.destroy()

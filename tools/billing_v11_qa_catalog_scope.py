"""Actual per-department restriction regression; all grants and writes roll back."""
from pathlib import Path
from uuid import uuid4
import os,sys,json
ROOT=Path('/home/zyd/frappe/operations/rehab-v11-20261106')
sys.path.insert(0,str(ROOT/'candidate'));os.chdir('/home/zyd/frappe/rehab-bench/sites')
import frappe,rehab
assert Path(rehab.__file__).resolve().is_relative_to(ROOT/'candidate')
frappe.init('test_rehab_v11_20261106');frappe.connect();frappe.set_user('Administrator')
assert frappe.conf.db_name=='test_rehab_v11_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
from rehab import billing_v11_api as A,billing_v11_catalog as C,billing_v11_store as S
report=json.loads((ROOT/'v11-catalog-result.json').read_text());f=report['fixture']
seed=json.loads((ROOT/'v11-catalog-ui-seed.json').read_text())
fixture=json.loads((ROOT/'v11-fixture.json').read_text());department=next(t['department'] for t in fixture['tasks'] if t.get('department'))
checks=[]
def switch(user):
    frappe.set_user(user);frappe.local.session.data.csrf_token='isolated-v11-scope'
def fresh(name):return dict(name=name,expected_modified=str(S.read(name).modified))
def command(action,data):return A.command(action,str(uuid4()),dict(company=f['company'],**data))
def denied(label,fn):
    try:fn()
    except frappe.PermissionError:frappe.clear_messages();checks.append(label);return
    raise AssertionError(label)
def restrict(user):
    switch('Administrator')
    frappe.get_doc(dict(doctype='User Permission',user=user,allow='Medical Department',for_value=department,apply_to_all_doctypes=1)).insert(ignore_permissions=True)
    frappe.clear_cache(user=user)
try:
    restrict(f['editor']);switch(f['editor'])
    doc=S.read(seed['draft']);value=S.value(doc)
    assert C.detail(doc.name)['record']['can_edit'] is False
    checks.append('Department restriction preserves read-only global history')
    denied('Department-limited author cannot modify global mapping',lambda:command('catalog.mapping_save',dict(value,**fresh(doc.name))))
    denied('Department-limited author cannot submit global mapping',lambda:command('catalog.mapping_submit',dict(fresh(doc.name),reviewer=f['reviewer'])))
    frappe.db.rollback();frappe.clear_cache(user=f['editor'])
    restrict(f['reviewer']);switch(f['editor'])
    denied('Global submission cannot appoint a department-limited price reviewer',lambda:command('catalog.mapping_submit',dict(fresh(seed['draft']),reviewer=f['reviewer'])))
    switch(f['reviewer'])
    assert C.detail(seed['pending'])['record']['can_review'] is False
    denied('Department-limited price reviewer cannot decide global mapping',lambda:command('catalog.mapping_review',dict(fresh(seed['pending']),decision='approve',reason='【演示】应按范围阻断',confirmed=True)))
    frappe.db.rollback();frappe.clear_cache(user=f['reviewer'])
    restrict(f['clinical']);switch(f['clinical'])
    assert C.detail(seed['tcm'])['record']['can_clinical_review'] is False
    denied('Department-limited clinician cannot decide global mapping',lambda:command('catalog.mapping_clinical_review',dict(fresh(seed['tcm']),decision='approve',reason='【演示】应按范围阻断',confirmed=True)))
    result=dict(count=len(checks),checks=checks,rolled_back=True)
    (ROOT/'v11-catalog-scope-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result))
finally:
    frappe.db.rollback()
    for user in (f['editor'],f['reviewer'],f['clinical']):frappe.clear_cache(user=user)
    frappe.destroy()

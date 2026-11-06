"""Deployment wrapper for the single isolated V11 acceptance site."""
import sys
import os
from pathlib import Path
candidate=Path('/home/zyd/frappe/operations/rehab-v11-20261106/candidate')
sys.path.insert(0,str(candidate));os.chdir('/home/zyd/frappe/rehab-bench/sites')
import frappe
frappe.init('test_rehab_v11_20261106');frappe.connect();frappe.set_user('Administrator')
assert Path(__file__).resolve().is_relative_to(candidate)
assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
from tools.billing_v11_qa_fixture import run,source_permissions
company=frappe.db.get_value('Rehab Treatment Task','8f8p9ildlm','company')
assert company
try:
    if '--sources-only' in sys.argv:print(source_permissions())
    else:run(company)
finally:frappe.destroy()

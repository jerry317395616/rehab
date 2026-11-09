"""Disable only this run's fictional QA accounts and remove their credentials."""
import json
import os
from pathlib import Path

B = Path('/home/zyd/frappe/rehab-bench')
O = Path('/home/zyd/frappe/operations/rehab-discharge-20261102/console-auth-20261109')
os.chdir(B / 'sites')
import frappe
from frappe.sessions import delete_session
frappe.init('test_rehab_adminv11_20261106', sites_path=str(B / 'sites'))
frappe.connect()
try:
    assert frappe.conf.mute_emails and frappe.conf.pause_scheduler
    credential_file = O / 'qa-credentials.json'
    fixtures = json.loads(credential_file.read_text())
    for key, fixture in fixtures.items():
        user = fixture['user']
        assert key in ('staff', 'denied') and user.startswith('console-' + key + '-20261109-') and user.endswith('@example.test')
        frappe.db.set_value('User', user, 'enabled', 0)
        for (sid,) in frappe.db.sql('select sid from tabSessions where user=%s', (user,)):
            delete_session(user=user, sid_hash=sid, reason='Console QA completed')
        frappe.clear_cache(user=user)
    frappe.db.commit()
    credential_file.unlink()
    print(json.dumps({'qa_accounts_disabled': len(fixtures), 'credential_file_removed': True}))
finally:
    frappe.destroy()

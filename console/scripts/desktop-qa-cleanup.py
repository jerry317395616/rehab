"""Revoke only this run's fictional QA identities and erase their password file."""
import json
import os
from pathlib import Path
import sys

B = Path('/home/zyd/frappe/rehab-bench')
O = Path(sys.argv[1] if len(sys.argv) > 1 else '/home/zyd/frappe/operations/rehab-discharge-20261102/console-desktop-20261109')
os.chdir(B / 'sites')
import frappe
from frappe.sessions import delete_session
frappe.init('test_rehab_adminv11_20261106', sites_path=str(B / 'sites'))
frappe.connect()
try:
    assert frappe.conf.mute_emails and frappe.conf.pause_scheduler
    credentials = O / 'qa-credentials.json'
    users = json.loads(credentials.read_text())
    for actor, fixture in users.items():
        user = fixture['user']
        assert actor in ('manager', 'limited', 'hr', 'rehab', 'website') and user.startswith('desktop-' + actor + '-20261109-') and user.endswith('@example.test')
        frappe.db.set_value('User', user, 'enabled', 0)
        for (sid,) in frappe.db.sql('select sid from tabSessions where user=%s', (user,)):
            delete_session(user=user, sid_hash=sid, reason='Desktop QA completed')
        frappe.clear_cache(user=user)
    frappe.db.commit()
    credentials.unlink()
    print(json.dumps({'qa_actors_disabled': len(users), 'credential_file_removed': True}))
finally:
    frappe.destroy()

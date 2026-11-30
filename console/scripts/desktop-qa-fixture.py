"""Fictional desktop actors in the muted QA site; never touch production users."""
import json
import os
from pathlib import Path
import secrets
import sys

operation = Path(sys.argv[1]).resolve()
candidate = operation / 'candidate'
bench = Path('/home/zyd/frappe/rehab-bench')
os.chdir(bench / 'sites')
sys.path.insert(0, str(candidate))
import frappe
import rehab
assert Path(rehab.__file__).resolve().is_relative_to(candidate)
frappe.init('test_rehab_adminv11_20261106', sites_path=str(bench / 'sites'))
frappe.connect()
frappe.set_user('Administrator')
try:
    assert frappe.conf.mute_emails and frappe.conf.pause_scheduler
    from frappe.utils.password import update_password
    fixtures = {}
    for key, roles, kind in [('manager', ['System Manager'], 'System User'),
                             ('limited', ['System Manager'], 'System User'),
                             ('hr', ['HR User'], 'System User'),
                             ('rehab', ['Rehab Physician'], 'System User'),
                             ('website', [], 'Website User')]:
        user = 'desktop-' + key + '-20261109-' + secrets.token_hex(3) + '@example.test'
        password = secrets.token_urlsafe(28) + '!A9'
        frappe.get_doc(dict(doctype='User', email=user, first_name='【测试】应用桌面 ' + key,
            enabled=1, user_type=kind, send_welcome_email=0,
            block_modules=[{'module': name} for name in ['Users', 'Website']] if key == 'limited' else [],
            roles=[{'role': role} for role in roles])).insert(ignore_permissions=True)
        update_password(user, password)
        fixtures[key] = {'user': user, 'password': password}
    frappe.db.commit()
    frappe.clear_cache()
    path = operation / 'qa-credentials.json'
    path.write_text(json.dumps(fixtures))
    path.chmod(0o600)
    print(json.dumps({'qa_actors': len(fixtures), 'site': frappe.local.site}))
finally:
    frappe.destroy()

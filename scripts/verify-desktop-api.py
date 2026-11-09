"""Read-only live permission comparison using a bounded verification session."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import time
import requests

B = Path('/home/zyd/frappe/rehab-bench')
O = Path('/home/zyd/frappe/operations/rehab-discharge-20261102/console-desktop-20261109')
os.chdir(B / 'sites')
import frappe
frappe.init('rehab.myyr.top', sites_path=str(B / 'sites'))
frappe.connect()
frappe.set_user('Administrator')
session = None
try:
    from frappe.sessions import Session
    frappe.local.request_ip = '127.0.0.1'
    session = Session('Administrator', full_name='Administrator', user_type='System User',
        session_end=(datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(), audit_user='Administrator')
    client = requests.Session()
    client.headers.update({'Host': 'rehab.myyr.top', 'X-Forwarded-Proto': 'https'})
    client.cookies.set('sid', session.sid)
    base = 'http://127.0.0.1:17084'
    for attempt in range(15):
        projected = client.get(base + '/api/method/rehab.frontend_auth.get_apps', timeout=30)
        if projected.status_code == 200: break
        time.sleep(1)
    assert projected.status_code == 200, projected.status_code
    native = client.get(base + '/api/method/frappe.apps.get_apps', timeout=30)
    assert native.status_code == 200 and projected.json()['message'] == native.json()['message']
    identity = client.get(base + '/api/method/rehab.frontend_auth.get_session', timeout=30)
    assert identity.status_code == 200 and identity.json()['message']['userid'] == 'Administrator'
    guest = requests.get(base + '/api/method/rehab.frontend_auth.get_apps', headers={'Host': 'rehab.myyr.top'}, timeout=30)
    assert guest.status_code == 401
    result = {'passed': True, 'native_permission_parity': True, 'administrator_app_count': len(native.json()['message']), 'guest_status': guest.status_code}
    (O / 'live-api-verification.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result), flush=True)
finally:
    if session:
        from frappe.sessions import delete_session
        delete_session(sid=session.sid, user='Administrator', reason='Desktop API verification completed')
        frappe.db.commit()
    frappe.destroy()

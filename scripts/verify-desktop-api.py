"""Read-only live permission comparison using a bounded verification session."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import time
import requests

B = Path('/home/zyd/frappe/rehab-bench')
O = Path(sys.argv[1] if len(sys.argv) > 1 else '/home/zyd/frappe/operations/rehab-discharge-20261102/console-desktop-20261109')
os.chdir(B / 'sites')
import frappe
frappe.init('rehab.myyr.top', sites_path=str(B / 'sites'))
frappe.connect()
frappe.set_user('Administrator')
from frappe.translate import get_user_lang
frappe.local.lang = get_user_lang()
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
    assert native.status_code == 200
    apps = projected.json()['message']
    assert [app for app in apps if app['name'] != 'frappe'] == [app for app in native.json()['message'] if app['name'] != 'frappe']
    framework = [app for app in apps if app['name'] == 'frappe']
    assert len(framework) == 1
    registration = frappe.get_hooks('add_to_apps_screen', app_name='frappe')[0]
    assert frappe.get_attr(registration['has_permission'])()
    assert framework[0] == {'name': 'frappe', 'title': frappe._(registration['title']), 'logo': registration['logo'], 'route': registration['route']}
    assert client.get(base + registration['route'], timeout=30).status_code == 200
    assert client.get(base + registration['logo'], timeout=30).status_code == 200
    identity = client.get(base + '/api/method/rehab.frontend_auth.get_session', timeout=30)
    assert identity.status_code == 200 and identity.json()['message']['userid'] == 'Administrator'
    guest = requests.get(base + '/api/method/rehab.frontend_auth.get_apps', headers={'Host': 'rehab.myyr.top'}, timeout=30)
    assert guest.status_code == 401
    result = {'passed': True, 'native_permission_parity': True, 'framework_visible_and_accessible': True, 'administrator_app_count': len(apps), 'guest_status': guest.status_code}
    (O / 'live-api-verification.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result), flush=True)
finally:
    if session:
        from frappe.sessions import delete_session
        delete_session(sid=session.sid, user='Administrator', reason='Desktop API verification completed')
        frappe.db.commit()
    frappe.destroy()

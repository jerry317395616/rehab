"""Read-only production module parity using a bounded, revoked verification session."""
from datetime import datetime, timedelta, timezone
import json
from hashlib import sha256
import os
from pathlib import Path
import sys
import time
import requests

bench = Path('/home/zyd/frappe/rehab-bench')
operation = Path(sys.argv[1]).resolve()
os.chdir(bench / 'sites')
import frappe
from frappe.translate import get_user_lang

frappe.init('rehab.myyr.top', sites_path=str(bench / 'sites'))
frappe.connect()
frappe.set_user('Administrator')
frappe.local.lang = get_user_lang()
session = None
try:
    from frappe.boot import get_module_sidebars
    from frappe.sessions import Session
    from frappe.utils.modules import get_module_placement

    expected_menus = {}
    for entry in get_module_sidebars().values():
        if entry['app'] != 'frappe' or get_module_placement(entry['module']) != 'frappe':
            continue
        items = expected_menus.setdefault(entry['module'], {})
        for row in entry['items']:
            if row.get('type') in ('Section Break', 'Spacer') or not (row.get('link_to') or row.get('url')):
                continue
            item_id = sha256(row['key'].encode()).hexdigest()
            items.setdefault(item_id, {'id': item_id, 'title': row.get('label') or row.get('link_to') or frappe._('Link')})
    expected_menus = {name: list(items.values()) for name, items in expected_menus.items() if items}
    expected = sorted(expected_menus)
    frappe.local.request_ip = '127.0.0.1'
    session = Session('Administrator', full_name='Administrator', user_type='System User',
        session_end=(datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(), audit_user='Administrator')
    client = requests.Session()
    client.headers.update({'Host': 'rehab.myyr.top', 'X-Forwarded-Proto': 'https'})
    client.cookies.set('sid', session.sid)
    base = 'http://127.0.0.1:17084'
    path = '/api/method/rehab.frontend_auth.get_application'
    for attempt in range(15):
        response = client.get(base + path, params={'app_name': 'frappe'}, timeout=30)
        if response.status_code == 200: break
        time.sleep(1)
    assert response.status_code == 200, response.status_code
    data = response.json()['message']
    assert data['supported'] is True and data['app']['name'] == 'frappe'
    assert 'route' not in data['app']
    assert sorted(module['name'] for module in data['modules']) == expected
    assert len(data['modules']) == len({module['name'] for module in data['modules']})
    assert all(set(module) == {'name', 'title', 'items'} for module in data['modules'])
    assert {module['name']: module['items'] for module in data['modules']} == expected_menus
    unknown = client.get(base + path, params={'app_name': 'not-installed'}, timeout=30)
    assert unknown.status_code == 403
    guest = requests.get(base + path, params={'app_name': 'frappe'}, headers={'Host': 'rehab.myyr.top'}, timeout=30)
    assert guest.status_code == 401
    record = {'passed': True, 'native_module_parity': True, 'native_menu_parity': True, 'administrator_module_count': len(expected), 'administrator_menu_count': sum(len(items) for items in expected_menus.values()),
        'unknown_app_status': unknown.status_code, 'guest_status': guest.status_code, 'frontend_published': False}
    (operation / 'live-shell-api-verification.json').write_text(json.dumps(record, indent=2))
    print(json.dumps(record), flush=True)
finally:
    if session:
        from frappe.sessions import delete_session
        delete_session(sid=session.sid, user='Administrator', reason='Framework shell API verification completed')
        frappe.db.commit()
    frappe.destroy()

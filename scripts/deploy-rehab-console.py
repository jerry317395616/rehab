"""Deploy a browser-verified console into the existing Rehab app, with rollback."""
import ast
import hashlib
import json
import os
from pathlib import Path
import pwd
import shutil
import subprocess
import sys
import requests

B = Path('/home/zyd/frappe/rehab-bench')
A = B / 'apps/rehab'
O = Path('/home/zyd/frappe/operations/rehab-discharge-20261102/console-auth-20261109')
C = O / 'candidate'
user = pwd.getpwnam('zyd')
os.setegid(user.pw_gid)
os.seteuid(user.pw_uid)
os.chdir(B / 'sites')
import frappe
frappe.init('rehab.myyr.top', sites_path=str(B / 'sites'))
frappe.connect()
frappe.set_user('Administrator')

def git(*args):
    return subprocess.check_output(['git', '-C', str(A), *args], text=True).strip()

def restart():
    os.seteuid(0)
    try: subprocess.run(['systemctl', 'restart', 'frappe-rehab-web.service'], check=True)
    finally: os.seteuid(user.pw_uid)

def save(name, value):
    path = O / name
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + '\n')
    path.chmod(0o600)

files = ['rehab/frontend_auth.py', 'rehab/www/console.py', 'rehab/www/console.html', 'rehab/hooks.py']
backup = O / 'production-before'
installed = False
try:
    assert json.loads((O / 'qa-browser-verification.json').read_text())['passed'] is True
    assert not git('status', '--porcelain'), 'Production checkout has unrelated edits'
    assert git('rev-parse', 'HEAD') == '42cc40be' or git('rev-parse', '--short=8', 'HEAD') == '42cc40be'
    manifest = json.loads((C / 'rehab/public/console/manifest.json').read_text())
    for name, digest in manifest['files'].items():
        source = (C / 'rehab/public/console' / name).resolve()
        assert source.is_relative_to(C / 'rehab/public/console')
        assert hashlib.sha256(source.read_bytes()).hexdigest() == digest, name
    config = B / 'sites/rehab.myyr.top/site_config.json'
    config_hash = hashlib.sha256(config.read_bytes()).hexdigest()
    default_app = frappe.db.get_single_value('System Settings', 'default_app')
    counts = {dt: frappe.db.count(dt) for dt in ('Patient', 'Inpatient Record', 'Rehab Order', 'Therapy Session', 'Therapy Plan', 'Sales Invoice', 'Rehab Followup Plan')}
    peers = {}
    units = subprocess.check_output(['systemctl', 'list-units', '--all', '--type=service', '--no-legend', '--plain'], text=True)
    for line in units.splitlines():
        unit = line.split()[0]
        if ('frappe' in unit or 'child' in unit) and not unit.startswith('frappe-rehab-'):
            peers[unit] = subprocess.check_output(['systemctl', 'show', unit, '--property=ActiveState,MainPID,ExecMainStartTimestampMonotonic'], text=True)
    backup.mkdir(mode=0o700, exist_ok=False)
    existed = {}
    for name in files:
        existed[name] = (A / name).exists()
        if existed[name]:
            target = backup / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(A / name, target)
    save('production-input.json', {'head': git('rev-parse', 'HEAD'), 'files_existed': existed, 'config_sha256': config_hash,
        'default_app': default_app, 'clinical_counts': counts, 'peer_services': peers})
    installed = True
    for name in files[:-1]:
        source = C / name
        if source.suffix == '.py': ast.parse(source.read_text())
        shutil.copy2(source, A / name)
    subprocess.run([str(B / 'env/bin/python'), str(O / 'rehab-console-hooks.py'), str(A)], check=True)
    public = A / 'rehab/public/console'
    public.mkdir(parents=True, exist_ok=True)
    for name in manifest['files']:
        target = (public / name).resolve()
        assert target.is_relative_to(public)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(C / 'rehab/public/console' / name, target)
    temporary = public / 'manifest.tmp'
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    os.replace(temporary, public / 'manifest.json')
    frappe.clear_cache()
    from frappe.website.utils import clear_cache
    clear_cache()
    restart()
    headers = {'Host': 'rehab.myyr.top', 'X-Forwarded-Proto': 'https'}
    import time
    for attempt in range(15):
        try:
            response = requests.get('http://127.0.0.1:17084/console/user/login', headers=headers, timeout=15)
            if response.status_code == 200: break
        except requests.RequestException: pass
        time.sleep(1)
    assert response.status_code == 200 and 'no-store' in response.headers['Cache-Control']
    base = 'http://127.0.0.1:17084'
    for name, digest in manifest['files'].items():
        asset = requests.get(base + '/assets/rehab/console/' + name, headers=headers, timeout=30)
        assert asset.status_code == 200 and hashlib.sha256(asset.content).hexdigest() == digest, name
    assert requests.get(base + '/api/method/rehab.frontend_auth.get_session', headers=headers, timeout=30).status_code == 401
    native = requests.get(base + '/', headers=headers, timeout=30)
    assert native.status_code == 200 and native.headers.get('X-Page-Name') == 'login'
    assert hashlib.sha256(config.read_bytes()).hexdigest() == config_hash
    assert frappe.db.get_single_value('System Settings', 'default_app') == default_app
    changed_peers = [unit for unit, before in peers.items() if subprocess.check_output(['systemctl', 'show', unit, '--property=ActiveState,MainPID,ExecMainStartTimestampMonotonic'], text=True) != before]
    assert not changed_peers, changed_peers
    save('production-deployment.json', {'deployed': True, 'entry': 'https://rehab.myyr.top/console/', 'assets_verified': len(manifest['files']),
        'native_entry': 'unchanged', 'site_config': 'unchanged', 'other_services': 'unchanged',
        'clinical_count_differences': {dt: {'before': value, 'after': frappe.db.count(dt)} for dt, value in counts.items() if frappe.db.count(dt) != value}})
    print((O / 'production-deployment.json').read_text(), flush=True)
except Exception:
    if installed:
        for name in files:
            if existed[name]: shutil.copy2(backup / name, A / name)
            else: (A / name).unlink(missing_ok=True)
        frappe.clear_cache()
        restart()
    raise
finally:
    frappe.destroy()

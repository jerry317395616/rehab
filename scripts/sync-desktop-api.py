"""Sync only the tested app-owned desktop API; frontend publication is separate."""
import hashlib
import json
import os
from pathlib import Path
import pwd
import shutil
import subprocess
import sys

B = Path('/home/zyd/frappe/rehab-bench')
A = B / 'apps/rehab'
O = Path(sys.argv[1] if len(sys.argv) > 1 else '/home/zyd/frappe/operations/rehab-discharge-20261102/console-desktop-20261109')
expected_head = sys.argv[2] if len(sys.argv) > 2 else '2acd91ba'
identity = pwd.getpwnam('zyd')
os.setegid(identity.pw_gid)
os.seteuid(identity.pw_uid)
os.chdir(B / 'sites')
import frappe
frappe.init('rehab.myyr.top', sites_path=str(B / 'sites'))
frappe.connect()
frappe.set_user('Administrator')

def restart():
    os.seteuid(0)
    try: subprocess.run(['systemctl', 'restart', 'frappe-rehab-web.service'], check=True)
    finally: os.seteuid(identity.pw_uid)

target = A / 'rehab/frontend_auth.py'
backup = O / 'production-api-before.py'
installed = False
try:
    assert json.loads((O / 'desktop-browser-verification.json').read_text())['passed'] is True
    assert not subprocess.check_output(['git', '-C', str(A), 'status', '--porcelain'], text=True).strip()
    assert subprocess.check_output(['git', '-C', str(A), 'rev-parse', '--short=8', 'HEAD'], text=True).strip() == expected_head
    assert not backup.exists()
    config = B / 'sites/rehab.myyr.top/site_config.json'
    config_hash = hashlib.sha256(config.read_bytes()).hexdigest()
    frontend = A / 'rehab/public/console/manifest.json'
    frontend_hash = hashlib.sha256(frontend.read_bytes()).hexdigest()
    before = {dt: frappe.db.count(dt) for dt in ('Patient', 'Inpatient Record', 'Rehab Order', 'Therapy Session', 'Therapy Plan', 'Sales Invoice')}
    shutil.copy2(target, backup)
    shutil.copy2(O / 'candidate/rehab/frontend_auth.py', target)
    installed = True
    frappe.clear_cache()
    restart()
    assert hashlib.sha256(config.read_bytes()).hexdigest() == config_hash
    assert hashlib.sha256(frontend.read_bytes()).hexdigest() == frontend_hash
    record = {'backend_synced': True, 'source_sha256': hashlib.sha256(target.read_bytes()).hexdigest(),
        'frontend_published': False, 'site_config_changed': False,
        'clinical_count_differences': {dt: {'before': count, 'after': frappe.db.count(dt)} for dt, count in before.items() if frappe.db.count(dt) != count}}
    (O / 'api-sync.json').write_text(json.dumps(record, ensure_ascii=False, indent=2))
    print(json.dumps(record, ensure_ascii=False), flush=True)
except Exception:
    if installed:
        shutil.copy2(backup, target)
        frappe.clear_cache()
        restart()
    raise
finally:
    frappe.destroy()

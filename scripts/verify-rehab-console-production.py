"""Create and revoke only a bounded verification session; never change passwords."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess

B = Path('/home/zyd/frappe/rehab-bench')
O = Path('/home/zyd/frappe/operations/rehab-discharge-20261102/console-auth-20261109')
os.chdir(B / 'sites')
import frappe
frappe.init('rehab.myyr.top', sites_path=str(B / 'sites'))
frappe.connect()
frappe.set_user('Administrator')
session = None
secret = O / 'verification-session.json'
try:
    from frappe.sessions import Session
    frappe.local.request_ip = '127.0.0.1'
    session = Session('Administrator', full_name='Administrator', user_type='System User',
        session_end=(datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat(), audit_user='Administrator')
    secret.write_text(json.dumps({'sid': session.sid}))
    secret.chmod(0o600)
    result = subprocess.run(['/home/zyd/.local/opt/node24/bin/node', '/tmp/rehab-console-production-browser.cjs'], capture_output=True, text=True, timeout=240)
    (O / 'production-browser.log').write_text(result.stdout + result.stderr)
    assert result.returncode == 0, result.stderr
    print(result.stdout, flush=True)
finally:
    if session:
        from frappe.sessions import delete_session
        delete_session(sid=session.sid, user='Administrator', reason='Console verification completed')
        frappe.db.commit()
    secret.unlink(missing_ok=True)
    frappe.destroy()

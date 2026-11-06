"""Prove the isolated worker consumes a harmless read-only job on each queue."""
import json
import time
from pathlib import Path
import frappe
import rehab

root = Path('/home/zyd/frappe/operations/rehab-v11-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(root / 'candidate')
frappe.init('test_rehab_v11_20261106')
frappe.connect()
try:
    assert frappe.conf.db_name == 'test_rehab_v11_20261106'
    assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
    tables = ('Rehab Billing Workspace', 'Rehab Billing Workspace Event', 'Rehab Billing Workspace Operation')
    before = {dt: frappe.db.count(dt) for dt in tables}
    jobs = {queue: frappe.enqueue('frappe.utils.now', queue=queue) for queue in ('v11_billing', 'v11_documents')}
    deadline = time.monotonic() + 45
    while any(job.get_status(refresh=True).value not in ('finished', 'failed') for job in jobs.values()) and time.monotonic() < deadline:
        time.sleep(1)
    states = {queue: job.get_status(refresh=True).value for queue, job in jobs.items()}
    assert all(status == 'finished' for status in states.values()), states
    assert before == {dt: frappe.db.count(dt) for dt in tables}
    result = dict(queues=states, business_unchanged=True)
    (root / 'v11-worker-health-result.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result))
finally:
    frappe.db.rollback()
    frappe.destroy()

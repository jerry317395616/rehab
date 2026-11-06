"""Start only the V11 isolated site's explicitly configured queues."""
from pathlib import Path

import frappe
import rehab

candidate = Path('/home/zyd/frappe/operations/rehab-v11-20261106/candidate')
assert Path(rehab.__file__).resolve().is_relative_to(candidate)
frappe.init('test_rehab_v11_20261106')
assert frappe.conf.db_name == 'test_rehab_v11_20261106'
assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
assert {'v11_documents', 'v11_billing'} <= set(frappe.conf.get('workers') or {})
from frappe.utils.background_jobs import start_worker

start_worker(queue='v11_documents,v11_billing')

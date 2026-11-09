"""Independent native boot snapshots for fictional QA actors; no console API calls."""
import json
import os
from pathlib import Path
import sys

operation = Path(sys.argv[1]).resolve()
bench = Path('/home/zyd/frappe/rehab-bench')
os.chdir(bench / 'sites')
import frappe

fixtures = json.loads((operation / 'qa-credentials.json').read_text())
expected = {}
for actor in ('manager', 'limited', 'hr', 'rehab'):
    frappe.init('test_rehab_adminv11_20261106', sites_path=str(bench / 'sites'))
    frappe.connect()
    frappe.set_user(fixtures[actor]['user'])
    try:
        assert frappe.conf.mute_emails and frappe.conf.pause_scheduler
        from frappe.boot import get_module_sidebars
        from frappe.permissions import check_app_permission
        from frappe.utils.modules import get_module_placement
        sidebars = get_module_sidebars()
        modules = sorted({entry['module'] for entry in sidebars.values()
            if entry['app'] == 'frappe' and get_module_placement(entry['module']) == 'frappe'})
        expected[actor] = {'framework_allowed': bool(check_app_permission()), 'modules': modules}
    finally:
        frappe.destroy()
assert {'Users', 'Website'} <= set(expected['manager']['modules'])
assert not {'Users', 'Website'} & set(expected['limited']['modules'])
(operation / 'native-module-expectations.json').write_text(json.dumps(expected, indent=2))
print(json.dumps({actor: {'framework_allowed': result['framework_allowed'], 'module_count': len(result['modules'])} for actor, result in expected.items()}))

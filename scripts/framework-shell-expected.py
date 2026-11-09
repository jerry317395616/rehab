"""Independent native boot snapshots for fictional QA actors; no console API calls."""
import json
from hashlib import sha256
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
    from frappe.translate import get_user_lang
    frappe.local.lang = get_user_lang()
    try:
        assert frappe.conf.mute_emails and frappe.conf.pause_scheduler
        from frappe.boot import get_module_sidebars
        from frappe.permissions import check_app_permission
        from frappe.utils.modules import get_module_placement
        sidebars = get_module_sidebars()
        menus = {}
        navigation_inputs = []
        for shell, entry in sidebars.items():
            if entry['app'] != 'frappe' or get_module_placement(entry['module']) != 'frappe':
                continue
            module_items = menus.setdefault(entry['module'], {})
            navigation_inputs.append({'module': entry['module'], 'rows': [{
                'key': sha256((shell + '\0' + row['key']).encode()).hexdigest(),
                'id': sha256(row['key'].encode()).hexdigest(),
                'label': (row.get('label') or '') if row.get('type') == 'Section Break' else row.get('label') or row.get('link_to') or frappe._('Link'),
                'icon': row.get('icon') or None, 'type': row.get('type'),
                'linked': bool(row.get('link_to') or row.get('url')),
                **{field: bool(row.get(field)) for field in ('child', 'indent', 'collapsible', 'show_arrow', 'keep_closed')},
            } for row in entry['items']]})
            for row in entry['items']:
                if row.get('type') in ('Section Break', 'Spacer') or not (row.get('link_to') or row.get('url')):
                    continue
                item_id = sha256(row['key'].encode()).hexdigest()
                module_items.setdefault(item_id, {'id': item_id, 'title': row.get('label') or row.get('link_to') or frappe._('Link')})
        menus = {name: list(items.values()) for name, items in menus.items() if items}
        expected[actor] = {'framework_allowed': bool(check_app_permission()), 'modules': sorted(menus), 'menus': menus, 'navigation_inputs': navigation_inputs}
    finally:
        frappe.destroy()
assert {'Users', 'Website'} <= set(expected['manager']['modules'])
assert not {'Users', 'Website'} & set(expected['limited']['modules'])
(operation / 'native-module-expectations.json').write_text(json.dumps(expected, indent=2))
print(json.dumps({actor: {'framework_allowed': result['framework_allowed'], 'module_count': len(result['modules']), 'menu_count': sum(len(items) for items in result['menus'].values())} for actor, result in expected.items()}))

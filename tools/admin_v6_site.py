"""Narrow production schema release; run as the bench owner in sites/."""
import argparse
import json
from pathlib import Path

import frappe
import rehab

ROOT = Path('/home/zyd/frappe/rehab-bench/apps/rehab')
OPS = Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
DOCTYPES = ('Healthcare Practitioner', 'Company', 'Medical Department', 'Therapy Type',
            'Role', 'Rehab Therapy Team', 'Rehab Resource', 'Rehab Staff Shift')


def permissions():
    return frappe.get_all('Custom DocPerm', filters={'parent': ['in', DOCTYPES]},
                          fields=['*'], order_by='name')


def canonical(value):
    return json.loads(frappe.as_json(value))


def main():
    p = argparse.ArgumentParser()
    p.add_argument('action', choices=['snapshot', 'install', 'rollback', 'verify'])
    p.add_argument('backup')
    args = p.parse_args()
    backup = Path(args.backup).resolve()
    assert backup.parent == OPS and backup.name.startswith('antpro-v6-')
    assert Path(rehab.__file__).resolve().is_relative_to(ROOT)
    frappe.init('rehab.myyr.top'); frappe.connect(); frappe.set_user('Administrator')
    try:
        assert frappe.conf.db_name == 'rehab_20261022'
        before = backup / 'permissions-before.json'
        after = backup / 'permissions-after.json'
        if args.action == 'snapshot':
            assert frappe.conf.maintenance_mode and not before.exists()
            before.write_text(frappe.as_json(permissions()), encoding='utf-8')
        elif args.action == 'install':
            assert frappe.conf.maintenance_mode and before.exists()
            for slug in ('rehab_admin_record', 'rehab_admin_event', 'rehab_admin_command'):
                frappe.reload_doc('rehab', 'doctype', slug, force=True)
            from rehab.admin_install import setup
            setup()
            after.write_text(frappe.as_json(permissions()), encoding='utf-8')
            frappe.db.commit(); frappe.clear_cache()
        elif args.action == 'rollback':
            assert frappe.conf.maintenance_mode and before.exists()
            original = json.loads(before.read_text(encoding='utf-8'))
            current = canonical(permissions())
            if current != original:
                # Do not overwrite an independently changed hospital permission.
                assert after.exists() and current == json.loads(after.read_text(encoding='utf-8'))
                frappe.db.delete('Custom DocPerm', {'parent': ['in', DOCTYPES]})
                for row in original:
                    row['doctype'] = 'Custom DocPerm'
                    frappe.get_doc(row).db_insert()
                frappe.db.commit()
            # Extra schemas and unassigned roles can remain; no history is deleted.
            frappe.clear_cache()
        else:
            from rehab.admin_install import ROLES
            import rehab.hooks as hooks
            assert hooks.app_home == '/rehab/12/01'
            assert hooks.add_to_apps_screen[0]['title'] == '康复系统'
            for dt in ('Rehab Admin Record', 'Rehab Admin Event', 'Rehab Admin Command'):
                assert frappe.db.exists('DocType', dt) and frappe.db.table_exists(dt)
            assert all(frappe.db.exists('Role', role) for role in ROLES)
            # Release never seeds production demonstration accounts or records.
            assert not frappe.db.exists('User', {'name': ['like', 'qa_v6_admin_20261105_%']})
        print('V6_ADMIN_PRODUCTION_' + args.action.upper() + '_OK')
    finally:
        frappe.db.rollback(); frappe.destroy()


if __name__ == '__main__':
    main()

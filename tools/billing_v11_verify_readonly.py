"""Read-only V11 runtime verification; no synthetic provider or business writes."""
import argparse
import json
from pathlib import Path

import frappe
import rehab


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--qa', action='store_true')
    args = parser.parse_args()
    site = 'test_rehab_v11_20261106' if args.qa else 'rehab.myyr.top'
    frappe.init(site)
    frappe.connect()
    frappe.set_user('Administrator')
    try:
        assert frappe.conf.db_name == ('test_rehab_v11_20261106' if args.qa else 'rehab_20261022')
        expected = '/home/zyd/frappe/operations/rehab-v11-20261106/candidate' if args.qa else '/home/zyd/frappe/rehab-bench/apps/rehab'
        assert Path(rehab.__file__).resolve().is_relative_to(expected)
        if args.qa:
            assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
        from rehab import billing_v11_api as api
        tables = ('Rehab Billing Workspace', 'Rehab Billing Workspace Event', 'Rehab Billing Workspace Operation')
        before = {dt: frappe.db.count(dt) for dt in tables}
        bootstrap = api.bootstrap()
        assert bootstrap['version'] == 'v11-billing-20261106'
        assert set(bootstrap['capabilities']['billing_modules']) == {'01', '02', '03', '04'}
        options = api.options()
        assert options['companies'] and len(options['companies']) <= 20
        checks = []
        for company in options['companies']:
            for menu in ('01', '02', '03', '04'):
                value = api.queue(menu, dict(company=company['value']), 1)
                assert isinstance(value, dict) and isinstance(value.get('rows'), list)
                checks.append(dict(menu=menu, rows=len(value['rows'])))
        assert before == {dt: frappe.db.count(dt) for dt in tables}, 'Read verification wrote financial business'
        print(json.dumps(dict(site=site, provider=options['provider']['his'], checks=checks,
                              business_unchanged=True), ensure_ascii=False))
    finally:
        frappe.db.rollback()
        frappe.destroy()


if __name__ == '__main__':
    main()

"""Exercise the pinned demo source and native catalogue APIs without stubs.

Seeded data stays persistent. Scratch mutations below are always rolled back.
"""
import argparse
from collections import Counter
from datetime import timedelta
from decimal import Decimal
import json
from pathlib import Path
from uuid import uuid4

import frappe
from frappe.utils import now_datetime


def run():
    from rehab import billing_v11_api as A, billing_v11_catalog as C, billing_v11_store as S, demo_catalog as D
    state = json.loads(Path('/tmp/REHAB_DEMO_PRICE_20261108_V1-' + frappe.local.site + '.json').read_text())
    users, company, checks = state['users'], D.COMPANY, []
    def check(label, value=True):
        assert value, label
        checks.append(label)
    def switch(user):
        frappe.set_user(user)
    def command(action, data=None, request=None):
        return A.command(action, request or str(uuid4()), dict(company=company, **(data or {})))
    def fresh(name):
        return dict(name=name, expected_modified=str(S.read(name).modified))
    def rejected(label, fn):
        key = 'demo_price_' + uuid4().hex[:12]
        frappe.db.savepoint(key)
        try:
            fn()
        except (frappe.PermissionError, frappe.ValidationError, ValueError):
            frappe.db.rollback(save_point=key)
            frappe.clear_messages()
            check(label)
            return
        raise AssertionError('Expected rejection: ' + label)
    switch(users['editor'])
    totals = {}
    for tab, minimum in [('catalog', 120), ('rehab', 60), ('tcm', 60), ('sync', 120)]:
        pages = [A.queue('03', dict(company=company, tab=tab), page) for page in (1, 2, 3)]
        check(tab + ': at least required persisted records', pages[0]['total'] >= minimum)
        check(tab + ': distinct native pagination', len({row['name'] for page in pages for row in page['rows']}) == 60)
        check(tab + ': explicitly labelled local sample', pages[0]['source_mode'] == 'Demonstration' and '非医院HIS' in pages[0]['source_label'])
        totals[tab] = pages[0]['total']
    docs = C.internal_docs(company, ['Mapping'])
    statuses = Counter(doc.status for doc in docs if doc.name in state['mappings'].values())
    check('seeded draft, pending and independently published mappings', statuses == {'Draft': 20, 'Pending Review': 20, 'Published': 80})
    sync_before = frappe.db.count(S.RECORD, dict(company=company, kind='CatalogSync'))
    operation = str(uuid4())
    no_change = command('catalog.import_preview', request=operation)
    check('no-change source retains history and creates no extra import', no_change['no_changes'] is True and frappe.db.count(S.RECORD, dict(company=company, kind='CatalogSync')) == sync_before)
    check('same source command reuses durable receipt', command('catalog.import_preview', request=operation)['operation'] == no_change['operation'])
    configured = frappe.local.conf[D.KEY]
    try:
        frappe.local.conf[D.KEY] = dict(configured, sha256='0' * 64)
        rejected('modified source bytes fail their pinned digest', lambda: command('catalog.import_preview'))
    finally:
        frappe.local.conf[D.KEY] = configured
    check('local source never activates for another company', D.provider('not-the-demo-company') is None)
    project = next(row for row in state['projects'] if row['category'] == 'Rehab' and row['index'] == 0)
    original = S.read(state['mappings'][project['code']])
    value = S.value(original)
    data = {key: value[key] for key in ('therapy_type', 'category', 'catalog_record', 'source_unit', 'units_per_charge', 'department', 'valid_from', 'valid_to', 'disabled', 'reason')}
    data.update(valid_from=str(now_datetime() + timedelta(hours=3)), reason='【演示】原生目录操作回归；非医院价格批准。')
    created = command('catalog.mapping_save', data)
    name = created['name']
    changed = dict(data, **fresh(name), reason=data['reason'] + ' 已核对单位。')
    command('catalog.mapping_save', changed)
    rejected('stale mapping cannot overwrite a newer edit', lambda: command('catalog.mapping_save', dict(data, name=name, expected_modified=created['modified'])))
    quote = A.preview('03', 'catalog.quantity', dict(name=name, amount='2', unit='次'))
    check('exact native quantity trial creates no fee', quote['writes_performed'] is False and Decimal(quote['quote']['amount']) == Decimal(value['price']) * 2)
    rejected('trial rejects a silently changed source unit', lambda: A.preview('03', 'catalog.quantity', dict(name=name, amount='2', unit='unsupported-unit')))
    rejected('author cannot select self as independent reviewer', lambda: command('catalog.mapping_submit', dict(fresh(name), reviewer=users['editor'])))
    command('catalog.mapping_submit', dict(fresh(name), reviewer=users['reviewer']))
    rejected('submitted mapping cannot be edited', lambda: command('catalog.mapping_save', dict(data, **fresh(name))))
    switch(users['reviewer'])
    command('catalog.mapping_review', dict(fresh(name), decision='return', confirmed=True, reason='【演示】退回补充来源说明。'))
    switch(users['editor'])
    command('catalog.mapping_save', dict(data, **fresh(name)))
    command('catalog.mapping_submit', dict(fresh(name), reviewer=users['reviewer']))
    switch(users['reviewer'])
    published = command('catalog.mapping_review', dict(fresh(name), decision='approve', confirmed=True, reason='【演示】独立软件样本审核，非医院正式价格。'))
    check('independent review publishes only a future version', published['status'] == 'Published' and not published['effective_now'])
    check('native history retains edit, submission, return and publication', len(C.detail(name)['events']) >= 7)
    switch(users['editor'])
    discarded = command('catalog.mapping_save', data)
    command('catalog.mapping_discard', fresh(discarded['name']))
    check('delete retains cancelled record and audit history', S.read(discarded['name']).status == 'Cancelled' and len(C.detail(discarded['name'])['events']) == 2)
    tcm = next(row for row in state['projects'] if row['category'] == 'TCM' and row['index'] == 10)
    tcm_name = state['mappings'][tcm['code']]
    switch(users['reviewer'])
    rejected('TCM price approval requires separate clinical unit review', lambda: command('catalog.mapping_review', dict(fresh(tcm_name), decision='approve', confirmed=True, reason='【演示】缺少专业审核必须拦截。')))
    switch('Administrator')
    rejected('IT administrator has no implicit price editing authority', lambda: command('catalog.import_preview'))
    switch('Guest')
    rejected('guest cannot read the catalogue', lambda: A.queue('03', dict(company=company)))
    return dict(passed=True, site=frappe.local.site, institution=company, totals=totals, seed_statuses=dict(statuses), checks=checks,
                scratch_changes_rolled_back=True, source_transport_mocked=False, hospital_his_claimed=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--site', required=True, choices=['rehab.myyr.top', 'test_rehab_adminv11_20261106'])
    args = parser.parse_args()
    frappe.init(args.site)
    frappe.connect()
    try:
        frappe.set_user('Administrator')
        result = run()
        print(json.dumps(result, ensure_ascii=False))
    finally:
        frappe.db.rollback()
        frappe.destroy()

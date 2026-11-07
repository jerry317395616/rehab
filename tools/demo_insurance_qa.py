"""Source-backed insurance QA. Scratch business mutations are rolled back."""
import argparse
import json
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import frappe


def run():
    from rehab import billing_v11_api as A, billing_v11_insurance as I, billing_v11_store as S
    from rehab.billing_v11_readcache import request as read_request
    from rehab.insurance_rules import POLICY
    from rehab.patient_portal_rules import digest
    state = json.loads(Path(frappe.get_site_path('private/files/rehab-demo-insurance/REHAB_DEMO_INSURANCE_20261108_V1-state.json')).read_text())
    company, users, checks, totals, seconds = '【演示】康复业务中心', state['users'], [], {}, {}
    def name(key): return state['objects'][key]['name']
    def check(label, condition=True):
        assert condition, label
        checks.append(label)
        print(json.dumps(dict(stage='verified',check=label)),flush=True)
    def switch(user): frappe.set_user(user)
    def fresh(value):
        doc = S.read(value)
        return dict(name=doc.name, expected=str(doc.modified))
    def command(action, value, request=None):
        return A.command(action, request or str(uuid4()), dict(company=company, **value))
    def rejected(label, fn):
        point = 'insurance_qa_' + uuid4().hex[:12]
        frappe.db.savepoint(point)
        try: fn()
        except (frappe.PermissionError, frappe.ValidationError, ValueError):
            frappe.db.rollback(save_point=point); frappe.clear_messages(); check(label)
        else: raise AssertionError('Expected rejection: ' + label)
    switch(users['officer'])
    searched=A.preview('04','insurance.checks',dict(company=company,search=name('check-current-59')))
    check('remote sample search reaches original records outside the first page', any(row['value']==name('check-current-59') for row in searched['rows']))
    for tab in ('rules', 'codes', 'exceptions', 'history', 'trials'):
        start = perf_counter()
        first = A.queue('04', dict(company=company, tab=tab), 1)
        # Each HTTP call normally gets its own transaction; release these
        # read locks too, so the independent resumable seed can keep working.
        frappe.db.rollback()
        third = A.queue('04', dict(company=company, tab=tab), 3)
        frappe.db.rollback()
        check(tab + ': at least 50 real rows and native page 3', first['total'] >= 50 and len(third['rows']) == 20 and not ({r['name'] for r in first['rows']} & {r['name'] for r in third['rows']}))
        totals[tab], seconds[tab] = first['total'], round((perf_counter()-start)/2, 3)
    detail=A.detail('04',name('workspace-rule-0'))
    check('rule detail authorizes only records tied to that exact version',detail['related'] and all(row['content']['rule']==detail['name'] for row in detail['related']))
    original_detail=A.detail('04',name('check-baseline-0'))
    check('original check history includes its current-policy recapture',any(row['name']==name('current-recheck-0') for row in original_detail['reviews']))
    frappe.db.rollback()
    current_name=name('check-current-0')
    check('current native check is fresh before a governing source edit',A.detail('04',current_name)['source_current'])
    point='insurance_source_current_cache';frappe.db.savepoint(point)
    from frappe.utils import add_to_date,get_datetime
    end=frappe.db.get_value('Rehab Treatment Task',name('task-0-0'),'ends_at')
    frappe.db.set_value('Rehab Treatment Task',name('task-0-0'),'ends_at',add_to_date(get_datetime(end),minutes=5,as_datetime=True))
    check('a new read does not reuse a prior collection after source changes',A.detail('04',current_name)['source_current'] is False)
    frappe.db.rollback(save_point=point)
    check('restored actual sources are recollected on a later read',A.detail('04',current_name)['source_current'])
    frappe.db.rollback()
    original = name('workspace-code-59')
    definition = json.loads(json.dumps(S.value(S.read(original))['definition']))
    definition['title'] = '【演示】原生医保编辑与独立审核回归'
    request = str(uuid4())
    created = command('insurance.code.save', dict(content=definition, previous=original), request)
    check('durable same-content retry reuses the business record', command('insurance.code.save', dict(content=definition, previous=original), request)['name'] == created['name'])
    draft = created['name']
    definition['title']+='（已修改）'
    definition['source_reference'] += '【演示】已核对来源关联。'
    command('insurance.code.save', dict(content=definition, **fresh(draft)))
    check('edited version name updates the list header and frozen content together',S.read(draft).title==definition['title'])
    rejected('stale edit cannot overwrite a newer version', lambda: command('insurance.code.save', dict(content=definition, name=draft, expected=created['modified'])))
    rejected('officer cannot approve their own coding', lambda: command('insurance.code.submit', dict(**fresh(draft), reviewer=users['officer'])))
    command('insurance.code.submit', dict(**fresh(draft), reviewer=users['reviewer']))
    rejected('submitted coding cannot be edited', lambda: command('insurance.code.save', dict(content=definition, **fresh(draft))))
    switch(users['reviewer'])
    command('insurance.code.review', dict(**fresh(draft), decision='return', reason='【演示】退回补充软件来源', confirmed=True))
    switch(users['officer'])
    command('insurance.code.save', dict(content=definition, **fresh(draft)))
    command('insurance.code.submit', dict(**fresh(draft), reviewer=users['reviewer']))
    switch(users['reviewer'])
    command('insurance.code.review', dict(**fresh(draft), decision='approve', reason='【演示】独立核对完成，不构成医院医保政策', confirmed=True))
    check('native return, correction and independent publication retain events', S.read(draft).status == 'Published' and len(I.detail(draft)['events']) >= 7)
    switch(users['officer'])
    cancelled = command('insurance.code.save', dict(content=definition, previous=draft))['name']
    command('insurance.code.discard', dict(**fresh(cancelled), reason='【演示】保留作废历史'))
    check('logical deletion removes draft from default query', A.queue('04', dict(company=company, tab='codes', search=cancelled))['total'] == 0)
    check('cancelled filter restores its immutable audit row', A.queue('04', dict(company=company, tab='codes', search=cancelled, status='Cancelled'))['rows'][0]['name'] == cancelled)
    published_rule = S.read(name('workspace-rule-59'))
    value = S.value(published_rule)
    definition = json.loads(json.dumps(value['definition']))
    yearly = next(r for r in definition['rules'] if r['key'] == 'yearly_units')
    yearly.update(enabled=False, ahead=dict(remaining='3'))
    created_rule = command('insurance.rule.save', dict(previous=published_rule.name, content=definition))['name']
    saved = S.value(S.read(created_rule))
    condition = next(r for r in saved['policy']['rules'] if r['key'] == 'yearly_units')
    check('native policy persists annual window, disabled rule and exact ahead threshold', condition['params']['period'] == 'CalendarYear' and condition['enabled'] is False and condition['ahead']['remaining'] == '3')
    check('rule native draft cannot silently become the active reviewed policy', frappe.db.get_value(POLICY, saved['native_policy'], 'status') == 'Draft' and I.activation(definition)['replaces'] == value['native_policy'])
    wrong = dict(definition, jurisdiction='【演示】未绑定地区')
    rejected('selected institution scope must explicitly bind this payer and region', lambda: command('insurance.rule.save', dict(content=wrong)))
    rejected('selected frame company cannot change an original operation', lambda: A.command('insurance.rule.discard', str(uuid4()), dict(company='not-the-demo-company', **fresh(created_rule), reason='【演示】越界应拦截')))
    command('insurance.rule.discard', dict(**fresh(created_rule), reason='【演示】作废未发布规则'))
    check('rule discard preserves an unpublished native draft', frappe.db.get_value(POLICY, saved['native_policy'], 'status') == 'Draft')
    rejected('cancelled rule cannot be submitted', lambda: command('insurance.rule.submit', dict(**fresh(created_rule), reviewer=users['reviewer'], trial=name('workspace-rule-59-trial'))))
    with read_request():
        I.activation(value['definition'], False)
        switch('Guest')
        rejected('read cache never transfers source authority to another actor', lambda: I.activation(value['definition'], False))
    switch(users['officer'])
    scope = name('scope')
    point = 'tamper_scope_digest'; frappe.db.savepoint(point)
    frappe.db.set_value('Rehab Insurance Scope', scope, 'source_digest', '0'*64, update_modified=False)
    rejected('new read rechecks the stored source digest after earlier cached reads', lambda: I.activation(value['definition']))
    frappe.db.rollback(save_point=point)
    check('current legitimate binding remains readable after rejected tamper', I.activation(value['definition'])['family'] == value['activation']['family'])
    rejected('invalid exception status is rejected rather than ignored', lambda: A.queue('04', dict(company=company, tab='exceptions', status='Published')))
    check('exception status filter actually selects matching risks', A.queue('04', dict(company=company, tab='exceptions', status='Blocked'))['total'] == 0)
    switch(users['reviewer'])
    original_check = name('check-baseline-0')
    original_digest = frappe.db.get_value('Rehab Insurance Check', original_check, 'payload_digest')
    result = command('insurance.exception.current_check', dict(check=original_check))
    recapture = S.value(S.read(result['name']))
    check('current-policy recheck captures a distinct immutable native result', recapture['mode'] == 'CurrentPolicy' and recapture['check'] != original_check and recapture['original_check'] == original_check and not recapture['billing_authorized'])
    check('current-policy recapture keeps the original result untouched', frappe.db.get_value('Rehab Insurance Check', original_check, 'payload_digest') == original_digest)
    check('all source condition snapshots retain their canonical digest', digest(value) == published_rule.content_digest)
    switch('Guest')
    rejected('guest cannot list the insurance workspace', lambda: A.queue('04', dict(company=company, tab='rules')))
    return dict(passed=True, site=frappe.local.site, totals=totals, seconds=seconds, checks=checks, scratch_changes_rolled_back=True, hospital_payer_or_CA_claimed=False)


def verify_evidence():
    import hashlib
    from io import BytesIO
    from pypdf import PdfReader
    from rehab import billing_v11_files as files,billing_v11_store as S
    from rehab.billing_v11_readcache import request as read_request
    state=json.loads(Path(frappe.get_site_path('private/files/rehab-demo-insurance/REHAB_DEMO_INSURANCE_20261108_V1-state.json')).read_text())
    frappe.set_user(state['users']['reviewer']);verified=0
    for index in range(60):
        with read_request():
            for prefix in ('trial-evidence','exception-evidence'):
                file=files.authorized_file(state['objects'][f'{prefix}-{index}']['name'])
                content=file.get_content();assert isinstance(content,bytes) and file.is_private
                evidence=S.value(S.read(file.attached_to_name))
                assert hashlib.sha256(content).hexdigest()==evidence['sha256']
                reader=PdfReader(BytesIO(content));assert len(reader.pages)==1
                text=reader.pages[0].extract_text()
                assert '【演示】' in text and state['objects'][f'check-current-{index}']['name'] in text and '不授权' in text
                verified+=1
            review=S.value(S.read(state['objects'][f'exception-review-{index}']['name']))
            assert review['conclusion']=='MaintainBlock' and review['billing_authorized'] is False
        frappe.db.rollback()
        if index%10==9:print(json.dumps(dict(stage='verified_private_evidence',software_cases=index+1,files=verified)),flush=True)
    return dict(passed=True,site=frappe.local.site,actual_files_verified=verified,hashes_and_original_sources_verified=True,passive_single_page_pdfs_verified=True,source_bound_review_annotations=60)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--site', required=True, choices=['test_rehab_adminv11_20261106','rehab.myyr.top']);parser.add_argument('--evidence',action='store_true');args=parser.parse_args()
    frappe.init(args.site); frappe.connect()
    try:
        frappe.set_user('Administrator'); print(json.dumps(verify_evidence() if args.evidence else run(), ensure_ascii=False), flush=True)
    finally: frappe.db.rollback(); frappe.destroy()

"""Synthetic version boundaries, never Xi'an policy or payable thresholds."""
import copy,unittest
from rehab.insurance_batch_rules import compile_batch
from rehab.insurance_v2_rules import evaluate_v2
from test_insurance_v2_rules import policy,service,facts


def proposal(name='A',version='P1',on='2026-10-25',edit=None):
    p=policy(stage='Schedule');p['rules'][0]['params']['maximum']='1'
    f=facts([service(name,start=on+' 10:00:00',planned=True)],stage='Schedule')
    i=dict(doctype='Rehab Treatment Task',name=name,native_name=name,original_version='TEST_VERSION',data=dict(company=p['company'],patient='TEST_PATIENT',starts_at=on+' 10:00:00'))
    v=dict(schema='rehab-insurance-action-v1',company=p['company'],patient='TEST_PATIENT',actor='TEST_ACTOR',stage='Schedule',clock=f['clock'],history_scope='LocalOnly',control=dict(name='CONTROL',content_digest='TEST',source_digest='TEST'),intent=i,policies=[dict(name=version,content_digest='TEST_CONTENT_'+version,source_digest='TEST_SOURCE_'+version)],policy_content=p,facts=f,evidence=dict(records={'TEST':[]}),routes=[dict(order='ORDER_'+name)],qualifications=[],resolved_exclusions=[],unresolved_issues=[])
    if edit:edit(v)
    v['result']=evaluate_v2(v['policy_content'],v['facts'])
    return name,dict(value=v)


class BatchVersionContracts(unittest.TestCase):
    def test_encounter_group_counts_calendar_peer_only_in_same_native_visit(self):
        def scoped(v,name='VISIT_A'):
            for e in v['facts']['current']:
                e['encounter']=dict(doctype='Patient Encounter',name=name,company='TEST_COMPANY',patient='TEST_PATIENT')
        def encounter(v):
            scoped(v);v['policy_content']['rules'][0]['params']['period']='Encounter'
        a=proposal(edit=encounter);b=proposal('B','P2',edit=scoped)
        result=compile_batch([a,b]);self.assertEqual(result['A']['value']['result']['status'],'Blocked')
        b=proposal('B','P2',edit=lambda v:scoped(v,'VISIT_B'))
        result=compile_batch([a,b]);self.assertEqual(result['A']['value']['result']['status'],'Pass')
        self.assertEqual(result['B']['value']['result']['status'],'Blocked')
    def test_encounter_batch_does_not_guess_identity_for_a_missing_peer(self):
        def encounter(v):
            v['policy_content']['rules'][0]['params']['period']='Encounter'
            v['facts']['current'][0]['encounter']=dict(doctype='Patient Encounter',name='VISIT_A',company='TEST_COMPANY',patient='TEST_PATIENT')
        result=compile_batch([proposal(edit=encounter),proposal('B','P2')])
        self.assertEqual(result['A']['value']['result']['status'],'Blocked')
        self.assertTrue(any(r['status']=='Unknown' for r in result['A']['value']['result']['findings']))
    def test_every_peer_counts_even_when_plans_are_excluded(self):
        a,b=proposal(),proposal('B',version='P2');before=copy.deepcopy([a,b]);r=compile_batch([a,b]);self.assertEqual([a,b],before)
        for name in ('A','B'):
            v=r[name]['value'];self.assertEqual(v['result']['status'],'Blocked');self.assertEqual(v['result']['applied_checks'],1);self.assertEqual(v['result']['findings'][-1]['observed'],'2');self.assertEqual(len(v['intent']['batch']),2);self.assertEqual(len(v['facts']['current']),2);self.assertEqual(len(v['policies']),2)
            self.assertEqual(v['batch_context']['target_ids'],['service:'+name]);self.assertEqual(v['batch_context']['target_intent_count'],1)
    def test_boundary_dates_use_own_policy_without_rejecting_peer_date(self):
        def first(v):v['policy_content']['valid_to']='2026-10-25'
        def second(v):v['policy_content']['valid_from']='2026-10-26'
        r=compile_batch([proposal(edit=first),proposal('B','P2','2026-10-26',second)])
        self.assertTrue(all(x['value']['result']['status']=='Pass' for x in r.values()))
    def test_new_version_rolling_window_includes_previous_version_current_peer(self):
        def second(v):
            v['policy_content']['valid_from']='2026-10-26';v['policy_content']['rules'][0]['params'].update(period='RollingCalendarDays',days=2)
        r=compile_batch([proposal(),proposal('B','P2','2026-10-26',second)]);self.assertEqual(r['A']['value']['result']['status'],'Pass');self.assertEqual(r['B']['value']['result']['status'],'Blocked');self.assertEqual(r['B']['value']['result']['findings'][-1]['observed'],'2')
    def test_same_version_peers_share_one_result(self):
        r=compile_batch([proposal(),proposal('B')]);self.assertIs(r['A'],r['B']);self.assertEqual(r['A']['value']['result']['applied_checks'],2)
    def test_distinct_versions_keep_distinct_results_and_exact_targets(self):
        r=compile_batch([proposal(),proposal('B','P2')]);self.assertNotEqual(r['A']['fingerprint'],r['B']['fingerprint'])
        for name in r:self.assertEqual({f['entry'] for f in r[name]['value']['result']['findings']},{'service:'+name})
    def test_peer_edit_invalidates_every_group_fingerprint(self):
        original=compile_batch([proposal(),proposal('B','P2')])
        def edit(v):v['intent']['data']['reason']='TEST changed peer'
        changed=compile_batch([proposal(),proposal('B','P2',edit=edit)])
        for name in original:self.assertNotEqual(original[name]['fingerprint'],changed[name]['fingerprint'])
    def test_peer_policy_digest_edit_invalidates_every_group_fingerprint(self):
        original=compile_batch([proposal(),proposal('B','P2')])
        def edit(v):v['policies'][0]['source_digest']='TEST_NEW_SOURCE'
        changed=compile_batch([proposal(),proposal('B','P2',edit=edit)])
        for name in original:self.assertNotEqual(original[name]['fingerprint'],changed[name]['fingerprint'])
    def test_source_order_does_not_change_groups_or_receipts(self):
        a,b=proposal(),proposal('B','P2');self.assertEqual(compile_batch([a,b]),compile_batch([b,a]))
    def test_single_source_preserves_standalone_fingerprint(self):
        from rehab.insurance_action_rules import fingerprint
        a=proposal();r=compile_batch([a])['A'];self.assertEqual(r['value'],a[1]['value']);self.assertEqual(r['fingerprint'],fingerprint(a[1]['value']));self.assertNotIn('batch_context',r['value'])
    def test_duplicate_operation_is_never_double_counted(self):
        a=proposal();self.assertRaises(ValueError,compile_batch,[a,a]);b=proposal('B');b[1]['value']['intent']['native_name']='A';self.assertRaises(ValueError,compile_batch,[a,b])
    def test_changed_patient_snapshot_is_not_discarded(self):
        self.assertRaises(ValueError,compile_batch,[proposal(),proposal('B','P2',edit=lambda v:v['evidence'].update(changed=True))])
    def test_changed_control_actor_stage_day_or_scope_is_not_combined(self):
        for change in (dict(actor='OTHER'),dict(stage='Execution'),dict(clock='2026-10-26 00:00:00'),dict(history_scope='OTHER'),dict(control={'name':'OTHER'})):
            self.assertRaises(ValueError,compile_batch,[proposal(),proposal('B','P2',edit=lambda v:v.update(change))])
    def test_different_payer_jurisdiction_or_timezone_requires_explicit_basis(self):
        for key in ('payor','jurisdiction','time_zone'):
            self.assertRaises(ValueError,compile_batch,[proposal(),proposal('B','P2',edit=lambda v:v['facts'].update({key:'OTHER'}))])
    def test_mixed_self_pay_is_not_assumed_to_share_counting_basis(self):
        def selfpay(v):v.update(facts=None,evidence=None,policies=[],result=dict(status='Self Pay'))
        a=proposal();b=proposal('B');selfpay(b[1]['value']);self.assertRaises(ValueError,compile_batch,[a,b])
    def test_entire_self_pay_batch_keeps_explicit_classification(self):
        rows=[proposal(),proposal('B')]
        for _,r in rows:r['value'].update(facts=None,evidence=None,policies=[],result=dict(status='Self Pay'))
        r=compile_batch(rows);self.assertIs(r['A'],r['B']);self.assertEqual(r['A']['value']['result']['status'],'Self Pay');self.assertEqual(r['A']['value']['batch_context']['target_ids'],[])
    def test_same_policy_different_frozen_content_is_rejected(self):
        self.assertRaises(ValueError,compile_batch,[proposal(),proposal('B',edit=lambda v:v['policy_content'].update(title='TEST_CHANGED'))])
    def test_conflicting_policy_reference_is_rejected(self):
        self.assertRaises(ValueError,compile_batch,[proposal(),proposal('B',edit=lambda v:v['policies'][0].update(content_digest='CHANGED'))])
    def test_unreplaced_history_cannot_be_lost_in_first_source(self):
        self.assertRaises(ValueError,compile_batch,[proposal(),proposal('B',edit=lambda v:v['facts']['history'].append(service('old')))])
    def test_original_peer_is_replaced_once_in_cumulative_history(self):
        a,b=proposal(),proposal('B');a[1]['value']['facts']['history']=[service('B',planned=True)];b[1]['value']['facts']['history']=[service('A',planned=True)]
        r=compile_batch([a,b]);self.assertEqual(r['A']['value']['result']['findings'][-1]['observed'],'2')
    def test_any_same_policy_incomplete_history_remains_unknown(self):
        r=compile_batch([proposal(),proposal('B',edit=lambda v:v['facts'].update(history_complete=False))]);self.assertEqual(r['A']['value']['result']['status'],'Blocked');self.assertFalse(r['A']['value']['facts']['history_complete'])
    def test_cross_version_non_schedule_batch_remains_explicitly_unsupported(self):
        rows=[proposal(),proposal('B','P2')]
        for _,r in rows:r['value']['stage']='Billing'
        self.assertRaises(ValueError,compile_batch,rows)
    def test_limit_is_enforced_before_partial_result(self):self.assertRaises(ValueError,compile_batch,[proposal(str(n)) for n in range(101)])


class ScopedEngineContracts(unittest.TestCase):
    def test_missing_peer_mapping_inside_period_blocks_own_target(self):
        p=policy(stage='Schedule');f=facts([service('A',planned=True),service('B','unknown',planned=True)],stage='Schedule');r=evaluate_v2(p,f,['service:A']);self.assertEqual(r['status'],'Blocked');self.assertTrue(any(x['status']=='Unknown' for x in r['findings']))
    def test_missing_peer_mapping_outside_period_is_not_required_by_day_count(self):
        p=policy(stage='Schedule');f=facts([service('A',planned=True),service('B','unknown',start='2026-10-26 10:00:00',planned=True)],stage='Schedule');self.assertEqual(evaluate_v2(p,f,['service:A'])['status'],'Pass')
    def test_invalid_or_empty_target_subset_cannot_pass(self):
        for targets in ([],['MISSING'],['service:current','service:current'],'service:current',[{}]):
            self.assertEqual(evaluate_v2(policy(),facts(),targets)['status'],'Blocked')
    def test_default_engine_still_checks_every_current_event(self):
        p=policy(stage='Schedule');p['valid_to']='2026-10-25';f=facts([service('A',planned=True),service('B',start='2026-10-26 10:00:00',planned=True)],stage='Schedule');self.assertEqual(evaluate_v2(p,f)['status'],'Blocked');self.assertEqual(evaluate_v2(p,f,['service:A'])['status'],'Pass')
    def test_scoped_result_keeps_every_other_current_in_gap_rule(self):
        p=policy('min_gap',stage='Schedule',params=dict(minutes=60,include_planned=False,gap_basis='EndToStart'));f=facts([service('A',planned=True),service('B',start='2026-10-25 10:30:00',planned=True)],stage='Schedule');r=evaluate_v2(p,f,['service:A']);self.assertEqual(r['status'],'Blocked');self.assertEqual(r['applied_checks'],1)
    def test_structurally_invalid_peer_never_disappears(self):
        p=policy(stage='Schedule');f=facts([service('A',planned=True),service('B',minutes=0,planned=True)],stage='Schedule');self.assertEqual(evaluate_v2(p,f,['service:A'])['status'],'Blocked')


if __name__=='__main__':unittest.main()

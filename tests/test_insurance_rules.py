"""Synthetic logic contracts only; none of these values are actual payer policy."""
import copy
import unittest
import json
from pathlib import Path
from rehab.insurance_rules import normalize_policy,normalize_credential,evaluate,period_window,in_period,decimal


def catalog(k='a',basis='Session',factor='1'):
    return dict(key=k,therapy_type='TEST_THERAPY_'+k,item_code='TEST_ITEM_'+k,code_system='TEST_CODE_SYSTEM',code_value='TEST_CODE_'+k,unit='TEST_UNIT',unit_basis=basis,units_per_basis=factor,care_settings=['Outpatient'])


def policy(kind='max_units',params=None,**overrides):
    p=dict(schema='rehab-insurance-policy-v1',title='TEST synthetic contract',company='TEST_COMPANY',payor='TEST_PAYOR',jurisdiction='TEST_SCOPE',source_reference='TEST explicit synthetic inputs; not real insurance guidance',valid_from='2026-01-01',valid_to='2026-12-31',review_due_on='2026-12-01',catalog=[catalog('a'),catalog('b')],rules=[dict(key='test_rule',title='TEST condition',kind=kind,entries=['a','b'],stages=['Billing'],severity='Block',params=params or dict(period='CalendarDay',time_basis='Service',include_planned=False,maximum='2'))])
    p.update(overrides);return p


def event(name='now',k='a',at='2026-10-25 10:00:00',**overrides):
    d=dict(id=name,therapy_type='TEST_THERAPY_'+k,item_code='TEST_ITEM_'+k,care_setting='Outpatient',department='TEST_DEPARTMENT',service_at=at,posting_at=at,sessions='1',minutes='30',quantity='1',amount='0.10',currency='TST',planned=False,actors={})
    d.update(overrides);return d


def facts(current=None,history=None,**overrides):
    d=dict(company='TEST_COMPANY',payor='TEST_PAYOR',jurisdiction='TEST_SCOPE',stage='Billing',clock='2026-10-25 10:00:00',history_complete=True,current=current or [event()],history=history or [])
    d.update(overrides);return d


class InsurancePolicyContracts(unittest.TestCase):
    def test_credential_does_not_invent_verification_evidence_or_expiry(self):
        v=dict(schema='rehab-insurance-credential-v1',company='TEST_COMPANY',practitioner='TEST_PROVIDER',qualification_code='TEST_LICENSE',verification_reference='TEST manually checked evidence',valid_from='2026-01-01',valid_to='2026-12-31')
        self.assertEqual(normalize_credential(v),v)
        for changes in ({'verification_reference':''},{'valid_to':''},{'valid_to':'2025-12-31'},{'verified':True}):
            self.assertRaises(ValueError,normalize_credential,{**v,**changes})

    def test_own_evidence_has_no_generic_roles_or_native_schema_changes(self):
        root=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype'
        for slug in ('rehab_insurance_policy','rehab_insurance_credential','rehab_insurance_event'):
            value=json.loads((root/slug/(slug+'.json')).read_text(encoding='utf-8'))
            self.assertEqual(value['permissions'],[]);self.assertFalse(value['allow_rename'])
            self.assertTrue(all(r['read_only'] for r in value['fields']))

    def test_normalized_mapping_is_a_fresh_value_with_explicit_links(self):
        p=policy();n=normalize_policy(p);self.assertEqual(n,p);n['catalog'][0]['unit']='OTHER'
        self.assertEqual(p['catalog'][0]['unit'],'TEST_UNIT')

    def test_arbitrary_expressions_and_unrecognized_fields_are_rejected(self):
        for change in ({'evaluate':'__import__("os")'}, {'source_reference':''}, {'jurisdiction':''}, {'payor':''}):
            with self.subTest(change=change),self.assertRaises(ValueError):normalize_policy(policy(**change))
        p=policy();p['rules'][0]['kind']='python';self.assertRaises(ValueError,normalize_policy,p)
        p=policy();p['rules'][0]['params']['sql']='select 1';self.assertRaises(ValueError,normalize_policy,p)

    def test_ambiguous_native_therapy_item_mapping_and_duplicate_keys_rejected(self):
        for mutate in (lambda p:p['catalog'].append(copy.deepcopy(p['catalog'][0])),lambda p:p['catalog'][1].update(therapy_type='TEST_THERAPY_a',item_code='TEST_ITEM_a'),lambda p:p['rules'].append(copy.deepcopy(p['rules'][0]))):
            p=policy();mutate(p);self.assertRaises(ValueError,normalize_policy,p)

    def test_qualification_and_combination_modes_are_explicit(self):
        for p in (policy('qualification',dict(roles=['requester'],codes=['TEST_LICENSE'],match='guess')),policy('combination',dict(period='CalendarDay',time_basis='Service',include_planned=False,mode='maybe'))):
            self.assertRaises(ValueError,normalize_policy,p)

    def test_dates_and_review_do_not_invent_a_valid_policy(self):
        for changes in ({'valid_from':'2027-01-01'},{'valid_to':'2025-01-01'},{'review_due_on':'2025-12-31'},{'review_due_on':''},{'valid_from':'2026-1-1'}):
            self.assertRaises(ValueError,normalize_policy,policy(**changes))

    def test_string_booleans_and_unsafe_numeric_values_rejected(self):
        for value in ('true',1,None):
            p=policy();p['rules'][0]['params']['include_planned']=value;self.assertRaises(ValueError,normalize_policy,p)
        for value in (True,1.1,'NaN','Infinity','-1','0.000000001'):
            self.assertRaises(ValueError,decimal,value)
        p=policy();p['catalog'][0]['units_per_basis']='0';self.assertRaises(ValueError,normalize_policy,p)
        self.assertEqual(str(decimal('0.100000000000')),'0.100000000000')

    def test_week_start_is_not_silently_assumed(self):
        p=policy();p['rules'][0]['params']['period']='CalendarWeek';self.assertRaises(ValueError,normalize_policy,p)
        p['rules'][0]['params']['week_starts_on']=6;normalize_policy(p)
        self.assertTrue(in_period(p['rules'][0]['params'],'2026-10-25 00:00:00','2026-10-26 10:00:00'))
        self.assertFalse(in_period(p['rules'][0]['params'],'2026-10-24 23:59:59','2026-10-26 10:00:00'))

    def test_amount_limits_require_actual_billing_and_no_planned_prices(self):
        base=dict(period='CalendarDay',time_basis='Posting',include_planned=False,maximum='1',currency='TST')
        p=policy('max_amount',base);normalize_policy(p)
        p['rules'][0]['stages']=['Order'];self.assertRaises(ValueError,normalize_policy,p)
        base['include_planned']=True;self.assertRaises(ValueError,normalize_policy,policy('max_amount',base))


class InsuranceEvaluation(unittest.TestCase):
    def result(self,p=None,f=None):return evaluate(p or policy(),f or facts())
    def test_threshold_is_inclusive_and_excess_is_blocked(self):
        self.assertEqual(self.result(f=facts(history=[event('h')]))['status'],'Pass')
        self.assertEqual(self.result(f=facts(history=[event('h'),event('h2')]))['status'],'Blocked')

    def test_warning_preserves_risk_and_is_not_a_clean_compliance_result(self):
        p=policy();p['rules'][0]['severity']='Warn'
        r=self.result(p,facts(history=[event('h'),event('h2')]))
        self.assertEqual(r['status'],'Risk');self.assertFalse(r['can_declare_compliant'])

    def test_missing_history_scope_never_becomes_zero(self):
        r=self.result(f=facts(history_complete=False));self.assertEqual(r['status'],'Blocked')
        self.assertTrue(any(x['status']=='Unknown' for x in r['findings']))
        self.assertEqual(self.result(f=facts(history_complete='true'))['status'],'Blocked')

    def test_wrong_company_payor_jurisdiction_and_expired_review_block(self):
        for changes in ({'company':'OTHER'},{'payor':'OTHER'},{'jurisdiction':'OTHER'},{'clock':'2026-12-02 00:00:00'},{'clock':'2025-12-31 23:59:59'}):
            self.assertEqual(self.result(f=facts(**changes))['status'],'Blocked')

    def test_unmapped_current_service_is_unknown_not_eligible(self):
        r=self.result(f=facts(current=[event(k='foreign')]))
        self.assertEqual(r['status'],'Blocked');self.assertFalse(r['can_declare_compliant'])

    def test_unmapped_historical_rehab_source_cannot_disappear_from_counts(self):
        self.assertEqual(self.result(f=facts(history=[event('foreign','missing')]))['status'],'Blocked')

    def test_catalog_care_setting_is_checked(self):
        self.assertEqual(self.result(f=facts(current=[event(care_setting='Bedside')]))['status'],'Blocked')

    def test_duplicate_original_events_are_rejected(self):
        self.assertEqual(self.result(f=facts(history=[event('x'),event('x')]))['status'],'Blocked')

    def test_current_service_revalidation_does_not_count_it_twice(self):
        self.assertEqual(self.result(f=facts(history=[event('now'),event('old')]))['status'],'Pass')

    def test_current_proposal_counts_even_if_other_plans_excluded(self):
        p=policy();p['rules'][0]['params']['maximum']='1';p['rules'][0]['stages']=['Schedule']
        r=self.result(p,facts(current=[event(planned=True)],history=[event('actual')],stage='Schedule'))
        self.assertEqual(r['status'],'Blocked')

    def test_other_plan_inclusion_is_explicit(self):
        p=policy();p['rules'][0]['params']['maximum']='1';f=facts(history=[event('planned',planned=True)])
        self.assertEqual(self.result(p,f)['status'],'Pass')
        p['rules'][0]['params']['include_planned']=True;self.assertEqual(self.result(p,f)['status'],'Blocked')

    def test_calendar_day_excludes_next_midnight(self):
        self.assertEqual(self.result(f=facts(history=[event('n',at='2026-10-26 00:00:00'),event('p',at='2026-10-24 23:59:59')]))['status'],'Pass')

    def test_rolling_interval_has_explicit_open_left_boundary(self):
        p=policy();q=p['rules'][0]['params'];q.update(period='RollingDays',days=1,maximum='1')
        self.assertEqual(self.result(p,facts(history=[event('boundary',at='2026-10-24 10:00:00')]))['status'],'Pass')
        self.assertEqual(self.result(p,facts(history=[event('inside',at='2026-10-24 10:00:00.000001')]))['status'],'Blocked')

    def test_month_transition_and_leap_day(self):
        q=dict(period='CalendarMonth',time_basis='Service',include_planned=False)
        self.assertTrue(in_period(q,'2028-02-29 23:59:59','2028-02-01 00:00:00'))
        self.assertFalse(in_period(q,'2028-03-01 00:00:00','2028-02-01 00:00:00'))
        a,b,_=period_window(q,'2026-12-31 12:00:00');self.assertEqual(str(b),'2027-01-01 00:00:00')

    def test_minute_conversion_and_missing_duration(self):
        p=policy();p['catalog'][0]=catalog('a','Minute','0.5');p['rules'][0]['params']['maximum']='15'
        self.assertEqual(self.result(p)['status'],'Pass')
        self.assertEqual(self.result(p,facts(current=[event(minutes=None)]))['status'],'Blocked')

    def test_zero_actual_units_do_not_create_false_pass(self):
        self.assertEqual(self.result(f=facts(current=[event(sessions='0')]))['status'],'Blocked')

    def test_exact_decimal_money_and_currency(self):
        p=policy('max_amount',dict(period='CalendarDay',time_basis='Posting',include_planned=False,maximum='0.30',currency='TST'))
        r=self.result(p,facts(current=[event(amount='0.20')],history=[event('old',amount='0.10')]))
        self.assertEqual(r['status'],'Pass');self.assertEqual(r['findings'][-1]['observed'],'0.3')
        self.assertEqual(self.result(p,facts(current=[event(currency='OTH')]))['status'],'Blocked')
        self.assertEqual(self.result(p,facts(current=[event(amount=None)]))['status'],'Blocked')

    def test_unrelated_decimal_context_cannot_round_financial_evidence(self):
        from decimal import localcontext
        p=policy('max_amount',dict(period='CalendarDay',time_basis='Posting',include_planned=False,maximum='100000000000.02',currency='TST'))
        with localcontext() as c:
            c.prec=4
            r=self.result(p,facts(current=[event(amount='100000000000.01')],history=[event('old',amount='0.01')]))
        self.assertEqual(r['status'],'Pass');self.assertEqual(r['findings'][-1]['observed'],'100000000000.02')

    def test_posting_time_is_not_guessed_from_service_time(self):
        p=policy('max_amount',dict(period='CalendarDay',time_basis='Posting',include_planned=False,maximum='1',currency='TST'))
        self.assertEqual(self.result(p,facts(current=[event(posting_at=None)]))['status'],'Blocked')

    def test_qualification_uses_verified_source_not_a_role_name(self):
        p=policy('qualification',dict(roles=['requester'],codes=['TEST_LICENSE'],match='All'))
        self.assertEqual(self.result(p)['status'],'Blocked')
        a={'requester':dict(active=True,complete=True,qualification_codes=['Physician'])}
        self.assertEqual(self.result(p,facts(current=[event(actors=a)]))['status'],'Blocked')
        a['requester']['qualification_codes']=['TEST_LICENSE'];self.assertEqual(self.result(p,facts(current=[event(actors=a)]))['status'],'Pass')
        a['requester']['complete']=False;self.assertEqual(self.result(p,facts(current=[event(actors=a)]))['status'],'Blocked')

    def test_inactive_native_practitioner_is_not_qualified(self):
        p=policy('qualification',dict(roles=['requester'],codes=['TEST_LICENSE'],match='Any'))
        a={'requester':dict(active=False,complete=True,qualification_codes=['TEST_LICENSE'])}
        self.assertEqual(self.result(p,facts(current=[event(actors=a)]))['status'],'Blocked')

    def test_department_uses_actual_source(self):
        p=policy('department',dict(departments=['TEST_OTHER']))
        self.assertEqual(self.result(p)['status'],'Blocked')

    def test_minimum_gap_boundary_and_proposed_items(self):
        p=policy('min_gap',dict(minutes=60,include_planned=False))
        self.assertEqual(self.result(p,facts(history=[event('old',at='2026-10-25 09:00:00')]))['status'],'Pass')
        p['rules'][0]['stages']=['Schedule']
        self.assertEqual(self.result(p,facts(current=[event('a'),event('b',at='2026-10-25 10:30:00')],stage='Schedule'))['status'],'Blocked')

    def test_historical_service_can_use_a_currently_reviewed_historical_version(self):
        p=policy(review_due_on='2027-02-01')
        r=self.result(p,facts(current=[event(at='2026-12-31 10:00:00',posting_at='2027-01-02 00:00:00')],clock='2027-01-02 10:00:00'))
        self.assertEqual(r['status'],'Pass')

    def test_current_review_cannot_authorize_service_outside_policy_dates(self):
        p=policy(review_due_on='2027-02-01')
        self.assertEqual(self.result(p,facts(current=[event(at='2027-01-01 10:00:00')],clock='2027-01-02 10:00:00'))['status'],'Blocked')

    def test_future_or_planned_actual_billing_is_not_a_compliance_pass(self):
        for e in (event(at='2026-10-25 10:00:00.000001'),event(planned=True)):
            self.assertEqual(self.result(f=facts(current=[e]))['status'],'Blocked')

    def test_forbidden_combination_checks_entire_current_document(self):
        p=policy('combination',dict(period='CalendarDay',time_basis='Service',include_planned=False,mode='AllTogether'))
        self.assertEqual(self.result(p)['status'],'Pass')
        self.assertEqual(self.result(p,facts(current=[event('a','a'),event('b','b')]))['status'],'Blocked')

    def test_no_applicable_rule_is_not_a_compliance_pass(self):
        p=policy();p['rules'][0]['stages']=['Execution'];r=self.result(p)
        self.assertEqual(r['status'],'NotAssessed');self.assertFalse(r['can_declare_compliant'])

    def test_aware_or_malformed_time_is_not_guessed(self):
        for value in ('2026-10-25T10:00:00+08:00',None,'now'):
            self.assertEqual(self.result(f=facts(clock=value))['status'],'Blocked')

    def test_large_online_workload_does_not_silently_sample(self):
        p=policy();p['rules']=[{**copy.deepcopy(p['rules'][0]),'key':'rule_'+str(i)} for i in range(100)]
        f=facts(current=[event('c'+str(i)) for i in range(100)],history=[event('h'+str(i)) for i in range(1000)])
        r=self.result(p,f);self.assertEqual(r['status'],'Blocked')
        self.assertTrue(any('后台核验' in x['message'] for x in r['findings']))


if __name__=='__main__':unittest.main()

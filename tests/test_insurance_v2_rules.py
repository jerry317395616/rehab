"""Synthetic contracts, never Xi'an policy thresholds or payable benefits."""
import copy
import unittest
from datetime import datetime,timedelta
from decimal import localcontext
from rehab.insurance_rules import normalize_policy,evaluate


def policy(kind='max_units',basis='Session',params=None,stage='Billing'):
    catalog=[dict(key=k,therapy_type='TEST_THERAPY_'+k,item_code='TEST_ITEM_'+k,code_system='TEST_SYSTEM',code_value='TEST_CODE_'+k,unit='TEST_UNIT',unit_basis=basis,units_per_basis='1',source_uom='TEST_UOM',care_settings=['Outpatient']) for k in ('a','b')]
    q=dict(period='CalendarDay',time_basis='Service',include_planned=False,maximum='2',financial_basis='GrossDebits' if basis=='InvoiceQuantity' else 'NotApplicable')
    p=dict(schema='rehab-insurance-policy-v2',title='TEST synthetic explicit measures',company='TEST_COMPANY',payor='TEST_PAYOR',jurisdiction='TEST_SCOPE',source_reference='TEST only; not an actual payer policy',valid_from='2026-01-01',valid_to='2026-12-31',review_due_on='2026-12-01',excluded_items=[],catalog=catalog,rules=[dict(key='test_rule',title='TEST condition',kind=kind,entries=['a','b'],stages=[stage],severity='Block',params=q if params is None else params)])
    return p


def service(name='current',k='a',start='2026-10-25 10:00:00',minutes=30,**changes):
    d=dict(id='service:'+name,occurrence='session:'+name,domain='Service',therapy_type='TEST_THERAPY_'+k,item_code='TEST_ITEM_'+k,care_setting='Outpatient',department='TEST_DEPT',service_at=start,service_precision='Exact',ends_at=str(datetime.fromisoformat(start)+timedelta(minutes=minutes)),posting_date=None,planned=False,sessions='1',minutes=str(minutes),quantity=None,quantity_uom=None,net_amount=None,insurance_amount=None,currency=None,direction=None,order_sessions=None,actors={})
    d.update(changes);return d


def charge(name='current',k='a',qty='1',net='100',insurance='60',occurrence=None,**changes):
    d=service(name,k);d.update(id='charge:'+name,occurrence=occurrence or 'session:'+name,domain='Charge',sessions=None,minutes=None,quantity=qty,quantity_uom='TEST_UOM',net_amount=net,insurance_amount=insurance,currency='TST',direction='Debit',posting_date='2026-10-25');d.update(changes);return d


def credit(name='refund',original='old',**changes):return charge(name,qty='-1',net='-100',insurance='-60',occurrence='session:'+original,direction='Credit',**changes)


def facts(current=None,history=None,**changes):
    d=dict(schema='rehab-insurance-facts-v2',company='TEST_COMPANY',payor='TEST_PAYOR',jurisdiction='TEST_SCOPE',stage='Billing',clock='2026-10-25 12:00:00',time_zone='Asia/Shanghai',history_complete=True,current=[service()] if current is None else current,history=[] if history is None else history);d.update(changes);return d


def money(basis='GrossDebits',amount='LineNetAmount',maximum='100',**changes):
    q=dict(period='CalendarDay',time_basis='Posting',include_planned=False,maximum=maximum,currency='TST',financial_basis=basis,amount_basis=amount);q.update(changes);return policy('max_amount',params=q)


def combination(presence='PerformedServices',**changes):
    q=dict(period='CalendarDay',time_basis='Service',include_planned=False,mode='AllTogether',presence_basis=presence);q.update(changes);return policy('combination',params=q)


class ExplicitMeasures(unittest.TestCase):
    def result(self,p=None,f=None):return evaluate(p or policy(),f or facts())
    def observed(self,r):return r['findings'][-1]['observed']
    def test_microsecond_minutes_use_timestamps_and_exact_aggregate_comparison(self):
        p=policy(basis='Minute');p['rules'][0]['params']['maximum']='2'
        rows=[service(str(i),start=f'2026-10-25 10:0{i}:00',minutes=0.666666667) for i in range(3)]
        r=self.result(p,facts([rows[-1]],rows[:-1]));self.assertEqual(r['status'],'Pass');self.assertEqual(self.observed(r),'2')
        rows[-1]=service('2',start='2026-10-25 10:02:00',minutes=0.666666683)
        self.assertEqual(self.result(p,facts([rows[-1]],rows[:-1]))['status'],'Blocked')
    def test_native_precision9_is_allowed_but_wrong_time_and_financial_precision_are_not(self):
        s=service(minutes=5.616666667);p=policy(basis='Minute');p['rules'][0]['params']['maximum']='6'
        self.assertEqual(self.result(p,facts([s]))['status'],'Pass')
        s['minutes']='5.6166666';self.assertEqual(self.result(p,facts([s]))['status'],'Blocked')
        from rehab.insurance_rules import decimal
        with self.assertRaises(ValueError):decimal('0.000000001')
    def test_v2_normalizes_without_changing_input(self):
        p=policy();before=copy.deepcopy(p);self.assertEqual(normalize_policy(p),p);self.assertEqual(p,before)
    def test_every_new_basis_is_required(self):
        for p,key in ((policy(),'financial_basis'),(money(),'amount_basis'),(combination(),'presence_basis')):
            del p['rules'][0]['params'][key]
            with self.assertRaises(ValueError):normalize_policy(p)
        p=policy();del p['catalog'][0]['source_uom'];self.assertRaises(ValueError,normalize_policy,p)
    def test_excluded_catalog_item_cannot_hide_a_current_service(self):
        p=policy();p['excluded_items']=['TEST_ITEM_a'];self.assertRaises(ValueError,normalize_policy,p)
    def test_order_does_not_invent_a_per_session_time(self):
        for kind,q in (('max_units',policy()['rules'][0]['params']),('min_gap',dict(minutes=60,include_planned=False,gap_basis='StartToStart')),('combination',combination()['rules'][0]['params'])):
            with self.assertRaises(ValueError):normalize_policy(policy(kind,params=q,stage='Order'))
    def test_order_total_is_distinct_from_period_count(self):
        p=policy('order_total',params={'maximum':'5'},stage='Order');s=service();s.update(domain='Order',planned=True,service_at='2026-10-25',service_precision='Date',ends_at=None,order_sessions='5',sessions=None,minutes=None)
        f=facts([s],stage='Order');self.assertEqual(self.result(p,f)['status'],'Pass');s['order_sessions']='6';self.assertEqual(self.result(p,f)['status'],'Blocked')
    def test_order_total_needs_session_catalog_and_order_stage(self):
        for p in (policy('order_total',basis='Minute',params={'maximum':'5'},stage='Order'),policy('order_total',params={'maximum':'5'})):
            self.assertRaises(ValueError,normalize_policy,p)
    def test_actual_service_count_survives_full_refund(self):
        p=policy();p['rules'][0]['params']['maximum']='1';r=self.result(p,facts(history=[service('old'),charge('old'),credit()]))
        self.assertEqual(r['status'],'Blocked');self.assertEqual(self.observed(r),'2')
    def test_invoice_quantities_use_actual_uom_and_not_session_count(self):
        p=policy(basis='InvoiceQuantity');r=self.result(p,facts([service(),charge(qty='2')],[service('old'),charge('old',qty='1')]))
        self.assertEqual(self.observed(r),'3');self.assertEqual(r['status'],'Blocked')
    def test_gross_and_net_quantities_are_distinct(self):
        p=policy(basis='InvoiceQuantity');p['rules'][0]['params']['maximum']='1';f=facts([charge()],[charge('old'),credit()])
        self.assertEqual(self.result(p,f)['status'],'Blocked');p['rules'][0]['params']['financial_basis']='NetCharges';self.assertEqual(self.observed(self.result(p,f)),'1')
    def test_gross_and_net_amounts_are_distinct(self):
        f=facts([charge()],[charge('old'),credit()]);self.assertEqual(self.observed(self.result(money(),f)),'2E+2');r=self.result(money('NetCharges'),f);self.assertEqual(r['status'],'Pass');self.assertEqual(self.observed(r),'1E+2')
    def test_insurance_amount_does_not_use_line_net_amount(self):
        f=facts([charge(net='100',insurance='60')]);self.assertEqual(self.result(money(maximum='80'),f)['status'],'Blocked');self.assertEqual(self.result(money(amount='InsuranceAmount',maximum='80'),f)['status'],'Pass')
    def test_exact_decimal_is_independent_of_process_context(self):
        with localcontext() as c:
            c.prec=3;r=self.result(money(maximum='100000000000.02'),facts([charge(net='100000000000.01')],[charge('old',net='0.01')]))
        self.assertEqual(r['status'],'Pass');self.assertEqual(self.observed(r),'100000000000.02')
    def test_uom_or_currency_mismatch_cannot_pass(self):
        for p,f in ((policy(basis='InvoiceQuantity'),facts([charge(quantity_uom='OTHER')])),(money(),facts([charge(currency='OTH')])),(combination('NetBilled'),facts([charge(quantity_uom='OTHER')]))):self.assertEqual(self.result(p,f)['status'],'Blocked')
    def test_money_needs_actual_charge_not_estimated_service(self):
        self.assertEqual(self.result(money(),facts())['status'],'Blocked')
    def test_refund_cannot_be_the_current_new_charge(self):
        self.assertEqual(self.result(money(),facts([credit()]))['status'],'Blocked')
    def test_missing_invoice_source_cannot_be_counted_as_zero(self):
        self.assertEqual(self.result(policy(basis='InvoiceQuantity'),facts())['status'],'Blocked')
    def test_missing_service_source_cannot_be_counted_as_zero(self):
        self.assertEqual(self.result(policy(),facts([charge()]))['status'],'Blocked')
    def test_pure_service_measure_cannot_use_a_financial_basis(self):
        p=policy();p['rules'][0]['params']['financial_basis']='NetCharges';self.assertRaises(ValueError,normalize_policy,p)
    def test_quantity_units_cannot_mix_without_explicit_conversion(self):
        p=policy();p['catalog'][1]['unit']='OTHER';self.assertRaises(ValueError,normalize_policy,p)
    def test_financial_quantity_cannot_run_at_schedule(self):self.assertRaises(ValueError,normalize_policy,policy(basis='InvoiceQuantity',stage='Schedule'))
    def test_service_measure_cannot_use_missing_posting_date(self):
        for p in (policy(),combination()):p['rules'][0]['params']['time_basis']='Posting';self.assertRaises(ValueError,normalize_policy,p)
    def test_posting_date_does_not_become_rolling_24h_timestamp(self):
        p=money(period='RollingDays',days=1);self.assertEqual(self.result(p,facts([charge()]))['status'],'Blocked')
    def test_rolling_calendar_days_include_the_whole_boundary_date(self):
        p=money(maximum='100',period='RollingCalendarDays',days=2);f=facts([charge()],[charge('old',posting_date='2026-10-24'),charge('outside',posting_date='2026-10-23')]);r=self.result(p,f);self.assertEqual(self.observed(r),'2E+2')
    def test_start_gap_and_end_gap_are_different(self):
        p=policy('min_gap',params=dict(minutes=60,include_planned=False,gap_basis='StartToStart'));f=facts(history=[service('old',start='2026-10-25 09:00:00')]);self.assertEqual(self.result(p,f)['status'],'Pass');p['rules'][0]['params']['gap_basis']='EndToStart';self.assertEqual(self.result(p,f)['status'],'Blocked')
    def test_end_gap_detects_overlap_and_future_proposals_symmetrically(self):
        p=policy('min_gap',params=dict(minutes=1,include_planned=True,gap_basis='EndToStart'),stage='Schedule');f=facts([service(planned=True)],[service('next',start='2026-10-25 10:15:00',planned=True)],stage='Schedule');self.assertEqual(self.result(p,f)['status'],'Blocked')
    def test_gap_unknown_project_only_blocks_when_its_exact_interval_could_violate(self):
        p=policy('min_gap',params=dict(minutes=60,include_planned=True,gap_basis='StartToStart'),stage='Schedule')
        current=service(planned=True)
        for start,expected in (('2026-10-25 08:59:59','Pass'),('2026-10-25 09:00:00','Pass'),('2026-10-25 09:00:01','Blocked'),('2026-10-25 10:59:59','Blocked'),('2026-10-25 11:00:00','Pass')):
            with self.subTest(basis='start',start=start):
                self.assertEqual(self.result(p,facts([current],[service('unknown',k='unknown',start=start)],stage='Schedule'))['status'],expected)
        p['rules'][0]['params']['gap_basis']='EndToStart'
        for start,expected in (('2026-10-25 08:30:00','Pass'),('2026-10-25 08:30:01','Blocked'),('2026-10-25 10:15:00','Blocked'),('2026-10-25 11:29:59','Blocked'),('2026-10-25 11:30:00','Pass')):
            with self.subTest(basis='end',start=start):
                self.assertEqual(self.result(p,facts([current],[service('unknown',k='unknown',start=start)],stage='Schedule'))['status'],expected)

    def test_gap_near_unmapped_batch_peer_and_known_conflict_are_not_hidden(self):
        from rehab.insurance_v2_rules import evaluate_v2
        p=policy('min_gap',params=dict(minutes=60,include_planned=False,gap_basis='StartToStart'),stage='Schedule')
        target=service('one',planned=True)
        peer=service('peer',k='unknown',start='2026-10-25 10:30:00',planned=True)
        self.assertEqual(evaluate_v2(p,facts([target,peer],stage='Schedule'),['service:one'])['status'],'Blocked')
        distant=service('unknown',k='unknown',start='2026-10-25 08:00:00')
        close=service('known',start='2026-10-25 09:30:00')
        result=self.result(p,facts([target],[distant,close],stage='Schedule'))
        self.assertEqual(result['status'],'Blocked');self.assertTrue(any(x['status']=='Risk' for x in result['findings']))
    def test_explicit_plan_inclusion_cannot_remove_the_current_proposal(self):
        p=policy(stage='Schedule');p['rules'][0]['params']['maximum']='1';f=facts([service(planned=True)],[service('other',planned=True)],stage='Schedule');self.assertEqual(self.result(p,f)['status'],'Pass');p['rules'][0]['params']['include_planned']=True;self.assertEqual(self.result(p,f)['status'],'Blocked')
    def test_service_and_charge_companions_do_not_double_count(self):
        r=self.result(policy(),facts([service(),charge()],[service('old'),charge('old')]))
        self.assertEqual(r['applied_checks'],1);self.assertEqual(self.observed(r),'2')
    def test_current_service_replaces_same_occurrence_under_a_different_id(self):
        p=policy();p['rules'][0]['params']['maximum']='1';f=facts(history=[service('different',occurrence='session:current')]);self.assertEqual(self.result(p,f)['status'],'Pass')
    def test_duplicate_service_occurrences_are_rejected(self):
        self.assertEqual(self.result(f=facts(history=[service('one',occurrence='session:old'),service('two',occurrence='session:old')]))['status'],'Blocked')
    def test_refunded_service_combination_still_happened(self):
        f=facts([service()],[service('b','b'),charge('b','b'),credit('rb',original='b',k='b')]);self.assertEqual(self.result(combination(),f)['status'],'Blocked')
    def test_net_billed_combination_can_remove_fully_refunded_occurrence(self):
        f=facts([charge()],[charge('b','b'),credit('rb',original='b',k='b')]);self.assertEqual(self.result(combination('GrossBilled'),f)['status'],'Blocked');self.assertEqual(self.result(combination('NetBilled'),f)['status'],'Pass')
    def test_net_combination_does_not_offset_a_different_occurrence(self):
        f=facts([charge()],[charge('b','b'),credit('rb',original='b',k='b'),charge('b2','b')]);self.assertEqual(self.result(combination('NetBilled'),f)['status'],'Blocked')
    def test_warning_remains_risk_without_granting_execution(self):
        p=policy();p['rules'][0]['severity']='Warn';r=self.result(p,facts(history=[service('old'),service('old2')]));self.assertEqual(r['status'],'Risk');self.assertFalse(r['can_declare_compliant']);self.assertFalse(r['clinical_execution_authorized'])
    def test_incomplete_source_is_never_zero_history(self):self.assertEqual(self.result(f=facts(history_complete=False))['status'],'Blocked')
    def test_unknown_mapping_is_not_dropped_from_financial_history(self):self.assertEqual(self.result(money(),facts([charge()],[charge('x',k='unknown')]))['status'],'Blocked')
    def test_no_applicable_rules_is_not_a_clean_result(self):
        p=policy(stage='Schedule');r=self.result(p,facts());self.assertEqual(r['status'],'NotAssessed');self.assertFalse(r['can_declare_compliant'])
    def test_execution_cannot_use_a_plan(self):self.assertEqual(self.result(policy(stage='Execution'),facts([service(planned=True)],stage='Execution'))['status'],'Blocked')
    def test_billing_cannot_use_future_or_unfinished_service(self):
        for start in ('2026-10-25 11:45:00','2026-10-25 13:00:00'):self.assertEqual(self.result(f=facts([service(start=start)]))['status'],'Blocked')
    def test_inconsistent_duration_is_not_usable(self):self.assertEqual(self.result(f=facts([service(minutes=30,ends_at='2026-10-25 11:00:00')]))['status'],'Blocked')
    def test_date_precision_charge_cannot_create_a_service_timestamp(self):self.assertEqual(self.result(money(),facts([charge(service_at='2026-10-25',service_precision='Date')]))['status'],'Blocked')
    def test_credentials_are_source_evidence_not_role_names(self):
        p=policy('qualification',params=dict(roles=['therapist'],codes=['TEST_LICENSE'],match='All'));s=service();s['actors']={'therapist':dict(active=True,complete=True,qualification_codes=['Rehab Therapist'])};self.assertEqual(self.result(p,facts([s]))['status'],'Blocked');s['actors']['therapist']['qualification_codes']=['TEST_LICENSE'];self.assertEqual(self.result(p,facts([s]))['status'],'Pass')

    def test_distinct_service_days_count_dates_not_visits_or_refunds(self):
        p=policy('max_days',params=dict(period='CalendarMonth',time_basis='Service',include_planned=False,maximum=2))
        old_time=dict(service_at='2026-10-24 09:00:00',ends_at='2026-10-24 09:30:00')
        f=facts([service(),charge()],[service('same',start='2026-10-25 08:00:00'),service('old',start='2026-10-24 09:00:00'),charge('old',**old_time),credit('refund',original='old',**old_time)])
        r=self.result(p,f);self.assertEqual(r['status'],'Pass');self.assertEqual(self.observed(r),'2')
        f['history'].append(service('earlier',start='2026-10-23 09:00:00'));r=self.result(p,f);self.assertEqual(r['status'],'Blocked');self.assertEqual(self.observed(r),'3')

    def test_distinct_days_respects_calendar_and_rolling_boundaries(self):
        p=policy('max_days',params=dict(period='RollingCalendarDays',days=2,time_basis='Service',include_planned=False,maximum=1))
        f=facts(history=[service('outside',start='2026-10-23 23:59:00')]);self.assertEqual(self.result(p,f)['status'],'Pass')
        f['history'].append(service('inside',start='2026-10-24 00:00:00'));self.assertEqual(self.result(p,f)['status'],'Blocked')
        p['rules'][0]['params'].update(period='RollingDays',days=1)
        f=facts(history=[service('boundary',start='2026-10-24 10:00:00')]);self.assertEqual(self.result(p,f)['status'],'Pass')
        f['history'].append(service('inside',start='2026-10-24 10:01:00'));self.assertEqual(self.result(p,f)['status'],'Blocked')

    def test_distinct_days_handles_plans_and_missing_sources(self):
        p=policy('max_days',params=dict(period='CalendarMonth',time_basis='Service',include_planned=False,maximum=1),stage='Schedule')
        f=facts([service(planned=True)],[service('other',start='2026-10-24 09:00:00',planned=True)],stage='Schedule')
        self.assertEqual(self.result(p,f)['status'],'Pass');p['rules'][0]['params']['include_planned']=True;self.assertEqual(self.result(p,f)['status'],'Blocked')
        p['rules'][0]['stages']=['Billing'];self.assertEqual(self.result(p,facts([charge()]))['status'],'Blocked')
        self.assertEqual(self.result(p,facts(history_complete=False))['status'],'Blocked')

    def test_distinct_days_requires_explicit_service_scope_and_integer(self):
        p=policy('max_days',params=dict(period='CalendarMonth',time_basis='Service',include_planned=False,maximum=2))
        for value in (0,-1,1.5,'2',True,10001):
            invalid=copy.deepcopy(p);invalid['rules'][0]['params']['maximum']=value
            with self.assertRaises(ValueError):normalize_policy(invalid)
        for change in ({'time_basis':'Posting'},{'extra':'not allowed'}):
            invalid=copy.deepcopy(p);invalid['rules'][0]['params'].update(change)
            with self.assertRaises(ValueError):normalize_policy(invalid)
        p['rules'][0]['stages']=['Order'];self.assertRaises(ValueError,normalize_policy,p)

    def test_distinct_days_checks_all_same_batch_peers_and_redacts_threshold(self):
        from rehab.insurance_v2_rules import evaluate_v2
        from rehab.insurance_action_rules import clinical_result
        p=policy('max_days',params=dict(period='CalendarMonth',time_basis='Service',include_planned=False,maximum=1),stage='Schedule')
        f=facts([service('one',planned=True),service('two',start='2026-10-24 09:00:00',planned=True)],stage='Schedule')
        result=evaluate_v2(p,f,['service:one']);self.assertEqual(result['status'],'Blocked');self.assertEqual(result['applied_checks'],1)
        view=clinical_result(dict(result=result,policy_content=p,facts=f));self.assertEqual(view['findings'][-1]['condition'],'治疗日期条件');self.assertNotIn('observed',view['findings'][-1]);self.assertNotIn('maximum',view['findings'][-1])

    def test_distinct_days_does_not_hide_unknown_in_period_project(self):
        p=policy('max_days',params=dict(period='CalendarMonth',time_basis='Service',include_planned=False,maximum=2))
        self.assertEqual(self.result(p,facts(history=[service('unknown',k='unknown')]))['status'],'Blocked')


if __name__=='__main__':unittest.main()

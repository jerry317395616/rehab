import copy,json,unittest
from pathlib import Path
from decimal import localcontext
from rehab.economics_rules import normalize_policy,normalize_close,request,aggregate,allocation_complete,number,POLICY,CLOSE,EVENT


def policy():
    return dict(schema='rehab-economics-policy-v1',company='C',title='TEST management allocation',valid_from='2026-01-01',valid_to='2026-12-31',review_due_on='2026-12-31',reference='TEST reviewed hospital basis, not a real tariff or salary',therapies=[dict(therapy_type='T',workload_basis='Session',points_per_basis='2',equipment_percent='40')],costs=[dict(account='EXP',cost_center='CC',cost_kind='Depreciation',outside_rehab=False,allocations=[dict(department='D',equipment='E',percent='100')],reference='TEST actual GL allocation basis')])


def close():return dict(schema='rehab-economics-close-v1',company='C',starts_on='2026-10-01',ends_on='2026-10-31',reference='TEST actual period source check',department_costs_complete=True,equipment_costs_complete=True)
def policy_v2():
    p=policy();p['schema']='rehab-economics-policy-v2';p['costs'][0]['allocations']=[dict(department='D',equipment='E',therapist='STAFF',therapy_type='T',percent='50'),dict(department='D',equipment='E',therapist='STAFF2',therapy_type='T',percent='50')];return p
def close_v2():return {**close(),'schema':'rehab-economics-close-v2','therapist_costs_complete':True,'therapy_type_costs_complete':True}
def query(dimensions=None,filters=None):return request('C','2026-10-01','2026-10-31',dimensions or ['department'],filters)
def data():
    scope=dict(department='D',therapist='STAFF',therapy_type='T',equipment='E',care_setting='Outpatient',team='TEAM',area='AREA')
    return dict(issues=[],reservations=[dict(**scope,id='P',day='2026-10-25',status='Scheduled',minutes='45')],services=[dict(**scope,id='S',patient='P',day='2026-10-25',minutes='30',rule=policy()['therapies'][0])],charges=[dict(**scope,id='I',day='2026-10-26',amount='100',rule=policy()['therapies'][0]),dict(**scope,id='R',day='2026-10-27',amount='-30',rule=policy()['therapies'][0])],costs=[dict(id='GL',day='2026-10-26',amount='20',cost_kind='Depreciation',outside_rehab=False,allocations=policy()['costs'][0]['allocations'])])


class ReviewedAllocationContracts(unittest.TestCase):
    def test_normalization_preserves_input_and_explicit_zero_share(self):
        p=policy();p['therapies'][0]['equipment_percent']='0';before=copy.deepcopy(p);r=normalize_policy(p);self.assertEqual(p,before);self.assertEqual(r['therapies'][0]['equipment_percent'],'0')
    def test_no_automatic_device_income_or_performance_defaults(self):
        for k in ('equipment_percent','points_per_basis','workload_basis'):
            p=policy();del p['therapies'][0][k];self.assertRaises(ValueError,normalize_policy,p)
    def test_native_therapy_cannot_be_duplicated(self):
        p=policy();p['therapies']*=2;self.assertRaises(ValueError,normalize_policy,p)
    def test_exact_shares_must_cover_all_native_cost(self):
        p=policy();p['costs'][0]['allocations'][0]['percent']='99.999999';self.assertRaises(ValueError,normalize_policy,p)
    def test_split_costs_are_exact_and_do_not_mutate(self):
        p=policy();p['costs'][0]['allocations']=[dict(department='D',equipment='E',percent='33.333333'),dict(department='OTHER',equipment='',percent='66.666667')];self.assertEqual(normalize_policy(p),p)
    def test_outside_rehab_must_not_silently_have_allocation(self):
        p=policy();p['costs'][0]['outside_rehab']=True;self.assertRaises(ValueError,normalize_policy,p);p['costs'][0]['allocations']=[];self.assertTrue(normalize_policy(p)['costs'][0]['outside_rehab'])
    def test_duplicate_account_center_pair_is_ambiguous(self):
        p=policy();p['costs']*=2;self.assertRaises(ValueError,normalize_policy,p)
    def test_account_may_have_separate_explicit_cost_center_rules(self):
        p=policy();other=copy.deepcopy(p['costs'][0]);other['cost_center']='CC2';p['costs'].append(other);self.assertEqual(len(normalize_policy(p)['costs']),2)
    def test_duplicate_cost_target_is_not_double_counted(self):
        p=policy();a=p['costs'][0]['allocations'][0];a['percent']='50';p['costs'][0]['allocations'].append(dict(a));self.assertRaises(ValueError,normalize_policy,p)
    def test_negative_points_or_invalid_percent_cannot_be_published(self):
        for key,value in (('points_per_basis','-1'),('equipment_percent','101'),('equipment_percent','-1'),('equipment_percent','NaN')):
            p=policy();p['therapies'][0][key]=value;self.assertRaises(ValueError,normalize_policy,p)
    def test_binary_float_and_boolean_values_are_not_financial_evidence(self):
        for value in (0.1,True,float('nan'),float('inf')):self.assertRaises(ValueError,number,value)
    def test_nonfinite_or_excessive_precision_cannot_pass(self):
        for value in ('NaN','Infinity','1e19','0.0000000000001'):self.assertRaises(ValueError,number,value)
    def test_native_cost_kind_is_explicit(self):
        p=policy();p['costs'][0]['cost_kind']='AutomaticGuess';self.assertRaises(ValueError,normalize_policy,p)
    def test_unknown_or_privilege_fields_are_not_accepted(self):
        p=policy();p['ignore_permissions']=True;self.assertRaises(ValueError,normalize_policy,p)
    def test_period_and_review_cutoff_are_explicit(self):
        for key,value in (('valid_to','2025-01-01'),('review_due_on','2027-01-01'),('review_due_on','2025-12-31')):
            p=policy();p[key]=value;self.assertRaises(ValueError,normalize_policy,p)
    def test_no_profit_certificate_from_an_unchecked_cost_complete_flag(self):
        for value in (False,1,'true',None):
            p=close();p['department_costs_complete']=value;self.assertRaises(ValueError,normalize_close,p)
    def test_equipment_complete_attestation_is_separate_from_department(self):
        p=close();p['equipment_costs_complete']=False;self.assertFalse(normalize_close(p)['equipment_costs_complete'])
    def test_detailed_allocation_preserves_v1_and_requires_declared_projects(self):
        self.assertEqual(normalize_policy(policy()),policy())
        self.assertEqual(normalize_policy(policy_v2()),policy_v2())
        p=policy_v2();p['costs'][0]['allocations'][0]['therapy_type']='OTHER'
        with self.assertRaises(ValueError):normalize_policy(p)
        p=policy_v2();del p['costs'][0]['allocations'][0]['therapist']
        with self.assertRaises(ValueError):normalize_policy(p)
    def test_detailed_close_requires_explicit_boolean_attestations(self):
        self.assertEqual(normalize_close(close_v2()),close_v2())
        for key in ('therapist_costs_complete','therapy_type_costs_complete'):
            for invalid in (None,1,'true'):
                c=close_v2();c[key]=invalid
                with self.assertRaises(ValueError):normalize_close(c)
    def test_invented_source_totals_cannot_enter_closure(self):
        p=close();p['expense_total']='0';self.assertRaises(ValueError,normalize_close,p)
    def test_dates_allow_exactly_one_leap_year_and_reject_wider(self):
        self.assertEqual(request('C','2024-01-01','2024-12-31',['day'])['ends_on'],'2024-12-31');self.assertRaises(ValueError,request,'C','2024-01-01','2025-01-01',['day'])
    def test_arbitrary_and_duplicate_dimensions_are_rejected(self):
        for dimensions in ([],['sql'],['day','day'],[{}],['day','month','equipment','department']):self.assertRaises(ValueError,request,'C','2026-10-01','2026-10-31',dimensions)
    def test_server_query_never_accepts_history_or_permission_flags(self):
        for filters in ({'history':[]},{'ignore_permissions':'yes'},{'week':'2026-W01'},{'year':'2026'}):self.assertRaises(ValueError,request,'C','2026-10-01','2026-10-31',['day'],filters)
    def test_own_models_have_no_generic_roles_or_default_private_identity(self):
        root=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype'
        for name in (POLICY,CLOSE,EVENT):
            slug=name.lower().replace(' ','_');meta=json.loads((root/slug/(slug+'.json')).read_text(encoding='utf-8'));self.assertEqual(meta['permissions'],[]);self.assertFalse(meta['allow_rename'])
            for f in meta['fields']:
                if f.get('hidden'):self.assertFalse(f.get('reqd'));self.assertFalse(f.get('default'))


class ActualReportContracts(unittest.TestCase):
    def result(self,d=None,q=None,cert=None):return aggregate(d or data(),q or query(),True,cert)
    def test_iso_week_crosses_calendar_year_but_calendar_year_does_not(self):
        d=data();d['reservations']=[];d['charges']=[];d['costs']=[]
        d['services']=[dict(d['services'][0],id='S'+str(i),patient='P'+str(i),day=on) for i,on in enumerate(('2020-12-31','2021-01-01','2021-01-04'))]
        q=request('C','2020-12-31','2021-01-04',['week','year','therapist'])
        result=aggregate(d,q,False);groups={(x['dimensions']['week'],x['dimensions']['year']):x['completed'] for x in result['rows']}
        self.assertEqual(groups,{('2020-W53','2020'):1,('2020-W53','2021'):1,('2021-W01','2021'):1})
        self.assertEqual(result['totals']['completed'],3);self.assertIn('边界分组可能不完整',result['basis'])

    def test_week_and_year_keep_service_invoice_and_cost_dates_distinct(self):
        d=data();d['reservations']=[];d['services'][0]['day']='2020-12-31';d['charges'][0]['day']='2021-01-04';d['charges']=d['charges'][:1];d['costs'][0]['day']='2021-01-04'
        q=request('C','2020-12-31','2021-01-04',['week'])
        result=aggregate(d,q,True);rows={x['dimensions']['week']:x for x in result['rows']}
        self.assertEqual((rows['2020-W53']['completed'],rows['2020-W53']['income'],rows['2020-W53']['allocated_cost']),(1,'0','0'))
        self.assertEqual((rows['2021-W01']['completed'],rows['2021-W01']['income'],rows['2021-W01']['allocated_cost']),(0,'100','20'))
        self.assertTrue(result['cost_dimensions_supported']);self.assertTrue(all(r['profit'] is None for r in rows.values()))
    def test_credit_changes_income_but_never_reverses_actual_work(self):
        g=self.result()['rows'][0];self.assertEqual((g['completed'],g['actual_minutes'],g['income'],g['equipment_income'],g['points']),(1,'30','70','28','2'))
    def test_plans_never_create_a_performed_service_or_points(self):
        d=data();d['services']=[];d['charges']=[];d['costs']=[];g=self.result(d)['rows'][0];self.assertEqual((g['completed'],g['actual_minutes'],g['points']),(0,'0','0'));self.assertEqual(g['planned_minutes'],'45')
    def test_unreviewed_period_never_claims_profit(self):self.assertIsNone(self.result()['rows'][0]['profit'])
    def test_reviewed_department_and_device_have_distinct_profit_basis(self):
        g=self.result(cert=close())['rows'][0];e=self.result(q=query(['equipment']),cert=close())['rows'][0];self.assertEqual(g['profit'],'50');self.assertEqual(e['profit'],'8')
    def test_equipment_attestation_cannot_be_inherited_from_department(self):
        c=close();c['equipment_costs_complete']=False;self.assertEqual(self.result(cert=c)['rows'][0]['profit'],'50');self.assertIsNone(self.result(q=query(['equipment']),cert=c)['rows'][0]['profit'])
    def test_any_unknown_source_prevents_profit_even_with_attestation(self):
        d=data();d['issues']=[dict(code='unallocated_native_expense')];self.assertIsNone(self.result(d,cert=close())['rows'][0]['profit']);self.assertFalse(self.result(d,cert=close())['source_complete'])
    def test_staff_efficiency_does_not_invent_staff_cost_allocation(self):
        g=next(x for x in self.result(q=query(['therapist']),cert=close())['rows'] if x['dimensions']['therapist']=='STAFF');self.assertEqual(g['income'],'70');self.assertIsNone(g['allocated_cost']);self.assertIsNone(g['profit'])
    def test_personnel_filter_cannot_convert_department_cost_to_zero(self):
        r=self.result(q=query(['department'],{'therapist':'STAFF'}),cert=close());self.assertIsNone(r['rows'][0]['allocated_cost']);self.assertIsNone(r['rows'][0]['profit'])
    def test_reviewed_staff_and_project_costs_use_explicit_distribution(self):
        d=data();d['costs'][0]['allocations']=policy_v2()['costs'][0]['allocations']
        rows=self.result(d,q=query(['therapist','therapy_type']),cert=close_v2())['rows'];groups={(r['dimensions']['therapist'],r['dimensions']['therapy_type']):r for r in rows}
        self.assertEqual((groups['STAFF','T']['income'],groups['STAFF','T']['allocated_cost'],groups['STAFF','T']['profit']),('70','10','60'))
        self.assertEqual((groups['STAFF2','T']['income'],groups['STAFF2','T']['allocated_cost'],groups['STAFF2','T']['profit']),('0','10','-10'))
        self.assertEqual(self.result(d,q=query(['department']),cert=close_v2())['rows'][0]['allocated_cost'],'20')
    def test_partial_detailed_attribution_never_looks_complete(self):
        d=data();d['costs'][0]['allocations']=policy_v2()['costs'][0]['allocations'];d['costs'][0]['allocations'][1]['therapist']=''
        self.assertFalse(allocation_complete(d,{'therapist'}));r=self.result(d,q=query(['department'],{'therapist':'STAFF'}),cert=close_v2())
        self.assertFalse(r['cost_dimensions_supported']);self.assertIsNone(r['rows'][0]['allocated_cost']);self.assertIsNone(r['rows'][0]['profit'])
    def test_joint_dimensions_require_each_expense_to_have_both_targets(self):
        d=data();d['costs'][0]['allocations']=policy_v2()['costs'][0]['allocations'];d['costs'][0]['allocations'][0]['therapy_type']='';d['costs'][0]['allocations'][1]['therapist']=''
        self.assertFalse(allocation_complete(d,{'therapist','therapy_type'}))
        r=self.result(d,q=query(['therapist','therapy_type']),cert=close_v2());self.assertFalse(r['cost_dimensions_supported']);self.assertTrue(all(g['profit'] is None for g in r['rows']))
    def test_old_certification_cannot_authorize_detailed_profit(self):
        d=data();d['costs'][0]['allocations']=policy_v2()['costs'][0]['allocations']
        self.assertTrue(all(x['profit'] is None for x in self.result(d,q=query(['therapist']),cert=close())['rows']))
        c=close_v2();c['therapy_type_costs_complete']=False
        self.assertTrue(all(x['profit'] is None for x in self.result(d,q=query(['therapy_type']),cert=c)['rows']))
    def test_device_filter_uses_equipment_share_and_its_explicit_cost(self):
        g=self.result(q=query(['department'],{'equipment':'E'}),cert=close())['rows'][0];self.assertEqual(g['equipment_income'],'28');self.assertEqual(g['allocated_cost'],'20');self.assertEqual(g['profit'],'8')
    def test_posting_and_service_days_remain_distinct(self):
        rows=self.result(q=query(['day']))['rows'];r={x['dimensions']['day']:x for x in rows};self.assertEqual(r['2026-10-25']['completed'],1);self.assertEqual(r['2026-10-25']['income'],'0');self.assertEqual(r['2026-10-26']['completed'],0);self.assertEqual(r['2026-10-26']['income'],'100')
    def test_old_actual_service_can_have_current_period_income_without_new_work(self):
        d=data();d['services'][0]['day']='2026-09-30';g=self.result(d)['rows'][0];self.assertEqual(g['completed'],0);self.assertEqual(g['income'],'70');self.assertEqual(g['points'],'0')
    def test_missing_device_allocation_is_unknown_never_zero_or_full_income(self):
        d=data();d['charges'][0]['rule']=None;g=self.result(d,q=query(['equipment']),cert=close())['rows'][0];self.assertIsNone(g['equipment_income']);self.assertIsNone(g['profit'])
    def test_missing_workload_weight_does_not_assign_a_fake_zero_score(self):
        d=data();d['services'][0]['rule']=None;self.assertIsNone(self.result(d)['rows'][0]['points'])
    def test_minute_points_use_actual_minutes_not_scheduled_duration(self):
        d=data();d['services'][0]['rule'].update(workload_basis='Minute',points_per_basis='0.25');self.assertEqual(self.result(d)['rows'][0]['points'],'7.5')
    def test_expense_reversal_uses_net_posted_GL_cost(self):
        d=data();credit=copy.deepcopy(d['costs'][0]);credit.update(id='REV',amount='-5');d['costs'].append(credit);g=self.result(d,cert=close())['rows'][0];self.assertEqual(g['allocated_cost'],'15');self.assertEqual(g['profit'],'55')
    def test_outside_rehab_expense_is_separately_excluded_by_reviewed_mapping(self):
        d=data();d['costs'][0].update(outside_rehab=True,allocations=[]);self.assertEqual(self.result(d)['rows'][0]['allocated_cost'],'0')
    def test_workload_uses_distinct_actual_patients_and_actual_occurrences(self):
        d=data();s=copy.deepcopy(d['services'][0]);s['id']='S2';d['services'].append(s);g=self.result(d)['rows'][0];self.assertEqual(g['patients'],1);self.assertEqual(g['completed'],2);self.assertEqual(g['actual_minutes'],'60')
    def test_clinical_projection_contains_no_money_or_points(self):
        r=aggregate(data(),query(),False,close());g=r['rows'][0]
        for key in ('income','equipment_income','allocated_cost','profit','cost_by_kind','points'):self.assertNotIn(key,g)
    def test_exact_arithmetic_is_independent_of_host_decimal_context(self):
        d=data();d['charges'][0]['amount']='100000000000.01';d['charges'][1]['amount']='0.01'
        with localcontext() as c:c.prec=3;g=self.result(d)['rows'][0]
        self.assertEqual(g['income'],'100000000000.02');self.assertEqual(g['equipment_income'],'40000000000.008')
    def test_report_never_mutates_original_source_or_query(self):
        d=data();q=query();before=copy.deepcopy((d,q));self.result(d,q,close());self.assertEqual((d,q),before)
    def test_cancelled_and_uncompleted_reservations_never_inflate_future_load(self):
        d=data();a=copy.deepcopy(d['reservations'][0]);a['status']='Cancelled';b=copy.deepcopy(a);b['status']='Not Completed';d['reservations']=[a,b];g=self.result(d)['rows'][0];self.assertEqual(g['planned_minutes'],'0');self.assertEqual((g['cancelled'],g['not_completed']),(1,1))
    def test_complete_group_limit_cannot_be_silently_truncated(self):
        d=data();d['services']=[];d['charges']=[];d['costs']=[];a=d['reservations'][0];d['reservations']=[{**a,'department':'D'+str(i)} for i in range(1001)];self.assertRaises(ValueError,aggregate,d,query(),True,None)


if __name__=='__main__':unittest.main()

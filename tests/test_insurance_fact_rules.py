import copy,unittest
from test_insurance_history_rules import fixture,credit
from test_insurance_v2_rules import policy
from rehab.insurance_history_rules import assemble
from rehab.insurance_fact_rules import assemble_facts
from rehab.insurance_rules import evaluate


def collected(kind='invoice',edit=lambda c,r:None):
    c,r=fixture();c.update(time_zone='Asia/Shanghai',timezone_configured=True);edit(c,r)
    dt={'orders':'Rehab Order','tasks':'Rehab Treatment Task','sessions':'Therapy Session','invoices':'Sales Invoice','items':'Sales Invoice Item','therapies':'Therapy Type','departments':'Medical Department','admissions':'Inpatient Record'}
    return dict(anchor=dict(kind=kind,name={'task':'K','session':'S','invoice':'I'}[kind],company='C',patient='P'),history=assemble(c,r),evidence=dict(records={dt[k]:v for k,v in r.items()}))


def p():
    v=policy();v.update(company='C',payor='PAYOR',jurisdiction='TEST_SCOPE');v['catalog']=v['catalog'][:1];v['catalog'][0].update(therapy_type='T',item_code='ITEM',key='a',source_uom='Unit');v['rules'][0]['entries']=['a'];return v


class NativeFactTransformation(unittest.TestCase):
    def test_invoice_preserves_native_amounts_and_domains(self):
        c=collected();v=assemble_facts(p(),c);rows=v['facts']['current'];self.assertEqual(len(rows),2);charge=next(x for x in rows if x['domain']=='Charge');self.assertEqual((charge['quantity'],charge['net_amount'],charge['insurance_amount']),('1','9','7.2'));self.assertEqual(charge['posting_date'],'2026-10-26');self.assertEqual(v['current_orders'],{'charge:L':'O','session:S':'O'});self.assertEqual(evaluate(p(),v['facts'])['status'],'Pass')
    def test_current_invoice_and_native_session_are_not_double_counted(self):
        v=assemble_facts(p(),collected());self.assertEqual(evaluate(p(),v['facts'])['findings'][-1]['observed'],'1')
    def test_exact_service_remains_after_a_posted_full_credit(self):
        c=collected('session',lambda c,r:credit(r));policy=p();policy['rules'][0]['stages']=['Execution'];v=assemble_facts(policy,c);self.assertEqual(len(v['facts']['current']),1);self.assertEqual(len([x for x in v['facts']['history'] if x['domain']=='Charge']),2);self.assertEqual(evaluate(policy,v['facts'])['findings'][-1]['observed'],'1')
    def test_draft_invoice_is_current_intention_but_not_posted_history(self):
        def edit(c,r):r['invoices'][0]['docstatus']=r['items'][0]['docstatus']='0'
        v=assemble_facts(p(),collected(edit=edit));self.assertEqual(len([x for x in v['facts']['current'] if x['domain']=='Charge']),1);self.assertEqual(len([x for x in v['facts']['history'] if x['domain']=='Charge']),0)
    def test_draft_or_cancelled_credit_never_offsets_posted_history(self):
        for state in ('0','2'):
            c=collected('session',lambda c,r:credit(r,state=state));v=assemble_facts(p(),c);self.assertEqual(len([x for x in v['facts']['history'] if x['domain']=='Charge']),1)
    def test_retrospective_execution_requires_a_submitted_session(self):
        def edit(c,r):r['sessions'][0]['docstatus']='0';r['tasks'][0].update(status='Accepted',therapy_session=None);r['items'].clear();r['invoices'].clear()
        self.assertRaises(ValueError,assemble_facts,p(),collected('session',edit))
    def test_task_plan_has_no_estimated_money(self):
        def edit(c,r):r['sessions'].clear();r['items'].clear();r['invoices'].clear();r['tasks'][0].update(status='Accepted',therapy_session=None)
        v=assemble_facts(p(),collected('task',edit));e=v['facts']['current'][0];self.assertEqual(v['facts']['stage'],'Schedule');self.assertTrue(e['planned']);self.assertIsNone(e['quantity']);self.assertIsNone(e['insurance_amount'])
    def test_unknown_fee_keeps_history_incomplete(self):
        def edit(c,r):x=copy.deepcopy(r['items'][0]);x.update(name='OTHER',item_code='OTHER',reference_dt=None,reference_dn=None,rehab_order=None);r['items'].append(x)
        v=assemble_facts(p(),collected(edit=edit));self.assertFalse(v['facts']['history_complete']);self.assertEqual(evaluate(p(),v['facts'])['status'],'Blocked')
    def test_reviewed_nonrehab_exclusion_resolves_only_unbound_fee(self):
        def edit(c,r):x=copy.deepcopy(r['items'][0]);x.update(name='OTHER',item_code='OTHER',reference_dt=None,reference_dn=None,rehab_order=None);r['items'].append(x)
        v=p();v['excluded_items']=['OTHER'];built=assemble_facts(v,collected(edit=edit));self.assertTrue(built['facts']['history_complete']);self.assertEqual(len(built['resolved_exclusions']),1);self.assertEqual(len(built['facts']['current']),2)
    def test_exclusion_cannot_hide_a_clinical_reference_or_current_mapping(self):
        def edit(c,r):x=copy.deepcopy(r['items'][0]);x.update(name='OTHER',item_code='OTHER',reference_dt='Therapy Plan',reference_dn='PLAN',rehab_order=None);r['items'].append(x)
        v=p();v['excluded_items']=['OTHER'];self.assertFalse(assemble_facts(v,collected(edit=edit))['facts']['history_complete'])
        def mapped(c,r):edit(c,r);r['items'][-1].update(reference_dt=None,reference_dn=None);r['therapies'].append(dict(name='OTHER_T',item='OTHER',disabled='1'))
        self.assertFalse(assemble_facts(v,collected(edit=mapped))['facts']['history_complete'])
    def test_exclusion_does_not_hide_an_invalid_return_graph(self):
        def edit(c,r):x=copy.deepcopy(r['items'][0]);x.update(name='OTHER',item_code='OTHER',reference_dt=None,reference_dn=None,rehab_order=None,qty='-1');r['items'].append(x)
        v=p();v['excluded_items']=['OTHER'];built=assemble_facts(v,collected(edit=edit));self.assertFalse(built['facts']['history_complete']);self.assertTrue(built['unresolved_issues'])
    def test_exclusion_never_resolves_uncertain_clinical_record(self):
        def edit(c,r):x=copy.deepcopy(r['sessions'][0]);x.update(name='OLD_DRAFT',docstatus='0');r['sessions'].append(x)
        v=assemble_facts(p(),collected(edit=edit));self.assertFalse(v['facts']['history_complete']);self.assertEqual(evaluate(p(),v['facts'])['status'],'Blocked')
    def test_unmapped_actual_service_gap_uses_assembled_native_history(self):
        v=p();v['rules'][0].update(kind='min_gap',stages=['Execution'],params=dict(minutes=60,include_planned=False,gap_basis='EndToStart'))
        def build(start):
            def edit(c,r):
                o=copy.deepcopy(r['orders'][0]);o.update(name='O2',therapy_type='T2');r['orders'].append(o)
                t=copy.deepcopy(r['tasks'][0]);t.update(name='K2',rehab_order='O2',therapy_type='T2',therapy_session='S2');r['tasks'].append(t)
                s=copy.deepcopy(r['sessions'][0]);s.update(name='S2',rehab_order='O2',rehab_treatment_task='K2',therapy_type='T2',start_time=start);r['sessions'].append(s)
                r['therapies'].append(dict(name='T2',item='ITEM2',disabled='0'))
            return assemble_facts(v,collected('session',edit))
        far=build('08:30:00');self.assertTrue(far['facts']['history_complete']);self.assertEqual(evaluate(v,far['facts'])['status'],'Pass')
        near=build('08:30:01');self.assertTrue(near['facts']['history_complete']);self.assertEqual(evaluate(v,near['facts'])['status'],'Blocked')
    def test_refund_anchor_cannot_appear_as_new_current_billing(self):
        c=collected(edit=lambda c,r:credit(r));c['anchor']['name']='R';self.assertRaises(ValueError,assemble_facts,p(),c)
    def test_old_policy_is_never_silently_reinterpreted(self):
        v=p();v['schema']='rehab-insurance-policy-v1';del v['excluded_items'];del v['catalog'][0]['source_uom'];del v['rules'][0]['params']['financial_basis'];self.assertRaises(ValueError,assemble_facts,v,collected())
    def test_scope_mismatch_rejects_before_any_positive_result(self):
        c=collected();c['anchor']['patient']='OTHER';self.assertRaises(ValueError,assemble_facts,p(),c)


if __name__=='__main__':unittest.main()

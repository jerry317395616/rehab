import ast,copy,json,unittest
from pathlib import Path
from rehab.insurance_action_rules import clinical_result,TYPES
from rehab.funding_rules import normalize,family
from test_funding_rules import control
from test_insurance_fact_rules import p,collected
from rehab.insurance_fact_rules import assemble_facts
from rehab.insurance_rules import evaluate


class ClinicalPolicyContracts(unittest.TestCase):
    def test_policy_enforcement_is_a_separate_series_and_schema(self):
        v=control();v.update(schema='rehab-insurance-enforcement-v1',history_scope='LocalOnly');r=normalize('enforcement',v);self.assertNotEqual(family('enforcement',r),family('control',control()));self.assertRaises(ValueError,normalize,'control',v);self.assertRaises(ValueError,normalize,'enforcement',control())
    def test_no_invented_external_history_coverage(self):
        v=control();v.update(schema='rehab-insurance-enforcement-v1',history_scope='ExternalComplete');self.assertRaises(ValueError,normalize,'enforcement',v);v['history_scope']='LocalOnly';self.assertEqual(normalize('enforcement',v)['history_scope'],'LocalOnly')
    def test_activation_requires_explicit_history_scope_and_review_period(self):
        v=control();v.update(schema='rehab-insurance-enforcement-v1');self.assertRaises(ValueError,normalize,'enforcement',v);v['history_scope']='LocalOnly';del v['review_due_on'];self.assertRaises(ValueError,normalize,'enforcement',v)
    def test_clinical_result_cannot_leak_money_thresholds_or_raw_policy_text(self):
        v=dict(policy_content=dict(rules=[dict(key='private_100000',kind='max_amount')]),result=dict(status='Risk',applied_checks=1,findings=[dict(rule='private_100000',entry='HIDDEN_INVOICE',status='Risk',severity='Warn',observed='98101.23',maximum='100000',message='PRIVATE patient limit 100000 <script>secret</script>')]))
        original=copy.deepcopy(v);r=clinical_result(v);serialized=json.dumps(r,ensure_ascii=False)
        for secret in ('98101.23','100000','HIDDEN_INVOICE','PRIVATE','secret','private_'):self.assertNotIn(secret,serialized)
        self.assertEqual(r['findings'][0]['condition'],'费用条件');self.assertEqual(r['status'],'Risk');self.assertEqual(v,original)
    def test_all_clinical_outcomes_remain_non_authorizing(self):
        for status in ('Pass','Risk','Blocked','NotAssessed','Self Pay'):
            r=clinical_result(dict(result=dict(status=status,applied_checks=0,findings=[])));self.assertFalse(r['clinical_execution_authorized']);self.assertFalse(r['billing_authorized'])
    def test_unknown_and_block_messages_never_copy_source_exception(self):
        for status,severity in (('Unknown','Block'),('Risk','Block'),('Pass','Block')):
            r=clinical_result(dict(result=dict(status='Blocked',applied_checks=1,findings=[dict(rule='source',status=status,severity=severity,message='PRIVATE_SUM_8888')])));self.assertNotIn('PRIVATE',json.dumps(r));self.assertEqual(r['findings'][0]['status'],status)
    def test_own_control_and_all_action_evidence_have_no_generic_roles(self):
        root=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype'
        for name in ('Rehab Insurance Enforcement',*TYPES.values()):
            slug=name.lower().replace(' ','_');v=json.loads((root/slug/(slug+'.json')).read_text(encoding='utf-8'));self.assertEqual(v['permissions'],[]);self.assertFalse(v['allow_rename']);self.assertTrue(all(f['read_only'] for f in v['fields']))
    def test_order_total_uses_native_plan_total_without_fake_session_time(self):
        policy=p();policy['rules']=[dict(key='total',title='TEST order total',kind='order_total',entries=['a'],stages=['Order'],severity='Block',params={'maximum':'5'})]
        c=collected();c['anchor'].update(kind='order',name='O');c['proposal']=dict(therapy_type='T',care_setting='Outpatient',clinical_department='D',start_date='2026-10-26',sessions_planned=6)
        built=assemble_facts(policy,c);event=built['facts']['current'][0];self.assertEqual((event['service_at'],event['service_precision'],event['order_sessions']),('2026-10-26','Date','6'));self.assertIsNone(event['minutes']);self.assertIsNone(event['quantity']);self.assertEqual(evaluate(policy,built['facts'])['status'],'Blocked')
    def test_unknown_native_order_item_is_not_guessed_from_reviewed_catalog(self):
        policy=p();policy['rules']=[dict(key='total',title='TEST total',kind='order_total',entries=['a'],stages=['Order'],severity='Block',params={'maximum':'5'})];c=collected();c['anchor'].update(kind='order',name='O');c['proposal']=dict(therapy_type='OTHER',care_setting='Outpatient',clinical_department='D',start_date='2026-10-26',sessions_planned=1);built=assemble_facts(policy,c);self.assertEqual(evaluate(policy,built['facts'])['status'],'Blocked')
    def test_hook_configuration_cannot_silently_overwrite_native_mixins(self):
        path=Path(__file__).resolve().parents[1]/'rehab/hooks.py'
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if not isinstance(node,ast.Dict):continue
            keys=[k.value for k in node.keys if isinstance(k,ast.Constant) and isinstance(k.value,str)]
            self.assertEqual(len(keys),len(set(keys)),f'Duplicate hook dictionary keys: {keys}')
    def test_server_identity_fields_do_not_invent_metadata_defaults(self):
        root=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype'
        for name in ('Rehab Insurance Enforcement',*TYPES.values()):
            slug=name.lower().replace(' ','_');v=json.loads((root/slug/(slug+'.json')).read_text(encoding='utf-8'))
            for f in v['fields']:
                if f.get('hidden'):self.assertFalse(f.get('reqd'));self.assertFalse(f.get('default'))


if __name__=='__main__':unittest.main()

import copy,unittest
from rehab.insurance_audit_rules import verify_check,section_rows,intents,audit_consent
from rehab.insurance_action_rules import fingerprint
from rehab.patient_portal_rules import canonical,digest


def fixture():
    v=dict(schema='rehab-insurance-action-v1',company='C',patient='P',actor='clinician',stage='Execution',clock='2026-10-26 10:00:00',control=dict(name='ENABLE'),intent=dict(doctype='Rehab Clinical Record',name='CR',data=dict(name='CR')),result=dict(status='Risk',findings=[dict(observed='38.21',maximum='30',message='<script>literal evidence</script>')],clinical_execution_authorized=False),facts=dict(current=[dict(id='clinical:CR',minutes='30')],history=[dict(id='session:S',minutes='30')]),routes=[],policies=[],policy_content=dict(catalog=[dict(item_code='I')],rules=[dict(params=dict(maximum='30'))],excluded_items=['NON_REHAB'],title='POLICY'),evidence=dict(records={'Sales Invoice Item':[dict(name='L',net_amount='38.21')]},membership=dict(invoices=dict(names=['INV']))),qualifications=[])
    h=dict(company='C',patient='P',actor='clinician',stage='Execution',status='Risk',control='ENABLE',source_type='Rehab Clinical Record',source_name='CR',payload_json=canonical(v),payload_digest=digest(v),fingerprint=fingerprint(v))
    return h,v


class AuditEvidenceIntegrity(unittest.TestCase):
    def test_only_actual_explicit_auditor_confirmation_is_accepted(self):
        self.assertTrue(audit_consent(True))
        for value in (False,None,1,'true','1',{}):self.assertRaises(ValueError,audit_consent,value)
    def test_original_actor_is_preserved_without_recasting_as_auditor(self):
        h,v=fixture();before=copy.deepcopy(v);verify_check(h,v);self.assertEqual(v,before);self.assertEqual(h['actor'],'clinician')
    def test_scope_header_or_digest_tampering_never_proves_evidence(self):
        for field in ('company','patient','actor','stage','status','control','source_type','source_name','payload_json','payload_digest','fingerprint'):
            h,v=fixture();h[field]='OTHER';self.assertRaises(ValueError,verify_check,h,v)
    def test_recomputed_payload_hash_does_not_hide_original_fingerprint_change(self):
        h,v=fixture();v['facts']['current'][0]['minutes']='5';h.update(payload_json=canonical(v),payload_digest=digest(v));self.assertRaises(ValueError,verify_check,h,v)
    def test_audit_retains_actual_amounts_and_literal_policy_evidence(self):
        h,v=fixture();verify_check(h,v);self.assertEqual(section_rows(v,'sources')[0]['record']['net_amount'],'38.21');self.assertEqual(section_rows(v,'findings')[0]['message'],'<script>literal evidence</script>')
    def test_batch_and_compound_care_targets_remain_distinct(self):
        h,v=fixture();v['intent']=dict(batch=[dict(doctype='Rehab Clinical Record',name='CR',nursing_completion=dict(doctype='Rehab Nursing Task',name='N')),dict(doctype='Rehab Treatment Task',name='T',completion_target=dict(doctype='Therapy Session',name='S'))]);self.assertEqual([x['name'] for x in intents(v)],['CR','T','N','S'])
    def test_uncertainty_and_membership_remain_visible_beside_totals(self):
        _,v=fixture();v['unresolved_issues']=[dict(code='unattributed_line',row='L')];r={x['kind']:x['value'] for x in section_rows(v,'coverage')};self.assertEqual(r['membership']['invoices']['names'],['INV']);self.assertEqual(r['unresolved_issues'][0]['row'],'L')
    def test_unsupported_section_does_not_become_raw_payload_endpoint(self):
        _,v=fixture();self.assertRaises(ValueError,section_rows,v,'payload_json')
    def test_prior_native_fingerprint_semantics_remain_exact(self):
        _,v=fixture();expected=digest({k:x for k,x in v.items() if k not in ('clock','facts')}|dict(day=v['clock'][:10],current=v['facts']['current']));self.assertEqual(fingerprint(v),expected)

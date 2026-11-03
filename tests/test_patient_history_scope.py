import copy,unittest
from rehab.patient_history_rules import scope
from rehab.insurance_history_rules import assemble
from rehab.insurance_fact_rules import assemble_facts
from test_insurance_history_rules import fixture
from test_insurance_fact_rules import p


def identities():
    def node(name,patient,parent=None,request=None):
        return dict(name=name,patient=patient,merged_into=parent,status='Merged' if parent else 'Active',merge_request=request,merged_at='2026-10-25 10:00:00' if parent else None,modified='2026-10-25 10:00:00')
    def approval(name,source,target,sp,tp):
        return dict(name=name,action_type='Merge',status='Approved',source_identity=source,target_identity=target,source_patient=sp,target_patient=tp,requested_by='requester',reviewed_by='reviewer',requested_at='2026-10-25 09:00:00',reviewed_at='2026-10-25 10:00:00',modified='2026-10-25 10:00:00')
    return [node('A','P','B','M1'),node('B','P2'),node('C','P3','A','M2')],[approval('M1','A','B','P','P2'),approval('M2','C','A','P3','P')]


class ApprovedHistoryIdentity(unittest.TestCase):
    def test_all_retained_aliases_share_scope_without_rewriting_identifiers(self):
        nodes,proof=identities();before=copy.deepcopy(nodes)
        for patient in ('P','P2','P3'):
            result=scope(patient,nodes,proof,'2026-10-26 12:00:00')
            self.assertEqual(result['patients'],['P','P2','P3']);self.assertEqual(result['primary_patient'],'P2');self.assertEqual(result['patient'],patient)
            self.assertNotIn('reviewer',str(result));self.assertNotIn('requested_by',str(result))
        self.assertEqual(nodes,before)

    def test_unenrolled_legacy_patient_stays_one_identity_without_writes(self):
        self.assertEqual(scope('OLD',[],[],'2026-10-26 12:00:00')['patients'],['OLD'])

    def test_pending_rejected_same_reviewer_or_wrong_source_never_counts_as_merge(self):
        for changes in (dict(status='Pending'),dict(status='Rejected'),dict(action_type='Split'),dict(reviewed_by='requester'),dict(source_patient='OTHER'),dict(target_identity='OTHER'),dict(reviewed_at='2026-10-27 00:00:00')):
            nodes,proof=identities();proof[0].update(changes)
            with self.subTest(changes=changes),self.assertRaises(ValueError):scope('P',nodes,proof,'2026-10-26 12:00:00')

    def test_missing_proof_cycle_duplicate_patient_and_unrelated_root_are_rejected(self):
        edits=[lambda n,a:a.clear(),lambda n,a:n[1].update(merged_into='C',status='Merged'),lambda n,a:n[2].update(patient='P'),lambda n,a:n[2].update(merged_into=None,status='Active',merge_request=None,merged_at=None),lambda n,a:n[0].update(merged_into='MISSING')]
        for edit in edits:
            nodes,proof=identities();edit(nodes,proof)
            with self.assertRaises(ValueError):scope('P',nodes,proof,'2026-10-26 12:00:00')

    def test_split_changes_current_scope_without_removing_original_history(self):
        nodes,proof=identities();nodes[0].update(status='Active',merged_into=None,merge_request=None,merged_at=None)
        self.assertEqual(scope('P',nodes[::2],proof[1:],'2026-10-26 12:00:00')['patients'],['P','P3'])
        self.assertEqual(scope('P2',nodes[1:2],[],'2026-10-26 12:00:00')['patients'],['P2'])

    def test_scope_digest_is_order_independent_but_tracks_approval_changes(self):
        nodes,proof=identities();value=scope('P',nodes,proof,'2026-10-26 12:00:00')['source_digest']
        self.assertEqual(value,scope('P',nodes[::-1],proof[::-1],'2026-10-26 12:00:00')['source_digest'])
        proof[0]['modified']='2026-10-25 10:00:01'
        self.assertNotEqual(value,scope('P',nodes,proof,'2026-10-26 12:00:00')['source_digest'])


def combined():
    c,r=fixture();_,other=fixture()
    c.update(patient_members=['P','P2'],patient_customers={'P':'CUS','P2':'CUS2'},time_zone='Asia/Shanghai',timezone_configured=True)
    for group in ('orders','tasks','sessions','invoices','items'):
        for row in other[group]:
            row['name']+='2'
            if 'patient' in row:row['patient']='P2'
            for key in ('rehab_order','rehab_treatment_task','therapy_session','parent','reference_dn'):
                if row.get(key):row[key]+='2'
            if row.get('customer'):row['customer']='CUS2'
        r[group]+=other[group]
    return c,r


class OriginalPatientFinanceHistory(unittest.TestCase):
    def test_approved_identity_history_keeps_two_original_visits_and_charges(self):
        c,r=combined();before=copy.deepcopy(r);h=assemble(c,r)
        self.assertTrue(h['source_complete'],h['issues']);self.assertEqual(h['counts']['actual_services'],2);self.assertEqual(h['counts']['financial_rows'],2)
        self.assertEqual({(s['source_name'],s['patient'],s['task'],s['rehab_order']) for s in h['services']},{('S','P','K','O'),('S2','P2','K2','O2')})
        self.assertEqual({v['patient'] for v in h['financial_totals']},{'P','P2'});self.assertEqual(r,before)
        collected=dict(anchor=dict(kind='session',name='S',company='C',patient='P'),history=h,evidence=dict(records={'Rehab Order':r['orders'],'Therapy Type':r['therapies'],'Sales Invoice Item':r['items']}))
        facts=assemble_facts(p(),collected)['facts'];self.assertTrue(facts['history_complete'])
        self.assertEqual({e['occurrence'] for e in facts['history'] if e['domain']=='Service'},{'session:S','session:S2'})

    def test_alias_customer_cannot_be_replaced_by_primary_customer(self):
        c,r=combined();r['invoices'][1]['customer']='CUS';h=assemble(c,r)
        self.assertFalse(h['source_complete']);self.assertIn('customer_mismatch',[i['code'] for i in h['issues']])

    def test_native_source_cannot_be_rebound_to_a_different_alias_task(self):
        c,r=combined();r['sessions'][1]['rehab_treatment_task']='K';h=assemble(c,r)
        self.assertFalse(h['source_complete']);self.assertIn('task_mismatch',[i['code'] for i in h['issues']])

    def test_record_outside_approved_scope_is_not_silently_dropped(self):
        c,r=combined();r['sessions'][1]['patient']='UNRELATED';h=assemble(c,r)
        self.assertFalse(h['source_complete']);self.assertTrue(h['issues'])

    def test_incomplete_member_customer_map_cannot_claim_complete_history(self):
        c,r=combined();c['patient_customers'].pop('P2')
        with self.assertRaises(ValueError):assemble(c,r)

    def test_missing_alias_clinical_source_blocks_history_even_if_primary_is_complete(self):
        c,r=combined();r['sessions'][1]['docstatus']='0';r['tasks'][1].update(status='Accepted',therapy_session=None);h=assemble(c,r)
        self.assertFalse(h['source_complete']);self.assertIsNone(h['financial_totals']);self.assertEqual(h['counts']['actual_services'],1)


if __name__=='__main__':unittest.main()

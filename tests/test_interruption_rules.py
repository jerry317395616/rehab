import copy,unittest
from datetime import date,datetime,timedelta
from rehab.interruption_rules import facts_digest,matches,reviewed,required_text,operation,action
from rehab.prescription_rules import validate_occurrences
from test_prescription_rules import prescription

class InterruptionSafetyTests(unittest.TestCase):
    def setUp(self):
        self.run=dict(name='R1',treatment_task='T1',patient='P1',company='C1',rehab_order='O1',episode='E1',encounter_key='ip:V1',actor='A1',status='Interrupted',actual_start='2026-11-04 09:00:00',actual_end='2026-11-04 09:05:00',amount=5,unit='分钟',result='原实际部分训练',reaction='原实际反应',context_digest='c'*64,end_request_digest='e'*64)
        self.handoff={k:self.run[k] for k in ('treatment_task','patient','company','rehab_order','episode','encounter_key')}
        self.handoff.update(name='H1',execution='R1',facts_digest=facts_digest(self.run))
        self.review=dict(name='V1',handoff='H1',action='Review',decision='AllowMakeup',content='医师本人核对原事实后的后续安排',actor='D1',facts_digest=self.handoff['facts_digest'])
    def test_frozen_original_identity_time_dose_and_reaction_are_all_bound(self):
        self.assertTrue(reviewed(self.handoff,self.run,self.review))
        for key in ('patient','company','rehab_order','episode','encounter_key','treatment_task','actual_start','actual_end','amount','reaction','actor','end_request_digest'):
            altered=copy.deepcopy(self.run);altered[key]='different'
            with self.subTest(key=key):self.assertFalse(reviewed(self.handoff,altered,self.review))
    def test_hold_other_execution_or_non_review_cannot_allow_followup(self):
        for changed in (dict(decision='Hold'),dict(decision='NoFurther'),dict(handoff='H2'),dict(action='Handling'),dict(facts_digest='bad'),dict(actor=None),dict(content='')):
            with self.subTest(changed=changed):self.assertFalse(reviewed(self.handoff,self.run,{**self.review,**changed}))
        self.assertFalse(matches(self.handoff,{**self.run,'status':'Ended'}))
    def rows(self,gap=15):
        start=datetime(2026,11,4,9)
        return [dict(key='T1',start=start,end=start+timedelta(minutes=5),actual_end=start+timedelta(minutes=5),source='actual-execution',interrupted=True,interruption_review='V1'),dict(key='T2',start=start+timedelta(minutes=5+gap),end=start+timedelta(minutes=35+gap))]
    def test_reviewed_partial_time_is_preserved_but_still_counts_and_limits_gaps(self):
        rows=self.rows();value=prescription();original=copy.deepcopy(rows)
        self.assertEqual(len(validate_occurrences(value,rows,date(2026,11,4),2)),2);self.assertEqual(rows,original)
        for total,limit,gap in ((1,2,15),(2,1,15),(2,2,14)):
            with self.subTest(total=total,limit=limit,gap=gap),self.assertRaises(ValueError):validate_occurrences(prescription(period_limit=limit),self.rows(gap),date(2026,11,4),total)
    def test_reviewed_partial_requires_physical_source_and_original_actual_end(self):
        for change in ({'interruption_review':None},{'source':'reservation'},{'actual_end':None},{'actual_end':datetime(2026,11,4,9,6)}):
            rows=self.rows();rows[0].update(change)
            with self.subTest(change=change),self.assertRaises(ValueError):validate_occurrences(prescription(),rows,date(2026,11,4),2)
    def test_other_complete_and_proposed_records_keep_normal_duration_gate(self):
        rows=self.rows();rows[1]['end']=rows[1]['start']+timedelta(minutes=1)
        with self.assertRaises(ValueError):validate_occurrences(prescription(),rows,date(2026,11,4),2)
    def test_required_handoff_text_and_operation_context_cleanup(self):
        for value in (None,'',1,' '*20,'x'*4001):
            with self.assertRaises(ValueError):required_text(value,'现场处理')
        self.assertEqual(required_text('  原临床处置  ','现场处理'),'原临床处置')
        with self.assertRaises(RuntimeError):
            with operation('Review'):
                self.assertEqual(action(),'Review');raise RuntimeError()
        self.assertIsNone(action())

if __name__=='__main__':unittest.main()

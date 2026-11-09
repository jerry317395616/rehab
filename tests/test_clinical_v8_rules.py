import unittest
from rehab.clinical_v8_rules import assessment_answers,merge_answers,merge_fields,comparable,require_review,interval
from rehab.treatment_hold_rules import covers_time


class ClinicalRules(unittest.TestCase):
    def setUp(self):
        self.definition={'parameters':[dict(idx=1,parameter='转移',minimum_score=0,maximum_score=5,allowed_scores=[dict(score=0,label='需协助'),dict(score=5,label='独立')]) ]}
    def answer(self,state='Answered',score=0,reason=''):return [dict(idx=1,state=state,score=score,reason=reason)]
    def test_zero_is_a_complete_actual_answer(self):
        value=assessment_answers(self.definition,self.answer(),True)
        self.assertTrue(value['complete']);self.assertEqual(value['total'],0)
    def test_unanswered_does_not_become_zero(self):
        value=assessment_answers(self.definition,self.answer('Unanswered',None))
        self.assertIsNone(value['total']);self.assertFalse(value['complete']);self.assertEqual(value['native'][0]['answered'],0)
    def test_answered_without_score_can_be_retained_as_an_incomplete_draft(self):
        value=assessment_answers(self.definition,self.answer('Answered',None))
        self.assertEqual(value['answers'][0]['state'],'Answered')
        self.assertIsNone(value['answers'][0]['score']);self.assertIsNone(value['total'])
        self.assertFalse(value['complete']);self.assertEqual(value['native'][0]['answered'],0)
        self.assertTrue(value['errors'])
    def test_answered_without_score_cannot_be_submitted(self):
        with self.assertRaises(ValueError):assessment_answers(self.definition,self.answer('Answered',None),True)
    def test_partial_draft_retains_a_real_zero_and_an_unscored_item_separately(self):
        definition={'parameters':[self.definition['parameters'][0],dict(self.definition['parameters'][0],idx=2)]}
        value=assessment_answers(definition,self.answer()+[dict(idx=2,state='Answered',score=None,reason='')])
        self.assertEqual([r['answered'] for r in value['native']],[1,0])
        self.assertEqual([r['score'] for r in value['answers']],[0,None])
        self.assertIsNone(value['total'])
    def test_unable_draft_survives_missing_reason(self):
        value=assessment_answers(self.definition,self.answer('Unable',None))
        self.assertIn('原因',value['errors'][0]['message']);self.assertIsNone(value['total'])
    def test_unable_never_fakes_complete_score(self):
        with self.assertRaises(ValueError):assessment_answers(self.definition,self.answer('Unable',None,'不能配合'),True)
    def test_frozen_choices_reject_intermediate_value(self):
        with self.assertRaises(ValueError):assessment_answers(self.definition,self.answer(score=3),True)
    def test_missing_state_cannot_carry_zero(self):
        with self.assertRaises(ValueError):assessment_answers(self.definition,self.answer('Unable',0,'不能配合'))
    def test_two_sided_different_answer_requires_human_choice(self):
        with self.assertRaises(ValueError):merge_answers(self.answer('Unanswered',None),self.answer(score=0),self.answer(score=5),{})
    def test_human_choice_does_not_rewrite_other_source(self):
        server=self.answer(score=0);local=self.answer(score=5)
        result=merge_answers(self.answer('Unanswered',None),server,local,{'1':'server'})
        self.assertEqual(result,server);self.assertEqual(local[0]['score'],5)
    def test_disjoint_changes_merge_without_overwrite(self):
        base=self.answer('Unanswered',None);self.assertEqual(merge_answers(base,base,self.answer(score=5),{}),self.answer(score=5))
    def test_cross_visit_reports_are_not_comparable(self):
        one=dict(patient='P',encounter_key='ip:1',template_digest='v1',scale_min=0,scale_max=5,score_algorithm='frozen')
        self.assertFalse(comparable([one,dict(one,encounter_key='ip:2')])[0])
    def test_different_rules_are_not_comparable(self):
        one=dict(patient='P',encounter_key='ip:1',template_digest='v1',scale_min=0,scale_max=5,score_algorithm='frozen')
        self.assertFalse(comparable([one,dict(one,template_digest='v2')])[0])
    def test_author_cannot_self_review(self):
        with self.assertRaises(ValueError):require_review('A','A','A','Pending Review')
    def test_different_reviewer_cannot_take_over(self):
        with self.assertRaises(ValueError):require_review('A','B','C','Pending Review')
    def test_effective_stop_is_not_retroactive(self):
        stop=dict(paused_at='2026-11-05 09:00:00',scope_starts_at='2026-11-05 12:00:00',scope_ends_at=None)
        self.assertFalse(covers_time(stop,'2026-11-05 11:00:00','2026-11-05 11:30:00'))
        self.assertTrue(covers_time(stop,'2026-11-05 11:50:00','2026-11-05 12:20:00'))
        self.assertTrue(covers_time(stop,'2027-01-01 12:00:00'))
    def test_zero_length_period_is_rejected(self):
        with self.assertRaises(ValueError):interval('2026-11-05 10:00:00','2026-11-05 10:00:00')
    def test_recorder_metadata_does_not_create_false_answer_conflict(self):
        base=self.answer();server=[dict(base[0],actor='nurse',recorded_at='2026-11-05 09:00:00')]
        self.assertEqual(merge_answers(base,server,self.answer(score=5),{}),self.answer(score=5))
    def test_two_sided_conclusion_changes_require_choice(self):
        with self.assertRaises(ValueError):merge_fields({'conclusion':'a'},{'conclusion':'b'},{'conclusion':'c'},{})
    def test_unchanged_local_conclusion_preserves_server(self):
        self.assertEqual(merge_fields({'conclusion':'a'},{'conclusion':'b'},{'conclusion':'a'},{})['conclusion'],'b')
    def test_scalar_choice_keeps_selected_source(self):
        self.assertEqual(merge_fields({'notes':'a'},{'notes':'b'},{'notes':'c'},{'notes':'server'})['notes'],'b')

if __name__=='__main__':unittest.main()

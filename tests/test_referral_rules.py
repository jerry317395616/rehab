import unittest
from rehab.referral_rules import application, feedback, transition

class ReferralRulesTests(unittest.TestCase):
    def test_complete_application_and_no_implied_data(self):
        v={'reason':'肌力下降','clinical_question':'评估活动能力','contact':'病区医生','expected_at':'2026-11-03 10:00:00'}
        self.assertEqual(application(v)['expected_at'],'2026-11-03 10:00:00')
        for key in v:
            with self.subTest(key=key),self.assertRaises(ValueError):application(v|{key:''})
        with self.assertRaises(ValueError):application(v|{'expected_at':'2026-11-03T10:00:00+08:00'})
    def test_return_and_resubmit_only_originator(self):
        self.assertEqual(transition('Submitted','return',is_recipient=True,is_rehab_clinician=True),'Returned')
        self.assertEqual(transition('Returned','resubmit',is_requester=True),'Submitted')
        with self.assertRaises(ValueError):transition('Returned','resubmit',is_recipient=True,is_rehab_clinician=True)
        with self.assertRaises(ValueError):transition('Submitted','accept',is_requester=True)
    def test_transfer_and_clinical_feedback_require_recipient(self):
        self.assertEqual(transition('Submitted','accept',is_recipient=True,is_rehab_clinician=True),'Accepted')
        self.assertEqual(transition('Accepted','transfer',is_recipient=True,is_rehab_clinician=True),'Submitted')
        self.assertEqual(transition('Accepted','feedback',is_recipient=True,is_rehab_clinician=True),'Feedback')
        with self.assertRaises(ValueError):transition('Submitted','feedback',is_recipient=True,is_rehab_clinician=True)
        with self.assertRaises(ValueError):transition('Accepted','feedback',is_rehab_clinician=True)
    def test_unsuitable_cannot_be_reported_without_reason_and_review_conditions(self):
        v={'outcome':'Not Suitable','assessment':'','plan':'','reason':'临床不稳定','reassessment':'病情稳定后重新评估'}
        self.assertEqual(feedback(v)['outcome'],'Not Suitable')
        for k in ('reason','reassessment'):
            with self.assertRaises(ValueError):feedback(v|{k:''})
        with self.assertRaises(ValueError):feedback(v|{'outcome':'Suitable'})
        self.assertEqual(feedback(v|{'outcome':'Suitable','assessment':'已评估','plan':'后续计划'})['outcome'],'Suitable')

if __name__=='__main__':unittest.main()

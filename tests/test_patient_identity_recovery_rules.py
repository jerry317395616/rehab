import unittest
from rehab.patient_identity_rules import decision


class PatientIdentityRecoveryDecisionTests(unittest.TestCase):
    def test_independent_reviewer_can_apply_or_reject(self):
        self.assertEqual(decision('Submitted','author','reviewer','apply'),'Applied')
        self.assertEqual(decision('Submitted','author','reviewer','reject'),'Rejected')

    def test_author_cannot_review(self):
        for action in ('apply','reject'):
            with self.subTest(action=action), self.assertRaises(ValueError):
                decision('Submitted','author','author',action)

    def test_only_author_can_cancel(self):
        self.assertEqual(decision('Submitted','author','author','cancel'),'Cancelled')
        with self.assertRaises(ValueError):decision('Submitted','author','reviewer','cancel')

    def test_closed_or_incomplete_requests_cannot_be_decided(self):
        for status,author,actor,action in [('Applied','author','reviewer','apply'),
                                            ('Submitted','','reviewer','apply'),
                                            ('Submitted','author','','apply'),
                                            ('Submitted','author','reviewer','unknown')]:
            with self.subTest(status=status,action=action), self.assertRaises(ValueError):
                decision(status,author,actor,action)

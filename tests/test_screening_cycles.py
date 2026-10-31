import unittest

from rehab.screening_cycles import MAX_CYCLES, first_key, next_key, ordered_cases


class ScreeningCycleTests(unittest.TestCase):
    def test_legacy_root_and_unordered_followups_form_one_chain(self):
        rows=[dict(name='C',case_key=next_key('B')),dict(name='A',case_key=first_key('R','IP')),
              dict(name='B',case_key=next_key('A'))]
        self.assertEqual(ordered_cases(rows,'R','IP'),['A','B','C'])
        self.assertEqual(ordered_cases([],'R','IP'),[])

    def test_missing_root_or_orphan_never_silently_disappears(self):
        root=dict(name='A',case_key=first_key('R','IP'))
        for rows in ([dict(name='B',case_key=next_key('A'))],
                     [root,dict(name='C',case_key=next_key('missing'))],
                     [root,dict(name='A',case_key=next_key('A'))],
                     [root,dict(name='B',case_key=root['case_key'])]):
            with self.subTest(rows=rows),self.assertRaises(ValueError):
                ordered_cases(rows,'R','IP')

    def test_scope_limit_fails_before_truncation(self):
        with self.assertRaises(ValueError):ordered_cases([{}]*(MAX_CYCLES+1),'R','IP')

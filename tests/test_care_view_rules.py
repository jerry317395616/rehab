import unittest
from rehab.care_view_rules import field_sections,record_state,actual_minutes,missing_fields


class CareViewTests(unittest.TestCase):
    def test_sections_preserve_all_frozen_keys_without_inference(self):
        fields=[dict(key='f004',label='自定义风险评分'),dict(key='f001',label='操作前患者状态与风险核对'),dict(key='f099',label='实际手法')]
        self.assertEqual(field_sections(fields),dict(precheck=['f001'],procedure=['f004','f099']))

    def test_unrecorded_and_cancelled_records_are_not_drafts(self):
        self.assertEqual(record_state([]),'empty');self.assertEqual(record_state([dict(status='Cancelled',docstatus=0)]),'empty')

    def test_partial_scope_never_claims_no_record(self):
        self.assertEqual(record_state([],False),'unknown')

    def test_duplicate_active_records_require_reconciliation(self):
        self.assertEqual(record_state([dict(status='Draft',docstatus=0),dict(status='Submitted',docstatus=1)]),'unknown')

    def test_archiving_requires_submitted_docstatus(self):
        self.assertEqual(record_state([dict(status='Submitted',docstatus=0)]),'unknown');self.assertEqual(record_state([dict(status='Submitted',docstatus=1)]),'archived')

    def test_zero_and_explicit_no_are_answered_values(self):
        schema={'fields':[dict(key='n',required=True),dict(key='c',required=True)]}
        self.assertEqual(missing_fields(schema,dict(n=0,c=0),'a','b','结论','No',''),[])

    def test_missing_and_adverse_notes_are_independent(self):
        schema={'fields':[dict(key='n',required=True),dict(key='p',required=True)]}
        self.assertEqual(missing_fields(schema,dict(n=None,p=[]),None,None,'','Yes',''),['n','p','actual_start','actual_end','outcome','adverse_notes'])

    def test_actual_duration_does_not_invent_missing_or_reversed_time(self):
        self.assertIsNone(actual_minutes(None,None));self.assertIsNone(actual_minutes('2026-10-26 10:00','2026-10-26 09:00'))
        self.assertEqual(actual_minutes('2026-10-26 09:00:00','2026-10-26 09:25:30'),25.5)

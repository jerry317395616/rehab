import copy
import unittest
from rehab.case_note_rules import parse,validate_kind,operation,OPERATION,SUMMARY_FIELDS

def sample():
    return dict(title='病例',body='',summary={k:'' for k in SUMMARY_FIELDS},participants=['a'],sources=[])

class CaseNoteRulesTests(unittest.TestCase):
    def test_discussion_requires_another_participant_and_body(self):
        v=sample();v['body']='实际沟通'
        with self.assertRaises(ValueError):validate_kind('Discussion',parse(v),True)
        v['participants'].append('b');validate_kind('Discussion',parse(v),True)
        v['body']=' '
        with self.assertRaises(ValueError):validate_kind('Discussion',parse(v),True)
    def test_summary_draft_can_be_empty_but_archive_requires_facts(self):
        v=sample();validate_kind('Summary',parse(v),False)
        with self.assertRaises(ValueError):validate_kind('Summary',parse(v),True)
        v['summary']['outcome']='实际阶段记录';validate_kind('Summary',parse(v),True)
    def test_summary_and_discussion_fields_cannot_be_confused(self):
        v=sample();v['body']='沟通';v['summary']['goals']='目标';v['participants'].append('b')
        for kind in ('Summary','Discussion','Unknown'):
            with self.assertRaises(ValueError):validate_kind(kind,parse(v),True)
    def test_duplicate_participants_and_sources_are_rejected(self):
        v=sample();v['participants']=['a','a']
        with self.assertRaises(ValueError):parse(v)
        v=sample();item=dict(section='orders',name='a',modified='2026-01-01',scope='patient');v['sources']=[item,copy.deepcopy(item)]
        with self.assertRaises(ValueError):parse(v)
    def test_input_contract_excludes_ca_or_fake_archive_flags(self):
        for key in ('signed','signature_verified','emr_archived'):
            v=sample();v[key]=True
            with self.assertRaises(ValueError):parse(v)
    def test_revision_reason_is_optional_for_legacy_and_preserved_when_provided(self):
        legacy=sample();self.assertNotIn('revision_reason',parse(legacy))
        revised={**legacy,'revision_reason':'核对原执行记录后修订'}
        self.assertEqual(parse(revised)['revision_reason'],'核对原执行记录后修订')
    def test_operation_restores_after_exception(self):
        with self.assertRaises(RuntimeError):
            with operation('edit'):
                self.assertEqual(OPERATION.get(),'edit');raise RuntimeError()
        self.assertIsNone(OPERATION.get())

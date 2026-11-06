import unittest
from rehab.acupoint_review_rules import selection,batch_digest

class ReviewSelection(unittest.TestCase):
    def test_valid_selection_is_canonical(self):
        self.assertEqual(selection('["b","a"]'),['a','b'])
        self.assertEqual(batch_digest([{'name':'a','source':'x'}]),batch_digest([{'source':'x','name':'a'}]))
    def test_reject_empty_duplicate_invalid_or_oversize(self):
        for value in ([],['a','a'],[''],[' a'],['x\n'],['x'*141],list(map(str,range(101))),{},None,'[invalid'):
            with self.subTest(value=value),self.assertRaises(ValueError):selection(value)
    def test_preview_digest_changes_with_source_or_modified(self):
        row={'name':'x','source_reference':'actual source','modified':'one'}
        for change in ({'source_reference':'changed'}, {'modified':'two'}, {'name':'different'}):
            self.assertNotEqual(batch_digest([row]),batch_digest([row|change]))
    def test_detailed_review_preserves_legacy_digest_and_binds_new_fields(self):
        row={'name':'point','location':'legacy location'}
        details=('meridian_course','related_zangfu','clinical_effects')
        self.assertEqual(batch_digest([row]),batch_digest([row|dict.fromkeys(details,'')]))
        for field in details:
            self.assertNotEqual(batch_digest([row]),batch_digest([row|{field:'clinical text'}]))

if __name__=='__main__':unittest.main()

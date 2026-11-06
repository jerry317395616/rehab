import unittest
from rehab.document_v10_qc_rules import definition,independent,ratio,confirm,source_versions_match

class QualityRules(unittest.TestCase):
    def valid(self):
        return dict(rule_code='QC-EVAL',rule_type='assessment_timeliness',numerator='按时完成',denominator='本期到期任务',exclusions='取消任务',time_basis='due_date',deduplication='每任务一次',threshold_hours=0,responsible='doctor',warning=dict(mode='提示',threshold=80,recipient='reviewer',channel='站内通知',dedupe_hours=24))
    def test_unavailable_sources_do_not_form_false_denominator(self):
        result=ratio([dict(included=True,numerator=True),dict(included=True,numerator=False),dict(included=False,unavailable=True),dict(included=True,unavailable=True)])
        self.assertEqual(result['denominator'],2);self.assertEqual(result['numerator'],1);self.assertEqual(result['rate'],50)
    def test_empty_scope_is_not_one_hundred_percent(self):
        self.assertIsNone(ratio([])['rate'])
    def test_definition_requires_explanation_and_supported_engine(self):
        definition(self.valid())
        for key in ('denominator','numerator','exclusions','deduplication','responsible'):
            data=self.valid();data[key]=''
            with self.assertRaises(ValueError):definition(data)
        data=self.valid();data['rule_type']='eval(arbitrary)'
        with self.assertRaises(ValueError):definition(data)
    def test_undefined_notification_channel_is_rejected(self):
        data=self.valid();data['warning']['channel']='SMS'
        with self.assertRaises(ValueError):definition(data)
    def test_negative_or_nan_threshold_is_rejected(self):
        for invalid in (-1,10000,float('nan')):
            data=self.valid();data['threshold_hours']=invalid
            with self.assertRaises(ValueError):definition(data)
    def test_author_and_responsible_cannot_review(self):
        for author,assignee,reviewer,actor in [('a','b','a','a'),('a','b','b','b'),('a','b','c','d')]:
            with self.assertRaises(ValueError):independent(author,assignee,reviewer,actor,'Pending Review')
        independent('a','b','c','c','Pending Review')
    def test_completed_decision_cannot_be_repeated_as_new_review(self):
        with self.assertRaises(ValueError):independent('a','b','c','c','Approved')
    def test_checkbox_text_is_not_confirmation(self):
        for v in ('true','yes',False,None):
            with self.assertRaises(ValueError):confirm(v)
        confirm(True)
    def test_old_attachment_version_does_not_match_source_revision(self):
        refs=[dict(doctype='D',name='X',digest='v0')]
        self.assertFalse(source_versions_match(refs,{('D','X'):dict(digest='v1')}))
        self.assertTrue(source_versions_match(refs,{('D','X'):dict(digest='v0')}))

if __name__=='__main__':unittest.main()

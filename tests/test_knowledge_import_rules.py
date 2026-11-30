import copy,json,unittest
from rehab.knowledge_import_rules import batch
from tests.test_knowledge_rules import content

class KnowledgeImportTests(unittest.TestCase):
    def test_normalize_preserves_order_and_distinct_purposes(self):
        first=content(title='TEST A');second=content(title='TEST A',audience='Education')
        self.assertEqual([x['audience'] for x in batch(json.dumps([first,second]))],['Professional','Education'])
    def test_invalid_or_partial_batch_rejected(self):
        for value in ([],[content()]*21,[content(),content()], [content(),content(title='')],'{bad',{'title':'x'},'x'*(512*1024+1)):
            with self.subTest(value=str(value)[:80]),self.assertRaises(ValueError):batch(value)
    def test_no_cross_family_media(self):
        value=content(blocks=[dict(key='b1',kind='Media',media='PRIVATE',caption='TEST')])
        with self.assertRaises(ValueError):batch([value])
    def test_entire_normalization_and_source_url_rules_apply(self):
        bad=content(title='TEST different',rights_basis='Reference',references=[dict(title='TEST',url='http://example.invalid',note='TEST')])
        with self.assertRaises(ValueError):batch([content(),bad])

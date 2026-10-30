import copy
import unittest
from rehab.knowledge_rules import normalize,canonical,plain,media_names,byte_range,knowledge_operation,operation,confirmation,submit_batch_items


def content(**changes):
    return dict(schema='rehab-knowledge-v1',title='TEST knowledge',audience='Professional',category='TEST category',impairment='TEST impairment',tags=['TEST'],
        summary='TEST synthetic summary',blocks=[dict(key='b1',kind='Paragraph',text='TEST synthetic content only')],
        references=[dict(title='TEST reference',url='https://example.invalid/guide',note='TEST synthetic URL only')],rights_basis='Original',rights_note='TEST original material',
        public_access=False,review_due_on='2030-01-01') | changes


class KnowledgeRulesTests(unittest.TestCase):
    def test_batch_submission_is_closed_bounded_and_deterministic(self):
        import json
        row=lambda name:dict(name=name,modified='2026-10-30 12:00:00.123456')
        self.assertEqual([x['name'] for x in submit_batch_items(json.dumps([row('B'),row('A')]))],['A','B'])
        for value in ([],[row(str(i)) for i in range(21)],[row('A'),row('A')],[row('A')|{'other':1}],
                      [row('A\nB')],[dict(name='A',modified='')],[dict(name=None,modified='x')],'x'*12001):
            with self.subTest(value=value),self.assertRaises(ValueError):submit_batch_items(value)

    def test_complete_document_is_canonical_and_searchable(self):
        value=normalize(content());self.assertEqual(normalize(canonical(value)),value)
        self.assertIn('TEST impairment',plain(value));self.assertIn('TEST synthetic content',plain(value))

    def test_document_fields_are_closed(self):
        for change in ({'sql':'select 1'},{'schema':'unknown'},{'title':''},{'title':'<script>bad</script>'},{'summary':''}):
            with self.subTest(change=change),self.assertRaises(ValueError):normalize(content() | change)

    def test_public_professional_content_is_rejected(self):
        with self.assertRaises(ValueError):normalize(content(public_access=True))
        self.assertTrue(normalize(content(audience='Education',public_access=True))['public_access'])

    def test_public_scope_must_be_an_explicit_boolean(self):
        for value in ('true',1,None):
            with self.subTest(value=value),self.assertRaises(ValueError):normalize(content(public_access=value))

    def test_form_checkbox_false_cannot_be_interpreted_as_a_truthy_string(self):
        self.assertFalse(confirmation('false','TEST'));self.assertTrue(confirmation('true','TEST'))
        self.assertFalse(confirmation(False,'TEST'));self.assertTrue(confirmation(True,'TEST'))
        for value in (None,0,1,'yes','1','0',''):
            with self.subTest(value=value),self.assertRaises(ValueError):confirmation(value,'TEST')

    def test_duplicate_tags_and_unbounded_lists_are_rejected(self):
        for tags in (['x','x'],['x']*21,[None]):
            with self.subTest(tags=tags),self.assertRaises(ValueError):normalize(content(tags=tags))

    def test_reference_or_permission_requires_a_source(self):
        for basis in ('Reference','Permission'):
            with self.subTest(basis=basis),self.assertRaises(ValueError):normalize(content(rights_basis=basis,references=[]))

    def test_sources_cannot_include_credentials_scripts_or_cleartext_http(self):
        for address in ('javascript:alert(1)','http://example.invalid','https://user:password@example.invalid','https://example.invalid/a b'):
            with self.subTest(address=address),self.assertRaises(ValueError):normalize(content(references=[dict(title='TEST',url=address,note='TEST')]))

    def test_review_date_is_strict_iso_not_a_guessed_date(self):
        for day in ('20261025','10/25/2026','2026-02-29',''):
            with self.subTest(day=day),self.assertRaises(ValueError):normalize(content(review_due_on=day))

    def test_arbitrary_html_and_remote_media_blocks_are_not_supported(self):
        for block in (dict(key='b1',kind='HTML',html='<script>bad()</script>'),dict(key='b1',kind='Media',media='x',caption='TEST',src='https://example.invalid/track')):
            with self.subTest(block=block),self.assertRaises(ValueError):normalize(content(blocks=[block]))

    def test_literal_markup_is_preserved_as_text_for_safe_dom_rendering(self):
        value=normalize(content(blocks=[dict(key='b1',kind='Paragraph',text='<img src=x onerror=alert(1)>')]))
        self.assertEqual(value['blocks'][0]['text'],'<img src=x onerror=alert(1)>')

    def test_block_identity_is_stable_and_unique(self):
        value=content();value['blocks']*=2
        with self.assertRaises(ValueError):normalize(value)
        with self.assertRaises(ValueError):normalize(content(blocks=[dict(key='../x',kind='Paragraph',text='TEST')]))

    def test_media_list_is_deduplicated_without_losing_captions(self):
        value=normalize(content(blocks=[dict(key='b1',kind='Media',media='test-media',caption='First view'),dict(key='b2',kind='Media',media='test-media',caption='Second view')]))
        self.assertEqual(media_names(value),['test-media']);self.assertEqual(len(value['blocks']),2)

    def test_empty_bullets_or_media_alt_text_are_rejected(self):
        for block in (dict(key='b1',kind='Bullets',items=[]),dict(key='b1',kind='Media',media='x',caption='')):
            with self.subTest(block=block),self.assertRaises(ValueError):normalize(content(blocks=[block]))

    def test_long_documents_fail_instead_of_being_silently_truncated(self):
        blocks=[dict(key='b'+str(i),kind='Paragraph',text='x'*5000) for i in range(13)]
        with self.assertRaises(ValueError):normalize(content(blocks=blocks))

    def test_full_open_and_closed_byte_ranges(self):
        self.assertEqual(byte_range(None,100),(0,99,False));self.assertEqual(byte_range('bytes=2-5',100),(2,5,True))
        self.assertEqual(byte_range('bytes=90-',100),(90,99,True));self.assertEqual(byte_range('bytes=90-200',100),(90,99,True))

    def test_suffix_ranges_are_bounded(self):
        self.assertEqual(byte_range('bytes=-4',100),(96,99,True));self.assertEqual(byte_range('bytes=-200',100),(0,99,True))

    def test_invalid_or_multiple_ranges_are_rejected(self):
        for header in ('bytes=0-1,3-4','items=1-2','bytes=-','bytes=-0','bytes=100-','bytes=20-10','bytes=a-4'):
            with self.subTest(header=header),self.assertRaises(ValueError):byte_range(header,100)

    def test_internal_mutation_authorization_resets_after_failure(self):
        self.assertIsNone(operation())
        with self.assertRaises(RuntimeError):
            with knowledge_operation('publish'):
                self.assertEqual(operation(),'publish');raise RuntimeError()
        self.assertIsNone(operation())

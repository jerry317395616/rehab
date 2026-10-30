import copy,json,unittest
from rehab.assessment_rules import digest
from rehab.knowledge_rules import normalize,canonical,plain
from rehab.knowledge_source_rules import verified_content,valid_publication,event_references


def article():
    return normalize(dict(schema='rehab-knowledge-v1',title='TEST knowledge',audience='Professional',category='TEST category',impairment='',tags=['TEST'],summary='TEST synthetic summary',blocks=[dict(key='b1',kind='Paragraph',text='TEST synthetic only')],references=[dict(title='TEST source',url='https://example.invalid/source',note='TEST synthetic source')],rights_basis='Original',rights_note='TEST original fixture only',public_access=False,review_due_on='2030-01-01'))


class KnowledgeSourceRules(unittest.TestCase):
    def test_history_system_references_preserve_exact_current_source_identity(self):
        self.assertEqual(event_references('media_uploaded','上传私有素材 TEST_media-1'),[('Rehab Knowledge Media','TEST_media-1')])
        self.assertEqual(event_references('superseded','新版本 TEST_article-2 经临床审核发布'),[('Rehab Knowledge Article','TEST_article-2')])
        for action in ('created','edited','assign_editor','submit','return','publish','withdraw','discard'):
            self.assertEqual(event_references(action,'TEST audit note'),[])

    def test_unrecognized_or_ambiguous_history_references_fail_closed(self):
        for action,reason in [('unknown','TEST'),('media_uploaded','上传私有素材 TEST two'),('media_uploaded','上传私有素材 TEST\n'),('media_uploaded',None),('superseded','新版本 TEST 经临床审核发布 and more')]:
            with self.subTest(action=action,reason=reason),self.assertRaises(ValueError):event_references(action,reason)

    def verified(self,value=None,**changes):
        value=value or article();args=dict(raw=canonical(value),content_digest=digest(value),search_text=plain(value),indexed=value,links=[]);args.update(changes);return verified_content(**args)

    def test_canonical_frozen_body_and_derived_index_match(self):
        self.assertEqual(self.verified(),article())

    def test_same_body_with_wrong_digest_or_search_copy_is_rejected(self):
        for change in ({'content_digest':'0'*64},{'search_text':'TEST changed copy'}):
            with self.subTest(change=change),self.assertRaises(ValueError):self.verified(**change)

    def test_semantically_equal_noncanonical_json_is_rejected(self):
        with self.assertRaises(ValueError):self.verified(raw=json.dumps(article(),ensure_ascii=False))

    def test_hidden_index_does_not_override_frozen_body(self):
        for field,value in [('title','Changed'),('audience','Education'),('public_access',True),('review_due_on','2031-01-01')]:
            index=copy.deepcopy(article());index[field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):self.verified(indexed=index)

    def test_media_links_match_exact_set_and_complete_hash(self):
        v=article();v['blocks'].append(dict(key='b2',kind='Media',media='TEST_MEDIA',caption='TEST image'))
        links=[dict(media='TEST_MEDIA',sha256='a'*64)];self.assertEqual(self.verified(v,links=links),v)
        for bad in ([],links*2,[dict(media='OTHER',sha256='a'*64)],[dict(media='TEST_MEDIA',sha256='short')]):
            with self.subTest(links=bad),self.assertRaises(ValueError):self.verified(v,links=bad)

    def published(self,**changes):
        value=dict(status='Published',review_due_on='2030-01-01',reviewed_by='reviewer',created_by='author',last_edited_by='editor',reviewed_at='2026-10-29 12:00:00',review_note='TEST independent review',published_at='2026-10-29 12:00:00',company='TEST',family='family',active_key=digest(['TEST','family']));value.update(changes);return valid_publication(value,'2026-10-29')

    def test_current_independent_publication_fact_is_valid(self):
        self.assertTrue(self.published());self.assertTrue(self.published(review_due_on='2026-10-29'))

    def test_self_review_missing_review_or_changed_active_version_is_not_valid(self):
        for change in ({'reviewed_by':'author'},{'reviewed_by':'editor'},{'draft_editor':'reviewer'},{'reviewed_at':None},{'review_note':'  '},{'published_at':None},{'active_key':'changed'},{'family':'other'},{'status':'Superseded'}):
            with self.subTest(change=change):self.assertFalse(self.published(**change))

    def test_expired_or_invalid_dates_do_not_count_as_current_publication(self):
        for value in ('2026-10-28','invalid','2030-13-01',None):
            with self.subTest(value=value):self.assertFalse(self.published(review_due_on=value))

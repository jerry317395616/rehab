import unittest

from rehab.tcm_board_rules import classification


def form(**changes):
    return dict(name='form', status='Published', category='cat', template_title='已审核表单', revision=2, **changes)


def categories(**changes):
    value = dict(company='hospital', category_name='针灸', enabled=1)
    value.update(changes)
    return {'cat': value}


class TCMBoardRulesTests(unittest.TestCase):
    def test_current_published_category_is_identified_without_authorizing_treatment(self):
        result = classification('hospital', [form()], True, categories())
        self.assertEqual(result['state'], 'published')
        self.assertEqual(result['category_name'], '针灸')
        self.assertIn('实际执行仍须核对', result['reason'])

    def test_missing_source_permissions_do_not_mean_not_tcm(self):
        self.assertEqual(classification('hospital', [], False, {})['state'], 'unknown')
        self.assertEqual(classification('hospital', [form()], False, categories())['state'], 'unknown')
        self.assertEqual(classification('hospital', [form()], True, {})['state'], 'unknown')

    def test_no_historical_template_is_not_a_medical_classification(self):
        result = classification('hospital', [], True, {})
        self.assertEqual(result['state'], 'none')
        self.assertIn('没有已审核', result['reason'])

    def test_withdrawn_and_ambiguous_versions_require_review(self):
        self.assertEqual(classification('hospital', [dict(form(), status='Withdrawn')], True, categories())['state'], 'review')
        self.assertEqual(classification('hospital', [form(), dict(form(), name='other')], True, categories())['state'], 'review')

    def test_disabled_or_wrong_company_category_does_not_become_active(self):
        for changes in ({'enabled':0}, {'company':'other'}, {'category_name':''}):
            with self.subTest(changes=changes):
                self.assertEqual(classification('hospital', [form()], True, categories(**changes))['state'], 'review')

    def test_explicit_tag_is_visible_before_a_form_is_published(self):
        result = classification('hospital', [], True, categories(), 'cat')
        self.assertEqual((result['state'], result['category_name']), ('none', '针灸'))

    def test_conflicting_template_never_appears_ready(self):
        other = dict(form(), category='different')
        result = classification('hospital', [other], True, categories(), 'cat')
        self.assertEqual(result['state'], 'review')
        self.assertNotIn('category_name', result)


if __name__ == '__main__':
    unittest.main()

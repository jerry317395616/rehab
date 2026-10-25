import copy
import unittest
from rehab.protocol_rules import normalize, defaults, empty_defaults, selection, matches, canonical, protocol_operation, operation


def treatment(key='t1', **changes):
    return dict(key=key, kind='Treatment', title='TEST synthetic treatment', default_selected=False, therapy_type='TEST therapy',
                sessions_planned=None, frequency='', clinical_notes='', order_term='', defaults=empty_defaults()) | changes


def assessment(key='a1', **changes):
    return dict(key=key, kind='Assessment', title='TEST synthetic assessment', default_selected=False, template='TEST scale',
                template_digest='a'*64, stage='Initial', role='Rehab Therapist') | changes


def content(kind='Recommendation', **changes):
    return dict(schema='rehab-protocol-v1', title='TEST protocol', kind=kind, category='TEST type', impairment='TEST impairment',
        description='TEST configuration, not clinical guidance', reference='TEST original fixture', review_due_on='2030-01-01',
        recommend_enabled=kind=='Recommendation', recommend_default=False, combination='Select', business_type='Mixed',
        assessment_dispatch=False, treatment_dispatch=True,
        rule=dict(template='TEST scale', template_digest='a'*64, minimum=0, maximum=10) if kind=='Recommendation' else None,
        items=[assessment(), treatment()]) | changes


class ProtocolRulesTests(unittest.TestCase):
    def test_empty_doses_remain_empty(self):
        value=normalize(content());self.assertIsNone(value['items'][1]['sessions_planned']);self.assertEqual(value['items'][1]['defaults'],empty_defaults())

    def test_canonical_round_trip(self):
        value=normalize(content());self.assertEqual(normalize(canonical(value)),value)

    def test_unknown_fields_and_schema_rejected(self):
        for change in ({'sql':'select 1'},{'schema':'future'},{'patient':'TEST patient'}):
            with self.subTest(change=change),self.assertRaises(ValueError):normalize(content()|change)

    def test_no_patient_risk_or_signatures_in_defaults(self):
        for key in ('risk','signature_verified','assessed_at','patient'):
            with self.subTest(key=key),self.assertRaises(ValueError):defaults(empty_defaults()|{key:'TEST'})

    def test_exact_booleans_only(self):
        for field in ('recommend_enabled','recommend_default','assessment_dispatch','treatment_dispatch'):
            for value in ('false',0,1,None):
                with self.subTest(field=field,value=value),self.assertRaises(ValueError):normalize(content(**{field:value}))

    def test_default_requires_recommendation_enabled(self):
        with self.assertRaises(ValueError):normalize(content(recommend_enabled=False,recommend_default=True))

    def test_order_set_does_not_accept_result_rules(self):
        self.assertIsNone(normalize(content('Order Set'))['rule'])
        for change in ({'recommend_enabled':True},{'rule':content()['rule']}):
            with self.subTest(change=change),self.assertRaises(ValueError):normalize(content('Order Set',**change))

    def test_recommendation_requires_treatment(self):
        with self.assertRaises(ValueError):normalize(content(items=[assessment()]))

    def test_business_type_must_match_rows(self):
        for kind in ('Assessment','Treatment'):
            with self.subTest(kind=kind),self.assertRaises(ValueError):normalize(content(business_type=kind))

    def test_duplicate_and_bad_item_keys_rejected(self):
        for key in ('a1','<img>','1bad'):
            with self.subTest(key=key),self.assertRaises(ValueError):normalize(content(items=[assessment(),treatment(key)]))

    def test_row_count_and_required_fields(self):
        for items in ([],[treatment('t'+str(i)) for i in range(31)]):
            with self.subTest(count=len(items)),self.assertRaises(ValueError):normalize(content(items=items))

    def test_date_is_strict_iso(self):
        for value in ('20300101','2030-02-30','01/01/2030',''):
            with self.subTest(value=value),self.assertRaises(ValueError):normalize(content(review_due_on=value))

    def test_inclusive_score_bounds_and_exact_version(self):
        value=normalize(content());source=dict(assessment_template='TEST scale',template_digest='a'*64,total_score=0)
        self.assertTrue(matches(value,source,'TEST type','TEST impairment'))
        self.assertTrue(matches(value,source|{'total_score':10},'TEST type','TEST impairment'))
        for change in ({'total_score':-1},{'total_score':11},{'template_digest':'b'*64},{'assessment_template':'other'}):
            with self.subTest(change=change):self.assertFalse(matches(value,source|change,'TEST type','TEST impairment'))

    def test_type_and_impairment_are_explicit_not_fuzzy(self):
        value=normalize(content());source=dict(assessment_template='TEST scale',template_digest='a'*64,total_score=5)
        self.assertFalse(matches(value,source,'TEST','TEST impairment'));self.assertFalse(matches(value,source,'TEST type','other'))

    def test_disabled_recommendations_do_not_match(self):
        self.assertFalse(matches(normalize(content(recommend_enabled=False)),dict(assessment_template='TEST scale',template_digest='a'*64,total_score=5),'TEST type','TEST impairment'))

    def test_select_can_take_partial_enabled_items(self):
        value=normalize(content(assessment_dispatch=True));self.assertEqual([r['key'] for r in selection(value,['t1'])],['t1'])

    def test_disabled_dispatch_cannot_be_selected(self):
        with self.assertRaises(ValueError):selection(normalize(content()),['a1'])

    def test_all_means_all_enabled_rows(self):
        value=normalize(content(combination='All',assessment_dispatch=True))
        with self.assertRaises(ValueError):selection(value,['t1'])
        self.assertEqual(len(selection(value,['t1','a1'])),2)

    def test_unknown_duplicate_and_empty_selection_rejected(self):
        for selected in ([],['t1','t1'],['unknown'],None):
            with self.subTest(selected=selected),self.assertRaises(ValueError):selection(normalize(content()),selected)

    def test_null_is_distinct_from_zero(self):
        for value in (True,0,-1,'1.5'):
            with self.subTest(value=value),self.assertRaises(ValueError):normalize(content(items=[treatment(sessions_planned=value)]))
        self.assertEqual(defaults(empty_defaults()|{'gap_minutes':0})['gap_minutes'],0)

    def test_no_inverse_duration_or_duplicate_weekdays(self):
        for change in ({'duration_min':30,'duration_max':20},{'weekdays':[0,0]},{'weekdays':[7]}):
            with self.subTest(change=change),self.assertRaises(ValueError):defaults(empty_defaults()|change)

    def test_operation_context_restores_on_failure(self):
        self.assertIsNone(operation())
        with self.assertRaises(RuntimeError):
            with protocol_operation('apply'):
                self.assertEqual(operation(),'apply');raise RuntimeError()
        self.assertIsNone(operation())


if __name__=='__main__':unittest.main()

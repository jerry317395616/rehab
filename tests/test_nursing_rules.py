import unittest
from rehab.nursing_rules import dimensions, keyword, order_names, report_view, date_value


class NursingQueryRulesTests(unittest.TestCase):
    def test_any_ordered_subset_of_all_five_dimensions(self):
        value=['care_setting','company','department','project','staff']
        self.assertEqual(dimensions(value),value)
        self.assertEqual(dimensions('["project","staff"]'),['project','staff'])

    def test_invalid_and_duplicate_dimensions_do_not_fall_back_silently(self):
        for value in ([],['staff','staff'],['patient'],['count(*)'],{},'invalid'):
            with self.subTest(value=value),self.assertRaises(ValueError):dimensions(value)

    def test_like_wildcards_remain_literal_search_terms(self):
        self.assertEqual(keyword(' A_%\\ '),'A\\_\\%\\\\')

    def test_report_views_contain_no_arbitrary_fields_or_query_language(self):
        self.assertEqual(report_view('我的护理统计','week',['project'])['period'],'week')
        for args in (('', 'week',['staff']),('x','hour',['staff']),('x','day',['select patient'])):
            with self.assertRaises(ValueError):report_view(*args)

    def test_print_list_is_bounded_and_distinct(self):
        self.assertEqual(order_names('["A","B"]'),['A','B'])
        for value in ([],['A','A'],['x']*51,{},'[1]'):
            with self.subTest(value=value),self.assertRaises(ValueError):order_names(value)

    def test_dates_are_explicit_and_calendar_valid(self):
        self.assertEqual(str(date_value('2024-02-29')),'2024-02-29')
        for value in ('2025-02-29','2026/10/24',[],0,False,''):
            with self.subTest(value=value),self.assertRaises(ValueError):date_value(value,required=True)

import unittest
from datetime import date
from rehab.equipment_view_rules import inspection_state, matches_view


class EquipmentViewRulesTests(unittest.TestCase):
    def test_earliest_date_and_empty(self):
        today = date(2026, 10, 27)
        self.assertEqual(inspection_state([], today), 'none')
        self.assertEqual(inspection_state(['2026-10-28', '2026-10-27'], today), 'today')
        self.assertEqual(inspection_state(['2026-10-26', '2026-10-27'], today), 'overdue')
        self.assertEqual(inspection_state(['2026-10-28'], today), 'future')

    def test_categories_can_overlap_but_mine_requires_assignee(self):
        row = {'plans': [{'assigned_to': 'one', 'state': 'today'}, {'assigned_to': 'two', 'state': 'overdue'}], 'open_holds': 1, 'review_holds': 0}
        self.assertTrue(matches_view(row, 'today', 'one'))
        self.assertTrue(matches_view(row, 'overdue', 'one'))
        self.assertTrue(matches_view(row, 'mine', 'one'))
        self.assertFalse(matches_view(row, 'mine', 'other'))
        self.assertTrue(matches_view(row, 'holds', 'one'))
        self.assertFalse(matches_view(row, 'review', 'one'))

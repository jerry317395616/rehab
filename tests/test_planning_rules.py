import unittest
from datetime import datetime
from rehab.planning_rules import normalize_members,member_at,merge_periods,subtract_periods,period_minutes,workload,grid_domains


class PlanningRulesTests(unittest.TestCase):
    def test_member_dates_are_inclusive_without_overlapping_same_person(self):
        values=normalize_members([{'therapist':'a','public_alias':'治疗师01','valid_from':'2026-10-01','valid_to':'2026-10-10'},
            {'therapist':'a','public_alias':'治疗师01','valid_from':'2026-10-11'}])
        self.assertIsNotNone(member_at(values,'a','2026-10-10'));self.assertIsNotNone(member_at(values,'a','2026-10-11'))
        self.assertIsNone(member_at(values,'a','2026-09-30'))
        with self.assertRaises(ValueError):normalize_members([{'therapist':'a','public_alias':'01','valid_from':'2026-10-01'}, {'therapist':'a','public_alias':'01','valid_from':'2026-11-01'}])

    def test_public_aliases_cannot_contain_emails_or_collide_during_same_period(self):
        with self.assertRaises(ValueError):normalize_members([{'therapist':'a','public_alias':'a@example.invalid','valid_from':'2026-10-01'}])
        with self.assertRaises(ValueError):normalize_members([{'therapist':'a','public_alias':'01','valid_from':'2026-10-01'}, {'therapist':'b','public_alias':'01','valid_from':'2026-10-02'}])

    def test_workload_excludes_cancellations_from_completion_denominator(self):
        result=workload({'Scheduled':2,'Accepted':1,'Completed':2,'Not Completed':1,'Cancelled':10})
        self.assertEqual(result['planned'],6);self.assertEqual(result['completed'],2);self.assertEqual(result['completion_percent'],33.3)
        self.assertEqual(workload({'Cancelled':10})['completion_percent'],0)

    def test_shift_capacity_merges_overlapping_project_qualifications(self):
        h=lambda n:datetime(2026,10,24,n)
        self.assertEqual(period_minutes([(h(8),h(12)),(h(10),h(14)),(h(14),h(16))],h(9),h(15)),360)

    def test_busy_period_subtraction_keeps_half_open_boundaries(self):
        h=lambda n:datetime(2026,10,24,n)
        result=subtract_periods([(h(8),h(16))],[(h(7),h(9)),(h(10),h(12)),(h(14),h(17))])
        self.assertEqual(result,[(h(9),h(10)),(h(12),h(14))])

    def test_invalid_member_structure_and_reversed_period_are_rejected(self):
        for values in ([],['bad'],[{'therapist':'a','public_alias':'01','valid_from':'2026-10-10','valid_to':'2026-10-01'}]):
            with self.assertRaises(ValueError):normalize_members(values)

    def test_boundary_domains_match_exhaustive_half_open_checks_with_microseconds(self):
        from datetime import timedelta
        import random
        random.seed(21);anchor=datetime(2026,10,24)
        for _ in range(100):
            grid=random.choice([5,10,15]);duration=random.randint(5,60)
            holds=[(anchor+timedelta(minutes=random.randint(0,300),microseconds=random.choice([0,1,999999])),anchor+timedelta(minutes=random.randint(301,600))) for i in range(3)]
            boundaries=[v for pair in holds for v in pair]
            predicate=lambda a,b:not any(a<right and b>left for left,right in holds)
            latest=anchor+timedelta(minutes=720-duration)
            domains=grid_domains(anchor,anchor,latest,duration,grid,boundaries,predicate)
            found={tick for lo,hi in domains for tick in range(lo,hi+1,grid)}
            expected={tick for tick in range(0,720-duration+1,grid) if predicate(anchor+timedelta(minutes=tick),anchor+timedelta(minutes=tick+duration))}
            self.assertEqual(found,expected)

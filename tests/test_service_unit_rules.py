import unittest
from datetime import datetime, timedelta
from rehab.service_unit_rules import capacity, fits, solver_busy

T = datetime(2026, 10, 27, 9)
def t(minutes):return T + timedelta(minutes=minutes)


class ServiceUnitCapacityTests(unittest.TestCase):
    def test_native_overlap_configuration(self):
        self.assertEqual(capacity(False, 0), 1)
        self.assertEqual(capacity(True, 3), 3)
        for args in ((True, 0), (True, -1), (True, True), (True, 10001), ('yes', 2)):
            with self.subTest(args=args), self.assertRaises(ValueError):capacity(*args)

    def test_simultaneous_capacity_is_not_count_of_all_overlaps(self):
        old = [(t(0), t(30)), (t(30), t(60))]
        self.assertTrue(fits(old, [(t(15), t(45))], 2))
        self.assertFalse(fits(old, [(t(15), t(45))], 1))
        self.assertTrue(fits(old, [(t(60), t(90))], 1))

    def test_multiple_new_tasks_share_capacity(self):
        old = [(t(10), t(50))]
        new = [(t(0), t(30)), (t(20), t(60))]
        self.assertTrue(fits(old, new, 3))
        self.assertFalse(fits(old, new, 2))
        self.assertTrue(fits([(t(0), t(30)), (t(0), t(30))], [(t(30), t(60))], 1))

    def test_solver_segments_round_outwards_and_cap_preexisting_overbooking(self):
        old = [(t(-2), t(10)+timedelta(seconds=1)), (t(5), t(15)), (t(7), t(8))]
        self.assertEqual(solver_busy(old, T, 20, 2), [[0,5,1],[5,11,2],[11,15,1]])
        self.assertEqual(solver_busy([(t(30),t(40))], T, 20, 1), [])

    def test_bad_intervals_fail_closed(self):
        for old,new in (([(t(1),t(1))],[(t(0),t(5))]), ([],[(t(5),t(0))]), ([],[])):
            with self.subTest(old=old,new=new), self.assertRaises(ValueError):fits(old,new,1)

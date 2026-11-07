import unittest

from rehab.optimization_profile_rules import assert_assignment, narrow, normalize


class OptimizationProfileRulesTest(unittest.TestCase):
    def setUp(self):
        self.config = normalize(dict(daily_start="08:00", daily_end="17:00", weekdays=[2, 0, 2],
                                     rooms=["room-1"], equipment=["equipment-1"], staff=["staff-1"],
                                     assignment_mode="Team", min_duration=20, max_duration=45))
        self.request = dict(duration=30, therapist=None, team=None, rooms=["room-1", "room-2"],
                            need_equipment=1, equipment=["equipment-1"])
        self.timing = dict(starts_on="2030-01-01", ends_on="2030-01-03", daily_start="07:00")

    def test_narrows_explicit_resources_and_keeps_date_range(self):
        rows, timing = narrow([self.request], self.timing, self.config)
        self.assertEqual(rows[0]["rooms"], ["room-1"])
        self.assertEqual(rows[0]["assignment_mode"], "Team")
        self.assertEqual(timing["daily_start"], "08:00")
        self.assertEqual(timing["weekdays"], [0, 2])
        self.assertEqual(timing["ends_on"], "2030-01-03")
        self.assertEqual(self.request["rooms"], ["room-1", "room-2"])

    def test_does_not_convert_disjoint_scope_to_wildcard(self):
        for updates in (dict(rooms=["room-2"]), dict(equipment=["equipment-2"]),
                        dict(duration=46), dict(therapist="staff-2")):
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                narrow([{**self.request, **updates}], self.timing, self.config)

    def test_assignment_uses_frozen_team_and_resource_scope(self):
        row = dict(assigned_to="staff-1", room="room-1", equipment="equipment-1", therapy_team="team-1")
        assert_assignment(row, self.config)
        for key in row:
            with self.subTest(key=key), self.assertRaises(ValueError):
                assert_assignment({**row, key: None if key == "therapy_team" else "invalid"}, self.config)

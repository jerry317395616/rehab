import unittest
from time import monotonic

from rehab.optimization_conflicts import competing, frequency, unit_conflict
from rehab.solver_suggestions import subset, suggest


class OptimizationSuggestionsTest(unittest.TestCase):
    def test_selects_full_high_priority_orders_and_keeps_hard_input(self):
        payload = {
            "jobs": [
                dict(id="j0", order="low", priority=1, variants=[{}]),
                dict(id="j1", order="high", priority=10, variants=[{}]),
                dict(id="j2", order="high", priority=10, variants=[{}]),
            ],
            "appointments": {"a0": {"order": "low"}, "a1": {"order": "high"}},
            "prescriptions": {"low": {"limit": 1}, "high": {"limit": 2}},
            "group_limits": {"g0": {"orders": ["low", "high"], "history": [1]}},
            "units": {"u0": {"busy": [[0, 20, 1]]}},
        }

        def solve_trial(trial, deadline, *, ignore_frequency=False):
            ids = [job["id"] for job in trial["jobs"]]
            if "j0" in ids:
                return {"status": "INFEASIBLE"}
            self.assertEqual(ids, ["j1", "j2"])
            self.assertEqual(list(trial["appointments"]), ["a1"])
            self.assertEqual(trial["group_limits"]["g0"], {"orders": ["high"], "history": [1]})
            self.assertEqual(trial["units"], payload["units"])
            return {"status": "OPTIMAL", "assignments": ids}

        result = suggest(payload, solve_trial, monotonic() + 5)
        self.assertEqual(result["assignments"], ["j1", "j2"])
        self.assertEqual(result["deferred"], {"low": "Conflict"})
        self.assertEqual(subset(payload, {"low"})["prescriptions"], {"low": {"limit": 1}})

    def test_never_skips_higher_priority_when_solver_has_no_decision(self):
        payload = {"jobs": [dict(id=key, order=key, priority=priority, variants=[{}])
                            for key, priority in (("low", 1), ("high", 10))]}

        def solve_trial(trial, deadline):
            self.assertEqual(trial["jobs"][0]["id"], "high")
            return {"status": "UNKNOWN"}

        result = suggest(payload, solve_trial, monotonic() + 5)
        self.assertEqual(result["deferred"], {"high": "Unresolved", "low": "Unresolved"})
        self.assertEqual(result["assignments"], [])

    def test_reports_resource_objects_and_separate_frequency(self):
        common = dict(starts_at=20, ends_at=40, room="room1", equipment="equipment1", assigned_to="person1")
        labels = competing(dict(common, rehab_order="low"), dict(common, rehab_order="high"))
        self.assertEqual({row["kind"]: row["object_name"] for row in labels},
                         {"Staff": "person1", "Room": "room1", "Equipment": "equipment1"})
        job = dict(variants=[dict(starts=[[20, 30]])], order="low", daily_limit=1, gap_days=0)
        self.assertEqual(frequency({}, job, [job, job], "low")["kind"], "Frequency")

    def test_unit_capacity_uses_half_open_periods(self):
        data = {"units": {"u0": {"capacity": 2, "busy": [[0, 20, 2], [20, 30, 1]]}}}
        candidate = dict(starts_at=20, ends_at=40, room="room1", unit="u0", rehab_order="low")
        self.assertIsNone(unit_conflict(data, candidate, []))
        self.assertEqual(unit_conflict(data, candidate, [dict(candidate, room="room2")])["kind"], "Room")

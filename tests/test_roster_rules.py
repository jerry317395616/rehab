from datetime import date, datetime
from unittest import TestCase

from rehab.roster_rules import expand, normalize_people, normalize_slots, period


def slot(weekday=0, start="08:00", end="12:00", kind="Work", projects=None):
    return dict(weekday=weekday, start=start, end=end, kind=kind, projects=projects or [])


class RosterRulesTests(TestCase):
    def test_overlap_identifies_both_intervals_and_the_weekday(self):
        with self.assertRaises(ValueError) as conflict:
            normalize_slots([slot(3, "09:30", "10:30", "Rest"), slot(3, "09:00", "10:00", projects=["PT"])])
        for detail in ("周四", "09:00–10:00", "09:30–10:30"):
            self.assertIn(detail, str(conflict.exception))

    def test_week_expansion_supports_multiple_adjacent_shifts_and_nonbooking_types(self):
        rows = normalize_slots([
            slot(0, "12:00", "14:00", "Duty", ["PT2"]),
            slot(0, projects=["PT2", "PT1"]),
            slot(0, "14:00", "16:00", "Leave"),
            slot(1, kind="Rest"),
            slot(2, kind="Travel"),
        ])
        start, end = period("2026-11-09", "2026-11-15")
        occurrences = list(expand(rows, start, end))
        self.assertEqual(len(occurrences), 5)
        self.assertEqual(occurrences[0], (
            date(2026, 11, 9), datetime(2026, 11, 9, 8), datetime(2026, 11, 9, 12), rows[0],
        ))
        self.assertEqual(occurrences[0][-1]["projects"], ["PT1", "PT2"])
        self.assertEqual([row[-1]["projects"] for row in occurrences[2:]], [[], [], []])

    def test_rejects_overlap_and_work_types_with_incorrect_project_scope(self):
        invalid = [
            [slot(projects=["PT"]), slot(0, "11:59", "13:00", "Leave")],
            [slot(kind="Duty")],
            [slot(kind="Travel", projects=["PT"])],
            [slot(0, "08:00", "08:00", projects=["PT"])],
            [slot(0, "19:00", "08:00", projects=["PT"])],
            [slot(0, "06:00", "18:01", projects=["PT"])],
            [slot(projects=["PT", "PT"])],
        ]
        for rows in invalid:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                normalize_slots(rows)

    def test_available_scope_requires_verification_evidence_per_person(self):
        person = dict(therapist="therapist")
        with self.assertRaises(ValueError):
            normalize_people([person], True)
        with self.assertRaises(ValueError):
            normalize_people([person, person], False)
        self.assertEqual(normalize_people([dict(person, evidence=" 凭据1 ")], True),
                         [dict(person, evidence="凭据1")])

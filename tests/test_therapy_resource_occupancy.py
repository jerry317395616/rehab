"""Actual-end buffers and the physical start gate, independently of UI selection."""

import importlib.util
from datetime import datetime
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch


class Doc(dict):
    __getattr__ = dict.get


class Invalid(Exception):
    pass


class OccupancyTest(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1]
        package = types.ModuleType("rehab")
        package.__path__ = [str(root / "rehab")]
        frappe = types.ModuleType("frappe")
        frappe._dict = Doc
        frappe.db = types.SimpleNamespace(sql=Mock(return_value=[]))
        self.frappe = frappe
        frappe.throw = lambda message: (_ for _ in ()).throw(Invalid(message))
        utils = types.ModuleType("frappe.utils")
        self.now = datetime(2026, 11, 12, 11, 5)
        utils.now_datetime = lambda: self.now
        utils.get_datetime = lambda value: (
            datetime.fromisoformat(value) if isinstance(value, str) else value
        )
        scheduler = types.ModuleType("rehab.scheduling_api")
        scheduler._lock_people = Mock()
        history = types.ModuleType("rehab.execution_history")
        self.occupancy = history.occupancy = Mock(return_value=[])
        modules = patch.dict(
            sys.modules,
            {
                "rehab": package,
                "frappe": frappe,
                "frappe.utils": utils,
                "rehab.scheduling_api": scheduler,
                "rehab.execution_history": history,
            },
        )
        modules.start()
        self.addCleanup(modules.stop)
        spec = importlib.util.spec_from_file_location(
            "_therapy_resources_under_test", root / "rehab/therapy_resources.py"
        )
        self.q = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.q)
        rules = self.q.R.requirements(
            dict(
                rehab_requires_therapist=1,
                rehab_therapist_count=2,
                rehab_room_buffer=5,
                rehab_equipment_buffer=10,
            )
        )
        self.task = Doc(
            name="task",
            patient="patient",
            company="company",
            assigned_to="main",
            room="room",
            equipment="first",
            rehab_collaborators=[Doc(therapist="helper")],
            rehab_equipments=[Doc(equipment="first"), Doc(equipment="second")],
            rehab_resource_snapshot=self.q.R.canonical(rules),
        )

    def test_actual_end_buffer_does_not_hold_patient_or_staff(self):
        rows = self.q.occupancy_rows(
            self.task,
            datetime(2026, 11, 12, 8),
            datetime(2026, 11, 12, 11),
            self.now,
            datetime(2026, 11, 12, 11, 10),
            ["patient"],
            ["main", "helper"],
            ["room", "first", "second"],
        )
        self.assertEqual({r.equipment for r in rows}, {"first", "second"})
        self.assertTrue(all(not r.patient and not r.assigned_to and not r.room for r in rows))

    def test_buffer_endpoint_is_available(self):
        rows = self.q.occupancy_rows(
            self.task,
            datetime(2026, 11, 12, 8),
            datetime(2026, 11, 12, 11),
            datetime(2026, 11, 12, 11, 10),
            datetime(2026, 11, 12, 11, 15),
            [],
            [],
            ["first", "second"],
        )
        self.assertEqual(rows, [])

    def test_start_is_blocked_even_when_no_other_run_is_still_running(self):
        self.occupancy.return_value = [Doc(equipment="second")]
        with self.assertRaisesRegex(Invalid, "准备时段"):
            self.q.assert_live(self.task)
        args = self.occupancy.call_args.args
        self.assertEqual(set(args[2]), {"room", "first", "second"})
        self.assertEqual(args[5], True)
        self.assertEqual(args[6], "task")

    def test_resource_only_owner_is_not_continuously_reserved(self):
        rules = self.q.frozen(self.task)
        rules.update(requires_therapist=False, therapist_count=0)
        self.task.update(rehab_collaborators=[], rehab_resource_snapshot=self.q.R.canonical(rules))
        self.assertEqual(self.q.people(self.task), [])
        self.assertEqual(self.q.people(self.task, occupying=False), ["main"])

    def test_native_task_capability_does_not_admit_portal_or_disabled_accounts(self):
        for enabled, user_type in ((1, "Website User"), (0, "System User")):
            with self.subTest(enabled=enabled, user_type=user_type):
                self.frappe.db.get_value = Mock(
                    return_value=Doc(enabled=enabled, user_type=user_type)
                )
                self.assertFalse(self.q.native_right("read", "scoped-account"))

    def test_group_shares_staff_room_but_keeps_each_patient_and_device(self):
        self.task.update(
            rehab_group_session="group",
            department="department",
            therapy_type="type",
            starts_at="2026-11-12 10:00:00",
            ends_at="2026-11-12 10:30:00",
        )
        reference = Doc(self.task, name="other-member", patient="another-patient")
        with patch("rehab.booking_context.shared_devices", return_value=False):
            rows = self.q.occupancy_rows(
                self.task,
                datetime(2026, 11, 12, 10),
                datetime(2026, 11, 12, 10, 30),
                datetime(2026, 11, 12, 10),
                datetime(2026, 11, 12, 11),
                ["patient"],
                ["main", "helper"],
                ["room", "first", "second"],
                reference,
            )
        self.assertEqual({r.patient for r in rows if r.patient}, {"patient"})
        self.assertEqual({r.equipment for r in rows if r.equipment}, {"first", "second"})
        self.assertFalse(any(r.assigned_to or r.room for r in rows))

    def test_shared_group_devices_do_not_suppress_patient_conflicts(self):
        self.task.update(
            rehab_group_session="group",
            starts_at="2026-11-12 10:00:00",
            ends_at="2026-11-12 10:30:00",
        )
        reference = Doc(self.task, name="other-member")
        with patch("rehab.booking_context.shared_devices", return_value=True):
            rows = self.q.occupancy_rows(
                self.task,
                datetime(2026, 11, 12, 10),
                datetime(2026, 11, 12, 10, 30),
                datetime(2026, 11, 12, 10),
                datetime(2026, 11, 12, 11),
                ["patient"],
                ["main", "helper"],
                ["room", "first", "second"],
                reference,
            )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].patient, "patient")


if __name__ == "__main__":
    unittest.main()

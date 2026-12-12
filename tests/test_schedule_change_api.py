"""Regression for explicit resource arrays silently resetting an accepted appointment."""

import importlib
import json
import sys
from datetime import datetime
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch


class Doc(dict):
    __getattr__ = dict.get


def identity(value):
    return value


def invalid(message, *args):
    raise ValueError(message)


class ScheduleChangeTest(TestCase):
    def setUp(self):
        self.task = Doc(
            name="task",
            patient="patient",
            company="hospital",
            status="Accepted",
            assigned_to="primary",
            accepted_by="primary",
            therapy_team="team",
            room="room",
            starts_at=datetime(2026, 12, 14, 8),
            ends_at=datetime(2026, 12, 14, 8, 30),
            modified=datetime(2026, 12, 12, 9),
            equipment=None,
            rehab_booking_mode="Advance",
            rehab_resource_snapshot='{"schema":"rehab-therapy-resources-v1"}',
            rehab_resource_plan='{"collaborators":[],"equipment":[]}',
        )
        order = Doc(name="order")
        episode = Doc(name="ep", encounter_key="pe:visit", status="Active")
        package = ModuleType("rehab")
        package.__path__ = [str(Path(__file__).resolve().parents[1] / "rehab")]
        self.scheduling = Mock(TASK="Rehab Treatment Task")
        self.scheduling._locked_task.return_value = self.task, order
        self.scheduling.reschedule.return_value = {"task": {"name": self.task.name}}
        self.bookings = Mock()
        self.bookings.history.return_value = [Doc(name="booking")]
        self.bookings.save.return_value = Doc(name="change")
        frappe = SimpleNamespace(
            session=Doc(user="operator"),
            db=Mock(transaction_writes=0),
            throw=invalid,
            get_doc=lambda dt, *args: Doc(dt) if isinstance(dt, dict) else self.task,
            TimestampMismatchError=RuntimeError,
        )
        frappe.db.sql.return_value = []
        modules = patch.dict(
            sys.modules,
            {
                "rehab": package,
                "frappe": frappe,
                "frappe.utils": SimpleNamespace(
                    get_datetime=lambda d: datetime.fromisoformat(d) if isinstance(d, str) else d,
                    now_datetime=Mock(),
                    get_system_timezone=Mock(),
                ),
                "frappe.exceptions": SimpleNamespace(
                    QueryDeadlockError=TimeoutError, QueryTimeoutError=TimeoutError
                ),
                "rehab.scheduling_api": self.scheduling,
                "rehab.medical_staff": SimpleNamespace(lead_calendar_only=lambda: False),
                "rehab.transfer_api": SimpleNamespace(
                    checked=lambda fn, *args: fn(*args),
                    text=lambda text, *args: text,
                    ORDER_FIELDS=("name",),
                    staff=lambda: True,
                ),
                "rehab.treatment_bookings": self.bookings,
                "rehab.function_access": SimpleNamespace(
                    business_whitelist=lambda **kwargs: identity, business_functions=Mock()
                ),
                "rehab.protocol_api": SimpleNamespace(request_key=lambda *args: "request"),
                "rehab.screening_api": SimpleNamespace(atomic=identity),
                "rehab.scheduling_writes": SimpleNamespace(controlled_write=identity),
                "rehab.onsite_api": SimpleNamespace(
                    _scope=lambda *args, **kwargs: (self.task, order, episode, {})
                ),
                "rehab.prescription_policy": SimpleNamespace(assert_unrecorded=Mock()),
                "rehab.care_api": SimpleNamespace(assert_task_change_allowed=Mock()),
                "rehab.booking_context": SimpleNamespace(current=lambda: {}),
            },
        )
        modules.start()
        self.addCleanup(modules.stop)
        for module in ("rehab.schedule_change_api", "rehab.therapy_resources"):
            sys.modules.pop(module, None)
        self.api = importlib.import_module("rehab.schedule_change_api")
        self.api.source = Mock(return_value=(self.task, order))
        self.api.credentials = Mock(return_value={})
        self.api.targets = Mock(return_value=[])
        self.request = dict(
            action="Reschedule",
            name="task",
            expected_modified=str(self.task.modified),
            episode="ep",
            starts_at="2026-12-14T08:00",
            ends_at="2026-12-14 08:30:00",
            room="room",
        )

    def confirm(self, proposal, token="obsolete"):
        return self.api.confirm(
            **proposal,
            preview_token=token,
            reason="test",
            request_id="req",
            acknowledged=1,
            targets_confirmed=1,
        )

    def assert_unchanged(self, **overrides):
        proposal = {**self.request, **overrides}
        with self.assertRaisesRegex(ValueError, "新安排与原预约相同"):
            self.api.preview(**proposal)
        with self.assertRaisesRegex(ValueError, "新安排与原预约相同"):
            self.confirm(proposal)
        self.scheduling._slot.assert_not_called()
        self.scheduling.reschedule.assert_not_called()
        self.bookings.append.assert_not_called()
        self.bookings.save.assert_not_called()

    def test_empty_and_omitted_resources_preserve_acceptance(self):
        self.assert_unchanged()
        self.assert_unchanged(
            therapy_team="team", equipment="", collaborators=[], equipment_list=[], booking_mode="Advance"
        )
        self.task["rehab_booking_mode"] = None
        self.assert_unchanged(assigned_to="primary", collaborators="[]", equipment_list="[]", booking_mode="")

    def test_child_rows_are_normalized_and_omitted_resources_are_inherited(self):
        self.task.update(
            equipment="device-A",
            rehab_equipments=[Doc(equipment="device-B"), Doc(equipment="device-A")],
            rehab_collaborators=[Doc(therapist="bob"), Doc(therapist="amy")],
            rehab_booking_mode="Onsite",
            rehab_resource_plan=json.dumps(
                dict(collaborators=["amy", "bob"], equipment=["device-A", "device-B"])
            ),
        )
        self.assert_unchanged(equipment="device-A")
        self.assert_unchanged(
            equipment="device-A",
            collaborators=["bob", "amy"],
            equipment_list=["device-B", "device-A"],
            booking_mode="Onsite",
        )
        self.assert_unchanged(
            equipment="device-A", collaborators=["amy", "bob"], equipment_list=["device-A", "device-B"]
        )

    def test_changes_still_pass_through_slot_validation_and_can_be_confirmed(self):
        for fields in (
            dict(starts_at="2026-12-14 08:15"),
            dict(ends_at="2026-12-14 08:45"),
            dict(room="other"),
            dict(therapy_team="other"),
            dict(collaborators=["amy"]),
            dict(booking_mode="Onsite"),
            dict(equipment="device-A", equipment_list=["device-A"]),
        ):
            with self.subTest(fields=fields):
                proposal = {**self.request, **fields}
                preview = self.api.preview(**proposal)
                self.assertEqual(
                    self.scheduling._slot.call_args.kwargs["therapy_team"], fields.get("therapy_team", "team")
                )
                result = self.confirm(proposal, preview["preview_token"])
                self.assertEqual(result["change"], "change")
                self.scheduling.reschedule.assert_called_once()
                self.scheduling.reset_mock()

    def test_removing_optional_device_and_switching_primary_are_real_changes(self):
        self.task.update(
            equipment="device-A",
            rehab_equipments=[Doc(equipment="device-A"), Doc(equipment="device-B")],
            rehab_resource_plan='{"collaborators":[],"equipment":["device-A","device-B"]}',
        )
        for equipment, equipment_list in (
            ("device-A", ["device-A"]),
            ("device-B", ["device-B", "device-A"]),
            (None, []),
        ):
            self.api.preview(**self.request, equipment=equipment, equipment_list=equipment_list)
        self.assertEqual(self.scheduling._slot.call_count, 3)

    def test_legacy_task_does_not_persist_an_extended_plan(self):
        self.task.update(rehab_resource_snapshot=None, rehab_resource_plan=None, equipment="device-A")
        self.assert_unchanged(equipment="device-A", equipment_list=["device-A"], booking_mode="Advance")
        self.assert_unchanged(equipment="device-A", equipment_list=["device-B"])
        self.api.preview(**self.request, equipment="device-B", equipment_list=["device-B"])
        self.scheduling._slot.assert_called_once()

    def test_duplicate_user_input_is_still_invalid(self):
        with self.assertRaisesRegex(ValueError, "不能重复"):
            self.api.preview(**self.request, collaborators=["bob", "bob"])
        self.scheduling._slot.assert_not_called()

    def test_concurrent_confirmation_recovers_with_same_normalized_resource_payload(self):
        proposal = dict(
            self.request,
            collaborators=["bob", "amy"],
            equipment="A",
            equipment_list=["B", "A"],
            booking_mode="Advance",
        )
        preview = self.api.preview(**proposal)
        self.scheduling._slot.side_effect = TimeoutError
        self.api.recover_payload = Mock(side_effect=[None, dict(recovered=True)])
        result = self.confirm(proposal, preview["preview_token"])
        self.assertTrue(result["recovered"])
        first, retry = self.api.recover_payload.call_args_list
        self.assertEqual(retry, first)
        self.scheduling.reschedule.assert_not_called()

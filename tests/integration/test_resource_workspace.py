import unittest
from datetime import datetime, timedelta
from uuid import uuid4

import frappe
from rehab import resource_console as rooms, resource_workspace as api, room_policy as policy
from rehab import department_directory


class ResourceWorkspaceTests(unittest.TestCase):
    def setUp(self):
        if not (
            frappe.local.site.startswith("test_")
            and frappe.conf.mute_emails
            and frappe.conf.pause_scheduler
        ):
            self.fail("Isolated test site required")
        self.original = frappe.session.user
        frappe.set_user("Administrator")
        frappe.db.savepoint("workspace_resources")
        self.addCleanup(self.restore)
        self.company = frappe.db.get_value("Company", {}, "name")
        self.department = "QA" + uuid4().hex[:12]
        department_directory.create(
            dict(
                values=dict(
                    company=self.company, department_name=self.department, disabled=0, is_group=0
                ),
                new_medical=True,
                first_confirmed=True,
            )
        )
        self.base = dict(company=self.company, department=self.department)

    def restore(self):
        frappe.db.rollback(save_point="workspace_resources")
        frappe.set_user(self.original)

    def area(self):
        return api.save_area(
            dict(
                values=dict(**self.base, area_name=self.department, display_label="一区", enabled=1)
            )
        )

    def room(self, **extra):
        return rooms.save_room(
            dict(
                values=dict(**self.base, resource_name=self.department, enabled=1, **extra),
                profile=dict(
                    kind="综合治疗",
                    capacity=2,
                    hours=[dict(start="08:00", end="12:00", days=[1, 2, 3, 4, 5])],
                ),
            )
        )

    def test_room_and_area(self):
        area = self.area()
        room = self.room(area=area["name"])
        info = policy.policy(room["name"])
        self.assertTrue(info["code"].startswith("CD-"))
        self.assertTrue(api.impact(area["name"], "area")["blocked"])
        with self.assertRaisesRegex(frappe.ValidationError, "启用资源"):
            api.save_area(dict(**area, values=dict(enabled=0)))
        with self.assertRaisesRegex(frappe.ValidationError, "同名"):
            self.area()
        with self.assertRaisesRegex(frappe.ValidationError, "跨机构"):
            api.save_area(dict(**area, values=dict(department="other")))
        self.assertEqual(
            rooms.search_options("area", company=self.company, department=self.department)[0][
                "value"
            ],
            area["name"],
        )
        rooms.save_room(dict(**room, values=dict(enabled=0)))
        api.save_area(dict(**area, values=dict(enabled=0)))
        self.assertFalse(frappe.db.get_value(api.AREA, area["name"], "enabled"))

    def test_booking_intervals_and_seats(self):
        room = self.room()
        config = policy.policy(room["name"])
        self.assertEqual(config["capacity"], 2)
        day = frappe.utils.getdate()
        day += timedelta(days=7 - day.weekday())
        left = datetime.combine(day, datetime.min.time()) + timedelta(hours=8)
        right = left + timedelta(hours=4)
        policy.check(config, "test", left, right)
        for altered in (dict(config, bookable=0), dict(config, projects=["other"])):
            with self.assertRaises(frappe.ValidationError):
                policy.check(altered, "test", left, right)
        with self.assertRaisesRegex(frappe.ValidationError, "开放时间"):
            policy.check(config, "test", left, right + timedelta(minutes=1))
        pair = left, right
        for i in range(2):
            policy.check_seats(room["name"], config, [pair], True)
            task = frappe.get_doc(
                dict(
                    doctype="Rehab Treatment Task",
                    name=uuid4().hex,
                    **self.base,
                    room=room["name"],
                    patient="isolated-" + str(i),
                    assigned_to="Administrator",
                    starts_at=left,
                    ends_at=right,
                    status="Scheduled",
                    therapy_type="test",
                    rehab_order=uuid4().hex,
                    request_key=uuid4().hex,
                )
            )
            task.db_insert()
        with self.assertRaisesRegex(frappe.ValidationError, "场地容量不足"):
            policy.check_seats(room["name"], config, [pair], True)
        policy.check_seats(room["name"], config, [pair], True, task.name)
        policy.check_seats(room["name"], config, [(right, right + timedelta(hours=1))], True)
        with self.assertRaisesRegex(frappe.ValidationError, "场地容量不足"):
            policy.check_seats(room["name"], config, [pair, pair], True, task.name)
        events = api.calendar(
            [frappe._dict(name=room["name"])], left, right, frappe.utils.now_datetime()
        )[room["name"]]
        self.assertEqual(len(events), 2)
        self.assertNotIn("isolated-", str(events))
        self.assertNotIn(task.name, str(events))
        self.assertTrue(api.impact(room["name"])["blocked"])
        with self.assertRaisesRegex(frappe.ValidationError, "未关闭"):
            rooms.save_room(dict(**room, values=dict(enabled=0)))

    def test_equipment_follows_room_area(self):
        room = self.room(area=self.area()["name"])
        elsewhere = self.room()
        devices = []
        for moving in (0, 1):
            record = frappe.get_doc(
                dict(
                    doctype="Rehab Resource",
                    name=uuid4().hex,
                    resource_name=uuid4().hex,
                    **self.base,
                    resource_type="Equipment",
                    area=frappe.db.get_value("Rehab Resource", room["name"], "area"),
                    portable=moving,
                    enabled=1,
                )
            )
            record.db_insert()
            devices.append(record)
        choices = policy.device_choices(
            [
                *devices,
                *[frappe._dict(name=r["name"], resource_type="Room") for r in (room, elsewhere)],
            ]
        )
        self.assertEqual(choices[room["name"]], [d.name for d in devices])
        self.assertEqual(choices[elsewhere["name"]], [devices[1].name])

    def test_optimistic_update_and_invalid_weekday(self):
        room = self.room()
        changed = rooms.save_room(
            dict(**room, values=dict(notes="updated"), profile=dict(bookable=False, capacity=3))
        )
        with self.assertRaises(frappe.TimestampMismatchError):
            rooms.save_room(dict(**room, values=dict(enabled=0)))
        with self.assertRaises(frappe.ValidationError):
            rooms.save_room(
                dict(
                    **changed,
                    values=dict(enabled=0),
                    profile=dict(hours=[dict(days=[8], start="10:00", end="11:00")]),
                )
            )
        self.assertTrue(frappe.db.get_value("Rehab Resource", room["name"], "enabled"))
        self.assertEqual(policy.policy(room["name"])["capacity"], 3)
        self.assertFalse(policy.policy(room["name"])["bookable"])

    def test_atomic_validation(self):
        for invalid in [
            dict(capacity=0),
            dict(capacity=2.2),
            dict(bookable="1"),
            dict(projects=["missing"]),
            dict(
                hours=[
                    dict(days=[7], start="09:30", end="11:30"),
                    dict(days=[7], start="10:00", end="15:30"),
                ]
            ),
        ]:
            with self.assertRaises(frappe.ValidationError):
                rooms.save_room(
                    dict(
                        values=dict(**self.base, resource_name=self.department, enabled=1),
                        profile=invalid,
                    )
                )
            self.assertFalse(
                frappe.db.exists("Rehab Resource", dict(resource_name=self.department))
            )
        with self.assertRaises(frappe.PermissionError):
            api.save_area(dict(values=dict(**self.base, unknown=1)))

    def test_admin_uses_scoped_area_entry(self):
        user = (
            frappe.get_doc(
                dict(
                    doctype="User",
                    email=uuid4().hex + "@example.invalid",
                    first_name="区域验收",
                    user_type="System User",
                    send_welcome_email=0,
                    roles=[dict(role="康复系统管理员")],
                )
            )
            .insert()
            .name
        )
        frappe.set_user(user)
        area = self.area()
        self.assertFalse(frappe.has_permission(api.AREA, "create"))
        room = self.room(area=area["name"])
        self.assertTrue(policy.policy(room["name"])["code"])
        frappe.set_user("Guest")
        with self.assertRaises(frappe.AuthenticationError):
            api.impact(room["name"])

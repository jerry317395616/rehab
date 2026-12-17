"""Therapy workflows are exercised only on the muted test bench."""

import unittest
from uuid import uuid4
from unittest.mock import patch
import frappe
from rehab import (
    therapy_center as C,
    therapy_catalog as T,
    therapy_changes as X,
    doctor_workstation as D,
    order_classification as K,
)


class CenterTests(unittest.TestCase):
    def setUp(self):
        assert (
            frappe.local.site.startswith("test_")
            and frappe.conf.mute_emails
            and frappe.conf.pause_scheduler
        )
        frappe.set_user("Administrator")
        frappe.db.savepoint("therapy_center_test")
        self.protect = patch.object(
            frappe.db, "commit", side_effect=AssertionError("unexpected commit")
        )
        self.protect.start()
        self.addCleanup(self.undo)
        self.key = "QA-T-" + uuid4().hex[:10]
        self.row = dict(label=self.key, duration="30", scenes="门诊、床旁")

    def undo(self):
        self.protect.stop()
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point="therapy_center_test")

    def act(self, mode, *rows):
        data = dict(mode=mode, rows=list(rows))
        preview = X.preview(data)
        self.assertTrue(preview["token"], preview)
        return X.confirm(dict(data, token=preview["token"]))["names"]

    def test_directory(self):
        self.assertTrue(T.get_options()["center"])
        a, b = self.act("create", self.row, dict(self.row, label=self.key + "B"))
        result = C.listing(keyword=self.key, focus="config")
        self.assertEqual(result["total"], 2)
        self.assertEqual(result["metrics"]["enabled"], 2)
        r = C.overview(a)
        code = r["item"]["rehab_treatment_code"]
        self.assertRegex(code, "^ZL-[0-9]{6}$")
        self.assertEqual(r["item"]["rehab_allow_inpatient"], 0)
        self.assertEqual(
            X.download(dict(mode="export", filters=dict(keyword=self.key)))["count"], 2
        )
        self.act("adjust", dict(code=code, duration="45", scenes="住院"))
        self.assertEqual(C.overview(a)["item"]["default_duration"], 45)
        self.assertEqual(C.overview(b)["item"]["default_duration"], 30)
        company = frappe.get_all("Company", pluck="name", limit=1)
        dep = frappe.get_all("Medical Department", pluck="name", limit=1)
        if company and dep:
            self.assertIn("shifts", C.preflight(a, company[0], dep[0]))

    def test_default_and_booking(self):
        kind = frappe.get_doc(
            dict(doctype=K.TYPE, code=self.key + "T", type_name=self.key, business_kind="Treatment")
        ).insert()
        cat = frappe.get_doc(
            dict(
                doctype=K.CATEGORY,
                code=self.key + "C",
                category_name=self.key,
                order_type=kind.name,
            )
        ).insert()
        items = [
            frappe.get_doc(
                dict(
                    doctype=K.ITEM,
                    code=self.key + i,
                    item_name=self.key + i,
                    default_sessions=1,
                    order_type=kind.name,
                    order_category=cat.name,
                )
            )
            .insert()
            .name
            for i in ("A", "B")
        ]
        form = dict(
            values=dict(
                rehab_display_label=self.key,
                default_duration=30,
                rehab_allow_outpatient=1,
                rehab_default_order_item=items[1],
                rehab_order_items=[dict(order_item=k) for k in items],
            ),
            booking=dict(
                rehab_group_enabled=1,
                rehab_group_capacity=4,
                rehab_group_equipment_mode="PerPatient",
                rehab_fixed_slots_only=0,
                rehab_fixed_slots=[],
            ),
        )
        a = self.act("form", form)[0]
        self.assertEqual(C.overview(a)["booking"]["rehab_group_capacity"], 4)
        self.assertEqual(
            [
                r["value"]
                for r in D.linked_order_item_choices(a, "rehab_allow_outpatient")
                if r.get("preferred")
            ],
            [items[1]],
        )
        self.assertEqual(len(C.quotation(items)), 2)
        change = dict(
            name=a,
            modified=str(frappe.get_doc(T.TYPE, a).modified),
            values={"rehab_default_order_item": "Other"},
        )
        self.assertFalse(X.preview(dict(mode="form", rows=[change]))["token"])

    def test_no_partial_changes(self):
        file = X.X.workbook(
            X.MODES["create"],
            [self.row, dict(self.row, label=self.key + "B", duration="0")],
            X.HEADERS,
        )["file"]
        rows = X.read_file(dict(file=file, mode="create"))["rows"]
        r = X.preview(dict(mode="create", rows=rows))
        self.assertFalse(r["token"])
        self.assertEqual(r["rows"][1]["index"], 3)
        self.assertIn("error", r["rows"][1])
        data = dict(mode="create", rows=[self.row])
        token = X.preview(data)["token"]
        with self.assertRaises(frappe.TimestampMismatchError):
            X.confirm(dict(mode="create", rows=[dict(self.row, duration="10")], token=token))
        self.assertFalse(frappe.db.exists(T.TYPE, {"rehab_display_label": self.key}))

    def test_fixed_slot_actual_booking_calendar(self):
        from rehab.booking_settings import fixed_starts
        from datetime import date, timedelta

        company = frappe.get_all("Company", pluck="name", limit=1)[0]
        department = frappe.get_all("Medical Department", pluck="name", limit=1)[0]
        date_ = date.fromisoformat(frappe.utils.today()) + timedelta(days=2)
        slot = dict(
            company=company,
            department=department,
            enabled=1,
            weekday=date_.weekday(),
            starts_at="08:15:00",
            ends_at="08:45:00",
            valid_from=str(date_),
            valid_to=str(date_),
        )
        booking = dict(
            rehab_fixed_slots_only=1,
            rehab_fixed_slots=[slot],
            rehab_group_enabled=0,
            rehab_group_capacity=1,
            rehab_group_equipment_mode="PerPatient",
        )
        data = dict(
            values=dict(
                rehab_display_label=self.key, default_duration=30, rehab_requires_therapist=1
            ),
            booking=booking,
        )
        a = self.act("form", data)[0]
        ref = frappe._dict(company=company, clinical_department=department, therapy_type=a)
        self.assertEqual([t.strftime("%H:%M") for t in fixed_starts(ref, [date_], 30)], ["08:15"])
        self.assertEqual(fixed_starts(ref, [date_], 45), [])
        self.assertEqual(len(C.overview(a)["booking"]["rehab_fixed_slots"]), 1)
        invalid = dict(
            name=a,
            modified=str(frappe.get_doc(T.TYPE, a).modified),
            values=dict(default_duration=45),
        )
        self.assertFalse(X.preview(dict(mode="form", rows=[invalid]))["token"])
        self.assertEqual(frappe.db.get_value(T.TYPE, a, "default_duration"), 30)

    def test_draft_stale_or_rollback(self):
        data = dict(mode="create", rows=[self.row, dict(self.row, label=self.key + "B")])
        token = X.preview(data)["token"]
        original = T.persist

        def fail_after_first(doc, detail):
            if doc.rehab_display_label.endswith("B"):
                frappe.throw("rollback")
            return original(doc, detail)

        with (
            patch.object(T, "persist", side_effect=fail_after_first),
            self.assertRaises(frappe.ValidationError),
        ):
            X.confirm(dict(data, token=token))
        self.assertFalse(frappe.db.exists(T.TYPE, {"rehab_display_label": self.key}))
        a = self.act("create", self.row)[0]
        code = frappe.db.get_value(T.TYPE, a, "rehab_treatment_code")
        update = dict(mode="adjust", rows=[dict(code=code, duration="20")])
        before = X.preview(update)
        self.act("adjust", dict(code=code, duration="45"))
        with self.assertRaises(frappe.TimestampMismatchError):
            X.confirm(dict(update, token=before["token"]))
        self.assertEqual(frappe.db.get_value(T.TYPE, a, "default_duration"), 45)
        self.assertFalse(X.preview(dict(mode="create", rows=[self.row]))["token"])

    def test_rpc_and_read_access(self):
        from frappe.handler import execute_cmd
        from werkzeug.test import EnvironBuilder
        from werkzeug.wrappers import Request

        a = self.act("create", self.row)[0]
        method = "rehab.therapy_center.listing"
        query = dict(keyword=self.key, current="1", page_size="10", focus="config", cmd=method)
        req = Request(
            EnvironBuilder(
                path="/api/method/" + method, method="GET", query_string=query
            ).get_environ()
        )
        with (
            patch.object(frappe.local, "request", req, create=True),
            patch.object(frappe.local, "form_dict", frappe._dict(query), create=True),
        ):
            self.assertEqual(execute_cmd(method)["data"][0].name, a)
        frappe.set_user("Guest")
        with self.assertRaises((frappe.PermissionError, frappe.AuthenticationError)):
            C.overview(a)
        with self.assertRaises((frappe.PermissionError, frappe.AuthenticationError)):
            X.download(dict(mode="export"))

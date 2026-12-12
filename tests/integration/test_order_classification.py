"""Run on an isolated, schema-synced Frappe site; every test rolls back."""

import unittest
from unittest.mock import patch
from uuid import uuid4

import frappe

from rehab import charge_access as A
from rehab import charge_order_item as I
from rehab import order_classification as C
from rehab import order_classification_install as M


class ClassificationTests(unittest.TestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        assert frappe.local.site.startswith("test_")
        assert frappe.conf.mute_emails and frappe.conf.pause_scheduler
        frappe.db.savepoint("classification_test")
        self.commit = patch.object(
            frappe.db, "commit", side_effect=AssertionError("Unexpected commit")
        )
        self.commit.start()
        self.prefix = "OC-" + uuid4().hex[:10]
        self.type = self.make_type("T", "Treatment")
        self.assessment = self.make_type("A", "Assessment")
        self.category = self.make_category("C", self.type.name)
        self.assessment_category = self.make_category("AC", self.assessment.name)

    def tearDown(self):
        self.commit.stop()
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point="classification_test")
        frappe.clear_cache()

    def make_type(self, suffix, kind):
        return frappe.get_doc(
            dict(
                doctype=C.TYPE,
                code=self.prefix + suffix,
                type_name="测试" + suffix,
                business_kind=kind,
            )
        ).insert()

    def make_category(self, suffix, kind):
        return frappe.get_doc(
            dict(
                doctype=C.CATEGORY,
                code=self.prefix + suffix,
                category_name="测试" + suffix,
                order_type=kind,
            )
        ).insert()

    def item(self, suffix="I", **values):
        return frappe.get_doc(
            dict(
                doctype=C.ITEM,
                code=self.prefix + suffix,
                item_name="测试项目",
                default_sessions=1,
                **values,
            )
        )

    def classified(self, suffix="I", assessment=False):
        return self.item(
            suffix,
            order_type=(self.assessment if assessment else self.type).name,
            order_category=(self.assessment_category if assessment else self.category).name,
        ).insert()

    def test_console_numbering_skips_imports_and_records_changes(self):
        from frappe.model.naming import NamingSeries

        series = NamingSeries("YZ-.######")
        number = series.get_current_value() + 1
        while (
            frappe.db.exists(C.ITEM, f"YZ-{number:06d}")
            or frappe.db.exists(C.ITEM, {"code": f"YZ-{number:06d}"})
            or frappe.db.exists("Rehab Admin Record", f"ORDER-ITEM-YZ-{number:06d}")
        ):
            number += 1
        imported = f"YZ-{number:06d}"
        values = dict(
            item_name=self.prefix + "-自动编号",
            order_type=self.type.name,
            order_category=self.category.name,
        )
        existing = I.save_order_item(
            dict(values=dict(values, code=imported, item_name=self.prefix + "-导入"))
        )
        self.assertEqual(existing["name"], imported)
        created = I.save_order_item(dict(values=values))
        name = created["name"]
        self.assertRegex(name, r"^YZ-[0-9]{6}$")
        self.assertGreater(int(name[3:]), number)
        self.assertEqual(frappe.db.get_value(C.ITEM, name, "code"), name)
        self.assertEqual(frappe.db.get_value(C.ITEM, imported, "item_name"), self.prefix + "-导入")
        initial = I.get_history(name)
        self.assertEqual([row["action"] for row in initial["data"]], ["创建"])

        updated = created
        for change in ({"description": "不可回显原始内容"}, {"disabled": 1}, {"disabled": 0}):
            updated = I.save_order_item(dict(**updated, values=change, confirm_name=name))
            self.assertEqual(updated["name"], name)
        history = I.get_history(name)
        self.assertEqual(
            [row["action"] for row in history["data"]], ["启用", "停用", "修改", "创建"]
        )
        self.assertNotIn("不可回显原始内容", str(history))
        self.assertEqual(history["data"][2]["fields"], ["description"])

    def test_new_required_native_and_api(self):
        with self.assertRaisesRegex(frappe.ValidationError, "同时选择"):
            self.item().insert()
        with self.assertRaisesRegex(frappe.ValidationError, "同时选择"):
            I.save_order_item(dict(values=dict(code=self.prefix + "API", item_name="测试")))
        with (
            patch.dict(frappe.flags, rehab_charge_legacy_sync=True),
            self.assertRaisesRegex(frappe.ValidationError, "同时选择"),
        ):
            self.item("LEGACY-NEW").insert()

    def test_category_must_match_type_native_and_api(self):
        with self.assertRaisesRegex(frappe.ValidationError, "不属于"):
            self.item(
                order_type=self.type.name, order_category=self.assessment_category.name
            ).insert()
        doc = self.classified()
        with self.assertRaisesRegex(frappe.ValidationError, "不属于"):
            I.save_order_item(
                dict(
                    name=doc.name,
                    modified=str(doc.modified),
                    values=dict(order_category=self.assessment_category.name),
                )
            )

    def test_disabled_retained_but_not_new(self):
        doc = self.classified()
        self.category.disabled = 1
        self.category.save()
        doc.description = "保持原分类"
        doc.save()
        with self.assertRaisesRegex(frappe.ValidationError, "停用"):
            self.classified("NEW")
        options = C.link_options("category", order_type=self.type.name, current=self.category.name)
        self.assertTrue(next(r for r in options if r["value"] == self.category.name)["disabled"])
        self.assertNotIn(
            self.category.name,
            {r["value"] for r in C.link_options("category", order_type=self.type.name)},
        )
        filtered = C.link_options("category", order_type=self.type.name, include_disabled=1)
        self.assertFalse(next(r for r in filtered if r["value"] == self.category.name)["disabled"])
        self.assertNotIn(
            self.category.name,
            {
                r["value"]
                for r in C.link_options(
                    "category", order_type=self.assessment.name, current=self.category.name
                )
            },
        )

    def test_existing_unclassified_edit_and_filter(self):
        with patch.dict(frappe.flags, rehab_charge_catalog_migration=True):
            doc = self.item().insert()
        doc.description = "历史数据兼容"
        doc.save()
        result = I.get_order_items(keyword=doc.name, order_type="__unset__")
        self.assertIn(doc.name, [r.name for r in result["data"]])
        self.assertFalse(doc.order_type)
        doc.order_type = self.type.name
        with self.assertRaisesRegex(frappe.ValidationError, "同时选择"):
            doc.save()

    def test_cannot_clear_assigned_classification(self):
        doc = self.classified()
        with self.assertRaisesRegex(frappe.ValidationError, "同时选择"):
            I.save_order_item(
                dict(
                    name=doc.name,
                    modified=str(doc.modified),
                    values=dict(order_type="", order_category=""),
                )
            )

    def test_referenced_dictionary_integrity_and_delete(self):
        self.classified()
        self.type.business_kind = "Assessment"
        with self.assertRaisesRegex(frappe.ValidationError, "被引用"):
            self.type.save()
        self.category.order_type = self.assessment.name
        with self.assertRaisesRegex(frappe.ValidationError, "被引用"):
            self.category.save()
        with self.assertRaises(frappe.ValidationError):
            C.delete_entry(
                dict(kind="category", name=self.category.name, modified=str(self.category.modified))
            )

    def test_unreferenced_delete_and_stale_version(self):
        unused = self.make_category("FREE", self.type.name)
        with self.assertRaises(frappe.TimestampMismatchError):
            C.delete_entry(dict(kind="category", name=unused.name, modified="2000-01-01"))
        C.delete_entry(dict(kind="category", name=unused.name, modified=str(unused.modified)))
        self.assertFalse(frappe.db.exists(C.CATEGORY, unused.name))
        with self.assertRaises(frappe.TimestampMismatchError):
            C.save_entry(
                dict(
                    kind="type",
                    name=self.type.name,
                    modified="2000-01-01",
                    values=dict(type_name="改名"),
                )
            )

    def test_treatment_filter_and_native_gate(self):
        treatment = self.classified()
        assessment = self.classified("AI", assessment=True)
        with patch.dict(frappe.flags, rehab_charge_catalog_migration=True):
            legacy = self.item("LEGACY").insert()
        rows = A.query(C.ITEM, fields=["name"], filters=C.treatment_filters(), limit=10000)
        names = {r.name for r in rows}
        self.assertIn(treatment.name, names)
        self.assertIn(legacy.name, names)
        self.assertNotIn(assessment.name, names)
        C.assert_treatment(treatment)
        C.assert_treatment(legacy)
        with self.assertRaisesRegex(frappe.ValidationError, "评估类"):
            C.assert_treatment(assessment)
        self.type.disabled = 1
        self.type.save()
        with self.assertRaisesRegex(frappe.ValidationError, "停用"):
            C.assert_treatment(treatment)
        rows = A.query(C.ITEM, fields=["name"], filters=C.treatment_filters(), limit=10000)
        self.assertNotIn(treatment.name, {r.name for r in rows})

    def test_forged_native_treatment_uses_classification_guard(self):
        from rehab.charge_binding import validate_order

        assessment = self.classified(assessment=True)
        doc = frappe.new_doc("Rehab Order")
        doc.status = "Draft"
        doc.rehab_order_item = assessment.name
        with (
            patch("rehab.therapy_properties.assert_care_setting"),
            patch("rehab.charge_order_item.validate_legacy_selection", return_value=assessment),
            self.assertRaisesRegex(frappe.ValidationError, "评估类"),
        ):
            validate_order(doc)

    def test_directory_scope_attention_filter_and_zero_count_dictionaries(self):
        treatment = self.classified()
        assessment = self.classified("ASSESS", assessment=True)
        extra = self.make_category("ZZ", self.type.name)
        treatment.disabled = 1
        treatment.save()
        query = dict(keyword=self.prefix, order_type=self.type.name, page_size=1)
        enabled = I.get_order_items(disabled="0", **query)
        self.assertEqual(enabled["total"], 0)
        self.assertEqual(
            enabled["summary"],
            dict(total=1, enabled=0, disabled=1, needs_attention=1, unknown=0),
        )
        tree = {node["value"]: node for node in enabled["tree"]}
        self.assertEqual(tree[self.assessment.name]["count"], 1)
        self.assertEqual(tree[self.type.name]["count"], 0)
        counts = {node["value"]: node["count"] for node in tree[self.type.name]["children"]}
        self.assertEqual(counts[extra.name], 0)
        result = I.get_order_items(needs_attention="1", **query)
        self.assertEqual(result["total"], 1)
        row = result["data"][0]
        self.assertEqual(row["name"], treatment.name)
        self.assertEqual(row["therapy_count"], 0)
        self.assertEqual(row["charge_count"], 0)
        self.assertIn("未关联治疗项目", row["issues"])
        self.assertNotIn("未关联收费项目", row["issues"])
        detail = I.get_order_item(treatment.name)["item"]
        self.assertEqual(detail["issues"], row["issues"])
        self.assertEqual(I.get_order_item(assessment.name)["item"]["issues"], [])

    def test_directory_only_requires_charges_for_execution_billing(self):
        treatment = self.classified()
        name = self.prefix + "TX"
        therapy = frappe.get_doc(
            dict(
                doctype="Therapy Type",
                therapy_type=name,
                item_code=name,
                item_name=name,
                item_group=frappe.get_all(
                    "Item Group", filters={"is_group": 0}, pluck="name", limit=1
                )[0],
                default_duration=30,
                is_billable=0,
                rehab_project_kind="Treatment",
                rehab_requires_therapist=0,
                rehab_requires_equipment=0,
                rehab_charge_on_execution=0,
                rehab_order_items=[dict(order_item=treatment.name)],
            )
        ).insert()
        self.assertEqual(I.get_order_item(treatment.name)["item"]["issues"], [])
        therapy.rehab_charge_on_execution = 1
        therapy.save()
        result = I.get_order_items(keyword=treatment.name, needs_attention=1)
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["data"][0]["issues"], ["未关联收费项目"])

    def test_dictionary_api_roundtrip_and_labels(self):
        result = C.save_entry(
            dict(
                kind="type",
                values=dict(
                    code=self.prefix + "API",
                    type_name="API 类型",
                    business_kind="Treatment",
                    sort_order=3,
                ),
            )
        )
        self.assertEqual(result["name"], self.prefix + "API")
        doc = self.classified()
        rows = I.get_order_items(
            keyword=doc.name, order_type=self.type.name, order_category=self.category.name
        )
        row = next(r for r in rows["data"] if r.name == doc.name)
        self.assertEqual(row["order_type_label"], self.type.type_name)
        self.assertEqual(row["order_category_label"], self.category.category_name)

    def test_readonly_native_permissions_and_strict_payload(self):
        role = "OC READ " + self.prefix
        frappe.get_doc(dict(doctype="Role", role_name=role, desk_access=1)).insert()
        from frappe.permissions import add_permission

        for dt in (C.TYPE, C.CATEGORY, C.ITEM):
            add_permission(dt, role, 0, "read")
        user = frappe.get_doc(
            dict(
                doctype="User",
                email=self.prefix.lower() + "@example.invalid",
                first_name="测试",
                user_type="System User",
                send_welcome_email=0,
                roles=[dict(role=role)],
            )
        ).insert()
        frappe.set_user(user.name)
        self.assertFalse(C.get_options()["type"]["can_create"])
        self.assertTrue(C.get_entries("type")["success"])
        with self.assertRaises(frappe.PermissionError):
            C.save_entry(
                dict(
                    kind="type",
                    values=dict(code="FORGED", type_name="伪造", business_kind="Treatment"),
                )
            )
        with self.assertRaises(frappe.PermissionError):
            C.delete_entry(dict(kind="type", name=self.type.name, modified=str(self.type.modified)))
        with self.assertRaises(frappe.PermissionError):
            I.save_order_item(dict(values=dict(code="FORGED", item_name="伪造")))
        frappe.set_user("Administrator")
        with self.assertRaises(frappe.PermissionError):
            C.save_entry(dict(kind="type", values=dict(code="FORGED", owner="Administrator")))

    def test_marker_preserves_revocations(self):
        from rehab import system_admin_bootstrap as B

        role = B.baseline()["role"]["role_name"]
        if not frappe.db.exists("Role", role):
            frappe.get_doc(dict(doctype="Role", role_name=role, desk_access=1)).insert()
        frappe.db.delete("Patch Log", {"patch": M.MARKER})
        M.install()
        self.assertTrue(B.done(M.MARKER))
        frappe.db.delete("Custom DocPerm", {"parent": C.TYPE, "role": role})
        M.install()
        self.assertFalse(frappe.db.exists("Custom DocPerm", {"parent": C.TYPE, "role": role}))

    def test_guest_denied(self):
        frappe.set_user("Guest")
        with self.assertRaises(frappe.AuthenticationError):
            C.get_entries("type")

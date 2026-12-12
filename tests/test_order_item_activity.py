"""Console auto-numbering and safe order-item history without a Frappe site."""

import importlib
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch


class Doc(dict):
    __getattr__ = dict.get
    __setattr__ = dict.__setitem__

    def is_new(self):
        return not self.name

    def save(self):
        self.name = self.code
        self.modified = "v2"


class OrderItemActivityTest(unittest.TestCase):
    def setUp(self):
        package = types.ModuleType("rehab")
        package.__path__ = [str(Path(__file__).resolve().parents[1] / "rehab")]
        frappe = self.frappe = types.ModuleType("frappe")
        frappe.whitelist = lambda **_: lambda fn: fn

        def throw(text, error):
            raise error(text)

        frappe.throw = throw
        frappe.PermissionError = PermissionError
        frappe.ValidationError = ValueError
        frappe.QueryDeadlockError = type("Deadlock", (Exception,), {})
        frappe.new_doc = Mock(side_effect=lambda doctype: Doc(doctype=doctype))
        frappe.get_all = Mock(return_value=[])
        frappe.db = Mock(transaction_writes=0)
        frappe.db.get_value.return_value = None
        frappe.db.is_primary_key_violation.return_value = False
        frappe.local = types.SimpleNamespace(response_headers={})
        naming = types.ModuleType("frappe.model.naming")
        naming.NamingSeries = self.series = Mock()
        self.next_code = self.series.return_value.generate_next_name
        db = types.ModuleType("frappe.database.query")
        db.Engine = object
        document = types.ModuleType("frappe.model.document")
        document.Document = object
        modules = patch.dict(
            sys.modules,
            {
                "rehab": package,
                "frappe": frappe,
                db.__name__: db,
                naming.__name__: naming,
                document.__name__: document,
            },
        )
        modules.start()
        self.addCleanup(modules.stop)
        for module in ("charge_order_item", "charge_access", "order_item_charges", "admin_policy"):
            sys.modules.pop("rehab." + module, None)
        self.api = importlib.import_module("rehab.charge_order_item")
        self.doc = Doc(
            doctype="Rehab Order Item",
            name="LEGACY",
            code="LEGACY",
            owner="creator",
            creation="2026-11-01",
            disabled=0,
            modified="v1",
        )
        self.api.A.require = Mock()
        self.api.A.checked = Mock(return_value=self.doc)
        self.api.A.audit = Mock()
        self.api.A.fields = Mock(side_effect=lambda dt, fields, *a, **kw: list(fields))
        self.api.C.set_rows = Mock()

    def test_auto_code_skips_name_code_and_archived_template_conflicts_under_lock(self):
        self.next_code.side_effect = ["YZ-000001", "YZ-000002", "YZ-000003", "YZ-000004"]

        def occupied(doctype, filters, field, *, for_update, order_by):
            self.assertTrue(for_update)
            self.assertEqual(field, "name")
            return (doctype, filters) in [
                ("Rehab Order Item", "YZ-000001"),
                ("Rehab Order Item", {"code": "YZ-000002"}),
                ("Rehab Admin Record", "ORDER-ITEM-YZ-000003"),
            ]

        self.frappe.db.get_value.side_effect = occupied
        created = self.api.save_order_item({"values": {"item_name": "新医嘱"}})
        self.assertEqual(created["name"], "YZ-000004")
        self.series.assert_called_once_with("YZ-.######")
        self.assertEqual(self.next_code.call_count, 4)
        self.api.A.audit.assert_called_once()
        self.frappe.db.commit.assert_not_called()

    def test_manual_import_and_edit_keep_the_original_identifier(self):
        result = self.api.save_order_item({"values": {"code": "YZ-KF-017"}})
        self.assertEqual(result["name"], "YZ-KF-017")
        request = {"name": "LEGACY", "modified": "v1"}
        with self.assertRaisesRegex(ValueError, "保持不变"):
            self.api.save_order_item({**request, "values": {"code": "YZ-000001"}})
        with self.assertRaisesRegex(ValueError, "确认完整"):
            self.api.save_order_item({**request, "values": {"disabled": 1}})
        result = self.api.save_order_item({**request, "values": {"item_name": "修改名称"}})
        self.assertEqual(result["name"], "LEGACY")
        self.series.assert_not_called()

    def test_permission_denial_or_exhausted_number_space_cannot_save(self):
        self.api.A.require.side_effect = PermissionError()
        with self.assertRaises(PermissionError):
            self.api.save_order_item({"values": {}})
        self.series.assert_not_called()
        self.api.A.require.side_effect = None
        self.next_code.return_value = "YZ-1000000"
        with self.assertRaisesRegex(ValueError, "已用尽"):
            self.api.save_order_item({"values": {"code": ""}})
        self.api.A.audit.assert_not_called()
        self.frappe.db.rollback.assert_not_called()

    def test_first_series_collision_rechecks_permissions_and_rebuilds_charge_rows(self):
        collision = RuntimeError("duplicate series key")
        self.frappe.db.is_primary_key_violation.side_effect = lambda exc: exc is collision
        self.next_code.side_effect = [collision, self.frappe.QueryDeadlockError(), "YZ-000003"]
        values = {"item_name": "新项目", "charge_items": [{"item_code": "S1"}]}
        result = self.api.save_order_item({"values": values})
        self.assertEqual(result["name"], "YZ-000003")
        self.assertEqual(self.api.A.require.call_count, 3)
        self.assertEqual(self.api.C.set_rows.call_count, 3)
        self.assertEqual(values["charge_items"], [{"item_code": "S1"}])
        self.assertEqual(self.frappe.db.rollback.call_count, 2)
        self.api.A.audit.assert_called_once()

    def test_does_not_restart_callers_transaction_or_retry_an_insert(self):
        self.frappe.db.transaction_writes = 1
        self.next_code.side_effect = self.frappe.QueryDeadlockError()
        with self.assertRaises(self.frappe.QueryDeadlockError):
            self.api.save_order_item({"values": {}})
        self.frappe.db.transaction_writes = 0
        self.next_code.side_effect = None
        self.next_code.return_value = "YZ-000001"
        with patch.object(Doc, "save", side_effect=self.frappe.QueryDeadlockError()) as save:
            with self.assertRaises(self.frappe.QueryDeadlockError):
                self.api.save_order_item({"values": {}})
            save.assert_called_once()
        self.frappe.db.rollback.assert_not_called()

    def test_history_requires_native_document_read_access_before_any_version_query(self):
        self.api.A.checked.side_effect = PermissionError()
        with self.assertRaises(PermissionError):
            self.api.get_history("LEGACY")
        self.api.A.checked.assert_called_once_with("Rehab Order Item", "LEGACY")
        self.frappe.get_all.assert_not_called()

    def test_no_visible_fields_do_not_disclose_an_actor(self):
        self.api.A.fields.side_effect = [[], ["charge_items"], []]
        for _ in range(2):
            self.assertEqual(self.api.get_history("LEGACY")["data"], [])
        self.frappe.get_all.assert_not_called()

    def test_history_includes_creation_and_filters_masked_parent_and_child_fields(self):
        self.api.A.fields.side_effect = [["item_name", "charge_items"], ["enabled"]]
        self.frappe.get_all.return_value = [
            Doc(
                name="v1",
                owner="actor",
                creation="t1",
                data=json.dumps(
                    {
                        "changed": [["disabled", 1, 0], ["item_name", "hidden", "secret"]],
                        "row_changed": [["charge_items", 0, "row", [["item_code", "A", "B"]]]],
                    }
                ),
            ),
            Doc(
                name="v2",
                owner="actor",
                creation="t2",
                data=json.dumps(
                    {
                        "added": [["charge_items", {"enabled": 1, "item_code": "secret"}]],
                    }
                ),
            ),
            Doc(
                name="secret",
                owner="secret",
                creation="t3",
                data=json.dumps(
                    {
                        "changed": [["source_legacy_id", None, "secret"], ["disabled", 0, 1]],
                        "removed": [["charge_items", {"item_code": "secret"}]],
                    }
                ),
            ),
            Doc(name="broken", data="not a json object"),
        ]
        history = self.api.get_history("LEGACY")
        self.assertEqual(history["total"], 3)
        self.assertEqual(
            [(r["action"], r["fields"]) for r in history["data"]],
            [("修改", ["item_name"]), ("修改", ["charge_items"]), ("创建", [])],
        )
        self.assertNotIn("secret", str(history))
        self.assertNotIn("hidden", str(history))
        self.assertEqual(history["data"][-1]["actor"], "creator")
        query = self.frappe.get_all.call_args.kwargs
        self.assertEqual(query["filters"]["docname"], "LEGACY")
        self.assertEqual(query["filters"]["ref_doctype"], self.doc.doctype)
        self.assertEqual(query["limit"], 50)
        self.assertEqual(self.frappe.local.response_headers["Cache-Control"], "private, no-store")

    def test_status_actions_only_use_recognized_visible_check_values(self):
        changes = self.api._history_changes
        for old, new, action in [(1, 0, "启用"), ("0", "1", "停用"), ("old", "new", "修改")]:
            raw = json.dumps({"changed": [["disabled", old, new]]})
            self.assertEqual(changes(raw, {"disabled"}, set())["action"], action)
            self.assertIsNone(changes(raw, set(), set()))
        raw = json.dumps({"row_changed": [["charge_items", 0, "r", [["enabled", 1, 0]]]]})
        self.assertEqual(changes(raw, {"charge_items"}, {"enabled"})["fields"], ["charge_items"])
        for broken in ("[]", "null", '{"changed":[[], {}, 1]}', '{"row_changed":null}'):
            self.assertIsNone(changes(broken, {"disabled"}, set()))

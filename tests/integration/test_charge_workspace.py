import unittest
from uuid import uuid4
from unittest.mock import patch
from datetime import date, timedelta
import frappe
from rehab import (
    charge_batch as batch,
    charge_catalog_api as C,
    charge_workspace as W,
    charge_workbook as X,
    charge_price_api as P,
)


class ChargeTests(unittest.TestCase):
    def setUp(self):
        assert (
            frappe.local.site.startswith("test_")
            and frappe.conf.mute_emails
            and frappe.conf.pause_scheduler
        )
        frappe.set_user("Administrator")
        frappe.db.savepoint("charge_workspace_test")
        self.addCleanup(self.undo)
        self.protect = patch.object(
            frappe.db, "commit", side_effect=AssertionError("unexpected commit")
        )
        self.protect.start()
        self.label = "QA-C-" + uuid4().hex[:12]
        self.item = dict(
            item_name=self.label,
            item_group=frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[
                0
            ],
            stock_uom=frappe.get_all("UOM", filters={"enabled": 1}, pluck="name", limit=1)[0],
            rehab_national_code="001",
        )
        self.book = P.search_price_options("price_list")[0]["value"]
        self.start = frappe.utils.today()
        self.next = str(date.fromisoformat(self.start) + timedelta(days=2))
        self.rate = dict(
            price_list=self.book, valid_from=self.start, price_list_rate="23.50", note="隔离验收"
        )

    def undo(self):
        self.protect.stop()
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point="charge_workspace_test")

    def act(self, mode, *rows):
        data = dict(mode=mode, rows=list(rows))
        preview = batch.preview(data)
        self.assertTrue(preview["token"], preview)
        return batch.confirm(dict(data, token=preview["token"]))["names"]

    def test_flow(self):
        self.assertTrue(C.get_options()["workspace"])
        first, second = self.act(
            "items", dict(self.item, **self.rate), dict(self.item, item_name=self.label + "B")
        )
        self.assertTrue(first.startswith("SF-"))
        result = C.get_items(
            workspace=1, price_list=self.book, keyword=self.label, focus="unpriced"
        )
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["data"][0].name, second)
        self.assertEqual(result["totals"]["all"], 2)
        self.assertEqual(result["totals"]["unlinked"], 2)
        self.assertEqual(W.overview(first, self.book)["price"]["period"], "active")
        self.act("price", dict(self.rate, item_code=second, price_list_rate=0))
        self.assertEqual(W.overview(second, self.book)["price"]["amount"], 0)
        self.act(
            "adjust", dict(self.rate, item_code=first, price_list_rate=28, valid_from=self.next)
        )
        self.assertEqual(W.overview(first, self.book, self.start)["price"]["amount"], 23.5)
        self.assertEqual(W.overview(first, self.book, self.next)["price"]["amount"], 28)
        self.assertEqual(W.overview(first, self.book, self.start)["price"]["period"], "expiring")
        self.act("codes", dict(item_code=first, rehab_local_code="07"))
        self.assertEqual(W.overview(first)["rehab_local_code"], "07")
        self.assertTrue(W.history(first))
        self.assertFalse(W.impact(first)["blocked"])
        exported = X.download(
            dict(mode="export", filters=dict(keyword=self.label, price_list=self.book))
        )
        self.assertEqual(exported["count"], 2)
        d = C.get_item(first)["item"]
        change = dict(
            item_code=first,
            modified=str(d["modified"]),
            values={"disabled": True},
            confirm_name=first,
        )
        with patch.object(W, "dependencies", return_value={"pending": {"test"}, "drafts": set()}):
            with self.assertRaises(frappe.ValidationError):
                C.save_item(change)
        C.save_item(change)
        self.assertEqual(W.overview(first)["disabled"], 1)
        self.assertTrue(any(r["action"] == "停用收费项目" for r in W.history(first)))

    def test_rollback(self):
        raw = dict(
            mode="items", rows=[self.item, dict(self.item, item_name=self.label + "B", **self.rate)]
        )
        token = batch.preview(raw)["token"]
        self.assertTrue(token)
        with self.assertRaises(frappe.TimestampMismatchError):
            batch.confirm(dict(raw, token=token, rows=[self.item]))
        with patch.object(P, "create_price", side_effect=frappe.ValidationError("failed")):
            with self.assertRaises(frappe.ValidationError):
                batch.confirm(dict(raw, token=token))
        self.assertEqual(C.get_items(keyword=self.label)["total"], 0)
        self.assertFalse(batch.preview(dict(mode="items", rows=[self.item, self.item]))["token"])

    def test_file_and_access(self):
        item = dict(self.item, rehab_his_code="=1+1", **self.rate)
        blob = X.workbook(X.FORMATS["items"], [item])["file"]
        self.assertEqual(
            X.read_file(dict(file=blob, mode="items"))["rows"][0]["rehab_his_code"], "=1+1"
        )
        with self.assertRaises(frappe.ValidationError):
            X.read_file(dict(file=blob, mode="codes"))
        frappe.set_user("Guest")
        with self.assertRaises(frappe.AuthenticationError):
            batch.preview(dict(mode="items", rows=[self.item]))
        with self.assertRaises(frappe.AuthenticationError):
            X.download(dict(mode="export"))

    def test_periods_and_scope(self):
        code = self.act("items", dict(self.item, disabled=0))[0]
        self.assertEqual(C.get_items(workspace=1, keyword=self.label, focus="unpriced")["total"], 1)
        self.act(
            "price", dict(self.rate, item_code=code, valid_from=self.next, valid_upto=self.next)
        )
        self.assertEqual(C.get_items(workspace=1, keyword=self.label, focus="unpriced")["total"], 0)
        self.assertEqual(W.overview(code, self.book, self.start)["price"]["period"], "future")
        after = str(date.fromisoformat(self.next) + timedelta(days=5))
        self.assertEqual(W.overview(code, self.book, after)["price"]["period"], "expired")
        self.assertFalse(
            batch.preview(dict(mode="price", rows=[dict(self.rate, item_code=code)]))["token"]
        )
        self.act("price", dict(self.rate, item_code=code, valid_from=after))
        gap = str(date.fromisoformat(self.next) + timedelta(days=2))
        price = W.overview(code, self.book, gap)["price"]
        self.assertEqual(price["period"], "gap")
        self.assertEqual(price["next_start"], after)
        self.assertEqual(
            P.price_period([frappe._dict(uom="other")], [], "base", self.start)["period"], "unit"
        )
        self.assertEqual(P.price_period([], ["x", "y"], "base", self.start)["period"], "conflict")
        with patch.object(W, "readable", return_value=False):
            result = C.get_items(workspace=1, keyword=self.label)
            self.assertNotIn("unlinked", result["totals"])
            self.assertNotIn("order_count", result["data"][0])
            self.assertNotIn("no_record", result["data"][0])

    def test_stale_and_duplicate(self):
        code = self.act("items", self.item)[0]
        self.assertFalse(batch.preview(dict(mode="items", rows=[self.item]))["token"])
        data = dict(mode="codes", rows=[dict(item_code=code, rehab_local_code="002")])
        token = batch.preview(data)["token"]
        self.act("codes", dict(item_code=code, rehab_local_code="003"))
        with self.assertRaises(frappe.TimestampMismatchError):
            batch.confirm(dict(data, token=token))
        self.assertEqual(W.overview(code)["rehab_local_code"], "003")

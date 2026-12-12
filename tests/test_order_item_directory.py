"""Standalone directory regression tests. All records and grants are in memory."""

from collections import Counter, defaultdict
from importlib import import_module
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch


class Row(dict):
    __getattr__ = dict.get


ORDER = "Rehab Order Item"
TYPE = "Rehab Order Type"
CATEGORY = "Rehab Order Category"
CHARGE = "Rehab Order Item Charge"
MAPPING = "Rehab Therapy Order Item"
THERAPY = "Therapy Type"


def fail(message, exc=ValueError):
    raise exc(message)


def integer(value, low=1, high=100):
    if not low <= int(value) <= high:
        raise ValueError(value)
    return int(value)


class DirectoryTests(unittest.TestCase):
    def setUp(self):
        self.calls = Counter()
        self.hidden = defaultdict(set)
        self.masked = defaultdict(set)
        self.denied = set()
        self.tables = {
            TYPE: [
                Row(name="T", business_kind="Treatment", type_name="治疗", disabled=0),
                Row(name="A", business_kind="Assessment", type_name="评估", disabled=0),
            ],
            CATEGORY: [
                Row(name="C", order_type="T", category_name="运动", disabled=0),
                Row(name="B", order_type="A", category_name="评定", disabled=0),
                Row(name="Z", order_type="T", category_name="训练", disabled=0),
            ],
            ORDER: [
                Row(
                    name="O1",
                    order_type="T",
                    order_category="C",
                    item_name="训练一",
                    use_direct_charges=1,
                    disabled=0,
                ),
                Row(
                    name="O2",
                    order_type="T",
                    order_category="C",
                    item_name="训练二",
                    use_direct_charges=1,
                    disabled=1,
                ),
                Row(
                    name="O3",
                    order_type="A",
                    order_category="B",
                    item_name="评估",
                    use_direct_charges=0,
                    disabled=0,
                ),
            ],
            CHARGE: [
                Row(
                    parent="O1",
                    item_code="I",
                    enabled=1,
                    uom="次",
                    parenttype=ORDER,
                    parentfield="charge_items",
                )
            ],
            "Item": [
                Row(
                    name="I",
                    item_name="收费甲",
                    disabled=0,
                    stock_uom="次",
                    is_sales_item=1,
                    is_fixed_asset=0,
                    is_stock_item=0,
                )
            ],
            MAPPING: [
                Row(
                    order_item="O1",
                    parent="TR",
                    parentfield="rehab_order_items",
                    parenttype=THERAPY,
                )
            ],
            THERAPY: [
                Row(
                    name="TR",
                    disabled=0,
                    rehab_catalog_disabled=0,
                    rehab_charge_on_execution=1,
                    rehab_display_label="执行训练项目",
                )
            ],
            "Item Price": [],
        }
        package = ModuleType("rehab")
        package.__path__ = [str(Path(__file__).resolve().parents[1] / "rehab")]
        access = SimpleNamespace(
            text=lambda value: value,
            integer=integer,
            fail=fail,
            can=lambda dt, right, doc=None: dt not in self.denied and right == "read",
            require=lambda dt, right: (
                fail("denied", PermissionError) if dt in self.denied else None
            ),
            fields=lambda dt, fields, *args, **kwargs: [
                f for f in fields if f not in self.masked[dt]
            ],
            no_store=lambda value: value,
            query=self.query,
            like=lambda value: "%" + value + "%",
        )
        self.frappe = SimpleNamespace(
            PermissionError=PermissionError,
            whitelist=lambda **kw: lambda fn: fn,
            get_all=self.children,
            session=Row(user="Administrator"),
        )
        self.prices = SimpleNamespace(current_prices=Mock())
        modules = {
            "rehab": package,
            "rehab.charge_access": access,
            "frappe": self.frappe,
            "frappe.model.document": SimpleNamespace(Document=object),
            "rehab.charge_catalog_api": SimpleNamespace(
                SERVICE=dict(is_sales_item=1, is_fixed_asset=0, is_stock_item=0)
            ),
            "rehab.charge_price_api": self.prices,
        }
        with_modules = patch.dict(sys.modules, modules)
        with_modules.start()
        self.addCleanup(with_modules.stop)
        for name in (
            "order_item_directory",
            "charge_order_item",
            "order_item_charges",
            "order_classification",
        ):
            sys.modules.pop("rehab." + name, None)
        self.api = import_module("rehab.charge_order_item")
        self.directory = import_module("rehab.order_item_directory")

    def children(self, dt, **params):
        self.assertIn(dt, (CHARGE, MAPPING))
        self.assertIn("parenttype", params["filters"])
        self.assertIn("parentfield", params["filters"])
        return self.query(dt, **params)

    def query(self, dt, fields, filters=None, or_filters=None, **params):
        self.assertNotIn(dt, self.denied)
        self.assertFalse(self.masked[dt].intersection(fields))
        self.calls[dt] += 1
        records = []
        for row in self.tables[dt]:
            if row.name in self.hidden[dt]:
                continue
            if any(
                row.get(key) not in (val[1] if isinstance(val, list) else [val])
                for key, val in (filters or {}).items()
            ):
                continue
            if or_filters and not any(
                pattern[1].strip("%") in row.get(key, "") for key, pattern in or_filters.items()
            ):
                continue
            records.append(Row({key: row.get(key) for key in fields}))
        return records

    def test_facets_and_counts_before_pagination(self):
        result = self.api.get_order_items(order_type="T", page_size=1, disabled="0")
        self.assertEqual(result["total"], 1)
        self.assertEqual(
            result["summary"], dict(total=2, enabled=1, disabled=1, needs_attention=1, unknown=0)
        )
        self.assertEqual([n["count"] for n in result["tree"]], [1, 1])
        self.assertEqual([n["count"] for n in result["tree"][0]["children"]], [1, 0])
        item = result["data"][0]
        self.assertEqual(item["issues"], [])
        self.assertEqual(item["unchecked"], [])
        self.assertEqual(item["charge_count"], 1)
        self.assertEqual(item["charge_first"], "收费甲")
        self.assertEqual(item["therapy_count"], 1)
        self.assertEqual(item["therapy_first"], "执行训练项目")
        self.assertEqual(item["order_category_label"], "运动")
        self.assertFalse(item["can_edit"])
        self.prices.current_prices.assert_not_called()
        result = self.api.get_order_items(order_category="C", needs_attention="1", page_size=1)
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["data"][0].name, "O2")
        self.assertEqual(result["data"][0].issues, ["未关联治疗项目"])
        self.assertEqual([n["count"] for n in result["tree"]], [1, 0])
        self.assertEqual(result["summary"]["total"], 2)

    def test_zero_matches_still_exposes_authorized_empty_categories(self):
        result = self.api.get_order_items(keyword="无匹配")
        self.assertEqual(result["total"], 0)
        self.assertEqual(result["tree"][0]["children"][1]["value"], "Z")
        self.assertEqual(result["tree"][0]["children"][1]["count"], 0)

    def test_legacy_and_assessment_do_not_create_false_missing_links(self):
        result = self.api.get_order_items(order_type="A", keyword="O3", price_list="P")
        row = result["data"][0]
        self.assertFalse(row.use_direct_charges)
        self.assertEqual(row.issues, [])
        self.assertEqual(result["summary"]["unknown"], 1)
        self.assertIsNone(row.charge_count)
        self.prices.current_prices.assert_not_called()

    def test_disabled_links_and_classification(self):
        self.tables["Item"][0]["disabled"] = 1
        self.tables[THERAPY][0]["rehab_catalog_disabled"] = 1
        self.tables[CATEGORY][0]["disabled"] = 1
        row = self.api.get_order_items(keyword="O1")["data"][0]
        self.assertCountEqual(
            row.issues, ["医嘱分类已停用", "关联收费项目已停用", "关联治疗项目已停用"]
        )
        self.tables[THERAPY][0]["rehab_catalog_disabled"] = 0
        self.tables[CHARGE][0]["enabled"] = 0
        row = self.api.get_order_items(keyword="O1")["data"][0]
        self.assertIn("收费关联均已停用", row.issues)
        self.assertEqual(row.charge_count, 0)
        self.assertNotIn("charge_first", row)

    def test_only_enabled_execution_billing_requires_charge_rows(self):
        self.tables[CHARGE].clear()
        self.tables[THERAPY][0]["rehab_charge_on_execution"] = 0
        free = self.api.get_order_items(keyword="O1", price_list="P")
        self.assertEqual(free["summary"]["needs_attention"], 0)
        self.assertEqual(free["summary"]["unknown"], 0)
        self.assertEqual(free["data"][0].charge_count, 0)
        self.prices.current_prices.assert_not_called()
        self.tables[THERAPY].append(
            Row(self.tables[THERAPY][0], name="TR2", rehab_charge_on_execution=1)
        )
        self.tables[MAPPING].append(Row(self.tables[MAPPING][0], parent="TR2"))
        mixed = self.api.get_order_items(keyword="O1", needs_attention=1)
        self.assertEqual(mixed["total"], 1)
        self.assertEqual(mixed["data"][0].issues, ["未关联收费项目"])
        self.tables[THERAPY][1]["disabled"] = 1
        stopped = self.api.get_order_items(keyword="O1")["data"][0]
        self.assertEqual(stopped.issues, ["关联治疗项目已停用"])

    def test_assessment_does_not_require_charge_or_treatment(self):
        self.tables[ORDER][2]["use_direct_charges"] = 1
        row = self.api.get_order_items(keyword="O3")["data"][0]
        self.assertEqual(row.issues, [])
        self.assertEqual(row.unchecked, [])

    def test_hidden_execution_billing_flag_does_not_assume_charge_required(self):
        self.tables[CHARGE].clear()
        self.masked[THERAPY].add("rehab_charge_on_execution")
        result = self.api.get_order_items(keyword="O1")
        self.assertEqual(result["summary"]["unknown"], 1)
        self.assertEqual(result["summary"]["needs_attention"], 0)
        self.assertTrue(result["data"][0].unchecked)

    def test_non_execution_billing_still_checks_explicitly_configured_prices(self):
        self.tables[THERAPY][0]["rehab_charge_on_execution"] = 0
        self.prices.current_prices.return_value = {"I": {"status": "missing"}}
        row = self.api.get_order_items(keyword="O1", price_list="P")["data"][0]
        self.assertIn("所选价目表缺少当日有效价格", row.issues)
        self.prices.current_prices.assert_called_once()

    def test_hidden_masters_are_not_zero_or_false_alerts(self):
        for dt, name in (("Item", "I"), (THERAPY, "TR"), (CATEGORY, "C"), (ORDER, "O2")):
            self.hidden[dt].add(name)
        result = self.api.get_order_items(order_type="T")
        self.assertEqual(result["summary"]["total"], 1)
        row = result["data"][0]
        self.assertIsNone(row.charge_count)
        self.assertIsNone(row.therapy_count)
        self.assertNotIn("charge_first", row)
        self.assertNotIn("therapy_first", row)
        self.assertNotIn("order_category_label", row)
        self.assertNotIn("收费甲", str(result))
        self.assertNotIn("执行训练项目", str(result))
        self.assertEqual(row.issues, [])
        self.assertTrue(row.unchecked)
        self.assertEqual(result["summary"]["unknown"], 1)

    def test_masked_and_denied_fields_cannot_be_used_for_filters_or_counts(self):
        self.denied.update({THERAPY, "Item"})
        self.masked[ORDER].update({"disabled", "order_type"})
        with self.assertRaises(PermissionError):
            self.api.get_order_items(disabled="1")
        with self.assertRaises(PermissionError):
            self.api.get_order_items(order_type="T")
        result = self.api.get_order_items(keyword="O1")
        self.assertEqual(result["tree"], [])
        self.assertIsNone(result["summary"]["enabled"])
        self.assertIsNone(result["summary"]["disabled"])
        self.assertIsNone(result["data"][0].charge_count)
        self.assertEqual(self.calls[MAPPING], 0)
        self.assertEqual(self.calls[CHARGE], 0)

    def test_missing_and_unset_are_filtered_after_search(self):
        self.tables[ORDER][0].update(order_type="", order_category=None)
        result = self.api.get_order_items(keyword="训练", order_type="__unset__")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["tree"][-1]["value"], "__unset__")
        self.assertIn("未设置医嘱类型", result["data"][0].issues)
        self.assertEqual(result["tree"][1]["count"], 0)

    def test_price_query_requires_visible_unit_and_unique_sell_price(self):
        self.prices.current_prices.return_value = {"I": {"status": "missing"}}
        params = dict(keyword="O1", price_list="P", on_date="2026-12-13")
        row = self.api.get_order_items(**params)["data"][0]
        items, price_list, on_date = self.prices.current_prices.call_args.args
        self.assertEqual((items[0].stock_uom, price_list, on_date), ("次", "P", "2026-12-13"))
        self.assertIn("所选价目表缺少当日有效价格", row.issues)
        with patch.object(self.directory, "_unrestricted_prices", return_value=False):
            row = self.api.get_order_items(**params)["data"][0]
            self.assertEqual(row.issues, [])
            self.assertTrue(row.unchecked)
        self.prices.current_prices.return_value = {"I": {"status": "ambiguous"}}
        row = self.api.get_order_items(**params)["data"][0]
        self.assertIn("所选价目表存在重叠的有效价格", row.issues)
        self.prices.current_prices.side_effect = PermissionError()
        row = self.api.get_order_items(**params)["data"][0]
        self.assertFalse(row.issues)
        self.assertTrue(row.unchecked)
        self.prices.current_prices.reset_mock()
        self.tables[CHARGE][0]["uom"] = "组"
        row = self.api.get_order_items(**params)["data"][0]
        self.assertIn("收费关联与基本计价单位不一致", row.issues)
        self.prices.current_prices.assert_not_called()

    def test_detail_and_list_share_checks_without_exposing_price_fields(self):
        doc = self.tables[ORDER][0]
        doc["charge_items"] = self.tables[CHARGE]
        self.api.A.checked = Mock(return_value=doc)
        self.prices.current_prices.return_value = {
            "I": {"status": "priced", "amount": 125, "currency": "CNY", "name": "PRICE-ID"}
        }
        selected = self.api.get_order_items(keyword="O1", price_list="P")["data"][0]
        detail = self.api.get_order_item("O1", price_list="P")
        self.api.A.checked.assert_called_once_with(ORDER, "O1")
        for field in (
            "issues",
            "unchecked",
            "charge_count",
            "charge_first",
            "therapy_count",
            "therapy_first",
            "order_type_label",
            "order_category_label",
        ):
            self.assertEqual(selected[field], detail["item"][field])
        self.assertNotIn("PRICE-ID", str(detail))
        self.assertNotIn("PRICE-ID", str(selected))
        self.assertFalse(selected.issues)
        self.assertFalse(selected.unchecked)

    def test_missing_price_permission_skips_price_lookups(self):
        self.denied.add("Item Price")
        row = self.api.get_order_items(keyword="O1", price_list="P")["data"][0]
        self.assertTrue(row.unchecked)
        self.assertFalse(row.issues)
        self.prices.current_prices.assert_not_called()

    def test_more_results_do_not_add_per_row_queries(self):
        for i in range(150):
            self.tables[ORDER].append(Row(self.tables[ORDER][0], name=f"CLONE-{i}"))
        result = self.api.get_order_items(page_size=100)
        self.assertEqual(result["summary"]["total"], 153)
        self.assertEqual(result["total"], 153)
        self.assertEqual(len(result["data"]), 100)
        self.assertEqual(self.calls[ORDER], 2)
        for dt in (TYPE, CATEGORY, THERAPY, MAPPING, CHARGE, "Item"):
            self.assertEqual(self.calls[dt], 1)

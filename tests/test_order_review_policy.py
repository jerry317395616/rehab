"""Run the rule selector against actual relational data without a running bench."""

import importlib.util
import re
import sqlite3
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1] / "rehab"
RULES = "`tabRehab Order Review Rule`"


class OrderReviewPolicyTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(f"""
            create table {RULES}(name text primary key, rule_name text, company text,
                enabled integer, order_kind text, issuing_user text, issuer_role text,
                therapy_type text, order_item text, assessment_template text);
            create table tabCompany(name text primary key);
            create table tabHasRole(parenttype text, parentfield text, parent text, role text);
            create table tabRole(name text primary key, disabled integer);
            insert into tabCompany values ('A'), ('B');
            insert into tabRole values ('实习岗位',0), ('已停用岗位',1);
            insert into tabHasRole values ('User','roles','doctor','实习岗位'),
                ('User','roles','doctor','已停用岗位'), ('Role Profile','roles','other','实习岗位');
        """)
        self.queries = []
        fake = types.SimpleNamespace(
            session=types.SimpleNamespace(user="doctor"), db=types.SimpleNamespace(sql=self.sql),
            throw=self.throw, has_permission=lambda *args, **kwargs: True, PermissionError=PermissionError,
        )
        document = types.SimpleNamespace(Document=object)
        frame = patch.dict(sys.modules, {"frappe": fake, "frappe.model.document": document})
        frame.start()
        self.addCleanup(frame.stop)
        self.policy = self.load("rehab.order_review_policy", ROOT / "order_review_policy.py")
        controller_path = ROOT / "rehab/doctype/rehab_order_review_rule/rehab_order_review_rule.py"
        self.controller = self.load("policy_controller_test", controller_path).RehabOrderReviewRule
        self.treatment = {"kind": "Treatment", "therapy_type": "推拿", "order_item": "T"}
        self.assessment = {"kind": "Assessment", "template": "量表A"}

    def load(self, name, path):
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        return module

    @staticmethod
    def throw(msg, error=ValueError):
        raise error(msg)

    def sql(self, query, params):
        self.queries.append(query)
        query = re.sub(r" lock in share mode| for update", "", query)
        query = re.sub(r"%\((\w+)\)s", r":\1", query.replace("`tabHas Role`", "tabHasRole"))
        return self.db.execute(query.replace("%s", "?"), params).fetchall()

    def add(self, name, kind="全部", company="A", enabled=1, **filters):
        values = dict(name=name, rule_name=name, company=company, enabled=enabled, order_kind=kind, **filters)
        self.db.execute(
            f"insert into {RULES} ({','.join(values)}) values ({','.join('?' for _ in values)})",
            list(values.values()),
        )

    def test_direct_by_default_and_scoped_company_wide_match(self):
        self.add("other", company="B")
        self.add("off", enabled=0)
        self.assertEqual(self.policy.review_requirement("A", self.treatment), {"required": False, "reason": ""})
        self.add("全部医嘱")
        for item in (self.treatment, self.assessment):
            result = self.policy.review_requirement("A", item, lock=True)
            self.assertTrue(result["required"])
            self.assertIn("全部医嘱", result["reason"])
            self.assertIn("tabCompany", self.queries[-2])
            self.assertIn("lock in share mode", self.queries[-2])
            self.assertIn("lock in share mode", self.queries[-1])

    def test_issuer_project_and_assessment_apply_independently(self):
        self.add("指定医师和项目", kind="康复医嘱", issuing_user="doctor", therapy_type="推拿", order_item="T")
        self.add("指定量表", kind="评估医嘱", assessment_template="量表A")
        self.assertTrue(self.policy.review_requirement("A", self.treatment)["required"])
        self.assertFalse(self.policy.review_requirement("A", self.treatment, issuer="other")["required"])
        self.assertFalse(self.policy.review_requirement("A", {**self.treatment, "order_item": "X"})["required"])
        self.assertTrue(self.policy.review_requirement("A", self.assessment, issuer="other")["required"])
        self.assertFalse(self.policy.review_requirement("A", {**self.assessment, "template": "B"})["required"])

    def test_role_matches_only_enabled_role_assigned_to_the_issuing_user(self):
        self.add("停用", issuer_role="已停用岗位")
        self.assertFalse(self.policy.review_requirement("A", self.treatment)["required"])
        self.add("实习岗位规则", issuer_role="实习岗位")
        self.assertTrue(self.policy.review_requirement("A", self.treatment)["required"])
        self.assertFalse(self.policy.review_requirement("A", self.treatment, issuer="other")["required"])

    def test_reject_invalid_inputs_and_missing_schema(self):
        with self.assertRaises(ValueError):
            self.policy.review_requirement("A", {"kind": "unknown"})
        with self.assertRaises(ValueError):
            self.policy.review_requirement("", self.treatment)
        self.db.execute(f"drop table {RULES}")
        with self.assertRaises(sqlite3.OperationalError):
            self.policy.review_requirement("A", self.treatment)

    def test_rule_writer_locks_its_company_and_rejects_incompatible_filters(self):
        rule = self.controller()
        rule.get_doc_before_save = lambda: None
        rule.company, rule.order_kind, rule.enabled = "A", "评估医嘱", 1
        rule.issuing_user = rule.issuer_role = rule.therapy_type = rule.order_item = None
        rule.assessment_template = "量表A"
        rule.validate()
        self.assertIn("for update", self.queries[-1])
        rule.order_kind = "全部"
        with self.assertRaises(ValueError):
            rule.validate()
        rule.get_doc_before_save = lambda: types.SimpleNamespace(company="B")
        with self.assertRaises(ValueError):
            rule.validate()

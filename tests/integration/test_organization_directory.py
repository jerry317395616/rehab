"""Company and clinical extension checks on a muted, isolated Frappe site."""

from uuid import uuid4
import base64
from io import BytesIO
import unittest
from unittest.mock import patch
import frappe
from rehab import (
    department_directory as D,
    organization_changes as api,
    organization_profiles as P,
    organization_directory as O,
)
from rehab.console import console_companies as native


class OrganizationTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(
            frappe.local.site.startswith("test_")
            and frappe.conf.mute_emails
            and frappe.conf.pause_scheduler
        )
        frappe.set_user("Administrator")
        frappe.db.savepoint("org_test")
        self.addCleanup(self.restore)
        self.name = frappe.db.get_value("Company", {}, "name")
        self.view = native.get_company(self.name)
        self.inputs = dict(
            company=self.name, version=self.view["version"], values={}, reason="机构管理隔离验收"
        )

    def restore(self):
        frappe.db.rollback(save_point="org_test")
        frappe.set_user("Administrator")

    def save(self, data):
        review = api.preview(data)
        self.assertFalse(review["blocked"])
        return api.save(dict(data, token=review["token"]))

    def test_catalog(self):
        self.assertTrue(native.get_options()["org_enabled"])
        code = self.view["org"]["code"]
        self.assertTrue(code.startswith("JG-"))
        items = native.get_companies(keyword=code, enabled=1)
        self.assertEqual(items["total"], 1)
        self.assertEqual(items["data"][0].name, self.name)
        self.assertIn("staff", items["totals"])
        self.assertEqual(native.get_companies(selected=self.name)["total"], 1)
        self.assertGreaterEqual(O.people(self.name)["total"], 0)
        self.assertGreaterEqual(O.people(self.name, view="clinical")["total"], 0)
        self.assertEqual(native.get_companies(enabled=0, selected=self.name)["total"], 0)

    def test_review_version_history(self):
        data = dict(
            self.inputs,
            profile=dict(
                category="综合医院",
                director="示例负责人",
                license_no="123",
                valid_until=frappe.utils.today(),
            ),
            settings=dict(booking_step=30, expiry_days=60),
        )
        review = api.preview(data)
        self.assertTrue(review["high"])
        with self.assertRaises(frappe.TimestampMismatchError):
            api.save(dict(data, token=review["token"], profile=dict(category="其他")))
        api.save(dict(data, token=review["token"]))
        updated = native.get_company(self.name)
        self.assertEqual(P.settings_for(self.name)["booking_step"], 30)
        self.assertIn("到期", str(updated["org"]["checks"]))
        self.assertNotEqual(updated["version"], data["version"])
        with self.assertRaises(frappe.TimestampMismatchError):
            api.save(dict(data, token=review["token"]))
        self.assertEqual(O.history(self.name)["data"][0].change_reason, data["reason"])
        self.assertEqual(updated["company"]["modified"], self.view["company"]["modified"])

    def test_native_and_profile_atomic(self):
        data = dict(
            self.inputs, values=dict(phone_no="12345678"), profile=dict(address="隔离测试地址")
        )
        draft = api.preview(data)
        with patch.object(P, "record", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            api.save(dict(data, token=draft["token"]))
        self.assertEqual(P.snapshot(self.name)["profile"], self.view["org"]["profile"])
        self.assertEqual(
            native.get_company(self.name)["company"]["phone_no"], self.view["company"]["phone_no"]
        )
        self.save(data)
        self.assertEqual(native.get_company(self.name)["company"]["phone_no"], "12345678")

    def test_image_and_validation(self):
        from PIL import Image

        image = BytesIO()
        Image.new("RGB", (240, 220)).save(image, "PNG")
        url = "data:image/png;base64," + base64.b64encode(image.getvalue()).decode()
        self.save(dict(self.inputs, profile=dict(logo=url)))
        state = native.get_company(self.name)
        self.assertTrue(state["org"]["profile"]["logo"].startswith("data:image/png;"))
        self.assertNotIn("data:image", str(O.history(self.name)))
        for profile in (
            dict(logo="data:image/svg+xml;base64,AAAA"),
            dict(license_no="1", valid_until="2031-02-29"),
            dict(credit_code="123"),
            dict(valid_until="2032-02-29"),
        ):
            with self.assertRaises(frappe.ValidationError):
                api.preview(dict(self.inputs, version=state["version"], profile=profile))
        with self.assertRaises(frappe.PermissionError):
            api.preview(dict(self.inputs, version=state["version"], values=dict(abbr="BAD")))

    def test_department_defaults(self):
        from rehab import personnel_directory

        m = D.medical_choices(self.name)["options"][0]["value"]
        with self.assertRaises(frappe.PermissionError):
            api.preview(dict(self.inputs, settings=dict(default_medical="missing")))
        dept = D.create(
            dict(
                values=dict(
                    company=self.name,
                    department_name="OrgQA" + uuid4().hex[:8],
                    is_group=0,
                    disabled=0,
                ),
                medical=[m],
                first_confirmed=True,
            )
        )["name"]
        self.save(dict(self.inputs, settings=dict(default_medical=m)))
        self.assertTrue(personnel_directory.mapped_departments(self.name, dept)[0]["is_default"])
        self.assertIn(m, native.get_company(self.name)["org"]["medical"])

    def test_pause(self):
        data = dict(self.inputs, settings=dict(enabled=0))
        snapshot = api.preview(data)
        if snapshot["blocked"]:
            self.assertFalse(snapshot["token"])
        with patch.object(api, "blocks", return_value=["未完成评估"]):
            self.assertFalse(api.preview(data)["token"])
        with patch.object(api, "blocks", return_value=[]):
            self.save(data)
        with self.assertRaises(frappe.ValidationError):
            P.require_enabled(self.name)
        self.assertFalse(native.get_company(self.name)["org"]["enabled"])
        self.save(
            dict(
                self.inputs,
                version=native.get_company(self.name)["version"],
                settings=dict(enabled=1),
            )
        )
        P.require_enabled(self.name)

    def test_rehab_admin_and_restricted_user(self):
        def user(role):
            frappe.set_user("Administrator")
            u = frappe.get_doc(
                dict(
                    doctype="User",
                    email=uuid4().hex + "@example.invalid",
                    first_name="QA",
                    send_welcome_email=0,
                    roles=[dict(role=role)],
                )
            ).insert()
            frappe.set_user(u.name)

        user("康复系统管理员")
        self.assertTrue(native.get_company(self.name)["can_edit"])
        self.save(dict(self.inputs, profile=dict(category="康复中心")))
        self.assertFalse(frappe.has_permission(P.PROFILE, "read"))
        user("康复科负责人")
        with self.assertRaises(frappe.PermissionError):
            O.history(self.name)
        with self.assertRaises(frappe.PermissionError):
            O.people(self.name)
        with self.assertRaises(frappe.PermissionError):
            api.preview(
                dict(
                    self.inputs,
                    version=P.snapshot(self.name)["revision"],
                    profile=dict(category="康复中心"),
                )
            )
        frappe.set_user("Guest")
        with self.assertRaises(frappe.AuthenticationError):
            native.get_company(self.name)

    def test_create(self):
        name = "OrgQA-" + uuid4().hex[:8]
        values = dict(
            company_name=name,
            abbr=uuid4().hex[:5].upper(),
            country=self.view["company"]["country"],
            default_currency=self.view["company"]["default_currency"],
            is_group=0,
        )
        new = self.save(dict(values=values, profile=dict(category="康复中心"), reason="配置新机构"))
        self.assertTrue(new["code"].startswith("JG-"))
        self.assertEqual(P.snapshot(new["name"])["profile"]["category"], "康复中心")

    def test_company_scope_and_multiple_institutions(self):
        name = "OrgQA-" + uuid4().hex[:8]
        values = dict(
            company_name=name,
            abbr=uuid4().hex[:5].upper(),
            country=self.view["company"]["country"],
            default_currency=self.view["company"]["default_currency"],
            is_group=0,
        )
        other = self.save(
            dict(values=values, profile=dict(category="康复中心"), reason="核实机构范围")
        )["name"]
        self.assertIn(other, {r["name"] for r in native.get_companies()["organizations"]})
        actor = frappe.get_doc(
            dict(
                doctype="User",
                email=uuid4().hex + "@example.invalid",
                first_name="QA",
                send_welcome_email=0,
                roles=[dict(role="康复系统管理员")],
            )
        ).insert()
        frappe.get_doc(
            dict(
                doctype="User Permission",
                user=actor.name,
                allow="Company",
                for_value=self.name,
                apply_to_all_doctypes=1,
            )
        ).insert()
        frappe.set_user(actor.name)
        visible = {r["name"] for r in native.get_companies()["organizations"]}
        self.assertIn(self.name, visible)
        self.assertNotIn(other, visible)
        for fn in (native.get_company, O.history, O.people):
            with self.assertRaises(frappe.PermissionError):
                fn(other)
        with self.assertRaises(frappe.PermissionError):
            api.preview(dict(self.inputs, company=other, profile=dict(director="超出范围")))

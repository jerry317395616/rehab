"""Native integration checks; isolated muted site, rollback after each case."""

import unittest
from unittest.mock import patch
from uuid import uuid4

import frappe

from rehab import department_mapping as M


class DepartmentMappingTests(unittest.TestCase):
    def setUp(self):
        assert frappe.local.site.startswith("test_")
        assert frappe.conf.mute_emails and frappe.conf.pause_scheduler
        frappe.set_user("Administrator")
        frappe.db.savepoint("department_mapping_test")
        self.commit = patch.object(
            frappe.db, "commit", side_effect=AssertionError("Unexpected commit")
        )
        self.commit.start()
        self.code = "DM-" + uuid4().hex[:10]
        companies = frappe.get_all("Company", pluck="name", order_by="name", limit=2)
        self.assertEqual(len(companies), 2)
        self.company, self.other = companies
        self.dept = self.department("D", self.company)
        self.other_dept = self.department("O", self.other)
        self.medical = self.med("PT")
        self.second = self.med("OT")

    def tearDown(self):
        self.commit.stop()
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point="department_mapping_test")
        frappe.clear_cache()

    def department(self, suffix, company, group=0):
        from frappe.utils.nestedset import get_root_of

        return frappe.get_doc(
            dict(
                doctype="Department",
                department_name=self.code + suffix,
                company=company,
                parent_department=get_root_of("Department"),
                is_group=group,
            )
        ).insert()

    def med(self, suffix):
        return (
            frappe.get_doc(dict(doctype="Medical Department", department=self.code + suffix))
            .insert()
            .name
        )

    def mapping(self, dept=None, medical=None, **values):
        return frappe.get_doc(
            dict(
                doctype=M.TYPE,
                department=(dept or self.dept).name,
                medical_department=medical or self.medical,
                **values,
            )
        ).insert()

    def test_native_and_api_creation_derive_company(self):
        doc = self.mapping()
        self.assertEqual(doc.company, self.company)
        result = M.save_mapping(
            dict(department=self.dept.name, medical_department=self.second, disabled=0)
        )
        self.assertEqual(frappe.get_doc(M.TYPE, result["name"]).company, self.company)
        rows = M.get_mappings(self.dept.name)
        self.assertEqual(rows["total"], 2)
        self.assertTrue(rows["can_create"])

    def test_company_mismatch_and_strict_payload(self):
        self.assertEqual(self.mapping(company=self.other).company, self.company)
        with self.assertRaises(frappe.PermissionError):
            M.save_mapping(
                dict(
                    department=self.dept.name,
                    medical_department=self.medical,
                    company=self.other,
                    disabled=0,
                )
            )
        with self.assertRaisesRegex(frappe.ValidationError, "启停状态"):
            M.save_mapping(dict(department=self.dept.name, medical_department=self.medical))

    def test_one_department_many_medical_many_companies(self):
        self.mapping()
        self.mapping(medical=self.second)
        self.mapping(self.other_dept)
        self.assertEqual(M.get_mappings(self.dept.name)["total"], 2)
        self.assertEqual(M.get_mappings(self.other_dept.name)["total"], 1)

    def test_group_organization_can_map_but_public_root_cannot(self):
        group = self.department("GROUP", self.company, group=1)
        self.mapping(group)
        self.assertIn(self.medical, [r["value"] for r in M.medical_options(self.company)])
        from frappe.utils.nestedset import get_root_of

        with self.assertRaisesRegex(frappe.ValidationError, "公共根节点"):
            M.save_mapping(
                dict(
                    department=get_root_of("Department"),
                    medical_department=self.medical,
                    disabled=0,
                )
            )

    def test_duplicate_even_if_disabled_and_database_unique_index(self):
        doc = self.mapping()
        doc.disabled = 1
        doc.save()
        with self.assertRaisesRegex(frappe.ValidationError, "已存在"):
            self.mapping()
        duplicate = frappe.get_doc(
            dict(
                doctype=M.TYPE,
                department=self.dept.name,
                medical_department=self.medical,
                company=self.company,
            )
        )
        with (
            patch.object(M.RehabDepartmentMapping, "validate"),
            self.assertRaises(frappe.UniqueValidationError),
        ):
            duplicate.insert()

    def test_immutable_links_and_no_delete(self):
        doc = self.mapping()
        doc.medical_department = self.second
        with self.assertRaisesRegex(frappe.ValidationError, "不能改绑"):
            doc.save()
        with self.assertRaises(frappe.ValidationError):
            frappe.delete_doc(M.TYPE, doc.name, ignore_permissions=True)

    def test_company_scope_and_unconfigured_legacy(self):
        self.assertIn(self.second, {r["value"] for r in M.medical_options(self.company)})
        self.mapping()
        allowed = {r["value"] for r in M.medical_options(self.company)}
        self.assertIn(self.medical, allowed)
        self.assertNotIn(self.second, allowed)
        self.assertIn(self.second, {r["value"] for r in M.medical_options(self.other)})
        M.assert_scope(self.company, self.medical)
        with self.assertRaisesRegex(frappe.ValidationError, "未配置"):
            frappe.get_doc(
                dict(
                    doctype="Therapy Type",
                    therapy_type=self.code + "TX",
                    default_duration=30,
                    is_billable=0,
                    rehab_project_kind="Treatment",
                    rehab_requires_therapist=0,
                    rehab_requires_equipment=0,
                    rehab_departments=[dict(company=self.company, department=self.second)],
                )
            ).insert()
        M.assert_scope(self.other, self.second)

    def test_narrow_default_grant_and_later_revocation(self):
        from rehab import department_mapping_install as install
        from rehab import system_admin_bootstrap as B

        role = B.baseline()["role"]["role_name"]
        before = frappe.get_all(
            "Custom DocPerm", filters={"parent": ["!=", M.TYPE]}, fields="*", order_by="name"
        )
        frappe.db.delete("Patch Log", {"patch": install.MARKER})
        frappe.db.delete("Custom DocPerm", {"parent": M.TYPE, "role": role})
        install.install_permissions()
        self.assertTrue(
            frappe.db.exists(
                "Custom DocPerm",
                {"parent": M.TYPE, "role": role, "read": 1, "create": 1, "write": 1},
            )
        )
        self.assertEqual(
            before,
            frappe.get_all(
                "Custom DocPerm", filters={"parent": ["!=", M.TYPE]}, fields="*", order_by="name"
            ),
        )
        frappe.db.delete("Custom DocPerm", {"parent": M.TYPE, "role": role})
        install.install_permissions()
        self.assertFalse(frappe.db.exists("Custom DocPerm", {"parent": M.TYPE, "role": role}))

    def test_stopping_last_mapping_never_reopens_scope(self):
        doc = self.mapping()
        M.save_mapping(
            dict(name=doc.name, modified=str(doc.modified), department=self.dept.name, disabled=1)
        )
        self.assertTrue(M.configured(self.company))
        self.assertEqual(M.medical_options(self.company), [])
        current = M.medical_options(self.company, current=self.medical)
        self.assertTrue(current[0]["disabled"])
        with self.assertRaisesRegex(frappe.ValidationError, "未配置"):
            M.assert_scope(self.company, self.medical)
        # Mapping administration must still be able to select previously unmapped masters.
        self.assertIn(
            self.second, {r["value"] for r in M.search_medical_departments(self.dept.name)}
        )

    def test_disabled_parent_and_reactivation(self):
        doc = self.mapping()
        self.dept.disabled = 1
        with self.assertRaisesRegex(frappe.ValidationError, "启用的医疗科室关联"):
            self.dept.save()
        # Existing sites may have a disabled parent from before the guard.
        frappe.db.set_value("Department",self.dept.name,"disabled",1)
        self.dept.reload()
        self.assertNotIn(self.medical, {r["value"] for r in M.medical_options(self.company)})
        with self.assertRaisesRegex(frappe.ValidationError, "启用的组织部门"):
            self.mapping(medical=self.second)
        doc.disabled = 1
        doc.save()
        doc.disabled = 0
        with self.assertRaisesRegex(frappe.ValidationError, "启用的组织部门"):
            doc.save()
        self.dept.disabled = 0
        self.dept.save()
        doc.reload()
        doc.disabled = 0
        doc.save()

    def test_stale_update_and_department_binding(self):
        doc = self.mapping()
        with self.assertRaises(frappe.TimestampMismatchError):
            M.save_mapping(
                dict(name=doc.name, modified="2000-01-01", department=self.dept.name, disabled=1)
            )
        with self.assertRaisesRegex(frappe.ValidationError, "改绑"):
            M.save_mapping(
                dict(
                    name=doc.name,
                    modified=str(doc.modified),
                    department=self.other_dept.name,
                    disabled=1,
                )
            )

    def test_existing_clinical_links_preserved_new_native_doc_rejected(self):
        self.mapping()
        for dt, field in (
            ("Rehab Therapy Team", "department"),
            ("Rehab Staff Roster Plan", "department"),
            ("Rehab Order", "clinical_department"),
        ):
            old = frappe._dict(company=self.company, **{field: self.second})
            doc = frappe.get_doc(dict(doctype=dt, company=self.company, **{field: self.second}))
            with patch.object(doc, "get_doc_before_save", return_value=old):
                M.guard_selection(doc)
            with (
                patch.object(doc, "get_doc_before_save", return_value=None),
                self.assertRaisesRegex(frappe.ValidationError, "未配置"),
            ):
                M.guard_selection(doc)
            self.assertIn(
                "rehab.department_mapping.guard_selection",
                frappe.get_hooks("doc_events")[dt]["validate"],
            )

    def test_therapy_api_choices_and_forged_selection(self):
        from rehab.therapy_catalog import search_options

        self.mapping()
        self.assertEqual(
            {r["value"] for r in search_options("department", company=self.company)}, {self.medical}
        )
        with self.assertRaisesRegex(frappe.ValidationError, "未配置"):
            M.assert_scope(self.company, self.second)

    def reader(
        self, department_write=False, medical_read=True, medical_select=False, company_scope=None
    ):
        role = self.code + " READ"
        frappe.get_doc(dict(doctype="Role", role_name=role, desk_access=1)).insert()
        from frappe.permissions import add_permission

        for dt in (M.TYPE, "Company", "Department"):
            add_permission(dt, role, 0, "read")
        frappe.db.set_value("Custom DocPerm", {"parent": M.TYPE, "role": role, "permlevel": 0},
                            {"create": 1, "write": 1})
        if department_write:
            frappe.db.set_value("Custom DocPerm", {"parent": "Department", "role": role, "permlevel": 0}, "write", 1)
        if medical_read:
            add_permission("Medical Department", role, 0, "read")
        if medical_select:
            add_permission("Medical Department", role, 0, "select")
        user = frappe.get_doc(
            dict(
                doctype="User",
                email=self.code.lower() + "@example.invalid",
                first_name="测试",
                user_type="System User",
                send_welcome_email=0,
                roles=[dict(role=role)],
            )
        ).insert()
        if company_scope:
            frappe.get_doc(
                dict(
                    doctype="User Permission",
                    user=user.name,
                    allow="Company",
                    for_value=company_scope,
                    apply_to_all_doctypes=1,
                )
            ).insert()
        frappe.clear_cache()
        frappe.set_user(user.name)
        return user

    def test_mapping_right_alone_does_not_allow_department_write(self):
        self.mapping()
        self.reader()
        self.assertFalse(M.get_mappings(self.dept.name)["can_create"])
        with self.assertRaises(frappe.PermissionError):
            M.save_mapping(
                dict(department=self.dept.name, medical_department=self.second, disabled=0)
            )
        with self.assertRaises(frappe.PermissionError):
            self.mapping(medical=self.second)

    def test_authorized_non_administrator_can_create_and_toggle_mapping(self):
        dept = self.dept.name
        self.reader(department_write=True, company_scope=self.company)
        self.assertTrue(M.get_mappings(department=dept)["can_create"])
        created = M.save_mapping(dict(department=dept, medical_department=self.medical, disabled=0))
        name = created["name"]
        for scope in ({"department": dept}, {"medical_department": self.medical}):
            rows = M.get_mappings(**scope)["data"]
            self.assertTrue(any(row.name == name and row.can_edit for row in rows))
        disabled = M.save_mapping(dict(name=name, department=dept, modified=created["modified"], disabled=1))
        self.assertEqual(frappe.db.get_value(M.TYPE, name, "disabled"), 1)
        M.save_mapping(dict(name=name, department=dept, modified=disabled["modified"], disabled=0))
        self.assertEqual(frappe.db.get_value(M.TYPE, name, "disabled"), 0)
        self.assertFalse(frappe.has_permission(M.TYPE, "delete", doc=name))

    def test_company_user_permissions_apply_to_api_and_native_list(self):
        first = self.mapping()
        self.mapping(self.other_dept)
        self.reader(department_write=True, company_scope=self.company)
        self.assertEqual(M.get_mappings(self.dept.name)["total"], 1)
        self.assertEqual(M.get_mappings(medical_department=self.medical)["total"], 1)
        choices = M.search_organizations(self.medical)
        self.assertIn(self.dept.name, {r["value"] for r in choices})
        self.assertNotIn(self.other_dept.name, {r["value"] for r in choices})
        with self.assertRaises(frappe.PermissionError):
            M.get_mappings(self.other_dept.name)
        self.assertEqual({r.name for r in frappe.get_list(M.TYPE, fields=["name"])}, {first.name})

    def test_native_list_hides_unreadable_medical_sources(self):
        self.mapping()
        self.reader(medical_read=False)
        self.assertEqual(frappe.get_list(M.TYPE, fields=["name"]), [])
        with self.assertRaises(frappe.PermissionError):
            M.get_mappings(self.dept.name)

    def test_select_only_medical_choices_stay_scoped(self):
        self.mapping()
        self.reader(medical_read=False, medical_select=True)
        self.assertEqual({r["value"] for r in M.medical_options(self.company)}, {self.medical})

    def test_guest_denied(self):
        frappe.set_user("Guest")
        with self.assertRaises(frappe.AuthenticationError):
            M.get_mappings(self.dept.name)

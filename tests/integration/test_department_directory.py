"""Run on an isolated site with ERPNext, HRMS and Rehab installed."""

import unittest
from unittest.mock import patch
from uuid import uuid4
import frappe
from rehab import department_directory as api, department_profiles as profiles
from rehab.console import console_departments as native


class WorkstationTests(unittest.TestCase):
    def setUp(self):
        if not (
            frappe.local.site.startswith("test_")
            and frappe.conf.mute_emails
            and frappe.conf.pause_scheduler
        ):
            self.fail("Requires a test site with mail and scheduling disabled")
        self.original = frappe.session.user
        frappe.set_user("Administrator")
        frappe.db.savepoint("department_test")
        self.addCleanup(self.restore)
        self.company = frappe.db.get_value("Company", {}, "name")

    def restore(self):
        frappe.db.rollback(save_point="department_test")
        frappe.set_user(self.original)

    def new(self, **kw):
        return api.create(
            dict(
                values=dict(
                    company=self.company,
                    department_name="QA" + uuid4().hex[:10],
                    parent_department=None,
                    is_group=0,
                    disabled=0,
                ),
                **kw,
            )
        )

    def test_sessions_require_unambiguous_visible_sources_for_missing_departments(self):
        department = "QA-" + uuid4().hex
        other = "QB-" + uuid4().hex
        today = frappe.utils.getdate()
        person, another = (uuid4().hex for _ in range(2))
        for patient in (person, another):
            frappe.get_doc(dict(doctype="Patient", name=patient, first_name="QA")).db_insert()

        def sample(*, unit=None, days=0, submitted=1, reverse=True, status="Completed",
                   order_unit=department, patient=person, project="PT", task_unit=department):
            session, task, order = (uuid4().hex for _ in range(3))
            common = dict(company=self.company, therapy_type="PT", patient=person)
            frappe.get_doc(dict(
                common, doctype="Rehab Order", name=order, clinical_department=order_unit,
            )).db_insert()
            frappe.get_doc(dict(
                common, doctype="Rehab Treatment Task", name=task, department=task_unit,
                status=status, therapy_session=session if reverse else None,
                rehab_order=order, request_key=uuid4().hex, patient=patient, therapy_type=project,
            )).db_insert()
            frappe.get_doc(dict(
                common, doctype="Therapy Session", name=session, department=unit,
                docstatus=submitted, start_date=frappe.utils.add_days(today, -days),
                rehab_order=order, rehab_treatment_task=task,
            )).db_insert()

        sample(unit=department)  # Direct attribution, never counted twice.
        sample(days=29)
        sample(unit="")
        sample(unit=other)
        sample(days=30)
        sample(days=-1)
        sample(submitted=0)
        sample(submitted=2)
        sample(reverse=False)
        sample(status="Accepted")
        sample(order_unit=other)
        sample(patient=another)
        sample(project="OT")
        sample(task_unit=other)
        self.assertEqual(api._session_count(self.company, [department]), 3)
        self.assertEqual(api._session_count(self.company, [other]), 1)
        self.assertEqual(api._session_count(self.company, [department, other]), 4)
        self.assertEqual(api._session_count(uuid4().hex, [department]), 0)
        for hidden in ("Rehab Treatment Task", "Rehab Order", "Therapy Session"):
            with self.subTest(hidden=hidden), patch.object(
                api, "readable", side_effect=lambda dt, fields: dt != hidden
            ):
                self.assertEqual(api._session_count(self.company, [department]), 1)

    def test_one_step_clinical_creation(self):
        from rehab import department_clinical as clinical, department_mapping, personnel_directory

        org = self.new(profile=dict(category="康复治疗"), new_medical=True, first_confirmed=True)[
            "name"
        ]
        label = frappe.db.get_value("Department", org, "department_name")
        profile = api.detail(org)["profile"]
        self.assertTrue(profile["code"])
        self.assertEqual(profile["default_medical"], label)
        self.assertEqual(profile["medical"], [label])
        self.assertTrue(personnel_directory.mapped_departments(self.company, org)[0]["is_default"])
        for section in ["teams", "resources", "roster", "projects"]:
            data = clinical.workspace(org, section)
            self.assertIn("rows", data)
            if section != "projects":
                self.assertEqual(data["rows"], [])
        mapping = department_mapping.get_mappings(department=org)["data"][0]
        self.assertFalse(clinical.mapping_impact(mapping.name)["blocked"])
        other = self.new(medical=[label], first_confirmed=True)["name"]
        self.assertTrue(clinical.mapping_impact(mapping.name)["shared"])
        self.assertEqual(profiles.default_for(other), label)

    def test_clinical_create_is_atomic(self):
        name = "QA" + uuid4().hex[:10]
        payload = dict(
            values=dict(company=self.company, department_name=name, is_group=0, disabled=0),
            first_confirmed=True,
            new_medical=True,
        )
        with self.assertRaises(frappe.ValidationError):
            api.create(dict(payload, profile={"category": "错误类型"}))
        self.assertFalse(frappe.db.exists("Medical Department", name))
        self.assertFalse(frappe.db.exists("Department", {"department_name": name}))
        from rehab import medical_departments

        medical_departments.save_entry(dict(values=dict(department=name)))
        with self.assertRaisesRegex(frappe.ValidationError, "同名"):
            api.create(payload)
        self.assertFalse(frappe.db.exists("Department", {"department_name": name}))
        with self.assertRaises(frappe.ValidationError):
            api.create(dict(payload, medical=[name]))

    def test_last_mapping_and_global_state_recheck_at_save(self):
        from rehab import (
            department_mapping as links,
            department_clinical as clinical,
            medical_departments as master,
        )

        org = self.new(new_medical=True, first_confirmed=True)["name"]
        unit = profiles.default_for(org)
        row = links.get_mappings(department=org)["data"][0]
        self.assertFalse(clinical.mapping_impact(row.name)["blocked"])
        state = master.preview_action(unit, "state")
        self.assertFalse(state["blocked"])
        room = frappe.get_doc(
            dict(
                doctype="Rehab Resource",
                resource_name="QA" + uuid4().hex[:8],
                enabled=1,
                resource_type="Room",
                company=self.company,
                department=unit,
            )
        ).insert()
        impact = clinical.mapping_impact(row.name)
        self.assertIn("启用的治疗资源", impact["blocked"])
        self.assertEqual(impact["impact"]["resources"], 1)
        self.assertEqual(
            [r.name for r in clinical.workspace(org, "resources")["rows"]], [room.name]
        )
        change = dict(department=org, name=row.name, modified=str(row.modified), disabled=1)
        with self.assertRaisesRegex(frappe.ValidationError, "治疗资源"):
            links.save_mapping(change)
        with self.assertRaisesRegex(frappe.ValidationError, "治疗资源"):
            master.run_action(
                dict(
                    name=unit,
                    action="state",
                    disabled=1,
                    confirmed=True,
                    modified=state["modified"],
                )
            )
        self.assertTrue(master.enabled(unit))
        self.assertEqual(profiles.default_for(org), unit)
        other = self.new(medical=[unit], first_confirmed=True)["name"]
        self.assertTrue(clinical.mapping_impact(row.name)["shared"])
        links.save_mapping(change)
        self.assertFalse(profiles.default_for(org))
        self.assertEqual(profiles.default_for(other), unit)
        self.assertFalse(clinical.workspace(org, "resources")["rows"])
        self.assertIn("启用的治疗资源", master.preview_action(unit, "state")["blocked"])

    def test_directory(self):
        created = self.new(profile=dict(category="行政", short_name="管理"))
        name = created["name"]
        result = api.detail(name)
        code = result["profile"]["code"]
        self.assertTrue(code.startswith("BM-"))
        self.assertEqual(api.page_flags(dict(names=[name]))[0].name, name)
        self.assertEqual(api.members(name)["data"], [])
        self.assertGreater(api.history(name)["total"], 0)
        data = dict(
            department=name,
            modified=created["modified"],
            values=dict(disabled=1),
            profile=dict(category="后勤"),
        )
        preview = api.preview(data)
        self.assertEqual(preview["impact"]["staff"], 0)
        self.assertFalse(preview["blocked"])
        api.save(dict(**data, token=preview["token"]))
        self.assertEqual(api.detail(name)["profile"]["category"], "后勤")
        with self.assertRaises(frappe.TimestampMismatchError):
            api.save(dict(**data, token=preview["token"]))
        current = native.get_department(name)["department"]
        renamed = native.rename_department(
            dict(
                department=name,
                new_name="QA" + uuid4().hex[:10],
                modified=str(current["modified"]),
                confirm_name=name,
            )
        )
        self.assertEqual(api.detail(renamed["name"])["profile"]["code"], code)

    def test_import(self):
        row = dict(department_name="Import" + uuid4().hex[:8], category="行政")
        data = dict(company=self.company, rows=[row])
        self.assertEqual(api.bulk(data)["count"], 1)
        self.assertFalse(
            frappe.db.exists("Department", {"department_name": row["department_name"]})
        )
        with self.assertRaises(frappe.ValidationError):
            api.bulk(dict(company=self.company, rows=[row, row], confirm=True))
        self.assertEqual(api.bulk(dict(**data, confirm=True))["count"], 1)
        self.assertTrue(
            any(
                n.get("department_name") == row["department_name"] for n in api.directory()["nodes"]
            )
        )

    def test_admin_transfer_and_guards(self):
        from rehab.console import console_employees as hr

        name = self.new()["name"]
        target = self.new()["name"]
        gender = frappe.db.get_value("Gender", {}, "name")
        person = hr.save(
            dict(
                values=dict(
                    company=self.company,
                    first_name="QA" + uuid4().hex[:6],
                    gender=gender,
                    department=name,
                    date_of_birth="1990-01-01",
                    date_of_joining="2025-03-02",
                )
            )
        )
        account = frappe.get_doc(
            dict(
                doctype="User",
                email=uuid4().hex + "@example.invalid",
                first_name="QA",
                user_type="System User",
                send_welcome_email=0,
                roles=[{"role": "康复系统管理员"}],
            )
        ).insert()
        frappe.set_user(account.name)
        staff = api.members(name)
        self.assertTrue(staff["can_transfer"])
        employee = staff["data"][0]
        self.assertEqual(employee.name, person["name"])
        self.assertTrue(api.staff_options(self.company))
        self.assertEqual(api.detail(name)["profile"]["direct"], 1)
        before = api.detail(name)["department"]
        data = dict(department=name, modified=str(before["modified"]), values=dict(disabled=1))
        preview = api.preview(data)
        self.assertIn("在职人员", preview["blocked"])
        with self.assertRaises(frappe.ValidationError):
            api.save(dict(**data, token=preview["token"]))
        task = dict(
            source=name,
            destination=target,
            employee=employee.name,
            modified=str(employee.modified),
            reason="QA",
        )
        api.transfer(task)
        self.assertEqual(api.members(target)["data"][0].name, employee.name)
        with self.assertRaises(frappe.TimestampMismatchError):
            api.save(dict(**data, token=preview["token"]))
        with self.assertRaises(frappe.TimestampMismatchError):
            api.transfer(task)

    def test_medical(self):
        from rehab import department_mapping, personnel_directory

        choices = api.medical_choices(self.company)["options"]
        self.assertTrue(choices)
        medical = choices[0]["value"]
        name = self.new(
            profile=dict(category="临床", default_medical=medical),
            medical=[medical],
            first_confirmed=True,
        )["name"]
        context = api.detail(name)
        self.assertEqual(context["profile"]["medical"], [medical])
        self.assertEqual(context["profile"]["default_medical"], medical)
        matches = personnel_directory.mapped_departments(self.company, name)
        self.assertTrue(matches[0]["is_default"])
        mapping = department_mapping.get_mappings(department=name)["data"][0]
        department_mapping.save_mapping(
            dict(department=name, name=mapping.name, modified=str(mapping.modified), disabled=1)
        )
        self.assertFalse(profiles.default_for(name))
        self.assertTrue(department_mapping.configured(self.company))
        self.assertIn("未关联医疗科室", api.detail(name)["profile"]["issues"])
        with self.assertRaises(frappe.ValidationError):
            self.new(profile=dict(category="临床", default_medical=medical))

    def test_no_grants(self):
        name = self.new()["name"]
        user = frappe.get_doc(
            dict(
                doctype="User",
                email=uuid4().hex + "@example.invalid",
                first_name="QA",
                user_type="System User",
                send_welcome_email=0,
                roles=[{"role": "康复科负责人"}],
            )
        ).insert()
        frappe.set_user(user.name)
        for method in (api.detail, api.history, api.members):
            with self.assertRaises(frappe.PermissionError):
                method(name)

    def test_company_boundary(self):
        from frappe.utils.nestedset import get_root_of

        local = self.new()["name"]
        other = frappe.db.get_value("Company", {"name": ["!=", self.company]}, "name")
        if not other:
            # A synthetic company identity suffices for verifying linked access. Never run ERP setup here.
            other = "QA-" + uuid4().hex[:7]
            frappe.get_doc(
                dict(
                    doctype="Company",
                    name=other,
                    company_name=other,
                    abbr=other[-5:],
                    default_currency="CNY",
                    country="China",
                )
            ).db_insert()
        outside = (
            frappe.get_doc(
                dict(
                    doctype="Department",
                    company=other,
                    department_name="QA" + uuid4().hex[:6],
                    parent_department=get_root_of("Department"),
                )
            )
            .insert()
            .name
        )
        with self.assertRaises(frappe.ValidationError):
            api.transfer(
                dict(source=local, destination=outside, employee="unavailable", reason="QA")
            )
        with self.assertRaises(frappe.ValidationError):
            self.new(profile=dict(scope="指定部门", managed=[outside]))
        actor = frappe.get_doc(
            dict(
                doctype="User",
                email=uuid4().hex + "@example.invalid",
                first_name="QA",
                user_type="System User",
                send_welcome_email=0,
                roles=[{"role": "康复系统管理员"}],
            )
        ).insert()
        frappe.get_doc(
            dict(
                doctype="User Permission",
                user=actor.name,
                allow="Company",
                for_value=self.company,
                apply_to_all_doctypes=1,
            )
        ).insert()
        frappe.set_user(actor.name)
        visible = {n.name for n in api.directory()["nodes"]}
        self.assertIn(local, visible)
        self.assertNotIn(outside, visible)
        for fn in [api.members, api.history, api.detail]:
            with self.assertRaises(frappe.PermissionError):
                fn(outside)

    def test_scope_and_hierarchy(self):
        first = self.new()
        group = first["name"]
        data = dict(department=group, modified=first["modified"], values=dict(is_group=1))
        api.save(dict(**data, token=api.preview(data)["token"]))
        sub = api.create(
            dict(
                values=dict(
                    company=self.company,
                    parent_department=group,
                    department_name="QAS" + uuid4().hex[:5],
                )
            )
        )
        current = api.detail(group)
        data = dict(
            department=group,
            modified=str(current["department"]["modified"]),
            values=dict(disabled=1),
        )
        self.assertIn("启用的下级部门", api.preview(data)["blocked"])
        data["values"] = {"disabled": 0}
        data["profile"] = dict(scope="指定部门", managed=[sub["name"]])
        api.save(data)
        self.assertEqual(api.detail(group)["profile"]["managed"], [sub["name"]])
        with self.assertRaises(frappe.ValidationError):
            self.new(profile=dict(category="错误分类"))

    def test_delegated_manager_and_default(self):
        from rehab.console import console_employees as hr
        from rehab.personnel_directory import mapped_departments

        member = hr.save(
            dict(
                values=dict(
                    company=self.company,
                    first_name="QA" + uuid4().hex[:6],
                    gender=frappe.db.get_value("Gender", {}, "name"),
                    date_of_birth="1990-01-01",
                    date_of_joining="2025-03-02",
                )
            )
        )
        actor = frappe.get_doc(
            dict(
                doctype="User",
                email=uuid4().hex + "@example.invalid",
                first_name="QA",
                user_type="System User",
                send_welcome_email=0,
                roles=[{"role": "康复系统管理员"}],
            )
        ).insert()
        self.assertTrue(api.directory()["staff"])
        frappe.set_user(actor.name)
        self.assertTrue(api.directory()["can_manage_scope"])
        medical = [m["value"] for m in api.medical_choices(self.company)["options"][:2]]
        self.assertTrue(medical)
        created = self.new(
            profile=dict(
                manager=member["name"], category="临床", default_medical=medical[-1], scope="本人"
            ),
            medical=medical,
            first_confirmed=True,
        )
        profile = api.detail(created["name"])["profile"]
        self.assertEqual(profile["manager"], member["name"])
        self.assertEqual(profile["scope"], "本人")
        self.assertEqual(
            [
                x["value"]
                for x in mapped_departments(self.company, created["name"])
                if x.get("is_default")
            ],
            [medical[-1]],
        )
        name = created["name"]
        data = dict(department=name, modified=created["modified"], values=dict(disabled=1))
        self.assertIn("启用的医疗科室关联", api.preview(data)["blocked"])

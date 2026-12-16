"""Run the directory composition against an in-memory database with scoped source IDs."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import re
import sqlite3
import sys
import unittest
from unittest.mock import Mock, patch


class PersonnelDirectoryTest(unittest.TestCase):
    def setUp(self):
        frappe = Mock()
        frappe.whitelist = lambda **kw: lambda f: f
        clinical = Mock(TYPE="Healthcare Practitioner", COMPANY="rehab_staff_company", KIND="rehab_staff_kind")
        rehab = Mock(medical_staff=clinical)
        hr = Mock(TYPE="Employee")
        modules = {
            "frappe": frappe, "frappe.query_builder.terms": Mock(), "rehab.console": Mock(console_employees=hr),
            "rehab.console.console_user_roles": Mock(),
            "rehab.console.console_user_creation": Mock(), "rehab.console.console_users": Mock(),
            "rehab.console.navigation": Mock(), "rehab": rehab,
        }
        spec = spec_from_file_location("staff", Path(__file__).resolve().parents[1]/"rehab/personnel_directory.py")
        self.api = module_from_spec(spec)
        with patch.dict(sys.modules, modules):
            spec.loader.exec_module(self.api)
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.create_function("CONCAT", 2, lambda a,b: None if b is None else a+b)
        for table, fields in self.columns().items():
            self.db.execute(f"CREATE TABLE `tab{table}` (name TEXT PRIMARY KEY, {', '.join(fields)})")
        self.api.access.integer.side_effect = lambda v,*args: int(v)
        self.api.access.text.side_effect = lambda v,*args,**kw: v
        self.api.access.like.side_effect = lambda v: "%"+v+"%"
        self.api.access.no_store.side_effect = lambda v: v
        self.api.access.fail.side_effect = PermissionError
        self.api.NamedParameterWrapper.return_value.get_parameters.side_effect = dict
        self.api._rights = Mock(return_value={f"can_read_{kind}": True for kind in ("user","employee","practitioner")})

        def query(sql, params, as_dict=False):
            cursor = self.db.execute(re.sub(r"%\((\w+)\)s", r":\1", sql), params)
            return [dict(r) if as_dict else tuple(r) for r in cursor]
        frappe.db.sql.side_effect = query

    def columns(self):
        return {"User": self.api.USER_FIELDS, "Employee": self.api.EMPLOYEE_FIELDS,
                "Healthcare Practitioner": self.api.PRACTITIONER_FIELDS}

    def insert(self, doctype, name, **values):
        keys = ["name", *values.keys()]
        self.db.execute(f"INSERT INTO `tab{doctype}` ({','.join(keys)}) VALUES ({','.join('?' for _ in keys)})",
                        [name, *values.values()])

    def read(self, masked=(), hidden=(), **kwargs):
        def sources(rights, collector):
            result = []
            for table, fields in self.columns().items():
                ids = Mock()
                ids.get_sql.return_value = f"SELECT name FROM `tab{table}` WHERE name <> 'out-of-scope'"
                result.append(self.api._source(table, fields, [f for f in fields if f not in masked],
                                               None if table in hidden else ids, collector))
            return result

        self.api._queries = sources
        return self.api.list_people(**kwargs)

    def test_complete_person_is_one_searchable_row_and_name_does_not_merge(self):
        self.insert("User","staff@example.net",full_name="Login name",username="staff-alias",user_type="System User",enabled=1)
        self.insert("Employee","E1",employee_name="Shared name",company="C",employee_number="023")
        self.insert("Healthcare Practitioner","P1",practitioner_name="Physician name", employee="E1",
                    user_id="staff@example.net",rehab_staff_kind="Doctor")
        self.insert("Employee","E2",employee_name="Shared name")
        self.assertEqual(self.read()["total"], 2)
        row = self.read(keyword="023", view="practitioner")["data"][0]
        self.assertEqual((row["employee"],row["practitioner"],row["user"]),("E1","P1","staff@example.net"))
        self.assertEqual(row["username"], "staff-alias")
        for keyword in ("Physician name", "Login name", "staff@example.net", "staff-alias"):
            self.assertEqual(self.read(keyword=keyword)["total"], 1)
        self.assertEqual(self.read(view="user")["total"], 1)
        self.assertEqual(self.read(masked=["username"], keyword="staff-alias")["total"], 0)
        self.assertIsNone(self.read(masked=["username"], view="user")["data"][0]["username"])

    def test_no_cross_scope_identity_or_masked_field_search(self):
        self.insert("User","out-of-scope",full_name="Private")
        self.insert("Employee","E",user_id="out-of-scope", employee_number="private-number")
        self.insert("Healthcare Practitioner","P", user_id="out-of-scope")
        self.assertEqual(self.read()["total"],2)
        self.assertTrue(all(not r["user"] for r in self.read()["data"]))
        self.assertEqual(self.read(masked=["employee_number"], keyword="private-number")["total"],0)
        self.assertEqual(self.read(keyword="out-of-scope")["total"],0)
        self.assertEqual(self.read(hidden=["Employee"])["total"],1)

    def test_legacy_shared_account_is_merged_only_for_unique_matching_employee(self):
        self.insert("User","u")
        self.insert("Employee","E1",user_id="u", company="C")
        self.insert("Healthcare Practitioner","P",user_id="u", rehab_staff_company="C")
        self.assertEqual(self.read()["total"],1)
        self.insert("Employee","E2",user_id="u",company="C")
        self.assertEqual(self.read()["total"],3)
        self.assertIsNone(self.read(view="practitioner")["data"][0]["employee"])

    def test_conflicting_old_binding_keeps_separate_rows(self):
        self.insert("User","u1")
        self.insert("User","u2")
        self.insert("Employee","E1",user_id="u1")
        self.insert("Healthcare Practitioner","P",employee="E1",user_id="u2")
        rows = self.read()["data"]
        self.assertEqual(len(rows),2)
        self.assertEqual({(r["employee"],r["practitioner"],r["user"]) for r in rows},
                         {("E1",None,"u1"),(None,"P","u2")})

    def test_page_total_and_stable_order_after_linking(self):
        for n in range(6):
            self.insert("Employee",f"E{n}",employee_name="Same")
        self.insert("Healthcare Practitioner","P1",employee="E1")
        a = self.read(current=1,page_size=3)
        b = self.read(current=2,page_size=3)
        self.assertEqual((a["total"],b["total"]),(6,6))
        self.assertEqual(len({r["key"] for r in a["data"]+b["data"]}),6)
        self.assertEqual(self.read(current=3,page_size=3)["data"],[])

    def test_explicitly_denied_view_cannot_be_queried(self):
        self.api._rights.return_value["can_read_user"] = False
        with self.assertRaises(PermissionError):
            self.read(view="user")

    def test_only_current_staff_origin_website_account_can_be_included(self):
        self.db.executescript("""
            ALTER TABLE tabUser ADD creation INT DEFAULT 10;
            CREATE TABLE `tabRehab Personnel Onboarding Receipt` (account TEXT, creation INT);
            CREATE TABLE `tabHas Role` (parenttype TEXT, parent TEXT, role TEXT);
            CREATE TABLE `tabRehab Patient Access` (portal_user TEXT);
            CREATE TABLE `tabRehab Individual Authorization` (account TEXT, function_key TEXT);
        """)
        for name in ["pending", "no-receipt", "recreated", "patient", "enrolled", "native-patient", "hidden"]:
            self.insert("User", name, user_type="Website User")
        self.insert("User", "enabled-staff", user_type="System User")
        self.db.executemany("INSERT INTO `tabRehab Personnel Onboarding Receipt` VALUES (?,?)",
                            [(n, 11) for n in ("pending", "patient", "enrolled", "native-patient", "hidden")] +
                            [("recreated", 9)])
        self.db.execute("INSERT INTO `tabHas Role` VALUES ('User','patient','Rehab Patient Portal')")
        self.db.execute("INSERT INTO `tabHas Role` VALUES ('User','native-patient','Patient')")
        self.db.execute("INSERT INTO `tabRehab Patient Access` VALUES ('enrolled')")

        self.insert("User", "enrolled-terminal", user_type="Website User")
        self.db.execute("INSERT INTO `tabRehab Personnel Onboarding Receipt` VALUES ('enrolled-terminal',11)")
        self.db.execute("INSERT INTO `tabRehab Individual Authorization` VALUES ('enrolled-terminal','Rehab Checkin Terminal')")

        def select(receipts):
            fragment = self.api._staff_accounts(receipts=receipts, patient_access=True)
            return {r[0] for r in self.db.execute("SELECT name FROM tabUser WHERE name <> 'hidden'" + fragment)}

        self.assertEqual(select(True), {"pending","enabled-staff"})
        self.assertEqual(select(False), {"enabled-staff"})

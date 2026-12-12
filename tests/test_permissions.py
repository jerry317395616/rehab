"""Pure checks of Rehab's narrowing policy; Frappe still applies base roles.

This intentionally does not pretend to test Frappe's role/User Permission or
DocShare machinery. Those boundaries require real-site integration tests.
"""

import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class Record(dict):
    __getattr__ = dict.get


class PermissionDenied(Exception):
    pass


class PermissionPolicyTests(unittest.TestCase):
    def setUp(self):
        fake = types.ModuleType("frappe")
        fake.session = types.SimpleNamespace(user="doctor")
        self.roles = {
            "doctor": ["Rehab Physician"],
            "reviewer": ["Rehab Clinical Reviewer"],
            "therapist": ["Rehab Therapist"],
            "auditor": ["Rehab Auditor"],
            "manager": ["Rehab Manager"],
            "unrelated": ["Rehab Therapist"],
            "outsider": ["System Manager"],
            "Guest": ["Guest"],
        }
        fake.get_roles = lambda user=None: self.roles.get(user or fake.session.user, [])
        fake.PermissionError = PermissionDenied
        def throw(message, exception):
            raise exception(message)
        fake.throw = throw
        fake.db = types.SimpleNamespace(escape=lambda value: "'" + value.replace("'", "''") + "'", exists=lambda *args, **kwargs: False)
        self.list_calls = []
        self.parent_query = "select `name` from `tabRehab Order` where role_and_user_permissions"

        def get_list(doctype, **kwargs):
            self.list_calls.append((doctype, kwargs))
            return types.SimpleNamespace(get_sql=lambda: self.parent_query)

        fake.get_list = get_list
        self.parent_checks = []
        self.parent_allowed = True

        def has_permission(doctype, action, **kwargs):
            self.parent_checks.append((doctype, action, kwargs))
            return self.parent_allowed

        fake.has_permission = has_permission
        self.order = Record(
            name="ORDER", requested_by="doctor", clinical_reviewer="reviewer", assigned_therapist="therapist"
        )
        fake.get_doc = lambda doctype, name: self.order
        self.frappe = fake
        self.context_allowed = True
        context = types.ModuleType('rehab.order_encounter')
        context.query = lambda user: '' if user == 'Administrator' else 'permitted_encounter_scope'
        context.access = lambda doc, user: self.context_allowed
        self.collaborating = set()
        resources = types.ModuleType('rehab.therapy_resources')
        resources.order_condition = lambda table, user: 'collaboration_test_scope' if user in self.collaborating else '1=0'
        resources.can_read_order = lambda doc, user: user in self.collaborating
        team = types.ModuleType('rehab.team_lead_scope')
        team.condition = lambda *args: '1=0'
        team.allows_order = lambda *args: False
        transfer = types.ModuleType('rehab.transfer_rules')
        transfer.reading = lambda *args: None
        dispatch = types.ModuleType('rehab.team_dispatch')
        dispatch.can_read_source = lambda *args: False
        # Explicitly model a user outside both additional read scopes. The
        # controller imports these lazily, after its own module was loaded.
        dispatch_scope = types.ModuleType('rehab.dispatch_permissions')
        dispatch_scope.order_scope = lambda table, user: "1=0"
        dispatch_scope.allows_order = lambda doc, user: False
        billing_scope = types.ModuleType('rehab.execution_charge_scope')
        billing_scope.companies = lambda user: ()
        billing_scope.completed_source = lambda dt: "1=0"
        billing_scope.readable = lambda doc, user: False
        self.billing_scope = billing_scope
        self.dispatch_scope = dispatch_scope
        patcher = patch.dict(sys.modules, {'rehab.order_encounter': context,
            'rehab.dispatch_permissions': dispatch_scope, 'rehab.execution_charge_scope': billing_scope,
            'rehab.therapy_resources': resources, 'rehab.team_lead_scope': team,
            'rehab.transfer_rules': transfer, 'rehab.team_dispatch': dispatch})
        patcher.start(); self.addCleanup(patcher.stop)
        path = Path(__file__).parents[1] / "rehab" / "permissions.py"
        spec = importlib.util.spec_from_file_location("_rehab_permissions_under_test", path)
        self.permissions = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"frappe": fake}):
            spec.loader.exec_module(self.permissions)

    def test_guest_cannot_enter_app(self):
        self.frappe.session.user = 'Guest'
        self.assertFalse(self.permissions.has_app_permission())

    def test_system_manager_enters_administration_without_clinical_powers(self):
        self.frappe.session.user = 'outsider'
        self.assertTrue(self.permissions.has_app_permission())
        for action in ('read','write','create','submit','print','delete'):
            self.assertFalse(self.permissions.order_permission(self.order,ptype=action,user='outsider'))

    def test_all_rehab_roles_and_administrator_can_enter_app(self):
        for user in ("doctor", "reviewer", "therapist", "auditor", "manager", "Administrator"):
            with self.subTest(user=user):
                self.frappe.session.user = user
                self.assertTrue(self.permissions.has_app_permission())

    def test_explicit_user_is_respected_for_manager_policy(self):
        self.frappe.session.user = "Administrator"
        self.assertFalse(self.permissions.is_manager("doctor"))
        self.assertTrue(self.permissions.is_manager("manager"))

    def test_guest_and_unrelated_user_are_denied_document_actions(self):
        for user in ("Guest", "outsider", "unrelated"):
            for action in ("read", "write", "select", "print", "delete"):
                with self.subTest(user=user, action=action):
                    self.assertIs(self.permissions.order_permission(self.order, ptype=action, user=user), False)

    def test_assigned_people_can_read_but_only_author_and_reviewer_can_write(self):
        for user in ("doctor", "reviewer", "therapist"):
            with self.subTest(user=user):
                self.assertIs(self.permissions.order_permission(self.order, ptype="read", user=user), True)
                self.assertEqual(self.permissions.order_permission(self.order, ptype="write", user=user), user != "therapist")

    def test_auditor_can_read_but_not_mutate(self):
        for action in ("read", "select", "print", "report"):
            self.assertIs(self.permissions.order_permission(self.order, ptype=action, user="auditor"), True)
        for action in ("create", "write", "delete", "cancel", "submit"):
            self.assertIs(self.permissions.order_permission(self.order, ptype=action, user="auditor"), False)

    def test_only_physician_or_manager_policy_allows_creation(self):
        for user in ("doctor", "manager", "Administrator"):
            self.assertIs(self.permissions.order_permission(self.order, ptype="create", user=user), True)
        for user in ("reviewer", "therapist", "auditor"):
            self.assertIs(self.permissions.order_permission(self.order, ptype="create", user=user), False)

    def test_manager_hook_returns_true_not_none_for_frappe17(self):
        for user in ("manager", "Administrator"):
            self.assertIs(self.permissions.order_permission(self.order, ptype="read", user=user), True)

    def test_permission_type_alias_uses_same_write_restriction(self):
        self.assertFalse(self.permissions.order_permission(self.order, permission_type="write", user="therapist"))
        self.assertTrue(self.permissions.order_permission(self.order, permission_type="read", user="therapist"))

    def test_queries_deny_outsiders_and_include_only_three_assignment_links(self):
        self.assertEqual(self.permissions.order_query("outsider"), "1=0")
        condition = self.permissions.order_query("doctor")
        for field in ("requested_by", "clinical_reviewer", "assigned_therapist"):
            self.assertIn("`tabRehab Order`." + field + "='doctor'", condition)
        self.assertNotIn("owner", condition)

    def test_query_escapes_explicit_user(self):
        self.roles["o'hare"] = ["Rehab Physician"]
        condition = self.permissions.order_query("o'hare")
        self.assertIn("'o''hare'", condition)
        self.assertNotIn("='o'hare'", condition)

    def test_transferred_therapist_can_read_but_not_write_order(self):
        self.frappe.db.exists = lambda doctype, filters: doctype == "Rehab Treatment Task" and filters["assigned_to"] == "unrelated"
        self.assertTrue(self.permissions.order_permission(self.order, ptype="read", user="unrelated"))
        self.assertFalse(self.permissions.order_permission(self.order, ptype="write", user="unrelated"))
        self.assertIn("rt.assigned_to='unrelated'", self.permissions.order_query("unrelated"))

    def test_dispatch_and_charging_are_separate_read_only_scopes(self):
        self.roles["lead"] = ["康复科负责人"]
        self.roles["clerk"] = ["Rehab Billing Clerk"]
        self.dispatch_scope.allows_order = lambda doc, user: user == "lead"
        self.dispatch_scope.order_scope = lambda table, user: "lead_scope" if user == "lead" else "1=0"
        self.billing_scope.companies = lambda user: ("Hospital",) if user == "clerk" else ()
        self.billing_scope.completed_source = lambda dt: "completed_only"
        self.billing_scope.readable = lambda doc, user: doc.get("completed") is True
        for user, scope in (("lead", "lead_scope"), ("clerk", "completed_only")):
            self.assertIn(scope, self.permissions.order_query(user))
            self.assertFalse(self.permissions.order_permission(self.order, ptype="write", user=user))
        self.assertTrue(self.permissions.order_permission(self.order, user="lead"))
        self.assertFalse(self.permissions.order_permission(self.order, user="clerk"))
        self.order["completed"] = True
        self.assertTrue(self.permissions.order_permission(self.order, user="clerk"))
        self.order["patient_encounter"] = "PE"
        self.context_allowed = False
        for user in ("lead", "clerk"):
            self.assertFalse(self.permissions.order_permission(self.order, user=user))

    def test_collaborator_has_only_source_read_and_select_access(self):
        self.collaborating.add('unrelated')
        for action in ('read', 'select'):
            self.assertTrue(self.permissions.order_permission(self.order, ptype=action, user='unrelated'))
        for action in ('write', 'delete', 'submit', 'create', 'print', 'report'):
            self.assertFalse(self.permissions.order_permission(self.order, ptype=action, user='unrelated'))
        self.assertIn('collaboration_test_scope', self.permissions.order_query('unrelated'))

    def test_collaborator_still_requires_native_encounter_scope(self):
        self.collaborating.add('unrelated')
        self.order['patient_encounter'] = 'PE'
        self.context_allowed = False
        self.assertFalse(self.permissions.order_permission(self.order, ptype='read', user='unrelated'))

    def test_manager_and_auditor_still_require_encounter_scope(self):
        for user in ("manager", "auditor"):
            self.assertEqual(self.permissions.order_query(user), "permitted_encounter_scope")
        self.assertEqual(self.permissions.order_query("Administrator"), "")

    def test_linked_order_denied_when_context_is_inconsistent(self):
        self.order['patient_encounter']='PE'
        self.context_allowed=False
        for user in ('doctor','reviewer','therapist','manager','auditor'):
            self.assertFalse(self.permissions.order_permission(self.order,ptype='read',user=user))

    def test_event_query_uses_parent_permission_filtered_list_with_same_user(self):
        result = self.permissions.event_query("therapist")
        self.assertEqual(self.list_calls, [("Rehab Order", {"fields": ["name"], "limit_page_length": 0, "user": "therapist", "run": False})])
        self.assertEqual(result, "`tabRehab Order Event`.`rehab_order` in (" + self.parent_query + ")")

    def test_event_query_uses_current_user_when_none_is_passed(self):
        self.permissions.event_query()
        self.assertEqual(self.list_calls[0][1]["user"], "doctor")

    def test_sharing_cannot_override_the_clinical_access_policy(self):
        for doctype in ("Rehab Order", "Rehab Order Event", "Rehab Quality Operand Mapping", "Rehab Quality Operand Mapping Event", "Rehab Quality Exchange Format", "Rehab Quality Exchange Event", "Rehab Quality Exchange Package"):
            with self.subTest(doctype=doctype), self.assertRaises(PermissionDenied):
                self.permissions.validate_share(Record(share_doctype=doctype))

    def test_unrelated_sharing_is_unaffected(self):
        self.permissions.validate_share(Record(share_doctype="Sales Invoice"))

    def test_event_read_requires_parent_read_permission_and_explicit_user(self):
        event = Record(rehab_order="ORDER")
        self.assertTrue(self.permissions.event_permission(event, ptype="read", user="therapist"))
        self.assertEqual(self.parent_checks, [("Rehab Order", "read", {"doc": self.order, "user": "therapist"})])
        self.parent_allowed = False
        self.assertFalse(self.permissions.event_permission(event, ptype="read", user="unrelated"))

    def test_event_mutation_is_denied_even_for_manager(self):
        for action in ("create", "write", "delete", "submit", "cancel", "share", "export"):
            self.assertFalse(self.permissions.event_permission(Record(rehab_order="ORDER"), ptype=action, user="Administrator"))
        self.assertEqual(self.parent_checks, [])

    def test_orphan_event_is_not_readable(self):
        self.assertFalse(self.permissions.event_permission(Record(), ptype="read", user="manager"))


if __name__ == "__main__":
    unittest.main()

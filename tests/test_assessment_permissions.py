"""Assessment policy tests; real Frappe User Permission SQL is tested on the isolated site."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class Record(dict):
    __getattr__ = dict.get


class AssessmentPermissionTests(unittest.TestCase):
    def setUp(self):
        self.roles = {"doctor": ["Rehab Physician"], "therapist": ["Rehab Therapist"],
                      "nurse": ["Rehab Nurse"], "manager": ["Rehab Manager"],
                      "auditor": ["Rehab Auditor"], "stranger": ["Rehab Physician"], "Guest": ["Guest"]}
        self.allowed = {("Patient", "PATIENT"), ("Company", "COMPANY")}
        self.list_calls, self.document_calls = [], []
        self.field_levels = {}
        self.frappe = types.ModuleType("frappe")
        self.frappe.session = types.SimpleNamespace(user="doctor")
        self.frappe.PermissionError = PermissionError
        self.frappe.get_roles = lambda user=None: self.roles.get(user or self.frappe.session.user, [])
        self.frappe.get_meta = lambda dt: types.SimpleNamespace(get_permlevel_access=lambda **kw:[0],get_field=lambda k:types.SimpleNamespace(permlevel=self.field_levels.get((dt,k),0)))
        self.frappe.get_doc = lambda doctype, name: Record(name=name, doctype=doctype)
        self.frappe.whitelist = lambda **kw: lambda function: function
        self.frappe.db = types.SimpleNamespace(escape=lambda value: "'" + value.replace("'", "''") + "'",
            get_value=lambda *args, **kwargs: types.SimpleNamespace(enabled=1,user_type='System User'))
        self.frappe.get_list = self.get_list
        self.frappe.has_permission = self.has_permission
        fake_utils = types.ModuleType("frappe.utils")
        fake_utils.get_datetime = lambda value: value
        fake_utils.getdate = lambda value: value
        fake_utils.now_datetime = lambda: None
        fake_permissions = types.ModuleType("rehab.permissions")
        fake_permissions.is_manager = lambda user=None: (user or self.frappe.session.user) in ("manager", "Administrator")
        module_path = Path(__file__).parents[1] / "rehab" / "assessment_api.py"
        spec = importlib.util.spec_from_file_location("_assessment_policy_under_test", module_path)
        self.api = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"frappe": self.frappe, "frappe.utils": fake_utils,
                                     "rehab.permissions": fake_permissions}):
            spec.loader.exec_module(self.api)
        fake_protocol = types.ModuleType('rehab.protocol_permissions')
        fake_v7 = types.ModuleType('rehab.patient_v7_api')
        fake_v7.live_roles = lambda user=None: set(self.roles.get(user or self.frappe.session.user, []))
        fake_protocol.fields_allowed = lambda *args, **kwargs: True
        context_spec = importlib.util.spec_from_file_location('_assessment_context_for_policy',
                          Path(__file__).parents[1] / 'rehab' / 'assessment_context.py')
        context = importlib.util.module_from_spec(context_spec)
        with patch.dict(sys.modules, {'frappe': self.frappe, 'frappe.utils': fake_utils}):
            context_spec.loader.exec_module(context)
        modules = patch.dict(sys.modules, {'frappe': self.frappe, 'frappe.utils': fake_utils,
                             'rehab.permissions': fake_permissions, 'rehab.protocol_permissions': fake_protocol,
                             'rehab.patient_v7_api': fake_v7,
                             'rehab.assessment_api': self.api, 'rehab.assessment_context': context})
        modules.start(); self.addCleanup(modules.stop)
        self.doc = Record(patient="PATIENT", company="COMPANY", assigned_to="therapist",
                          assigned_by="doctor", assigned_role="Rehab Therapist", status="Assigned", docstatus=0)

    def get_list(self, doctype, **kwargs):
        self.list_calls.append((doctype, kwargs))
        if kwargs.get("run") is False:
            user = kwargs["user"]
            return types.SimpleNamespace(get_sql=lambda: f"select name from `{doctype}` where visible_to_{user}")
        name = kwargs["filters"]["name"]
        return [Record(name=name)] if (doctype, name) in self.allowed else []

    def has_permission(self, doctype, action, **kwargs):
        self.document_calls.append((doctype, action, kwargs))
        return True

    def test_permission_probe_does_not_queue_a_dialog_but_still_denies(self):
        self.frappe.local = types.SimpleNamespace(message_log=['existing message'])
        def denied(*args, **kwargs):
            self.frappe.local.message_log.append('permission denied')
            raise PermissionError('not permitted')
        self.frappe.get_list = denied
        with self.assertRaises(PermissionError):self.api._query_for('Vital Signs','therapist')
        self.assertEqual(self.frappe.local.message_log,['existing message'])

    def test_explicit_user_reaches_both_query_and_document_permissions(self):
        self.assertTrue(self.api.task_permission(self.doc, "read", user="therapist"))
        self.assertEqual({call[1]["user"] for call in self.list_calls}, {"therapist"})
        self.assertEqual({call[2]["user"] for call in self.document_calls}, {"therapist"})

    def test_manager_and_auditor_do_not_bypass_linked_query_restrictions(self):
        for hidden in ("Patient", "Company"):
            self.allowed = {pair for pair in self.allowed if pair[0] != hidden}
            for user in ("manager", "auditor", "therapist", "doctor"):
                with self.subTest(hidden=hidden, user=user):
                    self.assertFalse(self.api.task_permission(self.doc, "read", user=user))
            self.allowed = {("Patient", "PATIENT"), ("Company", "COMPANY")}

    def test_only_assignee_can_fill_not_dispatcher_or_manager(self):
        for user in ("doctor", "manager", "auditor", "stranger", "nurse"):
            self.assertFalse(self.api.task_permission(self.doc, "write", user=user))
        self.assertTrue(self.api.task_permission(self.doc, "write", user="therapist"))

    def test_revoked_assigned_role_and_closed_tasks_cannot_be_written(self):
        self.roles["therapist"] = ["Rehab Nurse"]
        self.assertFalse(self.api.task_permission(self.doc, "write", user="therapist"))
        self.roles["therapist"] = ["Rehab Therapist"]
        for status, docstatus in (("Completed", 1), ("Cancelled", 0)):
            self.doc.update(status=status, docstatus=docstatus)
            self.assertFalse(self.api.task_permission(self.doc, "write", user="therapist"))

    def test_native_creation_sharing_and_destructive_actions_are_denied(self):
        for action in ("create", "share", "delete", "cancel", "amend"):
            for user in ("manager", "doctor", "therapist", "auditor"):
                self.assertFalse(self.api.task_permission(self.doc, action, user=user))

    def test_unrelated_staff_cannot_read_clinical_task(self):
        self.assertFalse(self.api.task_permission(self.doc, "read", user="stranger"))
        self.assertFalse(self.api.task_permission(self.doc, "read", user="Guest"))

    def test_queries_include_both_link_permissions_for_manager_and_auditor(self):
        for user in ("manager", "auditor"):
            query = self.api.task_query(user)
            self.assertIn(".patient in (select name from `Patient`", query)
            self.assertIn(".company in (select name from `Company`", query)
            self.assertNotIn(".assigned_to=", query)
            self.assertIn("visible_to_" + user, query)

    def test_v2_snapshot_cannot_bypass_child_criteria_field_revocation(self):
        self.doc['score_algorithm']='sum-options-integer-v2'
        self.assertTrue(self.api.task_permission(self.doc,'read',user='therapist'))
        self.field_levels['Rehab Assessment Score','allowed_scores_json']=9
        self.assertFalse(self.api.task_permission(self.doc,'read',user='therapist'))
        self.assertIn("score_algorithm,'')!='sum-options-integer-v2'",self.api.task_query('therapist'))
        self.doc['score_algorithm']='sum-integer-v1'
        self.assertTrue(self.api.task_permission(self.doc,'read',user='therapist'))

    def test_ordinary_query_requires_assignment_as_well_as_links(self):
        query = self.api.task_query("therapist")
        self.assertIn(".assigned_to='therapist'", query)
        self.assertIn(".assigned_by='therapist'", query)
        self.assertIn(".patient in (", query)
        self.assertIn(".company in (", query)

    def test_invalid_link_name_never_becomes_filter_dictionary(self):
        self.assertFalse(self.api._visible_link("Patient", {"name": ["like", "%"]}))
        self.assertEqual(self.list_calls, [])


if __name__ == "__main__":
    unittest.main()

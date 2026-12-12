"""Administrator's virtual portal roles must not determine the login landing."""
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


class LoginHomePageTests(unittest.TestCase):
    def setUp(self):
        self.frappe = types.ModuleType('frappe')
        self.roles = {'Administrator': ['System Manager', 'Rehab Patient Portal', 'Rehab Checkin Terminal'],
                      'patient@example.invalid': ['Rehab Patient Portal'],
                      'staff@example.invalid': ['康复系统管理员'], 'Guest': ['Guest']}
        self.frappe.get_roles = lambda user: self.roles[user]
        self.frappe.db = types.SimpleNamespace(table_exists=lambda dt: True, exists=lambda dt, filters: False)
        self.frappe.get_hooks = Mock(return_value=['rehab.patient_portal_guard.home_page'])
        self.frappe.get_attr = Mock()
        rules = types.ModuleType('rehab.patient_portal_rules')
        rules.ROLE = 'Rehab Patient Portal'
        rules.allowed_request = Mock()
        self.kiosk = types.ModuleType('rehab.kiosk_guard')
        self.kiosk.enrolled = Mock(side_effect=lambda user: user == 'terminal@example.invalid')
        modules = patch.dict(sys.modules, {'frappe': self.frappe,
                    'rehab.patient_portal_rules': rules, 'rehab.kiosk_guard': self.kiosk})
        modules.start(); self.addCleanup(modules.stop)
        # Reload against this test's Frappe session even when another test
        # has already imported the access module with a different fake.
        sys.modules.pop('rehab.function_access', None)
        spec = importlib.util.spec_from_file_location('_login_home_under_test',
                    Path(__file__).parents[1] / 'rehab' / 'patient_portal_guard.py')
        self.guard = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.guard)

    def test_administrator_with_all_roles_lands_in_desk(self):
        self.assertEqual(self.guard.home_page('Administrator'), '/desk')
        self.kiosk.enrolled.assert_not_called()

    def test_real_patient_retains_own_portal(self):
        self.assertEqual(self.guard.home_page('patient@example.invalid'), '/rehab-patient')

    def test_real_terminal_retains_kiosk(self):
        self.assertEqual(self.guard.home_page('terminal@example.invalid'), '/rehab-kiosk')

    def test_staff_and_guest_keep_native_default(self):
        self.assertIsNone(self.guard.home_page('staff@example.invalid'))
        self.assertIsNone(self.guard.home_page('Guest'))

    def test_ordinary_user_retains_other_application_home_hook(self):
        self.frappe.get_hooks.return_value = ['another_app.home', 'rehab.patient_portal_guard.home_page']
        previous = Mock(return_value='/existing-home'); self.frappe.get_attr.return_value = previous
        self.assertEqual(self.guard.home_page('staff@example.invalid'), '/existing-home')
        previous.assert_called_once_with('staff@example.invalid')


if __name__ == '__main__':unittest.main()

"""Native setup and dedicated-account regressions on a muted isolated test site.

Every case rolls back; no company or permanent account is created.
"""
import unittest
from unittest.mock import patch

import frappe
from frappe.desk.page.setup_wizard import setup_wizard as native
from rehab import setup_wizard as rehab_setup


class SetupWizardRoleTests(unittest.TestCase):
    email = 'rehab-setup-role-test@example.invalid'

    def setUp(self):
        assert frappe.local.site.startswith('test_')
        assert frappe.conf.mute_emails and frappe.conf.pause_scheduler
        frappe.set_user('Administrator')
        self.original_users = frappe.db.count('User')
        self.original_companies = frappe.db.count('Company')
        self.original_roles = frappe.db.count('Has Role')
        self.commit = patch.object(frappe.db, 'commit', side_effect=AssertionError('Tests must not commit'))
        self.commit.start()
        self.addCleanup(self.commit.stop)
        self.incomplete()
        self.assertTrue(rehab_setup.DEDICATED_ROLES.issubset(native._get_default_roles()))
        self.assertFalse(frappe.db.exists('User', self.email))

    def tearDown(self):
        frappe.db.rollback()
        frappe.set_user('Administrator')
        frappe.clear_cache(user=self.email)
        frappe.clear_cache()
        self.assertFalse(rehab_setup._SETUP_STAFF.get())
        self.assertEqual(self.original_users, frappe.db.count('User'))
        self.assertEqual(self.original_companies, frappe.db.count('Company'))
        self.assertEqual(self.original_roles, frappe.db.count('Has Role'))

    def user(self, roles):
        doc = frappe.new_doc('User')
        doc.update({'email': self.email, 'first_name': 'Setup Role Regression',
                    'send_welcome_email': 0})
        doc.append_roles(*roles)
        doc.flags.no_welcome_mail = True
        return doc

    def incomplete(self):
        frappe.db.set_single_value('System Settings', 'setup_complete', 0)
        frappe.db.set_value('Installed Application', {'app_name': ['in', ['frappe', 'erpnext']]},
                            'is_setup_complete', 0)
        frappe.clear_cache()
        self.assertFalse(frappe.is_setup_complete())

    def test_native_initializer_uses_adapter_and_creates_staff_without_dedicated_roles(self):
        command = 'frappe.desk.page.setup_wizard.setup_wizard.initialize_system_settings_and_user'
        self.assertEqual(frappe.override_whitelisted_method(command),
                         'rehab.setup_wizard.initialize_system_settings_and_user')
        settings = frappe.get_single('System Settings')
        data = {field: settings.get(field) for field in ('language', 'country', 'currency', 'time_zone')}
        frappe.get_attr(frappe.override_whitelisted_method(command))(
            data, {'email': self.email, 'full_name': 'Setup Role Regression'})
        user = frappe.get_doc('User', self.email)
        roles = {r.role for r in user.roles}
        self.assertEqual(user.user_type, 'System User')
        self.assertIn('System Manager', roles)
        self.assertFalse(roles.intersection(rehab_setup.DEDICATED_ROLES))
        self.assertTrue({'System Manager', 'Rehab Manager', '康复系统管理员'}.issubset(roles))
        self.assertFalse(rehab_setup._SETUP_STAFF.get())
        self.assertFalse(frappe.db.get_single_value('System Settings', 'setup_complete'))
        self.assertEqual(self.original_companies, frappe.db.count('Company'))

    def test_setup_completion_delegates_to_native_with_scoped_roles_and_restores_context(self):
        command = 'frappe.desk.page.setup_wizard.setup_wizard.setup_complete'
        self.assertEqual(frappe.override_whitelisted_method(command), 'rehab.setup_wizard.setup_complete')
        def stage(args):
            native.create_or_update_user(frappe._dict(email=self.email, full_name='Setup Role Regression'))
            native.add_all_roles_to(self.email)
            self.assertFalse({r.role for r in frappe.get_doc('User', self.email).roles}
                             .intersection(rehab_setup.DEDICATED_ROLES))
            return {'status': 'ok'}
        with patch.object(native, 'setup_complete', side_effect=stage):
            self.assertEqual(rehab_setup.setup_complete({}), {'status': 'ok'})
        self.assertFalse(rehab_setup._SETUP_STAFF.get())
        with patch.object(native, 'setup_complete', side_effect=ValueError('native failure')):
            with self.assertRaisesRegex(ValueError, 'native failure'):
                rehab_setup.setup_complete({})
        self.assertFalse(rehab_setup._SETUP_STAFF.get())

    def test_administrator_can_receive_native_all_roles_without_portal_identity(self):
        native.add_all_roles_to('Administrator')
        admin = frappe.get_doc('User', 'Administrator')
        self.assertEqual(admin.user_type, 'System User')
        self.assertFalse({r.role for r in admin.roles}.intersection(rehab_setup.DEDICATED_ROLES))
        self.assertTrue(rehab_setup.DEDICATED_ROLES.issubset(frappe.get_roles('Administrator')))
        from rehab.patient_portal_guard import home_page
        self.assertEqual(home_page('Administrator'), '/desk')

    def test_native_setup_process_runs_the_user_creation_stage(self):
        # Exercise the failing native stage without configuring a company or
        # running fixtures/login from the end of the full site setup.
        args = frappe._dict(email=self.email, full_name='Setup Role Regression', language='English')
        stages = [{'status': 'Testing account setup', 'tasks': [
            {'fn': native.update_global_settings, 'args': args, 'app_name': 'frappe'}]}]
        with patch.object(native, 'get_setup_stages', return_value=stages), \
                patch.object(native, 'run_setup_success'):
            self.assertEqual(rehab_setup.setup_complete(args), {'status': 'ok'})
        user = frappe.get_doc('User', self.email)
        self.assertEqual(user.user_type, 'System User')
        self.assertIn('System Manager', {r.role for r in user.roles})
        self.assertFalse({r.role for r in user.roles}.intersection(rehab_setup.DEDICATED_ROLES))

    def test_all_role_assignment_outside_native_setup_remains_rejected(self):
        with self.assertRaisesRegex(frappe.ValidationError, '康复患者门户'):
            self.user(native._get_default_roles()).insert()

    def test_dedicated_patient_and_terminal_stay_isolated_even_during_setup(self):
        for role in rehab_setup.DEDICATED_ROLES:
            with self.subTest(role=role):
                doc = self.user([role]).insert()
                self.assertEqual(doc.user_type, 'Website User')
                with rehab_setup._setup_staff():
                    with self.assertRaises(frappe.ValidationError):
                        native.add_all_roles_to(self.email)
                frappe.db.rollback()
                self.incomplete()
                frappe.clear_cache(user=self.email)

    def test_existing_registered_terminal_without_role_is_not_converted_to_staff(self):
        # Registration remains authoritative even if its role was removed.
        doc = self.user(native._get_default_roles())
        doc.name = self.email
        with rehab_setup._setup_staff(), patch.object(frappe.db, 'exists', return_value=True):
            rehab_setup.prepare_staff_roles(doc)
        self.assertTrue(rehab_setup.DEDICATED_ROLES.issubset({r.role for r in doc.roles}))

    def test_guest_cannot_run_setup_adapters(self):
        frappe.set_user('Guest')
        with self.assertRaises(frappe.PermissionError):
            rehab_setup.initialize_system_settings_and_user({}, {})
        with self.assertRaises(frappe.PermissionError):
            rehab_setup.setup_complete({})
        self.assertFalse(rehab_setup._SETUP_STAFF.get())

    def test_completed_site_initializer_remains_noop(self):
        frappe.db.set_single_value('System Settings', 'setup_complete', 1)
        frappe.db.set_value('Installed Application', {'app_name': ['in', ['frappe', 'erpnext']]},
                            'is_setup_complete', 1)
        frappe.clear_cache()
        rehab_setup.initialize_system_settings_and_user({}, {'email': self.email, 'full_name': 'Unused'})
        self.assertFalse(frappe.db.exists('User', self.email))
        self.assertFalse(rehab_setup._SETUP_STAFF.get())

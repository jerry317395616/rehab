"""Test the console's base identity boundary and native application delegation."""
import importlib.util
from hashlib import sha256
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch


class AuthenticationError(Exception):
    pass


class PermissionError(Exception):
    pass


class FrontendAuthTests(unittest.TestCase):
    def setUp(self):
        self.frappe = ModuleType('frappe')
        self.frappe.session = SimpleNamespace(user='staff@example.test')
        self.frappe.local = SimpleNamespace(site='test-console.example')
        self.staff = SimpleNamespace(enabled=1, user_type='System User', full_name='HR Staff', user_image=None, email='staff@example.test')
        self.frappe.db = SimpleNamespace(get_value=Mock(return_value=self.staff))
        self.frappe.whitelist = lambda **kwargs: lambda method: method
        self.frappe.AuthenticationError = AuthenticationError
        self.frappe.PermissionError = PermissionError
        self.frappe.throw = lambda message, exception: self.raise_error(message, exception)
        self.frappe.get_all = Mock(side_effect=lambda dt, **kwargs: ['HR User'] if dt == 'Has Role' else [])
        sessions = ModuleType('frappe.sessions')
        sessions.get_csrf_token = Mock(return_value='test-only-csrf')
        self.native = ModuleType('frappe.apps')
        self.native.get_apps = Mock(return_value=[{'name': 'hrms', 'title': 'Frappe HR', 'route': '/desk/hr-setup'}])
        self.framework = {'name': 'frappe', 'title': 'Framework', 'logo': '/assets/frappe/images/frappe-framework-logo.svg', 'route': '/desk/build', 'has_permission': 'frappe.permissions.check_app_permission'}
        self.framework_permission = Mock(return_value=False)
        self.frappe.get_active_apps = Mock(return_value=['frappe', 'hrms'])
        self.frappe.get_hooks = Mock(return_value=[self.framework])
        self.frappe.get_attr = Mock(return_value=self.framework_permission)
        self.frappe._ = lambda text: text
        self.sidebar = ModuleType('frappe.desk.doctype.sidebar.sidebar')
        self.sidebar.get_navigable_modules = Mock(return_value=['Build', 'Users', 'Website', 'Selling', 'Empty'])
        self.sidebar.SidebarContext = SimpleNamespace(for_modules=Mock(return_value=SimpleNamespace(bases={'Build': None, 'Build Extra': None, 'Users': None, 'Website': None, 'Empty': None})))
        self.rows = {
            'Build': [{'key': 'section', 'type': 'Section Break', 'label': 'Tools'}, {'key': 'DocType|DocType', 'type': 'Link', 'link_to': 'DocType', 'label': 'Document Types'}, {'key': 'spacer', 'type': 'Spacer'}],
            'Build Extra': [{'key': 'DocType|DocType', 'type': 'Link', 'link_to': 'DocType', 'label': 'Duplicate'}, {'key': 'Report|Changes', 'type': 'Link', 'link_to': 'Changes', 'label': 'Changes'}],
            'Users': [{'key': 'DocType|User', 'type': 'Link', 'link_to': 'User', 'label': 'Users'}],
            'Website': [{'key': 'DocType|Web Page', 'type': 'Link', 'link_to': 'Web Page', 'label': 'Web Pages'}],
        }
        self.sidebar.resolve_sidebar = Mock(side_effect=lambda shell, user, context: None if shell == 'Empty' else SimpleNamespace(module='Build' if shell == 'Build Extra' else shell, app='other_app' if shell == 'Website' else 'frappe', items=self.rows[shell]))
        module_utils = ModuleType('frappe.utils.modules')
        module_utils.get_module_placement = Mock(side_effect=lambda name: 'erpnext' if name == 'Selling' else 'frappe')
        self.modules = patch.dict(sys.modules, {'frappe': self.frappe, 'frappe.sessions': sessions, 'frappe.apps': self.native, 'frappe.desk.doctype.sidebar.sidebar': self.sidebar, 'frappe.utils.modules': module_utils})
        self.modules.start()
        spec = importlib.util.spec_from_file_location('console_auth_under_test', Path(__file__).parents[1] / 'rehab/frontend_auth.py')
        self.api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.api)

    def tearDown(self):
        self.modules.stop()

    @staticmethod
    def raise_error(message, exception):
        raise exception(message)

    @staticmethod
    def menu_item(key, title):
        return {'id': sha256(key.encode()).hexdigest(), 'title': title}

    def test_non_rehab_system_user_can_restore_identity(self):
        result = self.api.get_session()
        self.assertEqual(result['userid'], 'staff@example.test')
        self.assertEqual(result['roles'], ['HR User'])
        self.assertFalse(result['capabilities']['can_admin'])
        self.assertEqual(result['csrf_token'], 'test-only-csrf')

    def test_applications_are_exactly_the_native_permission_result(self):
        result = self.api.get_apps()
        self.assertIs(result, self.native.get_apps.return_value)
        self.native.get_apps.assert_called_once_with()

    def test_no_app_permission_is_an_empty_desktop(self):
        self.native.get_apps.return_value = []
        self.assertEqual(self.api.get_apps(), [])
        self.assertEqual(self.api.get_session()['userid'], 'staff@example.test')

    def test_authorized_framework_uses_its_registered_metadata_without_mutating_native_apps(self):
        self.framework_permission.return_value = True
        native_apps = list(self.native.get_apps.return_value)
        expected = {'name': 'frappe', 'title': 'Framework', 'logo': self.framework['logo'], 'route': '/desk/build'}
        for _ in range(2):
            result = self.api.get_apps()
            self.assertEqual(result, native_apps + [expected])
        self.assertEqual(self.native.get_apps.return_value, native_apps)
        self.frappe.get_hooks.assert_called_with('add_to_apps_screen', app_name='frappe')
        self.frappe.get_attr.assert_called_with('frappe.permissions.check_app_permission')

    def test_framework_permission_denial_keeps_native_apps_unchanged(self):
        self.assertEqual(self.api.get_apps(), self.native.get_apps.return_value)
        self.framework_permission.assert_called_once_with()

    def test_inactive_framework_is_not_added(self):
        self.framework_permission.return_value = True
        self.frappe.get_active_apps.return_value = ['hrms']
        self.assertEqual(self.api.get_apps(), self.native.get_apps.return_value)
        self.frappe.get_hooks.assert_not_called()

    def test_native_framework_entry_is_not_duplicated(self):
        self.native.get_apps.return_value.append({'name': 'frappe', 'title': 'Framework', 'route': '/desk/build'})
        self.assertEqual(self.api.get_apps(), self.native.get_apps.return_value)
        self.frappe.get_hooks.assert_not_called()

    def test_guest_never_reaches_native_application_discovery(self):
        self.frappe.session.user = 'Guest'
        with self.assertRaises(AuthenticationError): self.api.get_apps()
        self.native.get_apps.assert_not_called()

    def test_disabled_and_website_accounts_are_rejected(self):
        for enabled, user_type in [(0, 'System User'), (1, 'Website User')]:
            with self.subTest(enabled=enabled, user_type=user_type):
                self.staff.enabled, self.staff.user_type = enabled, user_type
                with self.assertRaises(PermissionError): self.api.get_session()
                with self.assertRaises(PermissionError): self.api.get_apps()
        self.native.get_apps.assert_not_called()

    def test_disabled_admin_role_does_not_grant_frontend_capability(self):
        self.frappe.get_all.side_effect = lambda dt, **kwargs: ['System Manager']
        self.assertFalse(self.api.get_session()['capabilities']['can_admin'])

    def test_native_errors_do_not_turn_into_a_successful_empty_desktop(self):
        self.native.get_apps.side_effect = RuntimeError('native discovery unavailable')
        with self.assertRaises(RuntimeError): self.api.get_apps()

    def test_framework_context_uses_native_permissions_and_groups_shells_by_module(self):
        self.framework_permission.return_value = True
        result = self.api.get_application('frappe')
        self.assertTrue(result['supported'])
        self.assertEqual(result['app'], {'name': 'frappe', 'title': 'Framework', 'logo': self.framework['logo']})
        self.assertEqual([{key: value for key, value in module.items() if key != 'navigation'} for module in result['modules']], [
            {'name': 'Build', 'title': 'Build', 'items': [self.menu_item('DocType|DocType', 'Document Types'), self.menu_item('Report|Changes', 'Changes')]},
            {'name': 'Users', 'title': 'Users', 'items': [self.menu_item('DocType|User', 'Users')]},
        ])
        self.sidebar.SidebarContext.for_modules.assert_called_once_with(['Build', 'Users', 'Website', 'Empty'], 'staff@example.test')
        self.assertEqual(self.sidebar.resolve_sidebar.call_count, 5)

    def test_blocked_modules_never_enter_the_resolution_context(self):
        self.framework_permission.return_value = True
        self.sidebar.get_navigable_modules.return_value = ['Build']
        self.sidebar.SidebarContext.for_modules.return_value.bases = {'Build': None}
        module = self.api.get_application('frappe')['modules'][0]
        self.assertEqual({key: value for key, value in module.items() if key != 'navigation'}, {'name': 'Build', 'title': 'Build', 'items': [self.menu_item('DocType|DocType', 'Document Types')]})
        self.sidebar.SidebarContext.for_modules.assert_called_once_with(['Build'], 'staff@example.test')

    def test_no_navigable_modules_is_a_valid_empty_result(self):
        self.framework_permission.return_value = True
        self.sidebar.get_navigable_modules.return_value = []
        self.assertEqual(self.api.get_application('frappe')['modules'], [])
        self.sidebar.SidebarContext.for_modules.assert_not_called()

    def test_native_items_are_not_mutated_and_section_only_modules_stay_hidden(self):
        self.framework_permission.return_value = True
        self.rows['Users'] = [{'key': 'only-section', 'type': 'Section Break', 'label': 'Nothing'}]
        before = repr(self.rows)
        result = self.api.get_application('frappe')
        self.assertEqual([module['name'] for module in result['modules']], ['Build'])
        self.assertEqual(repr(self.rows), before)

    def test_same_label_different_targets_and_url_items_keep_distinct_local_ids(self):
        self.framework_permission.return_value = True
        self.rows['Users'] += [{'key': 'DocType|Role', 'type': 'Link', 'link_to': 'Role', 'label': 'Users'}, {'key': 'URL|https://example.test', 'type': 'Link', 'url': 'https://example.test', 'label': 'Help'}]
        module = next(module for module in self.api.get_application('frappe')['modules'] if module['name'] == 'Users')
        self.assertEqual([item['title'] for item in module['items']], ['Users', 'Users', 'Help'])
        self.assertEqual(len({item['id'] for item in module['items']}), 3)
        self.assertTrue(all(set(item) == {'id', 'title'} for item in module['items']))

    def test_sections_preserve_children_flags_and_native_nonchild_behavior(self):
        rows = [
            {'key': 'orphan', 'type': 'Link', 'child': 1, 'link_to': 'Orphan', 'label': 'Orphan'},
            {'key': 'section-a', 'type': 'Section Break', 'label': 'Permissions', 'indent': 1, 'collapsible': 1, 'keep_closed': 1, 'show_arrow': 0, 'icon': 'lock'},
            {'key': 'child-a', 'type': 'Link', 'child': 1, 'link_to': 'User', 'label': 'User'},
            {'key': 'root', 'type': 'Link', 'link_to': 'Role', 'label': 'Role'},
            {'key': 'child-b', 'type': 'Link', 'child': 1, 'link_to': 'User Permission', 'label': 'User Permission'},
            {'key': 'section-b', 'type': 'Section Break', 'label': 'Static title', 'child': 1, 'indent': 0, 'collapsible': 0},
            {'key': 'child-c', 'type': 'Link', 'child': 1, 'link_to': 'DocType', 'label': 'DocType'},
        ]
        before = repr(rows)
        tree = self.api._sidebar_navigation(rows, 'Users')
        self.assertEqual([node['title'] for node in tree], ['Orphan', 'Permissions', 'Role', 'Static title'])
        self.assertEqual([node['title'] for node in tree[1]['children']], ['User', 'User Permission'])
        self.assertEqual([node['title'] for node in tree[3]['children']], ['DocType'])
        self.assertEqual({key: tree[1][key] for key in ('indent', 'collapsible', 'keep_closed', 'show_arrow', 'icon')}, {'indent': True, 'collapsible': True, 'keep_closed': True, 'show_arrow': False, 'icon': 'lock'})
        self.assertFalse(tree[3]['collapsible'])
        self.assertEqual(repr(rows), before)

    def test_empty_sections_are_removed_and_spacers_stay_in_their_parent(self):
        tree = self.api._sidebar_navigation([
            {'key': 'empty', 'type': 'Section Break', 'label': 'Empty'},
            {'key': 'group', 'type': 'Section Break', 'label': 'Group'},
            {'key': 'gap', 'type': 'Spacer', 'child': 1},
            {'key': 'item', 'type': 'Link', 'child': 1, 'link_to': 'User', 'label': 'User'},
        ], 'Users')
        self.assertEqual([node['title'] for node in tree], ['Group'])
        self.assertEqual([node['type'] for node in tree[0]['children']], ['divider', 'item'])

    def test_shell_boundaries_and_duplicate_entry_positions_are_preserved(self):
        self.framework_permission.return_value = True
        self.rows['Build'][0].update(collapsible=1, indent=1)
        self.rows['Build'][1]['child'] = 1
        module = self.api.get_application('frappe')['modules'][0]
        self.assertEqual([node['type'] for node in module['navigation']], ['section', 'divider', 'item', 'item'])
        first = module['navigation'][0]['children'][0]
        duplicate = module['navigation'][2]
        self.assertEqual(first['id'], duplicate['id'])
        self.assertNotEqual(first['key'], duplicate['key'])
        self.assertEqual(len(module['items']), 2)

    def test_other_permitted_apps_have_only_a_new_frontend_placeholder(self):
        result = self.api.get_application('hrms')
        self.assertFalse(result['supported'])
        self.assertEqual(result['modules'], [])
        self.assertNotIn('route', result['app'])
        self.sidebar.get_navigable_modules.assert_not_called()

    def test_unpermitted_and_unknown_apps_cannot_discover_modules(self):
        for name in ['frappe', 'not-installed', '../frappe']:
            with self.subTest(app=name):
                with self.assertRaises(PermissionError): self.api.get_application(name)
        self.sidebar.get_navigable_modules.assert_not_called()

    def test_guest_cannot_fetch_application_context(self):
        self.frappe.session.user = 'Guest'
        with self.assertRaises(AuthenticationError): self.api.get_application('frappe')
        self.native.get_apps.assert_not_called()

    def test_module_resolution_errors_are_not_reported_as_no_permission(self):
        self.framework_permission.return_value = True
        self.sidebar.resolve_sidebar.side_effect = RuntimeError('sidebar unavailable')
        with self.assertRaises(RuntimeError): self.api.get_application('frappe')


if __name__ == '__main__':
    unittest.main()

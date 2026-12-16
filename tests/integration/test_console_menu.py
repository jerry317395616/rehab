"""Native sidebar integration on an isolated muted site; every case rolls back."""
import json
import unittest
from unittest.mock import patch

import frappe
from frappe.boot import get_module_sidebars
from frappe.desk.doctype.custom_sidebar.custom_sidebar import save_site_sidebar
from rehab.console import navigation
from rehab import console_menu


class ConsoleMenuIntegrationTests(unittest.TestCase):
    def facts(self):
        return {dt: json.dumps(frappe.get_all(dt, fields='*', order_by='name'), sort_keys=True, default=str)
                for dt in ('User', 'Role', 'Has Role', 'DocPerm', 'Custom DocPerm', 'User Permission', 'Company', 'Patient')}

    def setUp(self):
        assert frappe.local.site.startswith('test_')
        assert frappe.conf.mute_emails and frappe.conf.pause_scheduler
        frappe.set_user('Administrator')
        self.original = self.facts()
        self.commit = patch.object(frappe.db, 'commit', side_effect=AssertionError('Tests cannot commit'))
        self.commit.start()
        self.addCleanup(self.commit.stop)
        self.config = console_menu.definition()
        self.expected = {(r['link_type'], r['link_to']) for g in self.config['sections'] for r in g['items']}
        frappe.db.delete('Patch Log', {'patch': 'rehab.console.sidebar_defaults:' + self.config['version']})
        for name in frappe.get_all('Custom Sidebar', filters={'module': 'Rehab'}, pluck='name'):
            frappe.db.delete('Sidebar Item', {'parent': name, 'parenttype': 'Custom Sidebar'})
            frappe.db.delete('Custom Sidebar', {'name': name})
        frappe.clear_cache()

    def tearDown(self):
        frappe.db.rollback()
        frappe.set_user('Administrator')
        frappe.clear_cache()
        self.assertEqual(self.original, self.facts())

    def layer(self):
        return frappe.get_doc('Custom Sidebar', {'module': 'Rehab', 'user': ''})

    def projected(self):
        return navigation.get_application('rehab')

    def targets(self, app):
        return {(r['target']['type'], r['target']['name']) for m in app['modules'] for r in m['items']}

    def test_six_native_sections_twenty_one_pages_and_unchanged_permissions(self):
        others = {k: v for k, v in get_module_sidebars().items() if v['app'] != 'rehab'}
        console_menu.install()
        self.assertEqual(self.original, self.facts())
        result = self.projected()
        self.assertEqual(self.targets(result), self.expected)
        sections = [n for m in result['modules'] for n in m['navigation'] if n['type'] == 'section']
        self.assertEqual([n['title'] for n in sections], [g['label'] for g in self.config['sections']])
        self.assertTrue(all(n['children'] and n['indent'] and n['collapsible'] for n in sections))
        self.assertEqual(others, {k: v for k, v in get_module_sidebars().items() if v['app'] != 'rehab'})

    def test_old_entries_are_hidden_but_retained_for_the_menu_editor(self):
        console_menu.install()
        old = [r for r in self.layer().sidebar_items if r.link_to == 'rehab-assistant']
        self.assertTrue(old)
        self.assertTrue(all(r.hidden for r in old))
        self.assertTrue(frappe.db.exists('Page', 'rehab-assistant'))
        self.assertTrue(frappe.db.exists('DocType', 'Rehab Order'))

    def test_repeated_install_keeps_manual_labels_order_and_hiding(self):
        console_menu.install()
        rows = [r.as_dict() for r in self.layer().sidebar_items]
        row = next(r for r in rows if r.get('link_to') == 'User')
        row.update(label='医院自定账号菜单', hidden=1)
        save_site_sidebar('Rehab', items=rows, label='医院自定康复菜单')
        before = self.layer().as_dict()
        console_menu.install()
        self.assertEqual(self.layer().as_dict(), before)
        self.assertNotIn(('DocType', 'User'), self.targets(self.projected()))

    def test_personal_unhide_does_not_reenable_an_unimplemented_feature(self):
        console_menu.install()
        frappe.get_doc({'doctype': 'Custom Sidebar', 'module': 'Rehab', 'user': 'Administrator',
                        'sidebar_items': [{'type': 'Link', 'link_type': 'Page', 'link_to': 'rehab-assistant',
                                           'hidden': 0, 'added': 0, 'child': 0}]}).insert(ignore_permissions=True)
        raw = get_module_sidebars()
        self.assertTrue(any(r.get('link_to') == 'rehab-assistant'
                            for s in raw.values() if s['app'] == 'rehab' for r in s['items']))
        self.assertEqual(self.targets(self.projected()), self.expected)
        payload = dict(module_sidebars=raw)
        navigation.filter_boot(payload)
        self.assertFalse(any(r.get('link_to') == 'rehab-assistant'
                             for s in payload['module_sidebars'].values() if s['app'] == 'rehab' for r in s['items']))

    def test_native_administrator_boot_and_console_share_the_same_targets(self):
        console_menu.install()
        payload = dict(module_sidebars=get_module_sidebars())
        navigation.filter_boot(payload)
        actual = {(r['link_type'], r['link_to']) for s in payload['module_sidebars'].values()
                  if s['app'] == 'rehab' for r in s['items'] if r.get('type') == 'Link'}
        self.assertEqual(actual, self.targets(self.projected()))

    def test_restricted_role_sees_only_its_readable_function(self):
        console_menu.install()
        role = 'QA Console Menu Only'
        user = 'qa-console-menu@example.invalid'
        self.assertFalse(frappe.db.exists('Role', role))
        frappe.get_doc({'doctype': 'Role', 'role_name': role, 'desk_access': 1}).insert()
        if not frappe.db.exists('Custom DocPerm', {'parent': 'Rehab Order Item'}):
            for old in frappe.get_all('DocPerm', filters={'parent': 'Rehab Order Item'}, fields='*'):
                values = {k: v for k, v in old.items() if k not in ('name', 'creation', 'modified', 'owner', 'modified_by', 'doctype')}
                frappe.get_doc({'doctype': 'Custom DocPerm', **values}).insert(ignore_permissions=True)
        frappe.get_doc({'doctype': 'Custom DocPerm', 'parent': 'Rehab Order Item', 'parenttype': 'DocType',
                        'parentfield': 'permissions', 'role': role, 'read': 1}).insert(ignore_permissions=True)
        doc = frappe.new_doc('User')
        doc.update({'email': user, 'first_name': 'Menu QA', 'send_welcome_email': 0})
        doc.flags.no_welcome_mail = True
        doc.append_roles(role)
        doc.insert()
        before = self.facts()
        frappe.clear_cache()
        frappe.set_user(user)
        result = self.projected()
        self.assertEqual(self.targets(result), {('DocType', 'Rehab Order Item')})
        groups = [n for m in result['modules'] for n in m['navigation'] if n['type'] == 'section']
        self.assertEqual([g['title'] for g in groups], ['基础数据'])
        self.assertFalse({'erpnext', 'healthcare'}.intersection(a['name'] for a in navigation.get_apps()))
        self.assertEqual(before, self.facts())

import copy
import unittest

from rehab.console_menu import definition, filter_sidebars


def link(name, kind='DocType', **fields):
    return dict(type='Link', link_type=kind, link_to=name, key=name, **fields)


class ConsoleMenuTests(unittest.TestCase):
    def test_non_rehab_apps_are_unchanged(self):
        source = {'Users': dict(app='frappe', items=[link('User')])}
        self.assertIs(filter_sidebars(source), source)

    def test_unsupported_pages_and_external_links_are_hidden(self):
        source = {'Rehab': dict(app='rehab', items=[
            link('rehab-assistant', 'Page'), link('help', 'URL'), link('Therapy Type')])}
        self.assertEqual(filter_sidebars(source)['Rehab']['items'], [link('Therapy Type')])

    def test_empty_sections_are_removed_without_flattening_remaining_children(self):
        source = {'Rehab': dict(app='rehab', items=[
            dict(type='Section Break', label='旧功能'), link('legacy', 'Page', child=1),
            dict(type='Section Break', label='自己编排的名称'), link('Therapy Type', child=1)])}
        rows = filter_sidebars(source)['Rehab']['items']
        self.assertEqual([r.get('label') or r.get('link_to') for r in rows], ['自己编排的名称', 'Therapy Type'])
        self.assertEqual(rows[-1]['child'], 1)

    def test_feature_filter_preserves_personal_order_labels_and_input(self):
        source = {'Rehab': dict(app='rehab', items=[
            link('Role', label='自定角色名称'), link('User'), link('legacy', 'Page')])}
        original = copy.deepcopy(source)
        rows = filter_sidebars(source)['Rehab']['items']
        self.assertEqual([r['link_to'] for r in rows], ['Role', 'User'])
        self.assertEqual(rows[0]['label'], '自定角色名称')
        self.assertEqual(source, original)

    def test_empty_rehab_sidebar_disappears(self):
        self.assertEqual(filter_sidebars({'Rehab': dict(app='rehab', items=[link('legacy', 'Page')])}), {})

    def test_assessment_follows_doctor_in_clinical_section_and_targets_are_unique(self):
        groups = definition()['sections']
        entries = [(r['link_type'], r['link_to']) for g in groups for r in g['items']]
        self.assertEqual(len(groups), 6)
        clinical = next(group for group in groups if group['label'] == '患者与临床')
        targets = [item['link_to'] for item in clinical['items']]
        self.assertEqual(targets[targets.index('Rehab Doctor Workstation') + 1], 'rehab-assessments')
        self.assertIn(('Page', 'rehab-assessments'), entries)
        self.assertEqual(len(set(entries)), len(entries))


if __name__ == '__main__':
    unittest.main()

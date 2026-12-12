import json
import unittest
from pathlib import Path

class BusinessMenuTest(unittest.TestCase):
    def test_hierarchy_icons_and_safe_destinations(self):
        sidebar=json.loads(Path('rehab/rehab/sidebar/rehab/rehab.json').read_text(encoding='utf-8'))
        script=Path('rehab/public/js/menu_catalog.js').read_text(encoding='utf-8')
        catalog=json.loads(script.removeprefix('window.rehabMenuCatalog = ').removesuffix(';\n'))
        groups=[x for x in sidebar['items'] if x['type']=='Section Break']
        self.assertEqual(len(groups),12);self.assertEqual([g['label'] for g in groups],[g['label'] for g in catalog])
        self.assertTrue(all(x.get('icon') for x in sidebar['items']))
        links=[x for x in sidebar['items'] if x['type']=='Link'];self.assertTrue(all(x.get('child') for x in links))
        keys=[(x.get('link_type'),x.get('link_to'),x.get('route','')) for x in links]
        self.assertEqual(len(keys),len(set(keys)))
        additions = {
            ('Report', 'Rehab Charge Catalog', ''),
            ('DocType', 'Rehab Order Item', ''),
            ('DocType', 'Sales Invoice', ''),
            ('DocType', 'Rehab Equipment Type', ''),
            ('DocType', 'Rehab Equipment Plan', ''),
            ('DocType', 'Rehab Equipment Inspection', ''),
        }
        self.assertTrue(additions.issubset(keys))
        original_links = [link for link, key in zip(links, keys) if key not in additions]
        entries={x['key']:x for group in catalog for x in group['items']}
        guides=[x for x in links if x.get('link_to') in ('rehab-menu-guide','rehab-menu-admin')]
        self.assertEqual({x['route'] for x in guides},{k for k,v in entries.items() if v['status']!='available'})
        self.assertTrue(all((x['link_to']=='rehab-menu-admin')==(x['route'].startswith('v3-12-') or entries[x['route']]['status']=='optional') for x in guides))
        self.assertEqual(len(original_links),57)
        manifest=json.loads(Path('docs/ui_v3_manifest.json').read_text(encoding='utf-8'))
        self.assertEqual([x['label'] for x in original_links],[x['label'] for group in manifest['navigation'].values() for x in group])
        for guide in guides:
            item=entries[guide['route']]
            if item['status']=='partial':self.assertTrue(item['related'])
            elif item['status']=='unavailable':self.assertFalse(item['related'])
        self.assertIn(('Page','rehab-patient-list',''),keys)
        self.assertIn(('Page','rehab-workbench',''),keys)
        self.assertIn(('Page','rehab-patients','section-courses'),keys)
        self.assertIn(('Page','rehab-assessments','menu-results'),keys)
        self.assertEqual(len(manifest['states']),614)
        self.assertEqual(len(manifest['functions']),185)

if __name__=='__main__':unittest.main()

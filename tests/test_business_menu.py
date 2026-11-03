import json
import unittest
from pathlib import Path

class BusinessMenuTest(unittest.TestCase):
    def test_hierarchy_icons_and_safe_destinations(self):
        sidebar=json.loads(Path('rehab/rehab/sidebar/rehab/rehab.json').read_text(encoding='utf-8'))
        script=Path('rehab/public/js/menu_catalog.js').read_text(encoding='utf-8')
        catalog=json.loads(script.removeprefix('window.rehabMenuCatalog = ').removesuffix(';\n'))
        groups=[x for x in sidebar['items'] if x['type']=='Section Break']
        self.assertEqual(len(groups),20);self.assertEqual([g['label'] for g in groups],[g['label'] for g in catalog])
        self.assertTrue(all(x.get('icon') for x in sidebar['items']))
        links=[x for x in sidebar['items'] if x['type']=='Link'];self.assertTrue(all(x.get('child') for x in links))
        keys=[(x.get('link_type'),x.get('link_to'),x.get('route','')) for x in links]
        self.assertEqual(len(keys),len(set(keys)))
        entries={x['key']:x for group in catalog for x in group['items']}
        guides=[x for x in links if x.get('link_to') in ('rehab-menu-guide','rehab-menu-admin')]
        self.assertEqual({x['route'] for x in guides},{k for k,v in entries.items() if v['status']!='available'})
        self.assertTrue(all((x['link_to']=='rehab-menu-admin')==x['route'].startswith('g20-') for x in guides))
        self.assertTrue(all(('待完善' in x['label'] or '待建设' in x['label'] or '未启用' in x['label']) for x in guides))
        for guide in guides:
            item=entries[guide['route']]
            if item['status']=='partial':self.assertTrue(item['related'])
            else:self.assertFalse(item['related'])
        start=next(i for i,x in enumerate(sidebar['items']) if x['type']=='Section Break' and x['label']=='患者与档案')
        self.assertEqual(sidebar['items'][start+1]['label'],'康复患者档案')
        self.assertEqual(sidebar['items'][start+2]['type'],'Section Break')
        for route in ('menu-tasks','menu-implementation','menu-results'):
            self.assertIn(('Page','rehab-assessments',route),keys)

if __name__=='__main__':unittest.main()

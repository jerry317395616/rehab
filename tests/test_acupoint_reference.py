import hashlib
from collections import Counter
from pathlib import Path
import unittest

from rehab.acupoint_import_rules import parse_csv


class AcupointReferenceTests(unittest.TestCase):
    def setUp(self):
        self.file = Path(__file__).parents[1] / 'rehab/data/acupoint-reference-atlas-20261028.csv'
        self.raw = self.file.read_bytes()
        self.rows = parse_csv(self.raw.decode('utf-8'))

    def test_pinned_source_and_complete_fourteen_meridian_candidate(self):
        self.assertEqual(hashlib.sha256(self.raw).hexdigest(), '9a107d6329991e388cb8f2a84ebcfb197998ea75e81521e5734b42b2fdd210f9')
        self.assertEqual(Counter(r['entry_kind'] for r in self.rows), {'Meridian': 14, 'Body': 361})
        parents = {r['standard_code'] for r in self.rows if r['entry_kind'] == 'Meridian'}
        self.assertEqual({r['meridian_code'] for r in self.rows if r['entry_kind'] == 'Body'}, parents)
        self.assertEqual(len({(r['entry_kind'], r['standard_code']) for r in self.rows}), 375)

    def test_specific_entries_and_no_instructions_are_imported(self):
        points = {r['standard_code']: r for r in self.rows if r['entry_kind'] == 'Body'}
        self.assertEqual((points['LU-1']['entry_name'], points['LU-1']['meridian_code']), ('中府', 'LU'))
        self.assertEqual((points['ST-36']['entry_name'], points['ST-36']['pinyin']), ('足三里', 'zusanli'))
        self.assertTrue(all(not r['aliases'] for r in self.rows))
        self.assertTrue(all(set(r) == {'entry_kind','standard_code','entry_name','meridian_code','aliases','pinyin'} for r in self.rows))


if __name__ == '__main__':
    unittest.main()

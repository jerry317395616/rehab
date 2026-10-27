import hashlib
from pathlib import Path
import unittest

from rehab.acupoint_import_rules import parse_csv


class EarReferenceTests(unittest.TestCase):
    def setUp(self):
        file = Path(__file__).parents[1] / 'rehab/data/ear-reference-acuiq-20261028.csv'
        raw = file.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), 'cf4332cea8443207d94556d5912a5386d4c2987b6ef7b4f64976181fe42d458a')
        self.rows = parse_csv(raw.decode('utf-8'))

    def test_each_reference_remains_literature_qualified(self):
        self.assertEqual(len(self.rows), 17)
        for row in self.rows:
            self.assertEqual(row['entry_kind'], 'Ear')
            self.assertRegex(row['standard_code'], r'^LIT:PMC[0-9]+:[A-Z0-9]+$')
            self.assertTrue(row['aliases'])
            self.assertFalse(row['meridian_code'])

    def test_excludes_known_ambiguous_or_unverified_source_claims(self):
        codes = {row['aliases'] for row in self.rows}
        self.assertTrue({'TF4','AH6a','CO4'} <= codes)
        self.assertFalse({'TF1','TEF3','AT5','IC6','CO14','LO5'} & codes)
        points = {row['aliases']: row for row in self.rows}
        self.assertEqual(points['TF4']['entry_name'], '神門')
        self.assertEqual(points['AH6a']['standard_code'], 'LIT:PMC11668611:AH6A')


if __name__ == '__main__':
    unittest.main()

import unittest

from rehab.acupoint_import_rules import batch_digest, parse_csv

HEADER = "entry_kind,standard_code,entry_name,meridian_code,aliases,pinyin\n"
ROWS = "Body,ab1,合成体穴,m1,别名,test\nMeridian,m1,合成经络,,,test\nEar,e1,合成耳穴,,,test\n"


class ImportRulesTest(unittest.TestCase):
    def test_utf8_bom_normalization_and_meridian_can_follow_child(self):
        rows = parse_csv("\ufeff" + HEADER + ROWS)
        self.assertEqual([r["standard_code"] for r in rows], ["AB1", "M1", "E1"])
        self.assertEqual(rows[0]["meridian_code"], "M1")
        self.assertEqual(rows[0]["aliases"], "别名")

    def test_digest_covers_company_content_and_source(self):
        rows = parse_csv(HEADER + ROWS)
        original = batch_digest("a", "rights", "v1", rows)
        for altered in (batch_digest("b", "rights", "v1", rows), batch_digest("a", "rights2", "v1", rows),
                        batch_digest("a", "rights", "v2", rows), batch_digest("a", "rights", "v1", rows[:-1])):
            self.assertNotEqual(original, altered)

    def test_reject_bad_header_duplicate_invalid_kind_and_extra_cells(self):
        bad = ["wrong\n", HEADER, HEADER + "Body,a,one,,,\nBody,A,two,,,\n",
               HEADER + "Bogus,a,one,,,\n", HEADER + "Body,a,one,,,,extra\n",
               HEADER + "Meridian,a,one,parent,,\n", HEADER + "Body,?,one,,,\n",
               HEADER + 'Body,a,"unterminated,,,\n', HEADER + "Body,a,,muscle,,\n",
               HEADER + 'Ear,e,"=CMD()",,,\n']
        for data in bad:
            with self.subTest(data=data), self.assertRaises(ValueError): parse_csv(data)

    def test_bound_rows_size_and_invalid_encoding(self):
        for data in (HEADER + "Body,a,one,,,\n" * 1001, HEADER + "x" * (512 * 1024), "\ud800", HEADER + "\0"):
            with self.subTest(length=len(data)), self.assertRaises(ValueError): parse_csv(data)

    def test_quoted_commas_are_preserved(self):
        row = parse_csv(HEADER + 'Ear,e1,"合成,名称",,"别名,别名二",pin\n')[0]
        self.assertEqual(row["entry_name"], "合成,名称")
        self.assertEqual(row["aliases"], "别名,别名二")

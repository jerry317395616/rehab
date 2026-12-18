import json
import unittest

from rehab.assessment_rules import digest
from rehab.physician_note_payload import decode, encode


class TestPhysicianNotePayload(unittest.TestCase):
    def test_round_trip_preserves_clinical_text_and_html(self):
        data = {
            "html": '<h2 style="text-align:center">门诊病历</h2><table><tr><td colspan="2">甲 &amp; 乙</td></tr></table>',
            "title": r'复诊 "备注" < 3 > 2 \u003c',
            "refs": [{"body": "换行\n用量 < 10 & > 1"}],
            "identity": {"age": 0},
        }
        raw = encode(data)
        self.assertNotRegex(raw, "[<>&]")
        self.assertEqual(json.loads(raw), data)
        self.assertEqual(decode(raw, digest(data)), data)
        self.assertEqual(decode(json.dumps(data), digest(data)), data)

    def test_legacy_table_drafts_require_exact_original_digest(self):
        data = {"html": '<h2 style="text-align:center">标题</h2><td colspan="4">内容</td><p style="text-align:right">签名</p>'}
        raw = r'{"html":"<h2 style="">标题</h2><td colspan="\&quot;4\&quot;">内容</td><p style="">签名</p>"}'
        self.assertEqual(decode(raw, digest(data)), data)
        for value in (raw.replace("标题", "修改"), raw.replace("4", "2"), raw[:-1], None, "[]", "{}"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                decode(value, digest(data))
        with self.assertRaises(ValueError):
            decode(raw, digest({"html": data["html"].replace("center", "left")}))

    def test_unmodified_json_still_requires_a_matching_digest(self):
        with self.assertRaises(ValueError):
            decode(encode({"html": "1"}), digest({"html": "2"}))

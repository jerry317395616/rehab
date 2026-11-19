import unittest

from rehab.medical_template_format import SAMPLE, render_html, validated_html, verify_tokens


class TestMedicalTemplateFormat(unittest.TestCase):
    def test_preview_retains_table_and_replaces_tokens_as_text(self):
        markup, body = validated_html(
            '<h2>康复小结</h2><table><tr><td>患者姓名</td><td><b>{{patient_name}}</b></td></tr></table>'
        )
        self.assertIn("患者姓名\t{{patient_name}}", body)
        self.assertIn("<b>示例患者</b>", render_html(markup, SAMPLE))
        value = render_html(markup, {"patient_name": "<医护> & 测试"})
        self.assertIn("&lt;医护&gt; &amp; 测试", value)

    def test_unknown_and_split_placeholder_rejected(self):
        for markup in ("<p>{{unknown}}</p>", "<p>{{patient_<b>name</b>}}</p>", "<p>{{patient_name</p>"):
            with self.subTest(markup=markup), self.assertRaises(ValueError):
                validated_html(markup)
        verify_tokens("患者 {{patient}} · 文书 {{date}}")

    def test_cleans_executable_and_external_content(self):
        markup, body = validated_html(
            '<script>alert(1)</script><p onclick="alert(1)" style="text-align:center;position:fixed">正文</p>'
        )
        self.assertEqual(body, "正文")
        self.assertIn("text-align", markup)
        for unwanted in ("script", "onclick", "position"):
            self.assertNotIn(unwanted, markup)
        with self.assertRaisesRegex(ValueError, "嵌入文件"):
            validated_html('<p>正文</p><img src="https://example.invalid/patient.png">')


if __name__ == "__main__":
    unittest.main()

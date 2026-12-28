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

    def test_writer_breaks_survive_round_trip_only_for_empty_divs(self):
        marker = '<div data-page-break="true"></div>'
        raw = ('<p>{{patient_name}}</p>' + marker + '<p>第二页</p>' + marker + '<p>第三页</p>'
               '<div data-page-break="true">保留文字</div><div data-page-break="yes"></div>'
               '<p data-page-break="true">普通段落</p><div></div>'
               '<table><tr><td>' + marker + '</td></tr></table>')
        markup, _ = validated_html(raw)
        self.assertEqual(markup.count("data-page-break"), 2)
        self.assertIn("<div>保留文字</div>", markup)
        self.assertEqual(render_html(markup, SAMPLE).count(marker), 2)
        self.assertEqual(validated_html(markup)[0], markup)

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


    def test_outpatient_time_and_phase_are_not_invented(self):
        from rehab.medical_template_format import chart_values, check_fields, render_text
        raw = "{{visit_date}} {{visit_time}} {{visit_phase}}"
        fields = chart_values({"date": "2026-12-01", "time": "9:03:04.000001", "rehab_visit_type": "复诊"}, [], set())
        self.assertEqual(render_text(raw, fields), "2026-12-01 09:03 复诊")
        self.assertEqual(render_text(raw, chart_values({"time": "24:61", "rehab_visit_type": "other"}, [], set())), raw)
        with self.assertRaises(ValueError):
            check_fields(raw, "Plan")

    def test_scoped_tables_and_missing_fields(self):
        from rehab.medical_template_format import chart_values, check_fields, plain_html
        keys = {"order_table"}
        with self.assertRaises(ValueError):
            check_fields("{{order_table}}", "Treatment")
        with self.assertRaises(ValueError):
            check_fields("医嘱 {{order_table}}", "Chart")
        with self.assertRaises(ValueError):
            chart_values({}, [], keys)
        with self.assertRaises(ValueError):
            validated_html("<h1>{{order_table}}</h1>")
        fields = chart_values({"age": 0}, [{"kind": "order", "title": "<img>", "body": "A&B"},
                                           {"kind": "assessment", "title": "hidden", "body": "hidden"}], keys)
        result = render_html(plain_html("{{age}}\n{{doctor}}\n{{order_table}}"), fields)
        self.assertIn("<p>0</p>", result)
        self.assertIn("{{doctor}}", result)
        self.assertIn("<td>&lt;img&gt;</td>", result)
        self.assertIn("A&amp;B", result)
        self.assertNotIn("hidden", result)


if __name__ == "__main__":
    unittest.main()

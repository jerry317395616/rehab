"""Recognition must not convert headings, prompts or a template into completed content."""
import unittest
from rehab.outpatient_checks import omissions, visit_state


class OutpatientReviewTests(unittest.TestCase):
    def test_free_form_needs_manual_check(self):
        self.assertIn("处理意见", omissions("这是标题", False))

    def test_checklist_matches_visit_type(self):
        self.assertIn("既往史", omissions("", False))
        self.assertNotIn("既往史", omissions("", True))

    def test_text_and_table_cells(self):
        note = "主诉：合成资料\n现病史（复诊补充病情变化）\t已核实\n既往史\t无\n查体：已记录\n辅助检查：未做\n诊断：合成\n治疗及处理意见（含康复目标与计划）\t已说明"
        self.assertEqual(omissions(note, False), [])

    def test_does_not_count_the_next_section(self):
        missing = omissions("主诉：\n现病史：内容\n诊断：____\n处理意见：请填写\n医师签名：示例", False)
        self.assertTrue({"主诉","诊断","处理意见"}.issubset(missing))
        self.assertNotIn("现病史",missing)

    def test_label_subtitles_do_not_supply_missing_values(self):
        self.assertIn("主诉", omissions("主诉\n主要症状持续时间\t\n诊断：示例", False))

    def test_active_visits_and_legacy_work(self):
        self.assertEqual(visit_state(0, "Open", False, False), "waiting")
        for started, work in ((True,False),(False,True)):
            self.assertEqual(visit_state(0,"Open",started,work),"active")
        self.assertEqual(visit_state(0,"Ordered",False,False),"active")

    def test_terminal_state_wins(self):
        self.assertEqual(visit_state(1,"Open",True,True),"completed")
        self.assertEqual(visit_state(2,"Completed",True,True),"cancelled")

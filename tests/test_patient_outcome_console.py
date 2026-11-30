"""Isolated checks for the consultation binding in front of the native APIs."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType
import sys
import unittest
from unittest.mock import Mock, patch


class Row(dict):
    __getattr__ = dict.get


def passthrough(f):
    return f


class OutcomeTests(unittest.TestCase):
    def setUp(self):
        frappe = Mock()
        frappe.whitelist.return_value = passthrough
        frappe.parse_json.side_effect = lambda x: x
        frappe._dict = Row
        frappe.session.user = "physician"
        frappe.throw.side_effect = ValueError
        rehab = ModuleType("rehab")
        for n in ("assessment_api", "case_note_api", "doctor_workstation", "document_v10_api",
                  "document_v10_store", "document_v10_documents", "document_v10_signing",
                  "medical_templates", "patient_episode_api"):
            setattr(rehab, n, Mock())
        deps = {"frappe": frappe, "rehab": rehab, "rehab.screening_api": Row(atomic=passthrough),
                "rehab.clinical_v8_reports":Row(marker=Mock(return_value={"status":"Current"})),
                "rehab.protocol_api": Row(actor_lock=Mock()), "rehab.charge_access": Row(no_store=passthrough)}
        spec = spec_from_file_location("outcome_test", Path(__file__).parents[1]/"rehab/patient_outcome_console.py")
        self.api = module_from_spec(spec)
        with patch.dict(sys.modules, deps):
            spec.loader.exec_module(self.api)
        self.visit = Row(patient="P1", company="C", encounter_key="pe:E")
        self.row = Row(**self.visit, name="EP", status="Active")
        self.api.doctors.source.return_value = self.visit
        self.api.courses.read_episode.return_value = self.row, None, None
        self.api.courses.deny.side_effect = PermissionError
        self.scope = dict(patient="P1", encounter="pe:E", episode="EP", request="request-key")

    def test_check_patient_and_visit_before_returning_chart(self):
        with self.assertRaises(PermissionError):
            self.api.workspace("P2", "pe:E", "EP")
        with self.assertRaises(PermissionError):
            self.api.workspace("P1", "pe:OTHER", "EP")
        self.api.charts.records.assert_not_called()

    def test_document_cannot_be_signed_from_another_course(self):
        self.api.charts.read.return_value = Row(**self.visit, name="DOC", patient_episode="OTHER")
        with self.assertRaises(PermissionError):
            self.api.apply(dict(self.scope, action="sign_document", name="DOC", confirmed=True))
        self.api.documents.command.assert_not_called()

    def test_closed_episode_disallows_new_draft(self):
        self.row["status"] = "Closed"
        with self.assertRaises(ValueError):
            self.api.apply(dict(self.scope, action="save_summary", title="小结"))
        self.api.notes.create.assert_not_called()

    def test_template_and_edited_text_are_passed_to_native_save(self):
        self.api.apply(dict(self.scope, action="save_document", template="已发布模板",
                            content={"body":"医生核对后修改的内容"}))
        action, _, args = self.api.documents.command.call_args.args
        self.assertEqual(action, "document_save")
        self.assertEqual(args["medical_template"], "已发布模板")
        self.assertEqual(args["content"]["body"], "医生核对后修改的内容")

    def test_only_linked_note_can_be_archived(self):
        self.api.courses.selected_sources.return_value = {"sources":{"cases":[]}}
        with self.assertRaises(PermissionError):
            self.api.apply(dict(self.scope, action="archive_summary", name="FOREIGN", revision=1, confirmed=True))
        self.api.notes.archive.assert_not_called()

    def test_unsigned_or_unfinished_assessment_is_not_an_outcome(self):
        self.api.courses.source.return_value = (Row(docstatus=0, status="In Progress"),
            dict(encounter_key="pe:E", patient="P1", company="C", context_verified=True))
        self.assertIsNone(self.api.assessment_row("TASK", self.row, True))
        self.api.assessment_api._public_task.assert_not_called()

    def test_void_or_superseded_report_cannot_be_linked_as_current(self):
        self.api.courses.source.return_value = (Row(name="A", status="Completed", docstatus=1),
            dict(context_verified=True, encounter_key="pe:E"))
        for status in ("Voided", "Superseded"):
            with self.subTest(status=status):
                self.api.marker.return_value = {"status": status}
                with self.assertRaises(ValueError):
                    self.api.apply(dict(self.scope, action="link_assessment", name="A", confirmed=True))
                self.api.courses.add_source.assert_not_called()

    def test_native_archive_or_close_preserves_version_and_confirmation(self):
        self.api.courses.selected_sources.return_value={"sources":{"cases":["NOTE"]}}
        self.api.notes.get_note.return_value={"kind":"Summary"}
        self.api.apply(dict(self.scope,action="archive_summary",name="NOTE",revision=3,confirmed=True))
        self.api.notes.archive.assert_called_once_with("NOTE",3,True)
        self.api.apply(dict(self.scope,action="close",expected="rev",reason="本疗程已完成",confirmed=True))
        self.api.courses.close_episode.assert_called_once_with("EP","rev","本疗程已完成",True)

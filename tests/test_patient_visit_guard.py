"""Protect visit identity across native and console writes without changing care."""
import importlib.util
import sys
import types
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch


class Denied(Exception):pass


class Doc(dict):
    __getattr__ = dict.get
    def get_doc_before_save(self):return self.get('_before')
    def is_new(self):return self.get('_new',False)


class PatientVisitGuardTest(unittest.TestCase):
    def setUp(self):
        frappe=types.ModuleType('frappe')
        frappe.throw=Mock(side_effect=Denied)
        frappe.db=types.SimpleNamespace(sql=Mock(return_value=[]))
        utils=types.ModuleType('frappe.utils')
        utils.get_time=lambda value:datetime.strptime(str(value),'%H:%M:%S').time()
        context=patch.dict(sys.modules,{'frappe':frappe,'frappe.utils':utils})
        context.start();self.addCleanup(context.stop)
        spec=importlib.util.spec_from_file_location('visit_guard_under_test',Path(__file__).resolve().parents[1]/'rehab/patient_visit_guard.py')
        self.module=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.module)
        self.db=frappe.db

    def test_linked_source_cannot_change_patient_in_native_save(self):
        old=Doc(patient='original',company='hospital',encounter_time='09:30:00')
        doc=Doc(old,name='visit',patient='other',_before=old)
        with patch.object(self.module,'has_rehab_links',return_value=True):
            with self.assertRaises(Denied):self.module.protect(doc)

    def test_equivalent_native_time_does_not_count_as_identity_change(self):
        old=Doc(patient='patient',company='hospital',encounter_time=timedelta(hours=9,minutes=30))
        doc=Doc(old,name='visit',encounter_time='09:30:00',_before=old)
        with patch.object(self.module,'has_rehab_links',return_value=True):self.module.protect(doc)

    def test_duplicate_appointment_is_rejected_in_native_insert(self):
        self.db.sql.side_effect=[[],[['existing-visit']]]
        with self.assertRaises(Denied):self.module.protect(Doc(patient='patient',appointment='appointment',_new=True))

    def test_completed_encounter_remains_valid_for_ongoing_rehab(self):
        doc=Doc(patient_encounter='visit',patient='patient',company='hospital')
        self.db.sql.return_value=[Doc(patient='patient',company='hospital',docstatus=1)]
        self.module.lock_binding(doc)
        self.db.sql.return_value=[Doc(patient='other',company='hospital',docstatus=1)]
        with self.assertRaises(Denied):self.module.lock_binding(doc)
        self.db.sql.return_value=[Doc(patient='patient',company='hospital',docstatus=2)]
        with self.assertRaises(Denied):self.module.lock_binding(doc)


if __name__=='__main__':unittest.main()

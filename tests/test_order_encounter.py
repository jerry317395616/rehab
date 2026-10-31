import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class Record(dict):
    __getattr__ = dict.get
    __setattr__ = dict.__setitem__


class OrderEncounterTests(unittest.TestCase):
    def setUp(self):
        self.visible = True
        self.order_fields = True
        self.encounter_fields = True
        self.encounter = Record(patient='P',company='C',docstatus=0)
        self.order = Record(patient='P',company='C',care_setting='Outpatient',patient_encounter='E',inpatient_record=None)
        self.frappe = types.ModuleType('frappe')
        self.frappe.session = types.SimpleNamespace(user='doctor')
        self.frappe.PermissionError = PermissionError
        self.frappe.DoesNotExistError = KeyError
        self.frappe.db = types.SimpleNamespace(has_column=lambda *args: True)
        self.frappe.get_doc = lambda doctype,name: self.encounter
        def throw(message, exception=ValueError):raise exception(message)
        self.frappe.throw = throw
        assessment = types.ModuleType('rehab.assessment_api')
        assessment._visible_link = lambda *args: self.visible
        assessment._query_for = lambda *args: 'select permitted_encounter'
        permissions = types.ModuleType('rehab.protocol_permissions')
        permissions.fields_allowed = lambda doctype,fields,user=None: self.order_fields if doctype=='Rehab Order' else self.encounter_fields
        self.modules = {'frappe':self.frappe,'rehab.assessment_api':assessment,'rehab.protocol_permissions':permissions}
        spec = importlib.util.spec_from_file_location('order_encounter_under_test', Path(__file__).parents[1]/'rehab/order_encounter.py')
        self.module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,self.modules):spec.loader.exec_module(self.module)

    def test_identity_and_permission_are_checked_each_time(self):
        with patch.dict(sys.modules,self.modules):
            self.assertTrue(self.module.access(self.order,'doctor'))
            self.visible=False; self.assertTrue(self.module.access(self.order,'therapist'))
            self.order_fields=False; self.assertFalse(self.module.access(self.order,'therapist'))
            self.order_fields=True; self.encounter.company='OTHER'; self.assertFalse(self.module.access(self.order,'doctor'))
            self.encounter.company='C'; self.encounter.docstatus=2; self.assertFalse(self.module.access(self.order,'doctor'))

    def test_historical_unbound_order_remains_readable(self):
        self.order.patient_encounter=None
        self.visible=False
        self.assertTrue(self.module.access(self.order,'doctor'))

    def test_wrong_patient_setting_and_mixed_context_rejected(self):
        with patch.dict(sys.modules,self.modules):
            self.module.validate_binding('P','C','Outpatient','E')
            with self.assertRaises(ValueError):self.module.validate_binding('OTHER','C','Outpatient','E')
            with self.assertRaises(ValueError):self.module.validate_binding('P','C','Bedside','E')
            self.order.inpatient_record='IP';self.assertFalse(self.module.access(self.order,'doctor'))

    def test_list_query_fails_closed_without_context_fields(self):
        with patch.dict(sys.modules,self.modules):
            self.assertIn('order_pe.patient=',self.module.query('doctor'))
            self.order_fields=False
            self.assertNotIn('order_pe.patient=',self.module.query('doctor'))
            self.assertIn("=''",self.module.query('doctor'))
            self.assertEqual(self.module.query('Administrator'),'')
            self.frappe.db.has_column=lambda *args:False
            self.assertEqual(self.module.query('doctor'),'')


if __name__ == '__main__':unittest.main()

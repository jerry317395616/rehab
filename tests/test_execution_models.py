import importlib.util
from pathlib import Path
import sys,types,unittest
from unittest.mock import patch
from rehab.execution_rules import operation

class Row(dict):
    __getattr__=dict.get
    __setattr__=dict.__setitem__
    def is_new(self):return not self.get('_old')
    def get_doc_before_save(self):return self.get('_old')

class ExecutionModelTests(unittest.TestCase):
    def setUp(self):
        fake=types.ModuleType('frappe');fake.session=types.SimpleNamespace(user='therapist');fake.PermissionError=PermissionError
        def throw(message,exception=ValueError):raise exception(message)
        fake.throw=throw;doc=types.ModuleType('frappe.model.document');doc.Document=object
        spec=importlib.util.spec_from_file_location('execution_models_test',Path(__file__).parents[1]/'rehab/execution_models.py');self.m=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,{'frappe':fake,'frappe.model':types.ModuleType('frappe.model'),'frappe.model.document':doc}):spec.loader.exec_module(self.m)
    def row(self):
        r=Row(actor='therapist',status='Running',docstatus=0,actual_start='09:00',actual_location='病区12床',result='')
        r.meta=types.SimpleNamespace(fields=[types.SimpleNamespace(fieldname=k,fieldtype='Data') for k in r]);return r
    def test_direct_start_and_observation_writes_are_rejected(self):
        for cls in (self.m.TreatmentExecution,self.m.ExecutionObservation):
            with self.assertRaises(PermissionError):cls.validate(self.row())
        with operation('start'):self.m.TreatmentExecution.validate(self.row())
        with operation('observe'):self.m.ExecutionObservation.validate(self.row())
    def test_end_cannot_rewrite_start_or_actor_or_reverse_closed_status(self):
        old=self.row();r=Row(old);r._old=old;r.status='Ended';r.result='结束结果'
        with operation('end'):
            self.m.TreatmentExecution.validate(r)
            r.actual_start='09:01'
            with self.assertRaises(PermissionError):self.m.TreatmentExecution.validate(r)
            r.actual_start=old.actual_start;r.actor='other'
            with self.assertRaises(PermissionError):self.m.TreatmentExecution.validate(r)
            r.actor=old.actor;r._old=Row(old,status='Ended')
            with self.assertRaises(PermissionError):self.m.TreatmentExecution.validate(r)
    def test_observations_and_original_facts_are_retained(self):
        r=self.row();r._old=self.row()
        with operation('observe'):
            with self.assertRaises(PermissionError):self.m.ExecutionObservation.validate(r)
        for name in ('on_trash','before_rename','before_cancel','before_discard'):
            with self.assertRaises(PermissionError):getattr(self.m.TreatmentExecution,name)(r)

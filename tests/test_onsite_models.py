import importlib.util
from pathlib import Path
import sys,types,unittest
from unittest.mock import patch
from rehab.onsite_rules import operation


class OnsiteModelTests(unittest.TestCase):
    def setUp(self):
        fake=types.ModuleType('frappe');fake.session=types.SimpleNamespace(user='therapist');fake.PermissionError=PermissionError
        def throw(message,exception=ValueError):raise exception(message)
        fake.throw=throw
        document=types.ModuleType('frappe.model.document');document.Document=object
        spec=importlib.util.spec_from_file_location('onsite_models_test',Path(__file__).parents[1]/'rehab/onsite_models.py')
        module=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,{'frappe':fake,'frappe.model':types.ModuleType('frappe.model'),'frappe.model.document':document}):spec.loader.exec_module(module)
        self.model=module.TreatmentCheck

    def row(self,new=True,actor='therapist',docstatus=0):return types.SimpleNamespace(is_new=lambda:new,actor=actor,docstatus=docstatus)

    def test_generic_writes_and_overwrites_are_rejected(self):
        with self.assertRaises(PermissionError):self.model.validate(self.row())
        with operation('check'):
            self.model.validate(self.row())
            for row in (self.row(False),self.row(actor='other'),self.row(docstatus=1)):
                with self.assertRaises(PermissionError):self.model.validate(row)

    def test_deletion_cancellation_and_rename_are_rejected(self):
        for name in ('on_trash','before_rename','before_cancel','before_discard'):
            with self.assertRaises(PermissionError):getattr(self.model,name)(self.row())

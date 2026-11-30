import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class PatientProfileTests(unittest.TestCase):
    def test_profile_omits_unpermitted_and_unavailable_fields(self):
        frappe = types.ModuleType('frappe')
        frappe.whitelist = lambda *args, **kwargs: lambda fn: fn
        frappe.get_meta = lambda name: types.SimpleNamespace(has_field=lambda field: field != 'phone')
        utils = types.ModuleType('frappe.utils')
        for name in ('getdate', 'nowdate', 'get_system_timezone'):
            setattr(utils, name, lambda *args: None)
        imports = {
            'rehab.permissions': {'has_app_permission': None, 'ROLES': set(), 'is_manager': None},
            'rehab.protocol_permissions': {'fields_allowed': None},
            'rehab.inpatient_context': {'readable_document': None, 'current_admission': None},
            'rehab.clinical_api': {'_text': None, '_page': None},
            'rehab.assessment_api': {'_visible_link': None},
        }
        modules = {'frappe': frappe, 'frappe.utils': utils}
        for name, values in imports.items():
            module = types.ModuleType(name)
            module.__dict__.update(values)
            modules[name] = module
        with patch.dict(sys.modules, modules):
            path = Path(__file__).resolve().parents[1] / 'rehab' / 'patient_center_api.py'
            spec = importlib.util.spec_from_file_location('patient_center_profile_test', path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        class Patient(dict):
            def has_permission(self, permission):
                return permission == 'write'
        patient = Patient(patient_name='Patient', mobile='private-number', email='patient@example.invalid')
        module.access = lambda: None
        module.patient_doc = lambda name: patient
        module.fields_allowed = lambda doctype, fields: 'mobile' not in fields
        result = module.get_profile('patient')
        self.assertNotIn('mobile', result['groups']['contact'])
        self.assertNotIn('phone', result['groups']['contact'])
        self.assertEqual(result['groups']['contact']['email'], 'patient@example.invalid')
        self.assertNotIn('private-number', str(result))
        self.assertTrue(result['can_edit'])


if __name__ == '__main__':
    unittest.main()

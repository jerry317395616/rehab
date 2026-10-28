"""Both merged clinical features must keep patient-sensitive responses private."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class Headers(dict):
    def add(self, key, value):
        self[key] = value


class PrivateCacheHeadersTests(unittest.TestCase):
    def test_consent_and_equipment_routes_and_legacy_command(self):
        fake = types.ModuleType('frappe')
        fake.local = types.SimpleNamespace(form_dict={})
        path = Path(__file__).resolve().parents[1] / 'rehab' / 'patient_portal_guard.py'
        with patch.dict(sys.modules, {'frappe': fake}):
            spec = importlib.util.spec_from_file_location('rehab_cache_merge_test', path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            for method in ('rehab.consent_api.get_case', 'rehab.consent_patient_api.get_case',
                           'rehab.equipment_api.get_plan', 'rehab.equipment_workbench_api.get_context',
                           'rehab.quality_case_api.get_case', 'rehab.quality_data_api.get_dataset', 'rehab.quality_api.get_report',
                           'rehab.api.get_dashboard', 'rehab.api.get_order_events',
                           'rehab.clinical_api.get_patient_list', 'rehab.clinical_api.get_patient_overview',
                           'rehab.assessment_history_api.get_history', 'rehab.assessment_report_api.get_preview',
                           'rehab.future_module_api.get_private_source'):
                for prefix in ('/api/method/', '/api/v1/method/', '/api/v2/method/'):
                    response = types.SimpleNamespace(headers=Headers())
                    module.no_cache(response, types.SimpleNamespace(path=prefix + method))
                    self.assertEqual(response.headers['Cache-Control'], 'private, no-store')
                    self.assertEqual(response.headers['Vary'], 'Cookie, Authorization')
                fake.local.form_dict = {'cmd': method}
                response = types.SimpleNamespace(headers=Headers())
                module.no_cache(response, types.SimpleNamespace(path='/'))
                self.assertEqual(response.headers['Pragma'], 'no-cache')
                fake.local.form_dict = {}
            response = types.SimpleNamespace(headers=Headers())
            module.no_cache(response, types.SimpleNamespace(path='/assets/rehab/css/consent.css'))
            self.assertNotIn('Cache-Control', response.headers)

    def test_static_assets_and_other_apps_keep_their_own_cache_policy(self):
        fake = types.ModuleType('frappe')
        fake.local = types.SimpleNamespace(form_dict={})
        path = Path(__file__).resolve().parents[1] / 'rehab' / 'patient_portal_guard.py'
        with patch.dict(sys.modules, {'frappe': fake}):
            spec = importlib.util.spec_from_file_location('rehab_cache_boundary_test', path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            for path in ('/assets/rehab/css/rehab.css', '/api/method/other.rehab.api.get_dashboard',
                         '/api/method/rehabilitation.get_view'):
                response = types.SimpleNamespace(headers=Headers({'Cache-Control': 'public, max-age=3600'}))
                module.no_cache(response, types.SimpleNamespace(path=path))
                self.assertEqual(response.headers['Cache-Control'], 'public, max-age=3600')

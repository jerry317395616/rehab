"""Verify dashboard totals are derived from authorized source records."""
from datetime import date, datetime
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class Row(dict):
    __getattr__ = dict.get


class PermissionDenied(Exception):
    pass


class Missing(Exception):
    pass


class ActivityMetricsTests(unittest.TestCase):
    def setUp(self):
        self.denied, self.hidden, self.fields_denied = set(), set(), set()
        self.docs = {
            'p1': Row(name='p1', patient='patient-a', company='c', due_date=date(2026,10,27)),
            'p2': Row(name='p2', patient='patient-b', company='c', due_date=date(2026,10,28)),
            'a1': Row(name='a1', patient='patient-a', company='c', assigned_to='d1', assigned_role='Rehab Physician', submitted_at=datetime(2026,10,28,10)),
            'a2': Row(name='a2', patient='patient-b', company='c', assigned_to='d2', assigned_role='Rehab Therapist', submitted_at=datetime(2026,10,27,10)),
            'a3': Row(name='a3', patient='patient-a', company='c', assigned_to='d1', assigned_role='Rehab Physician', submitted_at=datetime(2026,10,27,10)),
            't1': Row(name='t1', patient='patient-a', company='c', start_date=date(2026,10,28)),
            't2': Row(name='t2', patient='patient-b', company='c', start_date=date(2026,10,27)),
        }
        self.buckets = {'pending':['p1','p2'], 'archived':['a1','a2','a3'], 'therapy':['t1','t2']}
        fake=types.ModuleType('frappe');fake.PermissionError=PermissionDenied;fake.DoesNotExistError=Missing
        fake.has_permission=lambda dt, action, **kw: (dt, getattr(kw.get('doc'), 'name', None)) not in self.denied and (dt,None) not in self.denied
        def get_list(dt, **kw):
            bucket='therapy' if dt=='Therapy Session' else ('pending' if kw['filters']['docstatus']==0 else 'archived')
            return [Row(name=x) for x in self.buckets[bucket][:kw['limit_page_length']]]
        fake.get_list=get_list;fake.get_doc=lambda dt,name:self.docs[name]
        utils=types.ModuleType('frappe.utils');utils.getdate=lambda value:value.date() if isinstance(value,datetime) else (date.fromisoformat(value) if isinstance(value,str) else value)
        permission=types.ModuleType('rehab.protocol_permissions');permission.fields_allowed=lambda dt,fields:dt not in self.fields_denied
        assessments=types.ModuleType('rehab.assessment_api');assessments._visible_link=lambda dt,name:(dt,name) not in self.hidden
        modules=patch.dict(sys.modules,{'frappe':fake,'frappe.utils':utils,'rehab.protocol_permissions':permission,'rehab.assessment_api':assessments})
        modules.start();self.addCleanup(modules.stop)
        spec=importlib.util.spec_from_file_location('activity_metrics_under_test',Path(__file__).parents[1]/'rehab/activity_metrics.py')
        self.module=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.module)
        self.first=date(2026,10,22);self.today=date(2026,10,28)

    def test_assessment_counts_trend_and_rank_exclude_denied_sources(self):
        self.denied.add(('Rehab Assessment Task','a3'))
        self.hidden.add(('Patient','patient-b'))
        result=self.module.assessment_activity(self.first,self.today)
        self.assertTrue(result['available']);self.assertEqual((result['pending'],result['overdue']),(1,1))
        self.assertEqual(dict(result['dates']),{'2026-10-28':1})
        self.assertEqual(result['ranking'],[{'assigned_to':'d1','completed':1}])
        self.assertEqual(result['physician'],result['ranking'])

    def test_therapy_counts_respect_document_and_company_permissions(self):
        self.denied.add(('Therapy Session','t1'))
        self.hidden.add(('Patient','patient-b'))
        result=self.module.therapy_activity(self.first,self.today)
        self.assertTrue(result['available']);self.assertEqual(dict(result['dates']),{})
        self.hidden.add(('Company','c'))
        self.denied.remove(('Therapy Session','t1'))
        self.assertEqual(dict(self.module.therapy_activity(self.first,self.today)['dates']),{})

    def test_missing_fields_and_oversized_results_are_not_zero(self):
        self.fields_denied.add('Rehab Assessment Task')
        self.assertFalse(self.module.assessment_activity(self.first,self.today)['available'])
        self.fields_denied.clear();self.module.MAX_SOURCE_ROWS=1
        result=self.module.assessment_activity(self.first,self.today)
        self.assertFalse(result['available']);self.assertIn('超过',result['reason'])
        self.assertFalse(self.module.therapy_activity(self.first,self.today)['available'])


if __name__ == '__main__':
    unittest.main()

import copy
import unittest
from rehab.transfer_diagnostic_rules import classify,issue,overlaps,ready
from rehab.transfer_rules import validate_scope


class TransferDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.task=dict(name='T1',patient='P1',company='C1',rehab_order='O1',therapy_type='PT',assigned_to='A',status='Scheduled',starts_at='2026-11-05 09:00:00',ends_at='2026-11-05 10:00:00')

    def test_every_overlap_is_marked_but_adjacent_slots_are_allowed(self):
        rows=[self.task,{**self.task,'name':'T2','starts_at':'2026-11-05 09:15:00','ends_at':'2026-11-05 09:30:00'},
              {**self.task,'name':'T3','starts_at':'2026-11-05 09:45:00','ends_at':'2026-11-05 10:15:00'},
              {**self.task,'name':'T4','starts_at':'2026-11-05 10:15:00','ends_at':'2026-11-05 10:30:00'}]
        before=copy.deepcopy(rows)
        self.assertEqual(overlaps(list(reversed(rows))),{'T1':['T2','T3'],'T2':['T1'],'T3':['T1'],'T4':[]})
        self.assertEqual(rows,before)

    def test_operational_diagnostics_preserve_source_and_time_boundaries(self):
        closed={**self.task,'name':'T2','status':'Completed','therapy_session':'S1'}
        self.assertEqual(len(validate_scope([self.task,closed],self.task,'remaining',operational=False)),2)
        with self.assertRaises(ValueError):validate_scope([self.task,closed],self.task,'remaining')
        for key in ('patient','company','rehab_order','therapy_type','assigned_to'):
            with self.subTest(key=key),self.assertRaises(ValueError):
                validate_scope([self.task,{**closed,key:'FOREIGN'}],self.task,'remaining',operational=False)
        for kwargs in ({'start':'2026-11-05 09:15:00'},{'end':'2026-11-05 09:30:00'}):
            with self.assertRaises(ValueError):validate_scope([self.task],self.task,'remaining',operational=False,**kwargs)
        with self.assertRaises(ValueError):validate_scope([self.task,self.task],self.task,'remaining',operational=False)

    def test_public_reasons_never_return_protected_error_details(self):
        for text,code in [('患者、治疗师、场地或设备已有占用，SECRET-PATIENT-88','OCCUPANCY'),
                          ('已核验班次 SECRET-STAFF','SHIFT'),('未知错误 SECRET-ORDER','CONSTRAINT')]:
            with self.subTest(code=code):
                result=classify(ValueError(text));self.assertEqual(result,issue(code));self.assertNotIn('SECRET',str(result))
        public=issue('ACCESS');public['message']='changed';self.assertNotEqual(issue('ACCESS')['message'],'changed')

    def test_only_complete_nonempty_passed_range_is_ready(self):
        self.assertFalse(ready([]));self.assertTrue(ready([{'issues':[]}]))
        self.assertFalse(ready([{'issues':[]},{'issues':[issue('PENDING')]}]))

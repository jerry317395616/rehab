import copy,unittest
from rehab.transfer_rules import validate_scope,task_snapshot,source_matches,operation,action,source_scope,reading

class TransferScopeTests(unittest.TestCase):
    def setUp(self):
        self.t=dict(name='T1',modified='2026-11-04 10:00:00',patient='P1',company='C1',rehab_order='O1',therapy_type='PT',assigned_to='A',status='Accepted',starts_at='2026-11-05 09:00:00',ends_at='2026-11-05 09:30:00')
        self.next={**self.t,'name':'T2','starts_at':'2026-11-06 09:00:00','ends_at':'2026-11-06 09:30:00'}
    def test_single_cannot_expand_or_duplicate_scope(self):
        for rows in ([],[self.t,self.next],[self.t,self.t],[self.next]):
            with self.assertRaises(ValueError):validate_scope(rows,self.t,'single')
        self.assertEqual(validate_scope([self.t],self.t,'single'),[self.t])
    def test_future_scope_keeps_exact_patient_order_project_and_owner(self):
        self.assertEqual(len(validate_scope([self.t,self.next],self.t,'remaining')),2)
        for key in ('patient','company','rehab_order','therapy_type','assigned_to'):
            with self.subTest(key=key),self.assertRaises(ValueError):validate_scope([self.t,{**self.next,key:'OTHER'}],self.t,'remaining')
    def test_time_boundary_completed_native_and_overlap_are_not_silently_skipped(self):
        for change in ({'status':'Completed'},{'native_appointment':'AP1'},{'therapy_session':'S1'},{'starts_at':'2026-11-05 09:15:00','ends_at':'2026-11-05 09:45:00'}):
            with self.subTest(change=change),self.assertRaises(ValueError):validate_scope([self.t,{**self.next,**change}],self.t,'remaining')
        with self.assertRaises(ValueError):validate_scope([self.t,self.next],self.t,'remaining',end='2026-11-06 09:00:00')
        with self.assertRaises(ValueError):validate_scope([self.t],self.t,'remaining',start='2026-11-05 10:00:00')
    def test_every_original_task_version_and_source_fact_is_bound(self):
        snap={'tasks':[task_snapshot(self.t),task_snapshot(self.next)]}
        self.assertTrue(source_matches(snap,[self.next,self.t]))
        for key in ('assigned_to','modified','starts_at','status','room','accepted_by','execution_schema','patient','rehab_order'):
            with self.subTest(key=key):self.assertFalse(source_matches(snap,[{**self.t,key:'CHANGED'},self.next]))
        self.assertFalse(source_matches(snap,[self.t]))
    def test_scope_check_does_not_mutate_facts_and_operation_always_clears(self):
        before=copy.deepcopy(self.t);validate_scope([self.t],self.t,'single');self.assertEqual(before,self.t)
        with self.assertRaises(RuntimeError):
            with operation('one'):
                self.assertEqual(action(),'one');raise RuntimeError()
        self.assertIsNone(action())
    def test_source_scope_never_crosses_actor_and_always_closes_on_error(self):
        with self.assertRaises(RuntimeError):
            with source_scope('receiver','P1','C1','O1',['T1']):
                self.assertEqual(reading('receiver')['tasks'],('T1',))
                self.assertIsNone(reading('other'))
                raise RuntimeError()
        self.assertIsNone(reading('receiver'))

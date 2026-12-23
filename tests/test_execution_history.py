from copy import deepcopy
from datetime import datetime,timedelta,date
import importlib.util,json,sys,types,unittest
from pathlib import Path
from unittest.mock import patch
from rehab.execution_history_rules import run_period,native_interval,match_native,unique_runs,HistoryError
from rehab.onsite_rules import canonical,digest
from rehab.execution_rules import SCHEMA
from rehab.cross_order_rules import normalize,validate

class Row(dict):
    __getattr__=dict.get
    __setattr__=dict.__setitem__

def fixture(state='Ended',end='2026-11-04 09:50:00',task_state='Accepted'):
    task=Row(name='T',rehab_order='O',patient='P',company='C',therapy_type='PT',assigned_to='actor',accepted_at='2026-11-04 08:59:00',status=task_state,
        starts_at='2026-11-04 09:00:00',ends_at='2026-11-04 09:30:00',room='R',equipment=None,therapy_session=None)
    context=dict(schema='onsite-check-v1',task=dict(task,status='Accepted'),episode=dict(name='E'),encounter='ip:V',order=dict(name='O'),patient=dict(name='P'))
    run=Row(name='RUN',schema_version=SCHEMA,treatment_task='T',patient='P',company='C',rehab_order='O',actor='actor',episode='E',encounter_key='ip:V',
        status=state,actual_start='2026-11-04 09:05:00',actual_end=end,identity_check='I',risk_check='K',context_digest=digest(context),snapshot_json=canonical(dict(context=context)))
    return task,run

class ExecutionHistoryTests(unittest.TestCase):
    def test_only_bound_fixed_session_can_use_a_verified_extension(self):
        from rehab.execution_history_rules import matches_checked_extension
        task, run = fixture(end='2026-11-04 09:35:00.123456')
        task.execution_schema = SCHEMA
        session = Row(rehab_treatment_task='T', start_date='2026-11-04', start_time='09:05:00.123456', duration=30)
        run.actual_start = '2026-11-04 09:05:00.123456'
        rule = dict(duration_min=30, duration_max=30)
        now = datetime(2026, 11, 4, 10)
        matches = lambda: matches_checked_extension(task, run, session, rule, now)
        self.assertFalse(matches())
        run.snapshot_json = canonical(dict(json.loads(run.snapshot_json), projected_end=run.actual_end))
        self.assertTrue(matches())
        for row, key, value in [(task,'execution_schema',None), (session,'rehab_treatment_task','U'),
                                (session,'duration',31), (session,'start_time','09:05:00'),
                                (run,'actual_end','2026-11-04 09:36:00'), (run,'actor','other'),
                                (run,'status','Interrupted'), (rule,'duration_min',20),
                                (task,'native_appointment','N'), (task,'rehab_group_session','G')]:
            with patch.dict(row, {key:value}):
                self.assertFalse(matches(), key)

    def test_fixed_projection_preserves_facts_and_reserves_full_dose(self):
        from rehab.execution_rules import projected_finish
        task, run = fixture('Running', None)
        start = datetime.fromisoformat(run.actual_start)
        rule = dict(duration_min=30, duration_max=30)
        self.assertEqual(projected_finish(task, rule, start + timedelta(microseconds=1)),
                         start + timedelta(minutes=30, microseconds=1))
        end = projected_finish(task, rule, start)
        run.snapshot_json = canonical(dict(json.loads(run.snapshot_json), projected_end=str(end)))
        self.assertEqual(run_period(task, run, start)['end'], end)
        self.assertEqual(run_period(task, run, end + timedelta(minutes=1))['end'], end + timedelta(minutes=1))
        run.status = 'Ended'
        run.actual_end = start + timedelta(minutes=29)
        self.assertEqual(run_period(task, run, end)['end'], run.actual_end)
        self.assertEqual(task.ends_at, '2026-11-04 09:30:00')

    def test_projection_refuses_uncoordinated_moves_and_preserves_flexible_slots(self):
        from rehab.execution_rules import projected_finish
        task, run = fixture('Running', None)
        start = datetime.fromisoformat(run.actual_start)
        rule = dict(duration_min=30, duration_max=30)
        self.assertEqual(projected_finish(task, None, start), datetime.fromisoformat(task.ends_at))
        self.assertEqual(projected_finish(task, dict(rule, duration_min=10), start), datetime.fromisoformat(task.ends_at))
        for key in ('rehab_group_session', 'native_appointment'):
            with self.assertRaises(ValueError):
                projected_finish(dict(task, **{key: 'other'}), rule, start)
        with self.assertRaises(ValueError):
            projected_finish(task, rule, datetime.fromisoformat(task.ends_at))
        with self.assertRaises(ValueError):
            projected_finish(dict(task, ends_at='2026-11-04 09:40:00'), rule, start)
        with self.assertRaises(ValueError):
            projected_finish(dict(task, starts_at='2026-11-04 23:20', ends_at='2026-11-04 23:50'),
                             rule, datetime.fromisoformat('2026-11-04 23:31'))

    def test_actual_overrun_replaces_plan_for_minimum_gap(self):
        t,r=fixture();period=run_period(t,r,datetime(2026,11,4,12));self.assertEqual(period['end'],datetime(2026,11,4,9,50));self.assertFalse(period['open'])
        policy=normalize(dict(schema='rehab-cross-order-limit-v1',company='C',title='TEST only',therapy_types=['PT','OT'],period_kind='Calendar',period_days=1,period_limit=2,gap_minutes=15,valid_from='2026-11-01',valid_to='2026-12-31',review_due_on='2026-12-31',basis='TEST explicit rule, not a clinical recommendation',history_scope='LocalOnly'))
        history=[dict(key='actual',therapy_type='PT',**period)]
        proposal=dict(key='next',therapy_type='OT',start=datetime(2026,11,4,10),end=datetime(2026,11,4,10,30))
        with self.assertRaises(ValueError):validate(policy,history,[proposal])
        proposal.update(start=datetime(2026,11,4,10,5),end=datetime(2026,11,4,10,35));validate(policy,history,[proposal])

    def test_open_end_is_not_fabricated_as_actual_finish(self):
        t,r=fixture('Running',None);p=run_period(t,r,datetime(2026,11,4,9,40));self.assertEqual(p['end'],datetime(2026,11,4,9,40));self.assertIsNone(p['actual_end']);self.assertTrue(p['open'])
        p=run_period(t,r,datetime(2026,11,4,9,10));self.assertEqual(p['end'],datetime(2026,11,4,9,30));self.assertIsNone(p['actual_end'])

    def test_interrupted_and_closed_partial_facts_do_not_disappear(self):
        t,r=fixture('Interrupted','2026-11-04 09:12:00','Not Completed');p=run_period(t,r,datetime(2026,11,4,12));self.assertTrue(p['interrupted']);self.assertEqual(p['end'],datetime(2026,11,4,9,12))
        with self.assertRaises(HistoryError):match_native(p,Row(start_date='2026-11-04',start_time='09:05',duration=7))

    def test_corrupt_identity_digest_plan_and_future_or_missing_end_are_rejected(self):
        t,r=fixture()
        for field,value in [('patient','other'),('company','other'),('rehab_order','other'),('actor','other'),('episode','other'),('context_digest','0'*64),('actual_end',None),('actual_end','2026-11-04 13:00:00'),('schema_version','unknown')]:
            with self.subTest(field=field),self.assertRaises(HistoryError):run_period(t,dict(r,**{field:value}),datetime(2026,11,4,12))
        with self.assertRaises(HistoryError):run_period(dict(t,ends_at='2026-11-04 10:00'),r,datetime(2026,11,4,12))
        with self.assertRaises(HistoryError):unique_runs([r,r])
        with self.assertRaises(HistoryError):run_period(t,dict(r,status='Running'),datetime(2026,11,4,12))

    def test_native_float_precision9_rounds_to_source_microseconds(self):
        row=Row(start_date='2026-11-04',start_time='9:05:00.123456',duration='5.616666667')
        start,end=native_interval(row);self.assertEqual(start,datetime(2026,11,4,9,5,0,123456));self.assertEqual(end-start,timedelta(minutes=5,seconds=37))
        for duration in ('nan','inf',0,-1,'not-a-number'):
            with self.assertRaises(HistoryError):native_interval(dict(row,duration=duration))

class LedgerCoalescingTests(unittest.TestCase):
    def setUp(self):
        fake=types.ModuleType('frappe')
        def throw(message,*args,**kwargs):raise ValueError(message)
        fake.throw=throw;utils=types.ModuleType('frappe.utils');utils.get_datetime=lambda v:v if isinstance(v,datetime) else datetime.fromisoformat(str(v));utils.getdate=lambda v:date.fromisoformat(str(v)[:10])
        history=types.ModuleType('rehab.execution_history');history.TASK_FIELDS='unused';history.native_interval=native_interval;history.match_native=match_native;history.checked=lambda fn,*args:fn(*args)
        policies=types.ModuleType('rehab.cross_order_policies');policies.current_segments=lambda c:[]
        writes=types.ModuleType('rehab.scheduling_writes');writes.controlled_write=lambda fn:fn
        self.patch=patch.dict(sys.modules,{'frappe':fake,'frappe.utils':utils,'rehab.execution_history':history,'rehab.cross_order_policies':policies,'rehab.scheduling_writes':writes});self.patch.start()
        self.mods=[]
        for name in ('prescription_policy','cross_order_runtime'):
            spec=importlib.util.spec_from_file_location('history_test_'+name,Path(__file__).parents[1]/'rehab'/f'{name}.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);self.mods.append(m)
    def tearDown(self):self.patch.stop()
    def ledgers(self,task,run,sessions):
        periods={task.name:run_period(task,run,datetime(2026,11,4,12))}
        for i,m in enumerate(self.mods):
            ledger=m.Ledger.__new__(m.Ledger);ledger.periods=periods
            if i:ledger.patient='P';ledger.patients={'P'};ledger.company='C';ledger.projects={'PT'};ledger.tasks={task.name:task};ledger.sessions={s.name:s for s in sessions}
            else:ledger.tasks=[task];ledger.sessions=sessions
            yield ledger
    def test_one_physical_event_before_and_after_native_submission(self):
        task,run=fixture()
        for docstatus in (0,1):
            s=Row(name='N',rehab_treatment_task='T',patient='P',company='C',therapy_type='PT',rehab_order='O',docstatus=docstatus,start_date='2026-11-04',start_time='09:05',duration=45)
            for ledger in self.ledgers(task,run,[s]):
                rows=ledger.occurrences();self.assertEqual(len(rows),1);self.assertEqual(rows[0]['end'],datetime(2026,11,4,9,50));self.assertEqual(rows[0]['source'],'actual-execution');self.assertEqual(ledger.occurrences('T'),[])
    def test_duplicate_native_or_conflicting_native_interval_never_becomes_two_events(self):
        task,run=fixture();s=Row(name='N',rehab_treatment_task='T',patient='P',company='C',therapy_type='PT',rehab_order='O',docstatus=1,start_date='2026-11-04',start_time='09:05',duration=30)
        for ledger in self.ledgers(task,run,[s]):
            with self.assertRaises(ValueError):ledger.occurrences()
        s.duration=45
        for ledger in self.ledgers(task,run,[s,Row(s,name='N2')]):
            with self.assertRaises(ValueError):ledger.occurrences()
    def test_partial_event_survives_task_not_completed_without_native_record(self):
        t,r=fixture('Interrupted','2026-11-04 09:12:00','Not Completed')
        for ledger in self.ledgers(t,r,[]):
            rows=ledger.occurrences();self.assertEqual(len(rows),1);self.assertTrue(rows[0]['interrupted'])

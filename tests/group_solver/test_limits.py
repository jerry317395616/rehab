"""Real pinned CP-SAT tests; run separately in the optimizer runtime."""
import copy,itertools,unittest
from rehab.solver_cli import solve

MINUTE=60000000
DAY=1440*MINUTE


def model(two=True,horizon=2880):
    p=dict(schema='rehab-solver-v1',horizon=horizon,grid=30,seconds=5,time_weight=1,load_weight=0,staff={'t0':dict(capacity=horizon*60,baseline=0)},jobs=[])
    for i in range(2 if two else 1):
        p['jobs'].append(dict(id='j'+str(i),patient='p0',order='o'+str(i),duration=30,earliest=0,priority=1,ordinal=1,daily_limit=2,gap_days=0,gap_minutes=0,
            variants=[dict(id='v'+str(i),therapist='t0',room='r'+str(i),equipment=None,starts=[[0,horizon-30]])]))
    p['group_limits']={'g0':dict(schema='rehab-group-limits-v1',orders=['o0','o1'] if two else ['o0'],period_kind='Rolling',period_days=1,period_limit=1,anchor_phase_days=0,gap_minutes=0,active_start_us=0,active_end_us=horizon*MINUTE,review_end_us=horizon*MINUTE,history=[])}
    return p


class SharedSolver(unittest.TestCase):
    def test_two_orders_share_calendar_limit_and_find_later_day(self):
        p=model();p['group_limits']['g0']['period_kind']='Calendar';result=solve(p)
        self.assertIn(result['status'],('OPTIMAL','FEASIBLE'));self.assertEqual(sorted(a['start'] for a in result['assignments']),[0,1440])

    def test_existing_excess_only_blocks_windows_containing_new_service(self):
        p=model(False);p['group_limits']['g0']['history']=[dict(start_us=-60*MINUTE,end_us=-45*MINUTE),dict(start_us=-30*MINUTE,end_us=-15*MINUTE)]
        result=solve(p);self.assertIn(result['status'],('OPTIMAL','FEASIBLE'));self.assertEqual(result['assignments'][0]['start'],1410)

    def test_microsecond_half_open_boundary_is_not_rounded_away(self):
        for delta,expected in ((0,'OPTIMAL'),(1,'INFEASIBLE')):
            p=model(False);p['jobs'][0]['variants'][0]['starts']=[[0,0]];p['group_limits']['g0']['history']=[dict(start_us=-DAY+delta,end_us=-DAY+MINUTE+delta)]
            self.assertEqual(solve(p)['status'],expected)

    def test_rule_activation_and_stop_are_exact(self):
        for at,expected in ((0,'OPTIMAL'),(30,'INFEASIBLE'),(90,'OPTIMAL')):
            p=model(False,180);p['jobs'][0]['variants'][0]['starts']=[[at,at]];rule=p['group_limits']['g0'];rule.update(period_limit=0,active_start_us=30*MINUTE,active_end_us=90*MINUTE)
            self.assertEqual(solve(p)['status'],expected)

    def test_expired_review_cannot_be_escaped_by_scheduling_later(self):
        p=model(False,180);p['jobs'][0]['variants'][0]['starts']=[[60,120]];p['group_limits']['g0']['review_end_us']=60*MINUTE
        self.assertEqual(solve(p)['status'],'INFEASIBLE')

    def test_long_history_interval_cannot_hide_behind_a_shorter_one(self):
        p=model(False,240);p['jobs'][0]['variants'][0]['starts']=[[60,150]];p['group_limits']['g0'].update(period_limit=20,gap_minutes=30,history=[dict(start_us=-60*MINUTE,end_us=120*MINUTE),dict(start_us=0,end_us=30*MINUTE)])
        result=solve(p);self.assertIn(result['status'],('OPTIMAL','FEASIBLE'));self.assertEqual(result['assignments'][0]['start'],150)

    def test_groups_cannot_mix_patient_aliases(self):
        p=model();p['jobs'][1]['patient']='p1'
        with self.assertRaises(ValueError):solve(p)

    def test_conditional_rolling_matches_independent_window_enumeration(self):
        for a,b in itertools.product((0,30,1410,1440,1470),repeat=2):
            p=model();p['group_limits']['g0']['period_limit']=2;p['group_limits']['g0']['history']=[dict(start_us=-30*MINUTE,end_us=-15*MINUTE)]
            p['jobs'][0]['variants'][0]['starts']=[[a,a]];p['jobs'][1]['variants'][0]['starts']=[[b,b]]
            starts=[-30,a,b];expected=abs(a-b)>=30
            for edge in starts:
                inside=[s for s in starts if edge<=s<edge+1440]
                if any(edge<=s<edge+1440 for s in (a,b)) and len(inside)>2:expected=False
            with self.subTest(a=a,b=b):self.assertEqual(solve(p)['status'] in ('OPTIMAL','FEASIBLE'),expected)


if __name__=='__main__':unittest.main()

import unittest
from datetime import datetime
from rehab.assignment_rules import selected, matches, domains

def row(revision=1,at='2026-10-28 09:07:00',**values):
    return dict(revision=revision,effective_from=at,action='Set',assigned_to='B',team_mode='Keep',**values)

class AssignmentRuleTests(unittest.TestCase):
    def test_exact_start_boundary_and_keep_team(self):
        rows=[row()]
        self.assertIsNone(selected(rows,'2026-10-28 09:06:59'))
        self.assertTrue(matches(rows,'A',None,'2026-10-28 09:06:59'))
        self.assertFalse(matches(rows,'A',None,'2026-10-28 09:07:00'))
        self.assertTrue(matches(rows,'B','any-team','2026-10-28 09:07:00'))

    def test_latest_revision_applies_only_in_its_window(self):
        rows=[row(),{**row(2,'2026-10-28 10:00:00'),'assigned_to':'C'}]
        self.assertEqual(selected(rows,'2026-10-28 09:59:59')['assigned_to'],'B')
        self.assertEqual(selected(rows,'2026-10-28 10:00:00')['assigned_to'],'C')
        rows.append({**row(3,'2026-10-28 08:00:00'),'action':'Clear'})
        self.assertIsNone(selected(rows,'2026-10-28 10:00:00'))

    def test_fixed_team_and_explicit_individual(self):
        rows=[{**row(),'team_mode':'Fixed','therapy_team':'TEAM'}]
        self.assertFalse(matches(rows,'B',None,'2026-10-28 10:00'))
        self.assertTrue(matches(rows,'B','TEAM','2026-10-28 10:00'))
        rows[0]['therapy_team']=None
        self.assertTrue(matches(rows,'B','','2026-10-28 10:00'))

    def test_solver_domains_split_at_next_legal_grid_start(self):
        anchor=datetime(2026,10,28,9)
        rows=[row()]
        self.assertEqual(domains(rows,[[0,60]],anchor,15,'A',None),[[0,0]])
        self.assertEqual(domains(rows,[[0,60]],anchor,15,'B',None),[[0,60]])
        self.assertEqual(domains(rows,[[15,60]],anchor,15,'A',None),[])

    def test_clear_then_new_future_rule_and_disjoint_domains(self):
        rows=[row(),{**row(2,'2026-10-28 09:30:00'),'action':'Clear'},
              {**row(3,'2026-10-28 09:45:00'),'assigned_to':'C'}]
        self.assertEqual(domains(rows,[[0,60]],datetime(2026,10,28,9),15,'A',None),[[0,0],[30,30]])
        self.assertEqual(domains([],[[0,15],[45,60]],datetime(2026,10,28,9),15,'A',None),[[0,15],[45,60]])

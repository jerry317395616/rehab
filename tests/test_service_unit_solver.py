"""Execute against the pinned local OR-Tools runtime when it is available."""
import copy
import importlib.util
import unittest


@unittest.skipUnless(importlib.util.find_spec('ortools'), 'requires the dedicated pinned OR-Tools runtime')
class ServiceUnitSolverTests(unittest.TestCase):
    def model(self):
        value={'schema':'rehab-solver-v1','horizon':120,'grid':15,'seconds':5,'time_weight':1,'load_weight':0,
          'staff':{'t1':{'capacity':7200,'baseline':0},'t2':{'capacity':7200,'baseline':0}},
          'jobs':[],'units':{'u0':{'capacity':1,'busy':[]}}}
        for i in (1,2):
            value['jobs'].append({'id':'j'+str(i),'patient':'p'+str(i),'order':'o'+str(i),'duration':30,'earliest':0,
              'priority':1,'ordinal':1,'daily_limit':1,'gap_days':0,'gap_minutes':0,
              'variants':[{'id':'v'+str(i),'therapist':'t'+str(i),'room':'r'+str(i),'equipment':None,'unit':'u0','starts':[[0,0]]}]})
        return value

    def test_shared_capacity_and_existing_occupancy(self):
        from rehab.solver_cli import solve
        model=self.model();self.assertEqual(solve(model)['status'],'INFEASIBLE')
        model['units']['u0']['capacity']=2
        self.assertIn(solve(model)['status'],('OPTIMAL','FEASIBLE'))
        model['units']['u0']['busy']=[[0,30,1]]
        for job in model['jobs']:job['variants'][0]['starts']=[[0,30]]
        result=solve(model);self.assertIn(result['status'],('OPTIMAL','FEASIBLE'))
        self.assertEqual(sorted(x['start'] for x in result['assignments']),[0,30])

    def test_invalid_unit_and_overlapping_compressed_segments_fail(self):
        from rehab.solver_cli import solve
        model=self.model();bad=copy.deepcopy(model);bad['jobs'][0]['variants'][0]['unit']='unknown'
        with self.assertRaises(ValueError):solve(bad)
        model['units']['u0']['busy']=[[0,30,1],[15,45,1]]
        with self.assertRaises(ValueError):solve(model)

    def test_selected_appointment_consumes_existing_capacity_exactly_once(self):
        from rehab.solver_cli import solve
        model=self.model();model['jobs']=model['jobs'][:1];model['staff']['t1']['baseline']=1800
        model['units']['u0']['busy']=[[0,30,1]]
        model['appointments']={'a0':{'patient':'p1','therapist':'t1','unit':'u0','start':0,'end':30}}
        model['jobs'][0]['variants'][0]['appointment']='a0'
        result=solve(model);self.assertIn(result['status'],('OPTIMAL','FEASIBLE'))
        self.assertEqual(result['assignments'][0]['start'],0)
        bad=copy.deepcopy(model);bad['appointments']['a0']['patient']='p2'
        with self.assertRaises(ValueError):solve(bad)
        bad=copy.deepcopy(model);bad['units']['u0']['busy']=[]
        with self.assertRaises(ValueError):solve(bad)

    def test_selected_appointment_is_mandatory_and_cannot_be_used_twice(self):
        from rehab.solver_cli import solve
        model=self.model();model['units']['u0']['capacity']=2;model['units']['u0']['busy']=[[0,30,1]]
        model['appointments']={'a0':{'patient':'p1','therapist':'t1','unit':'u0','start':0,'end':30}}
        model['jobs'][0]['variants'][0]['appointment']='a0'
        model['jobs'][1]['variants'][0]['starts']=[[30,30]]
        result=solve(model);self.assertIn(result['status'],('OPTIMAL','FEASIBLE'))
        self.assertEqual(sorted(x['start'] for x in result['assignments']),[0,30])
        model['jobs'][0]['variants'][0].pop('appointment')
        self.assertEqual(solve(model)['status'],'INFEASIBLE')

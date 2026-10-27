import copy,unittest
from datetime import date
from rehab.optimization_rules import policy,requests


class OptimizationRequestTests(unittest.TestCase):
    def setUp(self):
        self.policy={'starts_on':'2026-10-25','ends_on':'2026-11-07','daily_start':'08:00','daily_end':'18:00','weekdays':list(range(7))}
        self.row={'rehab_order':'order-a','duration':30,'risk_digest':'a'*64,'risk_acknowledged':1}

    def test_policy_cannot_backdate_cross_midnight_or_exceed_fourteen_days(self):
        for values in ({'starts_on':'2026-10-24'},{'ends_on':'2026-11-08'},{'daily_end':'07:00'},{'daily_end':'18:00:01'},{'daily_start':'08:00+04:00'}):
            with self.subTest(values=values),self.assertRaises(ValueError):policy({**self.policy,**values},date(2026,10,25))

    def test_objective_is_explicit_and_unknown_fields_are_rejected(self):
        self.assertEqual(policy({**self.policy,'mode':'Balanced'},date(2026,10,25))['load_weight'],1)
        for values in ({'mode':'Custom','time_weight':0,'load_weight':0},{'clinical_notes':'unexpected'},{'seconds':16},{'grid':7}):
            with self.subTest(values=values),self.assertRaises(ValueError):policy({**self.policy,**values},date(2026,10,25))

    def test_duplicate_orders_stale_risk_or_unacknowledged_notes_are_rejected(self):
        with self.assertRaises(ValueError):requests([self.row,self.row])
        for values in ({'risk_digest':'stale'},{'risk_acknowledged':0},{'duration':0},{'extra':'unexpected'}):
            with self.subTest(values=values),self.assertRaises(ValueError):requests([{**self.row,**values}])

    def test_team_and_equipment_choices_require_explicit_modes(self):
        for values in ({'team':'a'},{'equipment':['a']},{'assignment_mode':'Unknown'}):
            with self.subTest(values=values),self.assertRaises(ValueError):requests([{**self.row,**values}])
        value=requests([{**self.row,'assignment_mode':'Team','team':'a','equipment':['e','e'],'need_equipment':1}])[0]
        self.assertEqual(value['equipment'],['e']);self.assertEqual(value['team'],'a')

    def test_total_jobs_are_bounded_without_partial_request_truncation(self):
        rows=[{**self.row,'rehab_order':f'order-{i}','count':20} for i in range(6)]
        with self.assertRaises(ValueError):requests(rows)
        self.assertEqual(sum(r['count'] for r in requests(rows[:5])),100)

    def test_recurrence_limits_are_explicit_and_bounded(self):
        for values in ({'daily_limit':0},{'gap_days':14},{'gap_minutes':-1},{'rooms':['r']*31}):
            with self.subTest(values=values),self.assertRaises(ValueError):requests([{**self.row,**values}])

    def test_explicit_appointments_are_bounded_and_unique_across_orders(self):
        normalized=requests([{**self.row,'count':2,'native_appointments':['b','a']}])[0]
        self.assertEqual(normalized['native_appointments'],['a','b'])
        self.assertNotIn('native_appointments',requests([self.row])[0])
        with self.assertRaises(ValueError):requests([{**self.row,'count':2,'native_appointments':['a','a']}])
        with self.assertRaises(ValueError):requests([{**self.row,'native_appointments':['a','b']}])
        with self.assertRaises(ValueError):requests([{**self.row,'native_appointments':['a']},{**self.row,'rehab_order':'order-b','native_appointments':['a']}])

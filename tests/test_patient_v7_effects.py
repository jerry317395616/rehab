import unittest
from collections import deque
from types import SimpleNamespace
from rehab.patient_v7_effects import snapshot,restore

class Callbacks:
    def __init__(self):self._functions=deque()
    def add(self,function):self._functions.append(function)
    def reset(self):self._functions.clear()

class FailedClinicalRowEffectsTest(unittest.TestCase):
    def test_rolled_back_row_never_announces_a_nonexistent_task(self):
        db=SimpleNamespace(**{key:Callbacks() for key in ('before_commit','after_commit','before_rollback','after_rollback')})
        sent=[];db.after_commit.add(lambda:sent.append('successful previous case'))
        local=SimpleNamespace(_realtime_log=[{'task':'persisted-task'}]);before=snapshot(db,local)
        db.after_commit.add(lambda:sent.append('rolled-back clinical task'))
        local._realtime_log.append({'task':'rolled-back-task'})
        restore(before,local)
        for callback in db.after_commit._functions:callback()
        self.assertEqual(sent,['successful previous case'])
        self.assertEqual(local._realtime_log,[{'task':'persisted-task'}])

    def test_empty_failed_row_restores_empty_transaction_effects(self):
        db=SimpleNamespace(after_commit=Callbacks());local=SimpleNamespace();before=snapshot(db,local)
        db.after_commit.add(lambda:None);local._realtime_log=[{'task':'not committed'}]
        restore(before,local)
        self.assertEqual(list(db.after_commit._functions),[]);self.assertFalse(hasattr(local,'_realtime_log'))

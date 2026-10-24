import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch


class Deadlock(Exception): pass
class Timeout(Exception): pass
class Validation(Exception): pass


class SchedulingWriteTests(unittest.TestCase):
    def setUp(self):
        self.rollback=Mock()
        def throw(message,kind):raise kind(message)
        fake=types.SimpleNamespace(db=types.SimpleNamespace(rollback=self.rollback),throw=throw,ValidationError=Validation)
        errors=types.SimpleNamespace(QueryDeadlockError=Deadlock,QueryTimeoutError=Timeout)
        spec=importlib.util.spec_from_file_location('_scheduling_writes',Path(__file__).parents[1]/'rehab/scheduling_writes.py')
        self.module=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,{'frappe':fake,'frappe.exceptions':errors}):spec.loader.exec_module(self.module)

    def test_deadlock_rolls_back_entire_request_and_asks_for_explicit_retry(self):
        for kind in (Deadlock,Timeout):
            with self.subTest(kind=kind):
                self.rollback.reset_mock()
                def failing(name):raise kind('database detail must not escape')
                with self.assertRaisesRegex(Validation,'未保存.*刷新任务后重试'):
                    self.module.controlled_write(failing)('task')
                self.rollback.assert_called_once_with()

    def test_success_is_not_committed_or_retried_by_wrapper(self):
        target=Mock(return_value={'task':'saved'})
        self.assertEqual(self.module.controlled_write(target)('task'),{'task':'saved'})
        target.assert_called_once_with('task');self.rollback.assert_not_called()

    def test_permission_and_business_errors_keep_their_original_meaning(self):
        for error in (PermissionError('denied'),ValueError('invalid')):
            def failing():raise error
            with self.assertRaises(type(error)):self.module.controlled_write(failing)()
        self.rollback.assert_not_called()

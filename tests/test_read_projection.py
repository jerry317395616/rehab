"""Read lifetime boundaries; native permissions also run on the isolated site."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class Callbacks:
    def __init__(self):
        self.callbacks = []

    def add(self, callback):
        self.callbacks.append(callback)

    def run(self):
        callbacks, self.callbacks = self.callbacks, []
        for callback in callbacks:
            callback()


class ReadProjectionTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).parents[1] / 'rehab/read_projection.py'
        spec = importlib.util.spec_from_file_location('_projection_under_test', path)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.reads = self.documents = self.permissions = self.ordinary_calls = 0
        self.predicate = 'original'
        self.allowed = self.document_allowed = True
        self.current = False
        self.hooks = {
            'has_permission': {'*': ['erpnext.stock.doctype.company_restriction.company_restriction.has_inherited_permission']},
            'permission_query_conditions': {'*': ['erpnext.stock.doctype.company_restriction.company_restriction.get_inherited_permission_query_conditions']}}
        self.record = dict(name='A', current_value=1)
        self.controller = type('Document', (), {})
        self.db = self.database()
        self.frappe = types.ModuleType('frappe')
        self.frappe.local = types.SimpleNamespace(db=self.db)
        self.frappe.PermissionError = PermissionError
        self.frappe.get_meta = lambda dt: types.SimpleNamespace(issingle=False, is_virtual=False)
        self.frappe.get_hooks = lambda hook: self.hooks.get(hook, {})
        self.frappe.get_list = self.get_list
        self.frappe.get_doc = self.get_doc
        self.frappe.has_permission = self.has_permission
        base = types.ModuleType('frappe.model.base_document')
        base.get_controller = lambda dt: self.controller
        document = types.ModuleType('frappe.model.document')
        document.Document = self.controller
        current = types.ModuleType('rehab.insurance_current')
        current.using_current = lambda: self.current
        self.controller.load_from_db = lambda doc: None
        self.modules = patch.dict(sys.modules, {'frappe': self.frappe,
            'frappe.model.base_document': base, 'frappe.model.document': document,
            'rehab.insurance_current': current})
        self.modules.start()
        self.addCleanup(self.modules.stop)

    def database(self, isolation='REPEATABLE-READ'):
        return types.SimpleNamespace(transaction_writes=0, db_type='mariadb', _conn=object(),
            after_commit=Callbacks(), after_rollback=Callbacks(), sql=lambda sql: [(isolation,)])

    def get_list(self, dt, **kwargs):
        predicate = self.predicate
        def run(**kwargs):
            self.reads += 1
            return [dict(name='A')] if self.allowed else []
        return types.SimpleNamespace(get_sql=lambda: predicate, run=run)

    def get_doc(self, dt, name):
        self.documents += 1
        return dict(self.record)

    def has_permission(self, dt, action, **kwargs):
        self.permissions += 1
        return self.document_allowed

    def ordinary(self):
        self.ordinary_calls += 1
        return 'ordinary'

    def linked(self, user='doctor', dt='Patient'):
        return self.module.linked(dt, 'A', user, self.ordinary)

    def test_outside_projection_uses_ordinary_reader(self):
        self.assertEqual(self.linked(), 'ordinary')
        self.assertEqual(self.reads, 0)

    def test_duplicate_reads_still_run_document_permission_every_time(self):
        with self.module.projection() as scope:
            self.assertTrue(self.linked())
            self.document_allowed = False
            self.assertFalse(self.linked())
            self.assertEqual((self.reads, self.documents, self.permissions), (1, 1, 2))
            self.assertEqual(scope.hits, 1)
        self.assertFalse(scope.values)

    def test_actor_and_current_native_query_are_part_of_identity(self):
        with self.module.projection():
            self.assertTrue(self.linked())
            self.assertTrue(self.linked(user='auditor'))
            self.predicate = 'restricted'
            self.allowed = False
            self.assertFalse(self.linked())
            self.assertEqual(self.reads, 3)

    def test_write_and_zero_write_commit_or_rollback_invalidate_reads(self):
        with self.module.projection():
            self.assertTrue(self.linked())
            self.db.transaction_writes += 1
            self.assertTrue(self.linked())
            self.db.transaction_writes = 0
            self.db.after_commit.run()
            self.assertTrue(self.linked())
            # Same zero counter cannot hide a later transaction boundary.
            self.db.after_rollback.run()
            self.assertTrue(self.linked())
            self.assertEqual(self.reads, 4)

    def test_connection_change_discards_previous_snapshot(self):
        with self.module.projection():
            self.assertTrue(self.linked())
            self.frappe.local.db = self.database()
            self.allowed = False
            self.assertFalse(self.linked())
            self.assertEqual(self.reads, 2)

    def test_reconnected_physical_connection_does_not_borrow_old_snapshot(self):
        with self.module.projection():
            self.assertTrue(self.linked())
            self.db._conn = object()
            self.allowed = False
            self.assertFalse(self.linked())
            self.assertEqual(self.reads, 2)

    def test_nested_scopes_share_then_cleanup_after_exception(self):
        with self.assertRaisesRegex(ValueError, 'failed'):
            with self.module.projection() as outer:
                self.assertTrue(self.linked())
                with self.module.projection() as inner:
                    self.assertIs(inner, outer)
                    self.assertTrue(self.linked())
                raise ValueError('failed')
        self.assertFalse(outer.values)
        self.assertIsNone(self.module._scope.get())
        with self.module.projection():
            self.assertTrue(self.linked())
        self.assertEqual(self.reads, 2)

    def test_unknown_permission_hook_or_loader_uses_ordinary_reader(self):
        with self.module.projection():
            self.hooks['has_permission'] = {'Patient': ['another_app.permission']}
            self.assertEqual(self.linked(), 'ordinary')
            self.hooks['has_permission'] = {'*': ['another_app.global_permission']}
            self.assertEqual(self.linked(), 'ordinary')
            self.hooks.clear()
            self.hooks['permission_query_conditions'] = {'*': ['another_app.global_query']}
            self.assertEqual(self.linked(), 'ordinary')
            self.hooks.clear()
            self.controller = type('CustomPatient', (self.controller,), {'load_from_db': lambda doc: None})
            self.assertEqual(self.linked(), 'ordinary')
            self.assertEqual(self.linked(dt='Rehab Order'), 'ordinary')
        self.assertEqual(self.reads, 0)

    def test_current_locked_reader_and_non_repeatable_database_fall_back(self):
        with self.module.projection():
            self.current = True
            self.assertEqual(self.linked(), 'ordinary')
            self.current = False
            self.frappe.local.db = self.database('READ-COMMITTED')
            self.assertEqual(self.linked(), 'ordinary')
            self.frappe.local.db = self.database()
            self.frappe.local.db.db_type = 'postgres'
            self.assertEqual(self.linked(), 'ordinary')
        self.assertEqual(self.reads, 0)

    def test_full_bound_changes_reuse_only_and_never_truncates_results(self):
        self.module.MAX_ENTRIES = 1
        with self.module.projection() as scope:
            self.assertTrue(self.linked())
            self.assertTrue(self.linked(user='other'))
            self.assertTrue(self.linked(user='other'))
            self.assertEqual(len(scope.values), 1)
            self.assertEqual(self.reads, 3)

    def test_native_query_permission_error_is_denied(self):
        def deny(*args, **kwargs):
            raise PermissionError('revoked')
        with self.module.projection():
            self.assertTrue(self.linked())
            self.frappe.get_list = deny
            self.assertFalse(self.linked())


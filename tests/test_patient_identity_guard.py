"""Identity changes must not make an unrevoked patient grant live again."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class Database:
    def __init__(self, *, current='old', patient_grants=False, target_grants=False, duplicate=False):
        self.current = current
        self.patient_grants = patient_grants
        self.target_grants = target_grants
        self.duplicate = duplicate
        self.calls = []

    def table_exists(self, doctype):
        return doctype == 'Rehab Patient Access'

    def sql(self, query, values, as_dict=False):
        self.calls.append(query)
        if query.startswith('select user_id'):
            return [types.SimpleNamespace(user_id=self.current)]
        if 'tabRehab Patient Access' in query:
            return [('grant',)] if (self.patient_grants if 'where patient=' in query else self.target_grants) else []
        if 'tabPatient' in query:
            return [('other',)] if self.duplicate else []
        return [('user',)]


class IdentityGuardTests(unittest.TestCase):
    def guard(self, db, before='old', after='new'):
        fake = types.ModuleType('frappe')
        fake.db = db
        fake.get_roles = lambda _: ['Rehab Patient Portal']
        def reject(message):
            raise ValueError(message)
        fake.throw = reject
        path = Path(__file__).resolve().parents[1] / 'rehab' / 'patient_portal_guard.py'
        with patch.dict(sys.modules, {'frappe': fake}):
            spec = importlib.util.spec_from_file_location('identity_guard_test', path)
            module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        doc = types.SimpleNamespace(name='patient', user_id=after,
                                    get_doc_before_save=lambda: types.SimpleNamespace(user_id=before))
        module.validate_patient(doc)

    def test_unrevoked_patient_grant_blocks_unlink(self):
        with self.assertRaises(ValueError):
            self.guard(Database(patient_grants=True), after=None)

    def test_unrevoked_target_grant_blocks_rebinding(self):
        with self.assertRaises(ValueError):
            self.guard(Database(target_grants=True))

    def test_duplicate_native_patient_binding_is_rejected(self):
        with self.assertRaises(ValueError):
            self.guard(Database(duplicate=True))

    def test_stale_source_is_rejected(self):
        with self.assertRaises(ValueError):
            self.guard(Database(current='changed'))

    def test_revoked_grants_allow_binding_with_current_reads(self):
        db = Database(); self.guard(db)
        self.assertTrue(any('tabRehab Patient Access' in q and 'for update nowait' in q for q in db.calls))
        self.assertTrue(any('tabPatient' in q and 'for update nowait' in q for q in db.calls))


if __name__ == '__main__':
    unittest.main()

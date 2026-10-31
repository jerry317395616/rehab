import importlib.util
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch
from rehab.patient_episode_rules import EPISODE,LINK,EVENT,episode_operation,source_digest,active_key


class Record(dict):
    __getattr__=dict.get
    __setattr__=dict.__setitem__
    def get_doc_before_save(self):return self.get('_old')


class PatientEpisodeModelTests(unittest.TestCase):
    def setUp(self):
        fake=types.ModuleType('frappe');fake.session=types.SimpleNamespace(user='doctor')
        fake.PermissionError=PermissionError
        def throw(message,exception=ValueError):raise exception(message)
        fake.throw=throw
        parent=types.ModuleType('frappe.model');document=types.ModuleType('frappe.model.document');document.Document=object
        spec=importlib.util.spec_from_file_location('patient_episode_models_test',Path(__file__).parents[1]/'rehab/patient_episode_models.py')
        self.module=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,{'frappe':fake,'frappe.model':parent,'frappe.model.document':document}):spec.loader.exec_module(self.module)
        self.model=self.module.PatientEpisodeDocument
        Record.guard=lambda row:self.model.guard(row)

    def link(self,basis='NeedsReview'):
        identity=dict(section='orders',doctype='Rehab Order',name='O',patient='P',company='C',encounter_key='',context_verified=True)
        value=Record(doctype=LINK,docstatus=0,episode='EP',patient='P',company='C',section='orders',source_name='O',
            source_json=json.dumps(identity,ensure_ascii=False,sort_keys=True,separators=(',',':')),source_digest=source_digest(identity),
            match_basis=basis,status='Pending' if basis=='NeedsReview' else 'Active',evidence='identified at hospital',
            created_by='doctor',created_at='2026-10-31',reviewed_by=None,reviewed_at=None,active_key=None)
        if basis=='Matched':value.update(reviewed_by='doctor',reviewed_at='2026-10-31',active_key=active_key(identity))
        value.meta=types.SimpleNamespace(fields=[types.SimpleNamespace(fieldname=k) for k in value if k!='meta'])
        return value

    def test_direct_write_is_rejected(self):
        with self.assertRaises(PermissionError):self.model.validate(self.link())

    def test_unlinked_historical_source_requires_pending_review_and_evidence(self):
        with episode_operation('link_create'):
            row=self.link();self.model.validate(row)
            row.status='Active'
            with self.assertRaises(ValueError):self.model.validate(row)
            row=self.link();row.evidence=''
            with self.assertRaises(ValueError):self.model.validate(row)

    def test_self_review_and_forged_active_key_are_rejected(self):
        old=self.link();identity=json.loads(old.source_json)
        new=Record(old);new.meta=old.meta;new._old=old;new.status='Active';new.reviewed_by='doctor';new.reviewed_at='2026-10-31';new.review_note='confirmed';new.active_key=active_key(identity)
        with episode_operation('link_review'):
            with self.assertRaises(ValueError):self.model.validate(new)
        direct=self.link('Matched');direct.active_key='forged'
        with episode_operation('link_create'):
            with self.assertRaises(ValueError):self.model.validate(direct)

    def test_episode_identity_cannot_be_changed_when_closing(self):
        old=Record(doctype=EPISODE,docstatus=0,patient='P',company='C',encounter_key='pe:E',status='Active',opened_by='doctor',opened_at='2026-10-31')
        old.meta=types.SimpleNamespace(fields=[types.SimpleNamespace(fieldname=k) for k in old if k!='meta'])
        new=Record(old);new.meta=old.meta;new._old=old;new.status='Closed';new.closed_by='doctor';new.closed_at='2026-10-31';new.close_reason='complete';new.patient='other'
        with episode_operation('episode_close'):
            with self.assertRaises(PermissionError):self.model.validate(new)

    def test_event_cannot_be_rewritten(self):
        event=Record(doctype=EVENT,docstatus=0,actor='doctor',event_time='2026-10-31',action='Opened',_old=Record(name='old'))
        with episode_operation('event'):
            with self.assertRaises(PermissionError):self.model.validate(event)


if __name__=='__main__':unittest.main()

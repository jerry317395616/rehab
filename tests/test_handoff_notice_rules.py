import unittest
from rehab.handoff_notice_rules import select_route,route_key,notice_key,notice_digest,writing,writing_digest

class HandoffNoticeRulesTests(unittest.TestCase):
    def setUp(self):
        self.default=dict(name='D',company='C',department='DEP',therapy_team=None,lead='LEAD',enabled=1,valid_from='2026-11-01',valid_to=None)
        self.team={**self.default,'name':'T','therapy_team':'TEAM','lead':'TEAM_LEAD'}
    def test_exact_team_overrides_department_without_other_scope(self):
        rows=[self.default,self.team]
        self.assertEqual(select_route(rows,'C','DEP','TEAM','2026-11-04')['lead'],'TEAM_LEAD')
        self.assertEqual(select_route(rows,'C','DEP','OTHER','2026-11-04')['lead'],'LEAD')
        self.assertIsNone(select_route(rows,'OTHER','DEP','TEAM','2026-11-04'))
        self.assertIsNone(select_route(rows,'C','OTHER','TEAM','2026-11-04'))
    def test_disabled_future_and_expired_do_not_override_current_default(self):
        for changes in ({'enabled':0},{'valid_from':'2026-11-05'},{'valid_to':'2026-11-03'}):
            self.assertEqual(select_route([self.default,{**self.team,**changes}],'C','DEP','TEAM','2026-11-04')['lead'],'LEAD')
        self.assertEqual(select_route([{**self.team,'valid_to':'2026-11-04'}],'C','DEP','TEAM','2026-11-04')['lead'],'TEAM_LEAD')
    def test_duplicate_live_scope_is_error_not_arbitrary_lead(self):
        with self.assertRaises(ValueError):select_route([self.team,{**self.team,'name':'DUP'}],'C','DEP','TEAM','2026-11-04')
    def test_stable_keys_distinguish_company_department_team_recipient_and_event(self):
        self.assertEqual(route_key('C','DEP'),route_key('C','DEP',''))
        self.assertEqual(len({route_key('C','DEP'),route_key('C','DEP','TEAM'),route_key('OTHER','DEP'),route_key('C','OTHER')}),4)
        self.assertEqual(len({notice_key('R',None,'A'),notice_key('R',None,'B'),notice_key('R','D','A'),notice_key('OTHER',None,'A')}),4)
    def test_notice_integrity_binds_target_roles_routes_event_source_and_recorder(self):
        d=dict(transfer_request='R',transfer_decision=None,event='Pending',recipient='A',recipient_roles_json='["TeamLead"]',routing_json='[]',source_digest='S',actor='U',notice_key='K')
        for field in d:
            with self.subTest(field=field):self.assertNotEqual(notice_digest(d),notice_digest({**d,field:'CHANGED'}))
    def test_append_context_always_restores_nested_actor_free_digest(self):
        with writing('one'):
            with self.assertRaises(RuntimeError):
                with writing('two'):
                    self.assertEqual(writing_digest(),'two');raise RuntimeError()
            self.assertEqual(writing_digest(),'one')
        self.assertIsNone(writing_digest())

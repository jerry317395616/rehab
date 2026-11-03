from datetime import datetime,timedelta
from copy import deepcopy
import unittest
from rehab.onsite_rules import digest,fresh,identity_matches,risk_ack


class OnsiteRulesTests(unittest.TestCase):
    def test_patient_visit_task_and_episode_all_must_match(self):
        expected=dict(patient='P',encounter='ip:V',task='T',episode='E')
        self.assertTrue(identity_matches(expected,'P','ip:V','T','E'))
        for i in range(4):
            args=['P','ip:V','T','E'];args[i]='other'
            self.assertFalse(identity_matches(expected,*args))
            args[i]='';self.assertFalse(identity_matches(expected,*args))

    def test_checks_expire_and_never_transfer_to_another_actor_or_source(self):
        now=datetime(2026,11,4,9);context=dict(task='T',visit='V',episode='E',order_version='v1')
        check=dict(kind='Identity',actor='therapist',context_digest=digest(context),checked_at=now,expires_at=now+timedelta(minutes=15))
        self.assertTrue(fresh(check,context,'therapist',now,'Identity'))
        class FrappeDocumentLike:
            def get(self,key):return check.get(key)
        self.assertTrue(fresh(FrappeDocumentLike(),context,'therapist',now,'Identity'))
        self.assertFalse(fresh(check,context,'therapist',now+timedelta(minutes=15),'Identity'))
        self.assertFalse(fresh(check,context,'other',now,'Identity'))
        self.assertFalse(fresh(check,dict(context,order_version='v2'),'therapist',now,'Identity'))
        self.assertFalse(fresh(dict(check,checked_at=now+timedelta(seconds=1)),context,'therapist',now,'Identity'))
        self.assertFalse(fresh(dict(check,kind='Mismatch'),context,'therapist',now,'Identity'))
        self.assertFalse(fresh(dict(check,expires_at='bad'),context,'therapist',now,'Identity'))

    def test_risk_requires_exact_unique_items_and_clear_onsite_state(self):
        risk=dict(disposition='Precautions',checks=[dict(key='fall',result='Precaution'),dict(key='skin',result='Clear')])
        risk_ack(risk,['fall','skin'],True)
        for keys in ([],['fall'],['fall','fall'],['fall','skin','extra'],None):
            with self.assertRaises(ValueError):risk_ack(risk,keys,True)
        for clear in (False,0,'yes',None):
            with self.assertRaises(ValueError):risk_ack(risk,['fall','skin'],clear)
        for result in ('Unknown','Contraindicated'):
            blocked=deepcopy(risk);blocked['checks'][0]['result']=result
            with self.assertRaises(ValueError):risk_ack(blocked,['fall','skin'],True)
        with self.assertRaises(ValueError):risk_ack(dict(risk,disposition='Do Not Treat'),['fall','skin'],True)

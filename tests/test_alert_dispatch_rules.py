import unittest
from datetime import datetime,timedelta,timezone
from rehab.alert_dispatch_rules import fair_work,timing,heartbeat


class DispatchRules(unittest.TestCase):
    def test_notice_is_not_starved_by_identity_backlog(self):
        self.assertEqual(list(fair_work(['n1','n2'],['v1','v2','v3'])),[('delivery','n1'),('verification','v1'),('delivery','n2'),('verification','v2'),('verification','v3')])

    def test_every_input_is_processed_once_without_filling_missing_side(self):
        for a,b in (([],[]),([],['v']),(['n'],[])):
            values=list(fair_work(a,b));self.assertEqual(len(values),len(a)+len(b));self.assertEqual([v for k,v in values if k=='delivery'],a);self.assertEqual([v for k,v in values if k=='verification'],b)

    def test_waiting_uses_current_check_and_distinguishes_readiness(self):
        start=datetime(2026,10,29,12);r=timing(start,start,'Waiting Configuration',start+timedelta(seconds=31),True)
        self.assertEqual((r['basis'],r['seconds'],r['ready'],r['over_30_seconds']),('queue_to_check',31,True,True))
        self.assertFalse(timing(start,start,'Waiting Configuration',start,False)['ready'])

    def test_acceptance_duration_is_not_current_age_or_delivery_proof(self):
        start=datetime(2026,10,29,12);r=timing(start,start+timedelta(seconds=9),'Accepted',start+timedelta(days=1))
        self.assertEqual((r['seconds'],r['basis'],r['ready']),(9,'queue_to_state',None));self.assertFalse(r['is_delivery_proof']);self.assertFalse(r['is_read_proof'])

    def test_in_progress_attempt_age_keeps_growing_after_claim(self):
        start=datetime(2026,10,29,12);r=timing(start,start+timedelta(seconds=1),'Sending',start+timedelta(seconds=31))
        self.assertEqual((r['basis'],r['seconds'],r['ready'],r['over_30_seconds']),('queue_to_check',31,None,True))

    def test_exact_threshold_does_not_round_up_into_timely(self):
        start=datetime(2026,10,29)
        self.assertFalse(timing(start,start,'Waiting Configuration',start+timedelta(seconds=30))['over_30_seconds'])
        self.assertTrue(timing(start,start,'Waiting Configuration',start+timedelta(seconds=30,microseconds=1))['over_30_seconds'])

    def test_invalid_or_reversed_clock_has_no_invented_zero(self):
        start=datetime(2026,10,29)
        for created,changed,now in ((None,start,start),('bad',start,start),(start,start-timedelta(seconds=1),start),(start,start,start-timedelta(seconds=1)),(start.replace(tzinfo=timezone.utc),start,start)):
            self.assertEqual(timing(created,changed,'Accepted',now),dict(available=False,reason='unverifiable_time'))

    def test_site_time_strings_and_microseconds_are_preserved(self):
        r=timing('2026-10-29 12:00:00.000001','2026-10-29 12:00:02.000002','Accepted','2026-10-29 13:00:00')
        self.assertEqual(r['seconds'],2.000001)

    def test_fresh_heartbeat_retains_only_bounded_public_fields(self):
        self.assertEqual(heartbeat(dict(version=1,state='Running',at=100,secret='not forwarded'),105),dict(available=True,state='Running',at=100))

    def test_missing_stale_future_or_malformed_heartbeat_is_unverified(self):
        for value in (None,{},dict(version=1,state='Running',at=54),dict(version=1,state='Running',at=101),dict(version=1,state='Running',at=float('nan')),dict(version=1,state='Completed',at=True),dict(version=1,state='private arbitrary detail',at=100)):
            self.assertEqual(heartbeat(value,100),dict(available=False,state='Unverified'))


if __name__=='__main__':unittest.main()

import unittest
from datetime import datetime,timedelta
from rehab.cross_order_rules import normalize,validate,segments,SCHEMA


def policy(**changes):
    return normalize({**dict(schema=SCHEMA,company='Hospital',title='Explicit test limits',therapy_types=['B','A'],period_kind='Rolling',period_days=1,period_limit=2,gap_minutes=0,valid_from='2026-10-01',valid_to='2026-12-31',review_due_on='2026-12-31',basis='Explicit synthetic test rule, not a clinical dose',history_scope='LocalOnly'),**changes})


def event(key,day,hour=9,project='A',duration=30,microsecond=0):
    at=datetime(2026,10,1)+timedelta(days=day,hours=hour,microseconds=microsecond)
    return dict(key=key,start=at,end=at+timedelta(minutes=duration),therapy_type=project)


class SharedLimits(unittest.TestCase):
    def test_definition_is_explicit_and_canonical(self):
        p=policy();self.assertEqual(p['therapy_types'],['A','B']);self.assertEqual(normalize(p),p)
        for k in p:
            v=dict(p);v.pop(k)
            with self.subTest(k=k),self.assertRaises(ValueError):normalize(v)

    def test_bad_numbers_and_external_completeness_cannot_be_invented(self):
        for k,v in (('period_limit',True),('period_limit',-1),('period_days',0),('gap_minutes',-1),('history_scope','AllHIS'),('therapy_types',['A','A']),('review_due_on','2027-01-01')):
            p=policy();p[k]=v
            with self.subTest(k=k),self.assertRaises(ValueError):normalize(p)

    def test_two_orders_and_two_projects_share_the_same_window(self):
        h=[event('old_order_a',1,9),event('old_order_b',1,10,project='B')]
        with self.assertRaises(ValueError):validate(policy(),h,[event('new_order',1,11)])

    def test_period_boundary_is_exactly_half_open(self):
        h=[event('a',0,9)]
        validate(policy(period_limit=1),h,[event('b',1,9)])
        with self.assertRaises(ValueError):validate(policy(period_limit=1),h,[event('b',1,8.5)])

    def test_old_excess_does_not_poison_a_later_valid_window(self):
        h=[event('a',0,9),event('b',0,10)]
        validate(policy(period_limit=1),h,[event('c',2,9)])

    def test_window_starting_in_history_can_contain_a_proposal(self):
        h=[event('a',1,8),event('b',1,10)]
        with self.assertRaises(ValueError):validate(policy(),h,[event('c',1,9)])

    def test_other_new_proposals_contribute_even_outside_validity(self):
        p=policy(valid_from='2026-10-02',period_limit=1)
        with self.assertRaises(ValueError):validate(p,[],[event('a',0,23.5),event('b',1,1)])

    def test_unaffected_projects_and_dates_do_not_activate_the_rule(self):
        validate(policy(period_limit=0),[],[event('a',1,9,project='C')])
        validate(policy(valid_from='2026-10-05',period_limit=0),[],[event('a',1,9)])

    def test_calendar_uses_policy_anchor_across_leap_day(self):
        p=policy(valid_from='2028-02-28',valid_to='2028-03-03',review_due_on='2028-03-03',period_kind='Calendar',period_days=2,period_limit=1)
        a=dict(key='a',therapy_type='A',start=datetime(2028,2,29,23),end=datetime(2028,2,29,23,30))
        b=dict(key='b',therapy_type='B',start=datetime(2028,3,1,0),end=datetime(2028,3,1,0,30))
        validate(p,[a],[b])

    def test_minimum_gap_is_end_to_start(self):
        p=policy(gap_minutes=30);h=[event('a',1,9)]
        validate(p,h,[event('b',1,10)])
        with self.assertRaises(ValueError):validate(p,h,[event('b',1,10,microsecond=-1)])

    def test_long_nonadjacent_interval_is_not_missed(self):
        h=[event('a',1,9,duration=180),event('b',1,10,duration=10)]
        with self.assertRaises(ValueError):validate(policy(period_limit=10),h,[event('c',1,11)])

    def test_same_key_cannot_be_double_counted_or_silently_deduplicated(self):
        with self.assertRaises(ValueError):validate(policy(),[event('a',1,9)],[event('a',1,10)])

    def test_new_version_and_stop_do_not_retroactively_rewrite_old_service(self):
        a=dict(family='f',version=1,value=policy(),published_at='2026-10-01 08:00:00',withdrawn_at=None)
        b=dict(family='f',version=2,value=policy(period_limit=1),published_at='2026-10-02 15:00:00',withdrawn_at='2026-10-03 10:00:00')
        values=segments([b,a]);self.assertEqual([(r['version'],str(r['active_from']),str(r['active_to'])) for r in values],[(1,'2026-10-01 08:00:00','2026-10-02 15:00:00'),(2,'2026-10-02 15:00:00','2026-10-03 10:00:00')])

    def test_rule_publication_is_exact_and_does_not_apply_before_it(self):
        validate(policy(period_limit=0),[],[event('a',1,9)],active_from='2026-10-02 10:00:00',active_to='2026-10-03 10:00:00')
        with self.assertRaises(ValueError):validate(policy(period_limit=0),[],[event('a',1,10)],active_from='2026-10-02 10:00:00',active_to='2026-10-03 10:00:00')

    def test_future_service_after_review_due_is_blocked(self):
        with self.assertRaises(ValueError):validate(policy(review_due_on='2026-10-02'),[],[event('a',2,9)])


if __name__=='__main__':unittest.main()

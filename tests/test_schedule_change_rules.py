import unittest
from rehab.schedule_change_rules import booking_chain,change_action,mutation,mutating,seal,BOOKING,CHANGE

class BookingRulesTests(unittest.TestCase):
 def test_booking_digest_survives_datetime_database_roundtrip(self):
  from datetime import datetime
  class Doc(dict):
   doctype=BOOKING
  left=Doc(recorded_at=datetime(2026,11,5,10,20,30,123456),treatment_task='T1',source_json='{}')
  right=Doc(left,recorded_at='2026-11-05 10:20:30.123456')
  self.assertEqual(seal(left),seal(right))
 def test_optional_select_default_is_stable_across_frappe_insert(self):
  class Doc(dict):doctype=CHANGE
  self.assertEqual(seal(Doc(action='Reschedule',next_step=None)),seal(Doc(action='Reschedule',next_step='')))
 def test_history_is_single_complete_chain_independent_of_query_order(self):
  rows=[dict(name='new',previous_booking='old'),dict(name='old',previous_booking=None),dict(name='cancel',previous_booking='new')]
  self.assertEqual([r['name'] for r in booking_chain(rows)],['old','new','cancel'])
  self.assertEqual(booking_chain([]),[])
 def test_fork_missing_predecessor_cycle_and_unbounded_history_fail_closed(self):
  for rows in ([dict(name='a'),dict(name='b')],[dict(name='a',previous_booking='missing')],
               [dict(name='a'),dict(name='b',previous_booking='a'),dict(name='c',previous_booking='a')],
               [dict(name='a'),dict(name='b',previous_booking='c'),dict(name='c',previous_booking='b')],
               [dict(name=str(i),previous_booking=str(i-1) if i else None) for i in range(1001)]):
   with self.subTest(rows=rows[:3]),self.assertRaises(ValueError):booking_chain(rows)
 def test_cancellation_requires_explicit_followup_and_does_not_stop_order(self):
  for value in ('Replan','MedicalReview','NoFurther'):self.assertEqual(change_action('Cancel',value),'Cancel')
  for action,next_step in (('Cancel',None),('Cancel','StopOrder'),('Reschedule','Replan'),('unknown',None)):
   with self.assertRaises(ValueError):change_action(action,next_step)
 def test_internal_mutation_context_cannot_cross_actor_task_action_and_clears(self):
  self.assertFalse(mutating('A','T','cancel'))
  with self.assertRaises(RuntimeError):
   with mutation('A','T','cancel'):
    self.assertTrue(mutating('A','T','cancel'))
    for args in [('B','T','cancel'),('A','U','cancel'),('A','T','reschedule')]:self.assertFalse(mutating(*args))
    raise RuntimeError()
  self.assertFalse(mutating('A','T','cancel'))

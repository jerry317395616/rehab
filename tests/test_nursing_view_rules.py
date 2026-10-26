import unittest
from rehab.nursing_view_rules import task_state,check_result

class NursingViewRulesTests(unittest.TestCase):
    def task(self,**changes):return dict(status='Verified',requires_execution=1,checked_at='2026-10-26 09:00:00',identity_checked=1,project_checked=1,frequency_checked=1,**changes)
    def test_unchecked_zero_flags_are_not_mismatch(self):
        self.assertEqual(task_state(dict(status='Assigned',identity_checked=0),[]),'verify');self.assertEqual(check_result([0,0,0],None),'待明确核对')
    def test_verified_only_is_not_actual_completion(self):
        self.assertEqual(task_state(self.task(),[]),'execution')
    def test_check_only_has_separate_completion(self):
        t=self.task();t['requires_execution']=0;self.assertEqual(task_state(t,[]),'checked')
    def test_explicit_mismatch_is_separate(self):
        t=self.task();t.update(status='Mismatch',frequency_checked=0);self.assertEqual(task_state(t,[]),'mismatch')
    def test_draft_is_not_complete(self):
        self.assertEqual(task_state(self.task(),[dict(status='Draft',docstatus=0)]),'draft')
    def test_real_completion_requires_matching_submitted_record(self):
        t=self.task();t.update(status='Completed',completed_by='nurse',completed_at='2026-10-26 09:25:00');r=dict(status='Submitted',docstatus=1,recorded_by='nurse',actual_end=t['completed_at']);self.assertEqual(task_state(t,[r]),'completed');r['actual_end']='2026-10-26 09:24:00';self.assertEqual(task_state(t,[r]),'unknown')
    def test_incomplete_or_duplicate_source_is_unknown(self):
        self.assertEqual(task_state(self.task(),[],False),'unknown');self.assertEqual(task_state(self.task(),[dict(status='Draft',docstatus=0)]*2),'unknown')
    def test_invalid_archive_state_is_unknown(self):
        self.assertEqual(task_state(self.task(),[dict(status='Submitted',docstatus=0)]),'unknown');self.assertEqual(task_state(self.task(),[dict(status='Submitted',docstatus=1)]),'unknown')
    def test_cancelled_draft_does_not_block_new_record(self):
        self.assertEqual(task_state(self.task(),[dict(status='Cancelled',docstatus=0)]),'execution')
    def test_closed_and_corrupt_check_states_are_not_ready(self):
        self.assertEqual(task_state(dict(status='Cancelled'),[]),'cancelled');self.assertEqual(task_state(dict(status='Not Completed'),[]),'not_completed');t=self.task();t['checked_at']=None;self.assertEqual(task_state(t,[]),'unknown')

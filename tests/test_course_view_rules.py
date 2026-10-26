import unittest
from rehab.course_view_rules import node_state,close_blockers,nrs_delta


class CourseViewRulesTests(unittest.TestCase):
    def node(self,stage='Interim',number=4):return dict(stage=stage,session_number=number)
    def test_milestone_is_based_on_closed_treatment_count(self):
        self.assertEqual(node_state('Active',2,self.node(),[])['state'],'waiting')
        self.assertTrue(node_state('Active',3,self.node(),[])['ready'])
        self.assertEqual(node_state('Active',4,self.node(),[])['state'],'missed')
    def test_initial_and_final_are_different_boundaries(self):
        self.assertTrue(node_state('Active',0,self.node('Initial',1),[])['ready'])
        self.assertFalse(node_state('Active',5,self.node('Final',6),[])['ready'])
        self.assertTrue(node_state('Active',6,self.node('Final',6),[])['ready'])
    def test_archive_and_cancel_are_distinguished(self):
        self.assertEqual(node_state('Active',3,self.node(),[dict(status='Submitted',docstatus=1)])['state'],'archived')
        self.assertTrue(node_state('Active',3,self.node(),[dict(status='Cancelled',docstatus=0)])['ready'])
    def test_incomplete_or_invalid_source_is_unknown(self):
        for records in ([dict(status='Submitted',docstatus=0)],[dict(status='Draft',docstatus=2)],[dict(status='Draft',docstatus=0)]*2):
            self.assertEqual(node_state('Active',3,self.node(),records)['state'],'unknown')
        self.assertEqual(node_state('Active',None,self.node(),[])['state'],'unknown')
        self.assertEqual(node_state('Active',3,self.node(),[],False)['state'],'unknown')
    def test_closed_or_unapproved_courses_never_create_ready_nodes(self):
        for status in ('Draft','Completed','Terminated'):
            self.assertFalse(node_state(status,3,self.node(),[])['ready'])
    def test_close_requires_all_nodes_and_closed_treatments(self):
        reasons=close_blockers(dict(session_count=6),dict(completed=3),[dict(state='pending')])
        self.assertEqual(len(reasons['complete']),2);self.assertEqual(reasons['terminate'],[])
        self.assertEqual(close_blockers(dict(session_count=6),dict(completed=6),[dict(state='archived')])['complete'],[])
    def test_open_position_and_drafts_block_termination(self):
        reasons=close_blockers(dict(session_count=6,current_task='task'),dict(completed=0),[dict(state='draft',has_draft=True)])
        self.assertEqual(len(reasons['terminate']),2)
    def test_nrs_difference_preserves_explicit_zero(self):
        self.assertEqual(nrs_delta(dict(method='NRS',score=0,location='左膝'),dict(method='NRS',score=2,location='左膝')),-2)
        self.assertEqual(nrs_delta(dict(method='NRS',score=0,location='左膝'),dict(method='NRS',score=0,location='左膝')),0)
    def test_nrs_differences_require_matching_explicit_location_and_method(self):
        original=dict(method='NRS',score=2,location='左膝')
        for value in (dict(method='Other',score=None,location='左膝'),dict(method='NRS',score=1,location='右膝'),dict(method='NRS',score=None,location='左膝'),dict(method='NRS',score=11,location='左膝')):
            self.assertIsNone(nrs_delta(value,original))
        self.assertIsNone(nrs_delta(dict(method='NRS',score=1),dict(method='NRS',score=2)))

from datetime import datetime, timedelta
import unittest
from rehab.alert_rules import normalize, matches, alert_operation, operation, submitted_for_fast_scan, overdue_window, escalation_due, delivery_recipient_allowed, same_occurrence


def rule(kind='AssessmentOverdue', **changes):
    return dict(kind=kind, threshold=0, lookback_days=30, department='', recipient_mode='Self', recipients=[], priority='Normal') | changes


class AlertRulesTests(unittest.TestCase):
    def test_screening_review_requires_actual_current_event_and_deadline(self):
        p=normalize(rule('ScreeningReviewOverdue',threshold=10,recipient_mode='Assignee'))
        source={'status':'New','review_requested_at':'2026-10-25 09:50:00','review_cycle':'event-a','docstatus':0}
        self.assertFalse(matches(p,source,'2026-10-25 09:59:59'))
        self.assertTrue(matches(p,source,'2026-10-25 10:00:00'))
        for change in ({'status':'Confirmed'},{'status':'Dismissed'},{'status':'Assigned'}, {'review_cycle':None},{'review_requested_at':None},{'docstatus':2}):
            self.assertFalse(matches(p,source|change,'2026-10-25 10:00:00'))
        self.assertIsNone(overdue_window(p,datetime(2026,10,25,10)))
        facts={'source_time':source['review_requested_at'],'review_cycle':'event-a'}
        self.assertTrue(same_occurrence('ScreeningReviewOverdue',facts,source))
        self.assertFalse(same_occurrence('ScreeningReviewOverdue',facts,source|{'review_cycle':'event-b'}))
        self.assertFalse(same_occurrence('ScreeningReviewOverdue',facts,source|{'review_requested_at':'2026-10-25 09:51:00'}))
    def test_quality_source_change_requires_verified_case_and_explicit_fact(self):
        policy=normalize(rule('QualityCaseSourceStale'))
        self.assertIsNone(overdue_window(policy,datetime(2026,10,25,10)))
        self.assertTrue(matches(policy,{'status':'Verified','docstatus':0,'source_stale':True},'2026-10-25 10:00:00'))
        for change in ({'status':'Draft'},{'status':'Superseded'},{'status':'Withdrawn'},{'docstatus':2},{'source_stale':False},{'source_stale':None},{'source_stale':1}):
            self.assertFalse(matches(policy,{'status':'Verified','docstatus':0,'source_stale':True}|change,'2026-10-25 10:00:00'))
        with self.assertRaises(ValueError):normalize(rule('QualityCaseSourceStale',threshold=1))
        with self.assertRaises(ValueError):normalize(rule('QualityCaseSourceStale',recipient_mode='Assignee'))

    def test_fast_scan_requires_supported_archived_source(self):
        for kind in ('Rehab Clinical Record', 'Rehab Course Evaluation'):
            self.assertTrue(submitted_for_fast_scan(kind, {'status':'Submitted','docstatus':1}))
            for value in (None, {'status':'Draft','docstatus':0}, {'status':'Submitted','docstatus':0}, {'status':'Submitted','docstatus':2}):
                self.assertFalse(submitted_for_fast_scan(kind, value))
        self.assertTrue(submitted_for_fast_scan('Rehab Followup Record', {'status':'Submitted','docstatus':0}))
        self.assertFalse(submitted_for_fast_scan('Rehab Followup Record', {'status':'Draft','docstatus':0}))
        self.assertFalse(submitted_for_fast_scan('Rehab Followup Record', {'status':'Submitted','docstatus':2}))
        self.assertFalse(submitted_for_fast_scan('Patient', {'status':'Submitted','docstatus':1}))

    def test_no_arbitrary_executable_rules(self):
        for data in (rule() | {'sql':'1=1'}, rule(kind='Eval'), rule(threshold=True), rule(lookback_days=0), rule(lookback_days=367)):
            with self.subTest(data=data), self.assertRaises(ValueError): normalize(data)

    def test_selection_is_explicit_and_bounded(self):
        for changes in ({'recipients':['a']}, {'recipient_mode':'Selected'}, {'recipient_mode':'Selected','recipients':['a','a']}, {'recipient_mode':'All'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError): normalize(rule(**changes))
        self.assertEqual(normalize(rule(recipient_mode='Selected',recipients=['z','a']))['recipients'],['a','z'])

    def test_optional_escalation_is_closed_bounded_and_preserves_old_rules(self):
        base=rule();self.assertEqual(normalize(base),base)
        policy=normalize(base|{'escalation':{'after_minutes':10,'recipients':['z','a']}})
        self.assertEqual(policy['escalation'],{'after_minutes':10,'recipients':['a','z']})
        for invalid in (None,{}, {'after_minutes':True,'recipients':['a']}, {'after_minutes':0,'recipients':['a']}, {'after_minutes':43201,'recipients':['a']}, {'after_minutes':10,'recipients':[]}, {'after_minutes':10,'recipients':['a','a']}, {'after_minutes':10,'recipients':['a']*11}, {'after_minutes':1,'recipients':['a'],'extra':1}):
            with self.subTest(invalid=invalid),self.assertRaises(ValueError):normalize(base|{'escalation':invalid})
    def test_escalation_requires_original_open_active_and_due(self):
        policy=normalize(rule(escalation={'after_minutes':10,'recipients':['a']}))
        original=dict(status='Open',active_key='test',detected_at='2026-10-25 10:00:00',escalated_from=None)
        self.assertFalse(escalation_due(policy,original,'2026-10-25 10:09:59'))
        self.assertTrue(escalation_due(policy,original,'2026-10-25 10:10:00'))
        for changes in ({'status':'Acknowledged'},{'status':'Resolved'},{'active_key':None},{'detected_at':None},{'escalated_from':'parent'}):
            self.assertFalse(escalation_due(policy,original|changes,'2026-10-25 10:10:00'))
        self.assertFalse(escalation_due(normalize(rule()),original,'2026-10-25 10:10:00'))
    def test_escalation_delivery_requires_live_matching_parent_and_current_recipients(self):
        policy=normalize(rule(escalation={'after_minutes':10,'recipients':['supervisor']}))
        parent=dict(name='A',status='Open',active_key='active',detected_at='2026-10-25 10:00:00',escalated_from=None,recipient='doctor',family='F',kind='AssessmentOverdue',company='C',patient='P',department='D',source_doctype='Rehab Assessment Task',source_name='S')
        child=dict(parent, name='B',escalated_from='A',recipient='supervisor')
        at='2026-10-25 10:10:00'
        self.assertTrue(delivery_recipient_allowed(policy,child,parent,['doctor'],at))
        self.assertFalse(delivery_recipient_allowed(policy,child,parent,['doctor'],'2026-10-25 10:09:59'))
        for change in ({'status':'Acknowledged'},{'status':'Resolved'},{'active_key':None},{'patient':'other'},{'source_name':'other'},{'recipient':'other'},{'escalated_from':'nested'}):
            with self.subTest(change=change):self.assertFalse(delivery_recipient_allowed(policy,child,parent|change,['doctor'],at))
        self.assertFalse(delivery_recipient_allowed(policy,child,None,['doctor'],at))
        self.assertFalse(delivery_recipient_allowed(policy,child,parent,['doctor','supervisor'],at))
        self.assertFalse(delivery_recipient_allowed(normalize(rule()),child,parent,['doctor'],at))
        self.assertTrue(delivery_recipient_allowed(policy,parent,None,['doctor'],at))
        self.assertFalse(delivery_recipient_allowed(policy,parent,None,['other'],at))
    def test_assignee_only_on_assigned_tasks(self):
        with self.assertRaises(ValueError): normalize(rule('ClinicalAdverse',recipient_mode='Assignee'))
        normalize(rule('TreatmentOverdue',recipient_mode='Assignee',threshold=43200))
        normalize(rule('OrderReviewOverdue',recipient_mode='Assignee',threshold=60))
        with self.assertRaises(ValueError): normalize(rule('OrderSignatureOverdue',recipient_mode='Assignee'))

    def test_order_alerts_follow_actual_state_and_timestamp(self):
        at=datetime(2026,10,25,10)
        for kind,field,state in (('OrderReviewOverdue','submitted_at','Pending Review'),('OrderSignatureOverdue','reviewed_at','Awaiting Signature')):
            policy=normalize(rule(kind,threshold=10,lookback_days=1));source={'status':state,field:'2026-10-25 09:50:00','docstatus':0}
            self.assertFalse(matches(policy,source,at-timedelta(seconds=1)))
            self.assertTrue(matches(policy,source,at))
            for changes in ({'status':'Draft'},{'status':'Cancelled'},{'status':'Authorized'},{field:None},{'docstatus':2}):
                self.assertFalse(matches(policy,source|changes,at))
            self.assertEqual(overdue_window(policy,at),(at-timedelta(days=1),at-timedelta(minutes=10)))

    def test_quality_review_uses_actual_new_submission_and_explicit_assignee(self):
        p=normalize(rule('QualityCaseReviewOverdue',threshold=10,recipient_mode='Assignee'))
        source={'status':'In Review','review_requested_at':'2026-10-25 09:50:00','review_cycle':'a','docstatus':0}
        self.assertFalse(matches(p,source,'2026-10-25 09:59:59'))
        self.assertTrue(matches(p,source,'2026-10-25 10:00:00'))
        for change in ({'status':'Draft'},{'status':'Verified'},{'status':'Withdrawn'},{'review_requested_at':None},{'review_cycle':None},{'docstatus':2}):
            self.assertFalse(matches(p,source|change,'2026-10-25 10:00:00'))
        self.assertEqual(overdue_window(p,datetime(2026,10,25,10)),(datetime(2026,9,25,10),datetime(2026,10,25,9,50)))

    def test_quality_resubmission_invalidates_old_direct_and_escalated_facts(self):
        source={'review_requested_at':'2026-10-25 09:50:00','review_cycle':'new'}
        facts={'source_time':'2026-10-25 09:50:00','review_cycle':'new'}
        self.assertTrue(same_occurrence('QualityCaseReviewOverdue',facts,source))
        for change in ({'review_cycle':'old'},{'source_time':'2026-10-25 09:49:59'},{'review_cycle':None},{'source_time':None}):
            self.assertFalse(same_occurrence('QualityCaseReviewOverdue',facts|change,source))
        for invalid in ('not json',None,{}, {'source_time':'bad','review_cycle':'new'}):
            self.assertFalse(same_occurrence('QualityCaseReviewOverdue',invalid,source))
        self.assertTrue(same_occurrence('AssessmentOverdue',{},{}))

    def test_patient_independent_quality_report_uses_audited_review_cycle(self):
        p=normalize(rule('QualityReportReviewOverdue',threshold=5,recipient_mode='Assignee'))
        source={'status':'In Review','review_requested_at':'2026-10-25 09:55:00','review_cycle':'new','docstatus':0}
        self.assertFalse(matches(p,source,'2026-10-25 09:59:59'))
        self.assertTrue(matches(p,source,'2026-10-25 10:00:00'))
        for change in ({'status':'Draft'},{'status':'Approved'},{'review_requested_at':None},{'review_cycle':None},{'docstatus':2}):
            self.assertFalse(matches(p,source|change,'2026-10-25 10:00:00'))
        self.assertTrue(same_occurrence('QualityReportReviewOverdue',{'source_time':'2026-10-25 09:55:00','review_cycle':'new'},source))
        self.assertFalse(same_occurrence('QualityReportReviewOverdue',{'source_time':'2026-10-25 09:55:00','review_cycle':'previous'},source))

    def test_resource_and_dataset_review_use_distinct_submission_cycles(self):
        for kind in ('QualityResourceReviewOverdue','QualityDatasetReviewOverdue'):
            with self.subTest(kind=kind):
                p=normalize(rule(kind,threshold=5,recipient_mode='Assignee'))
                source={'status':'Completed' if kind=='QualityDatasetReviewOverdue' else 'In Review','review_status':'In Review','review_requested_at':'2026-10-25 09:55:00','review_cycle':'new','docstatus':0}
                self.assertFalse(matches(p,source,'2026-10-25 09:59:59'))
                self.assertTrue(matches(p,source,'2026-10-25 10:00:00'))
                for change in ({'review_requested_at':None},{'review_cycle':None},{'docstatus':2}):self.assertFalse(matches(p,source|change,'2026-10-25 10:00:00'))
                facts={'source_time':'2026-10-25 09:55:00','review_cycle':'new'}
                self.assertTrue(same_occurrence(kind,facts,source))
                self.assertFalse(same_occurrence(kind,facts,source|{'review_cycle':'other'}))
                if kind=='QualityDatasetReviewOverdue':
                    for change in ({'status':'Queued'},{'status':'Failed'},{'review_status':'Approved'},{'review_status':'Returned'}):self.assertFalse(matches(p,source|change,'2026-10-25 10:00:00'))
                else:
                    self.assertFalse(matches(p,source|{'status':'Verified'},'2026-10-25 10:00:00'))
                    with self.assertRaises(ValueError):normalize(rule(kind,department='D'))

    def test_clear_adverse_event_has_no_invented_threshold(self):
        with self.assertRaises(ValueError): normalize(rule('EvaluationAdverse',threshold=1))

    def test_date_due_today_is_not_overdue_until_next_calendar_day(self):
        policy=normalize(rule()); source={'status':'Assigned','due_date':'2026-10-25','docstatus':0}
        self.assertFalse(matches(policy,source,'2026-10-25 23:59:59'))
        self.assertTrue(matches(policy,source,'2026-10-26 00:00:00'))
        self.assertFalse(matches(normalize(rule(threshold=1)),source,'2026-10-26 23:59:59'))

    def test_pre_discharge_is_calendar_based_and_needs_actual_admitted_status(self):
        policy=normalize(rule('PreDischarge',threshold=1)); source={'status':'Admitted','expected_discharge':'2026-10-25'}
        self.assertTrue(matches(policy,source,'2026-10-25 23:00:00'))
        self.assertTrue(matches(policy,source | {'expected_discharge':'2026-10-26'},'2026-10-25 23:00:00'))
        self.assertTrue(matches(policy,source | {'expected_discharge':'2026-10-26 17:00:00'},'2026-10-25 23:00:00'))
        for changes in ({'status':'Admission Scheduled'},{'status':'Discharged'},{'expected_discharge':'2026-10-24'},{'docstatus':2}):
            self.assertFalse(matches(policy,source | changes,'2026-10-25 10:00:00'))

    def test_treatment_must_remain_unfinished_at_its_end_deadline(self):
        policy=normalize(rule('TreatmentOverdue',threshold=5)); source={'status':'Accepted','ends_at':'2026-10-25 10:00:00'}
        self.assertFalse(matches(policy,source,'2026-10-25 10:04:59'))
        self.assertTrue(matches(policy,source,'2026-10-25 10:05:00'))
        for status in ('Completed','Not Completed','Cancelled'):
            self.assertFalse(matches(policy,source | {'status':status},'2026-10-25 10:05:00'))

    def test_lookback_never_causes_an_open_old_occurrence_to_clear(self):
        self.assertTrue(matches(normalize(rule(lookback_days=1)),{'status':'Assigned','due_date':'2020-01-01'},'2026-10-25'))

    def test_adverse_events_only_from_explicit_archived_yes(self):
        policy=normalize(rule('ClinicalAdverse')); source={'status':'Submitted','docstatus':1,'adverse_event':'Yes','submitted_at':'2026-10-25 10:00:00'}
        self.assertTrue(matches(policy,source,'2026-10-25 10:00:01'))
        for changes in ({'status':'Draft'},{'docstatus':0},{'adverse_event':'No'},{'adverse_event':None},{'submitted_at':None}):
            self.assertFalse(matches(policy,source | changes,'2026-10-25 10:00:01'))

    def test_followup_disposition_is_explicit(self):
        policy=normalize(rule('FollowupAction')); source={'status':'Submitted','submitted_at':'2026-10-25 10:00:00','record_json':'{"needs_action":"Yes"}'}
        self.assertTrue(matches(policy,source,'2026-10-25 10:00:01'))
        for status in ('No','NotAssessed'):
            self.assertFalse(matches(policy,source | {'record_json':{'needs_action':status}},'2026-10-25 10:00:01'))

    def test_nursing_and_draft_timeouts_have_distinct_final_states(self):
        at=datetime(2026,10,25,10)
        self.assertTrue(matches(normalize(rule('NursingOverdue')),{'status':'Mismatch','due_at':at-timedelta(minutes=1)},at))
        self.assertFalse(matches(normalize(rule('NursingOverdue')),{'status':'Not Completed','due_at':at-timedelta(minutes=1)},at))
        self.assertTrue(matches(normalize(rule('ClinicalDraftOverdue')),{'status':'Draft','creation':at-timedelta(minutes=1)},at))
        self.assertFalse(matches(normalize(rule('ClinicalDraftOverdue')),{'status':'Submitted','creation':at-timedelta(minutes=1)},at))

    def test_aware_timestamps_are_rejected_not_silently_reinterpreted(self):
        with self.assertRaises(ValueError): matches(normalize(rule()),{'status':'Assigned','due_date':'2026-10-24'},'2026-10-25T10:00:00+04:00')

    def test_overdue_candidate_window_excludes_future_without_missing_due_boundary(self):
        at=datetime(2028,3,1,0,0,0)
        for kind,field,status in (('AssessmentOverdue','due_date','Assigned'),('FollowupOverdue','due_on','Pending')):
            policy=normalize(rule(kind,threshold=1,lookback_days=30));lower,upper=overdue_window(policy,at)
            self.assertEqual(str(upper),'2028-02-28')
            for due in (upper-timedelta(days=1),upper,upper+timedelta(days=1)):
                expected=matches(policy,{'status':status,field:str(due)},at)
                self.assertEqual(expected,lower<=due<=upper)
        for kind,field,status in (('TreatmentOverdue','ends_at','Scheduled'),('NursingOverdue','due_at','Mismatch'),('ClinicalDraftOverdue','creation','Draft')):
            policy=normalize(rule(kind,threshold=5,lookback_days=1));lower,upper=overdue_window(policy,at)
            for due in (upper-timedelta(seconds=1),upper,upper+timedelta(seconds=1)):
                expected=matches(policy,{'status':status,field:str(due)},at)
                self.assertEqual(expected,lower<=due<=upper)
    def test_discovery_window_retains_explicit_lookback_and_can_be_empty(self):
        at=datetime(2026,10,25,12,0,0);policy=normalize(rule('AssessmentOverdue',threshold=10,lookback_days=1))
        lower,upper=overdue_window(policy,at);self.assertGreater(lower,upper)
        self.assertIsNone(overdue_window(normalize(rule('ClinicalAdverse')),at))
        self.assertIsNone(overdue_window(normalize(rule('PreDischarge')),at))

    def test_context_authorization_is_reset_even_after_errors(self):
        self.assertIsNone(operation())
        with self.assertRaises(RuntimeError):
            with alert_operation('detect'):
                self.assertEqual(operation(),'detect');raise RuntimeError()
        self.assertIsNone(operation())

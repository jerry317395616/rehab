import unittest
from datetime import timedelta
from rehab.alert_monitor_rules import detection_delay,period,summarize
from rehab.alert_rules import normalize,SOURCES
from rehab.assessment_rules import digest

def fixture(kind,source,seen,threshold=0):
    policy=normalize(dict(kind=kind,threshold=threshold,lookback_days=30,department='',recipient_mode='Self',recipients=[],priority='Normal'))
    return dict(kind=kind,rule_snapshot=policy,rule_digest=digest(policy),detected_at=seen,
      facts_json=dict(time_field=SOURCES[kind][1],source_time=source,detected_at=seen))

class DetectionMonitor(unittest.TestCase):
    def test_date_and_minute_boundaries_and_event_clock(self):
        self.assertEqual(detection_delay(fixture('AssessmentOverdue','2028-02-28','2028-03-01 00:00:30',threshold=1)),timedelta(seconds=30))
        self.assertEqual(detection_delay(fixture('TreatmentOverdue','2026-10-25 10:00:00','2026-10-25 10:05:30.001',threshold=5)),timedelta(seconds=30,milliseconds=1))
        for kind in ('OrderReviewOverdue','OrderSignatureOverdue'):
            self.assertEqual(detection_delay(fixture(kind,'2026-10-25 10:00:00','2026-10-25 10:10:30',threshold=10)),timedelta(seconds=30))
        self.assertEqual(detection_delay(fixture('ClinicalAdverse','2026-10-25 10:00:00','2026-10-25 10:00:01')),timedelta(seconds=1))
    def test_unknown_when_clock_or_frozen_evidence_is_invalid(self):
        for d in (fixture('PreDischarge','2026-10-25','2026-10-25 10:00:00'),
                  fixture('TreatmentOverdue','2026-10-25 10:00:00','2026-10-25 10:00:00',threshold=1),
                  fixture('ClinicalAdverse','invalid','2026-10-25 10:00:01')):
            self.assertIsNone(detection_delay(d))
        d=fixture('ClinicalAdverse','2026-10-25 10:00:00','2026-10-25 10:00:01');d['rule_digest']='forged';self.assertIsNone(detection_delay(d))
        d=fixture('ClinicalAdverse','2026-10-25 10:00:00','2026-10-25 10:00:01');d['facts_json']['detected_at']='2026-10-25 10:00:02';self.assertIsNone(detection_delay(d))
    def test_escalation_is_not_counted_as_initial_source_detection_latency(self):
        d=fixture('TreatmentOverdue','2026-10-25 10:00:00','2026-10-25 10:05:00')
        d['facts_json']['escalation']=True
        self.assertIsNone(detection_delay(d))
    def test_summary_keeps_unknown_and_precise_30_second_boundary(self):
        r=summarize([timedelta(seconds=1),timedelta(seconds=30),timedelta(seconds=30,microseconds=1),None])
        self.assertEqual((r['records'],r['measurable'],r['unknown'],r['within_30_seconds']),(4,3,1,2))
        self.assertEqual((r['p50_seconds'],r['p95_seconds']),(30,30.000001))
        self.assertIsNone(summarize([None])['within_30_seconds'])
    def test_period_is_bounded_and_exact(self):
        self.assertEqual(str(period('2026-10-01','2026-10-31')[1]),'2026-11-01')
        for a,b in (('2026-10-01','2026-11-01'),('2026-10-02','2026-10-01'),('','2026-10-01'),('2026-1-01','2026-10-01')):
            with self.assertRaises(ValueError):period(a,b)

if __name__=='__main__':unittest.main()

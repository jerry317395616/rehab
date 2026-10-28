import unittest
from rehab.assessment_rules import snapshot_from_task,digest
from rehab.quality_event_rules import metric_assessment_snapshot


def task():
    value=dict(name='A',patient='P',company='C',department='D',stage='Initial',inpatient_record='IP',patient_encounter=None,
        care_setting='Inpatient',status='Completed',docstatus=1,assessed_at='2026-10-01 10:00:00',submitted_at='2026-10-01 11:00:00',
        assessment_template='T',template_name_snapshot='TEST scale',template_description='TEST',score_algorithm='sum-integer-v1',
        scale_min=0,scale_max=4,total_score=2,conclusion='TEST result',recommendations='TEST recommendation',
        responses=[dict(idx=i,parameter='TEST'+str(i),description='TEST',minimum_score=0,maximum_score=4,answered=1,score=n) for i,n in [(1,0),(2,2)]])
    value['template_digest']=digest(snapshot_from_task(value));return value


class MetricAssessmentSourceTests(unittest.TestCase):
    def test_existing_snapshot_shape_and_digest_preserved(self):
        row=task();template=snapshot_from_task(row);answers=[{k:r[k] for k in ('idx','answered','score')} for r in row['responses']]
        context={key:str(row.get(key) or '') for key in ('inpatient_record','patient_encounter','assessed_at')}
        expected=dict(name='A',patient='P',company='C',department='D',stage='Initial',template='TEST scale',template_digest=row['template_digest'],
            score=2,submitted_at=row['submitted_at'],content_digest=digest([template,answers,row['conclusion'],row['recommendations'],row['submitted_at'],context]),**context)
        self.assertEqual(metric_assessment_snapshot(row),expected)
    def test_legacy_without_context_keeps_legacy_digest(self):
        row=task()
        for key in ('inpatient_record','patient_encounter','assessed_at'):row[key]=None
        value=metric_assessment_snapshot(row);self.assertNotIn('assessed_at',value)
        template=snapshot_from_task(row);answers=[{k:r[k] for k in ('idx','answered','score')} for r in row['responses']]
        self.assertEqual(value['content_digest'],digest([template,answers,row['conclusion'],row['recommendations'],row['submitted_at']]))
    def test_redistributed_same_total_changes_source(self):
        row=task();old=metric_assessment_snapshot(row);row['responses'][0]['score']=1;row['responses'][1]['score']=1
        value=metric_assessment_snapshot(row);self.assertEqual(value['score'],old['score']);self.assertNotEqual(value['content_digest'],old['content_digest'])
    def test_clinical_notes_and_occurrence_changes_are_detected(self):
        original=task();old=metric_assessment_snapshot(original)
        for key,value in [('conclusion','changed'),('recommendations','changed'),('assessed_at','2026-10-01 10:01:00'),('inpatient_record','OTHER'),('stage','Final')]:
            self.assertNotEqual(metric_assessment_snapshot({**original,key:value}),old,key)
    def test_missing_child_or_wrong_total_rejected(self):
        row=task();row['responses'].pop()
        with self.assertRaises(ValueError):metric_assessment_snapshot(row)
        with self.assertRaises(ValueError):metric_assessment_snapshot({**task(),'total_score':3})
    def test_invalid_archive_rejected(self):
        for change in ({'status':'Assigned'},{'docstatus':0},{'submitted_at':None},{'care_setting':'Outpatient'},{'patient_encounter':'OTHER'}):
            with self.assertRaises(ValueError):metric_assessment_snapshot({**task(),**change})
    def test_unanswered_and_out_of_bounds_are_rejected(self):
        for change in ({'answered':0,'score':None},{'score':5}):
            row=task();row['responses'][0].update(change)
            with self.assertRaises(ValueError):metric_assessment_snapshot(row)
    def test_missing_template_evidence_is_rejected(self):
        row=task();row['responses'][0]['description']='changed'
        with self.assertRaises(ValueError):metric_assessment_snapshot(row)

if __name__=='__main__':unittest.main()

from datetime import datetime
import copy
import unittest
from rehab.screening_rules import normalize,evaluate,normalize_screen_batch,effective_on


def rule(**changes):
    return dict(schema='rehab-screening-v1',title='TEST reviewed rule',diagnoses=['TEST A'],diagnosis_mode='Any',age_min=None,age_max=None,
        admission_hours_max=None,vitals=[],vital_max_age_hours=None,risk='Review',region='WholeBody',disease_group='TEST',suggestion='TEST human review',
        reference='TEST original nonclinical configuration',review_due_on='2026-12-01',recipient='test@example.invalid',automatic=False)|changes


class ScreeningTests(unittest.TestCase):
    now=datetime(2026,10,25,12)

    def facts(self,**changes):return dict(diagnoses=['TEST A'],admitted_at='2026-10-25 00:00:00',dob='2000-10-26',vital=None)|changes
    def match(self,r=None,**facts):return evaluate(normalize(r or rule()),self.facts(**facts),self.now)

    def test_effective_date_keeps_legacy_and_bounds_new_versions(self):
        legacy=normalize(rule())
        self.assertNotIn('valid_from',legacy)
        self.assertTrue(effective_on(legacy,'2026-11-01'))
        new=normalize(rule(valid_from='2026-11-15'))
        self.assertFalse(effective_on(new,'2026-11-14'))
        self.assertTrue(effective_on(new,'2026-11-15'))
        self.assertTrue(effective_on(new,'2026-12-01'))
        self.assertFalse(effective_on(new,'2026-12-02'))
        with self.assertRaises(ValueError):normalize(rule(valid_from='2026-12-02'))

    def test_department_routes_are_explicit_and_preserve_legacy_digest(self):
        self.assertNotIn('department_routes',normalize(rule()))
        routes=[{'department':'内科','recipient':'doctor@example.invalid'},{'department':'外科','recipient':'other@example.invalid'}]
        self.assertEqual(len(normalize(rule(department_routes=routes))['department_routes']),2)
        with self.assertRaises(ValueError):normalize(rule(department_routes=[routes[0],routes[0]]))
        with self.assertRaises(ValueError):normalize(rule(department_routes=[{'department':'内科','recipient':''}]))

    def test_outpatient_rules_do_not_assume_an_admission_time(self):
        r=normalize(rule(care_setting='Outpatient'))
        facts={'care_setting':'Outpatient','diagnoses':['TEST A'],'dob':'2000-01-01','vital':None}
        self.assertEqual(evaluate(r,facts,self.now)['state'],'Matched')
        self.assertEqual(evaluate(normalize(rule()),facts,self.now)['state'],'Unknown')
        with self.assertRaises(ValueError):normalize(rule(care_setting='Outpatient',admission_hours_max=24))
        self.assertNotIn('care_setting',normalize(rule()))

    def test_exact_diagnosis(self):
        self.assertEqual(self.match()['state'],'Matched')
        self.assertEqual(self.match(diagnoses=['TEST AB'])['state'],'NotMatched')
    def test_absent_diagnosis_unknown(self):self.assertEqual(self.match(diagnoses=[])['state'],'Unknown')
    def test_all_diagnoses(self):self.assertEqual(self.match(rule(diagnoses=['TEST A','TEST B'],diagnosis_mode='All'))['state'],'NotMatched')
    def test_any_diagnosis(self):self.assertEqual(self.match(rule(diagnoses=['TEST A','TEST B']))['state'],'Matched')
    def test_excluded_recorded_diagnosis_prevents_match(self):
        configured=rule(excluded_diagnoses=['TEST C','TEST B'])
        self.assertEqual(normalize(configured)['excluded_diagnoses'],['TEST B','TEST C'])
        self.assertEqual(self.match(configured,diagnoses=['TEST A'])['state'],'Matched')
        result=self.match(configured,diagnoses=['TEST A','TEST B'])
        self.assertEqual(result['state'],'NotMatched');self.assertIn('住院诊断命中排除条件',result['unmatched'])
        self.assertEqual(self.match(configured,diagnoses=[])['state'],'Unknown')
        # A definite exclusion remains false even if another required input is unknown.
        result=self.match(configured|dict(age_min=18),diagnoses=['TEST A','TEST C'],dob='')
        self.assertEqual(result['state'],'NotMatched');self.assertTrue(result['missing'])
    def test_exclusion_validation_and_legacy_canonical_form(self):
        self.assertNotIn('excluded_diagnoses',normalize(rule()))
        self.assertEqual(normalize(rule(excluded_diagnoses=[]))['excluded_diagnoses'],[])
        for invalid in (None,'TEST B',['TEST B','TEST B'],['TEST A'],[''] ,['TEST '+str(i) for i in range(31)]):
            with self.subTest(invalid=invalid),self.assertRaises(ValueError):normalize(rule(excluded_diagnoses=invalid))
    def test_age_birthday(self):
        self.assertEqual(self.match(rule(age_min=25,age_max=25))['state'],'Matched')
        self.assertEqual(self.match(rule(age_min=26))['state'],'NotMatched')
    def test_missing_birth_is_unknown(self):self.assertEqual(self.match(rule(age_min=0),dob='')['state'],'Unknown')
    def test_future_birth_is_unknown(self):self.assertEqual(self.match(rule(age_min=0),dob='2027-10-01')['state'],'Unknown')
    def test_admission_boundary(self):
        self.assertEqual(self.match(rule(admission_hours_max=12))['state'],'Matched')
        self.assertEqual(self.match(rule(admission_hours_max=11))['state'],'NotMatched')
    def test_missing_admission_unknown(self):self.assertEqual(self.match(admitted_at='')['state'],'Unknown')
    def test_future_admission_unknown(self):self.assertEqual(self.match(admitted_at='2026-10-26 00:00:00')['state'],'Unknown')
    def vital_rule(self):return rule(vitals=[dict(field='pulse',minimum=0,maximum=100)],vital_max_age_hours=2)
    def test_zero_and_boundary_vital(self):
        for value in ('0','100',0,100):self.assertEqual(self.match(self.vital_rule(),vital=dict(measured_at='2026-10-25 10:00:00',pulse=value))['state'],'Matched')
    def test_vital_not_matching(self):self.assertEqual(self.match(self.vital_rule(),vital=dict(measured_at='2026-10-25 11:00:00',pulse='101'))['state'],'NotMatched')
    def test_absent_stale_future_vitals(self):
        for value in (None,dict(measured_at='2026-10-25 09:59:59',pulse=80),dict(measured_at='2026-10-25 12:00:01',pulse=80)):
            self.assertEqual(self.match(self.vital_rule(),vital=value)['state'],'Unknown')
    def test_vital_nonnumbers_not_zero(self):
        for value in ('',None,True,'NaN','inf','80 次/分'):
            self.assertEqual(self.match(self.vital_rule(),vital=dict(measured_at='2026-10-25 11:00:00',pulse=value))['state'],'Unknown')
    def test_definite_false_retains_missing(self):
        value=self.match(self.vital_rule(),diagnoses=['TEST B'])
        self.assertEqual(value['state'],'NotMatched');self.assertTrue(value['missing'])
    def test_rule_is_closed(self):
        with self.assertRaises(ValueError):normalize(rule(extra='forged'))
    def test_explicit_boolean(self):
        for value in ('0','false',0,1,None):
            with self.assertRaises(ValueError):normalize(rule(automatic=value))
    def test_no_implicit_threshold(self):
        value=normalize(rule());self.assertIsNone(value['age_min']);self.assertIsNone(value['admission_hours_max']);self.assertEqual(value['vitals'],[])
    def test_invalid_ranges(self):
        for changes in (dict(age_min=30,age_max=20),dict(age_min=True),dict(age_min=1.1),dict(admission_hours_max=float('nan')),dict(vital_max_age_hours=1)):
            with self.assertRaises(ValueError):normalize(rule(**changes))
    def test_duplicates(self):
        for changes in (dict(diagnoses=['TEST A','TEST A']),dict(vitals=[dict(field='pulse',minimum=None,maximum=None)],vital_max_age_hours=1)):
            with self.assertRaises(ValueError):normalize(rule(**changes))
    def test_reference_and_advice_required(self):
        for key in ('suggestion','reference','disease_group','recipient'):
            with self.assertRaises(ValueError):normalize(rule(**{key:''}))
    def test_date_exact(self):
        with self.assertRaises(ValueError):normalize(rule(review_due_on='2026-2-1'))

    def test_batch_is_bounded_and_deterministic(self):
        item=lambda admission, rule:dict(admission=admission,rule=rule,source_digest='a'*64)
        result=normalize_screen_batch([item('A','R2'),item('B','R1'),item('A','R1')])
        self.assertEqual([(x['rule'],x['admission']) for x in result],[('R1','A'),('R1','B'),('R2','A')])
        for value in ([],[item(str(i),'R') for i in range(21)],[item('A','R'),item('A','R')], 'x'*20001):
            with self.assertRaises(ValueError):normalize_screen_batch(value)

    def test_batch_rejects_untrusted_payloads(self):
        good=dict(admission='A',rule='R',source_digest='a'*64)
        for changes in (dict(source_digest='A'*64),dict(source_digest='a'*63),dict(admission='A\nB'),dict(rule=None),dict(extra=1)):
            with self.assertRaises(ValueError):normalize_screen_batch([good|changes])
        with self.assertRaises(ValueError):normalize_screen_batch([{'admission':'A'}])


if __name__=='__main__':unittest.main()

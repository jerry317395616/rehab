import copy
import json
import unittest
from rehab.consent_rules import (template_content, capture, ink, roster, operation, OPERATION)
from rehab.patient_portal_rules import allowed_request, digest


def template():
    return dict(title='测试文书', purpose='ClinicalConsent', body='医院独立审核的测试正文 <script>literal</script>', parties=['Patient','Physician'])


def acknowledgement():
    return dict(decision='Confirm', method='Typed', typed_name='测试本人', strokes=[], reason='', confirmed=True)


class ConsentRulesTests(unittest.TestCase):
    def test_clinical_template_requires_patient_and_physician(self):
        self.assertEqual(template_content(template())['parties'], ['Patient','Physician'])
        for parties in ([], ['Patient'], ['Patient','Therapist'], ['Patient','Physician','Physician'], ['Patient','Physician','Guardian']):
            v=template();v['parties']=parties
            with self.assertRaises(ValueError):template_content(v)

    def test_assessment_requires_four_distinct_parties(self):
        v=template();v['purpose']='AssessmentSigning'
        with self.assertRaises(ValueError):template_content(v)
        v['parties']=['Nurse','Patient','Therapist','Physician']
        self.assertEqual(template_content(v)['parties'], ['Patient','Physician','Therapist','Nurse'])

    def test_treatment_requires_the_executing_therapist(self):
        v=template();v['purpose']='TreatmentSigning'
        with self.assertRaises(ValueError):template_content(v)
        v['parties']=['Therapist','Patient','Physician']
        self.assertEqual(template_content(v)['parties'], ['Patient','Physician','Therapist'])
        v['parties'].append('Nurse')
        self.assertEqual(template_content(v)['parties'], ['Patient','Physician','Therapist','Nurse'])

    def test_treatment_two_party_template_does_not_force_additional_signers(self):
        v=template();v.update(purpose='TreatmentSigning',parties=['Therapist','Patient'])
        self.assertEqual(template_content(v)['parties'], ['Patient','Therapist'])
        self.assertEqual(roster({'Therapist':'actual-therapist'},['Patient','Therapist'],'patient'),
            {'Patient':'patient','Therapist':'actual-therapist'})
        v['parties']=['Patient','Therapist','Nurse']
        self.assertEqual(template_content(v)['parties'],['Patient','Therapist','Nurse'])
        v['parties']=['Patient','Nurse']
        with self.assertRaises(ValueError):template_content(v)

    def test_no_html_interpretation_or_text_loss(self):
        v=template();self.assertEqual(template_content(json.dumps(v))['body'],v['body'])

    def test_no_unreviewed_policy_or_verification_fields(self):
        for key in ('signature_verified','published','ca_reference','auto_approve'):
            v=template();v[key]=True
            with self.assertRaises(ValueError):template_content(v)

    def test_text_limits_and_required_body(self):
        for body in ('', ' ', 'a'*20001, '\x00'):
            v=template();v['body']=body
            with self.assertRaises(ValueError):template_content(v)

    def test_hospital_cannot_assign_patient_account(self):
        r=roster({'Physician':'doctor'},['Patient','Physician'],'patient')
        self.assertEqual(r,dict(Patient='patient',Physician='doctor'))
        with self.assertRaises(ValueError):roster({'Physician':'doctor','Patient':'other'},['Patient','Physician'],'patient')

    def test_no_duplicate_signer_or_unsupported_party(self):
        with self.assertRaises(ValueError):roster({'Physician':'patient'},['Patient','Physician'],'patient')
        with self.assertRaises(ValueError):roster({'Physician':'doctor','Nurse':'doctor'},['Patient','Physician','Nurse'],'patient')
        with self.assertRaises(ValueError):roster({'Physician':'Doctor','Nurse':'doctor'},['Patient','Physician','Nurse'],'patient')

    def test_requires_exact_bool_attestation(self):
        for value in (False,1,'true',None,[]):
            v=acknowledgement();v['confirmed']=value
            with self.assertRaises(ValueError):capture(v,'测试本人')

    def test_requires_exact_person_identity(self):
        with self.assertRaises(ValueError):capture(acknowledgement(),'他人')
        self.assertEqual(capture(acknowledgement(),'测试本人')['typed_name'],'测试本人')

    def test_decline_requires_reason_and_no_ink(self):
        v=acknowledgement();v['decision']='Decline'
        with self.assertRaises(ValueError):capture(v,'测试本人')
        v['reason']='拒绝本版本';self.assertEqual(capture(v,'测试本人')['decision'],'Decline')
        v['strokes']=[[[0,0],[1,1]]]
        with self.assertRaises(ValueError):capture(v,'测试本人')

    def test_only_handwritten_method_accepts_strokes(self):
        v=acknowledgement();v['strokes']=[[[10,20],[30,40]]]
        with self.assertRaises(ValueError):capture(v,'测试本人')
        v['method']='Handwritten';self.assertEqual(capture(v,'测试本人')['strokes'],v['strokes'])

    def test_strokes_are_numeric_bounded_and_nonempty(self):
        for v in ([], '<svg onload=alert(1)>', [[[-1,0],[1,1]]], [[[0,0],[1001,1]]], [[[True,0],[1,1]]], [[[1.5,0],[1,1]]], [[[0,0],[0,0]]], [[[0,0]]], [[[0,0],[1,1,2]]]):
            with self.assertRaises((ValueError, json.JSONDecodeError)):ink(v)
        self.assertEqual(ink('[[[0,0],[1000,1000]]]'), [[[0,0],[1000,1000]]])

    def test_stroke_and_payload_limits(self):
        for value in ([[[0,0],[1,1]]]*41, [[[0,0]]*8001], ' '*128001):
            with self.assertRaises(ValueError):ink(value)

    def test_content_digest_binds_decision_and_strokes(self):
        a=acknowledgement();b=copy.deepcopy(a);b.update(method='Handwritten',strokes=[[[0,0],[100,100]]])
        self.assertNotEqual(digest(capture(a,'测试本人')),digest(capture(b,'测试本人')))

    def test_extra_capture_fields_never_enable_ca(self):
        v=acknowledgement();v['signature_verified']=True
        with self.assertRaises(ValueError):capture(v,'测试本人')

    def test_operation_context_restores_after_error(self):
        self.assertIsNone(OPERATION.get())
        with self.assertRaises(RuntimeError):
            with operation('capture'):
                self.assertEqual(OPERATION.get(),'capture');raise RuntimeError()
        self.assertIsNone(OPERATION.get())

    def test_patient_only_explicit_api_routes(self):
        for base in ('/api/method/','/api/v1/method/','/api/v2/method/'):
            self.assertTrue(allowed_request(base+'rehab.consent_patient_api.capture_signature'))
            self.assertFalse(allowed_request(base+'rehab.consent_api.capture_signature'))
            self.assertFalse(allowed_request(base+'rehab.consent_api.issue'))
        self.assertFalse(allowed_request('/api/resource/Rehab Consent Case'))
        self.assertFalse(allowed_request('/api/method/rehab.consent_patient_api.get_case','rehab.consent_api.issue'))

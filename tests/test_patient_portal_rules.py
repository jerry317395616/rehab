import unittest
from rehab.patient_portal_rules import allowed_request,contact_change,contact_fields,contact_feedback,expiry,consent,digest,POLICY,page,own_followup_answers,received_days

class PatientPortalRules(unittest.TestCase):
    def test_scopes_do_not_include_clinical_mutation(self):
        self.assertEqual(POLICY['scopes'],['own_plans','own_tasks','own_progress','own_history','own_contact','care_team_messages'])
    def test_same_policy_digest_is_deterministic(self):self.assertEqual(digest(POLICY),digest(dict(reversed(list(POLICY.items())))))
    def test_real_confirmation(self):self.assertTrue(consent(True))
    def test_string_boolean_rejected(self):
        for v in ['true','false',1,0,False,None,{},[]]:
            with self.subTest(v=v),self.assertRaises(ValueError):consent(v)
    def test_expiry_requires_date(self):
        for v in ['','2026-10','2026-10-25T00:00:00',None]:
            with self.assertRaises(ValueError):expiry(v,'2026-10-25')
    def test_expiry_not_past(self):
        with self.assertRaises(ValueError):expiry('2026-10-24','2026-10-25')
    def test_expiry_bounded(self):
        with self.assertRaises(ValueError):expiry('2027-10-27','2026-10-25')
    def test_same_day_expiry_supported(self):self.assertEqual(expiry('2026-10-25','2026-10-25'),'2026-10-25')
    def test_normal_contact(self):self.assertEqual(contact_change(dict(mobile='+971 50 123 4567',phone='',reason='新联系方式'))['mobile'],'+971 50 123 4567')
    def test_identity_rebinding_is_not_a_contact_change(self):
        for key in ['user_id','email','patient','company','dob','first_name','status']:
            with self.subTest(key=key),self.assertRaises(ValueError):contact_change(dict(mobile='12345',phone='',reason='x',**{key:'forged'}))
    def test_v2_email_is_explicit_and_legacy_fields_stay_unchanged(self):
        old=contact_change(dict(mobile='12345',phone='',reason='x'))
        value=contact_change(dict(schema='rehab-patient-contact-v2',mobile='12345',phone='',email='Patient.Example+test@example.org',reason='x'))
        self.assertEqual(value['email'],'Patient.Example+test@example.org')
        self.assertEqual(contact_fields(value),{'mobile','phone','email'})
        self.assertEqual(contact_fields(old),{'mobile','phone'})
        self.assertNotIn('email',old)
        self.assertEqual(contact_change({**value,'email':''})['email'],'')
    def test_v2_email_rejects_header_injection_and_invalid_addresses(self):
        base=dict(schema='rehab-patient-contact-v2',mobile='',phone='',reason='x')
        for address in ('abc','a@','@example.org','Patient <a@example.org>','a@example.org\nCc:evil@example.org','a@example.org\x00evil'):
            with self.subTest(address=address),self.assertRaises(ValueError):contact_change({**base,'email':address})
        for change in ({'schema':'unknown'},{'user_id':'other'},{'extra':1}):
            with self.subTest(change=change),self.assertRaises(ValueError):contact_change({**base,'email':'a@example.org',**change})
    def test_patient_feedback_is_separate_and_bounded(self):
        self.assertEqual(contact_feedback('reject','  请联系医院核对  '),'请联系医院核对')
        self.assertEqual(contact_feedback('reject',''),'')
        self.assertEqual(contact_feedback('apply',''),'')
        for action,value in [('apply','不应保存'),('reject','x'*1001),('reject','x\x00y'),('invalid',''),('reject',None)]:
            with self.subTest(action=action,value=value),self.assertRaises(ValueError):contact_feedback(action,value)
    def test_phone_is_not_html(self):
        for v in ['<img src=x>','javascript:alert(1)','++','+()-','1\x0023','@evil']:
            with self.assertRaises(ValueError):contact_change(dict(mobile=v,phone='',reason='x'))
    def test_page_rejects_fraction_boolean_negative(self):
        for v in [True,0,-1,'1.5',1.5,'01',10001,None]:
            with self.assertRaises(ValueError):page(v)
    def test_page_accepts_transport_integer(self):self.assertEqual(page('2'),2)
    def test_received_days_validates_window(self):
        self.assertEqual(received_days('7'),7)
        for v in (True,0,31,1.5,'01','',None):
            with self.subTest(v=v),self.assertRaises(ValueError):received_days(v)
    def test_portal_can_use_own_read_api(self):
        for method in ('get_dashboard','get_assessment_detail','get_assessment_comparison','get_treatment_history_detail','get_followup_detail'):
            self.assertTrue(allowed_request('/api/method/rehab.patient_portal_api.'+method))
        self.assertFalse(allowed_request('/api/method/rehab.assessment_api.get_task'))
    def test_contact_withdrawal_handles_are_explicitly_allowed(self):
        for method in ('get_owned_contact_change_handles','cancel_contact_change'):
            self.assertTrue(allowed_request('/api/method/rehab.patient_portal_api.'+method))
    def test_portal_cannot_use_staff_reply_api(self):self.assertFalse(allowed_request('/api/method/rehab.patient_portal_api.reply_message'))
    def test_portal_cannot_use_native_unsafe_booking(self):self.assertFalse(allowed_request('/api/method/healthcare.healthcare.api.patient_portal.make_appointment'))
    def test_portal_cannot_use_generic_rpc(self):self.assertFalse(allowed_request('/api/method/frappe.client.get'))
    def test_portal_cannot_use_raw_rest_versions(self):
        for p in ['/api/resource/Patient','/api/v2/document/Patient/x','/api/v1/resource/Patient']:
            self.assertFalse(allowed_request(p,'rehab.patient_portal_api.get_portal'))
    def test_legacy_cmd_cannot_confuse_router(self):
        self.assertFalse(allowed_request('/api/method/frappe.client.get','rehab.patient_portal_api.get_portal'))
    def test_api_versions_cannot_escape_allowlist(self):
        for v in ['v1/','v2/','']:
            self.assertTrue(allowed_request('/api/'+v+'method/rehab.patient_portal_api.get_portal'))
            self.assertFalse(allowed_request('/api/'+v+'method/healthcare.healthcare.api.patient_portal.get_settings'))
    def test_raw_print_file_and_workspace_blocked(self):
        for p in ['/printview','/private/files/x.pdf','/backups/x','/desk','/patient-portal','/patient_portal']:
            self.assertFalse(allowed_request(p))
    def test_authenticated_web_pages_allowed(self):
        for p in ['/rehab-patient','/rehab-education','/login','/assets/rehab/js/patient_portal.js']:
            self.assertTrue(allowed_request(p))

class OwnFollowupProjection(unittest.TestCase):
    def fixture(self, **changes):
        from rehab.followup_rules import canonical, record_digest
        questions=[dict(key='q1',label='本人情况',kind='YesNo',required=True,choices=[]),dict(key='q2',label='其他情况',kind='Text',required=False,choices=[])]
        answers=dict(performed_at='2026-10-25 10:00:00',method='Telephone',outcome='Completed',respondent='Patient',relationship='',identity_confirmed=True,answers={'q1':False,'q2':None},summary='医护内部结论',needs_action='No',action_plan='',early_reason='')
        answers.update(changes)
        d=dict(name='record',followup_plan='plan',followup_task='task',patient='patient',company='company',recorded_by='clinician',status='Submitted',submitted_at='2026-10-25 10:30:00',outcome=answers['outcome'],task_snapshot=canonical(dict(task='task',plan='plan',questions=questions)),record_json=canonical(answers))
        d['content_digest']=record_digest(d)
        return d
    def test_only_answers_are_projected_and_false_is_not_missing(self):
        value=own_followup_answers(self.fixture(),'task','plan')
        self.assertEqual(value['answers'],[dict(question='本人情况',kind='YesNo',answer=False),dict(question='其他情况',kind='Text',answer=None)])
        self.assertNotIn('医护内部结论',str(value))
    def test_guardian_answers_are_not_disclosed_as_patient_answers(self):
        self.assertIsNone(own_followup_answers(self.fixture(respondent='Guardian',relationship='家属'),'task','plan'))
    def test_altered_record_or_wrong_task_rejected(self):
        d=self.fixture();d['record_json']=d['record_json'].replace('医护内部结论','篡改')
        with self.assertRaises(ValueError):own_followup_answers(d,'task','plan')
        with self.assertRaises(ValueError):own_followup_answers(self.fixture(),'another','plan')
    def test_outcome_and_archival_status_cannot_be_forged(self):
        for key,value in [('outcome','NoAnswer'),('status','Draft'),('submitted_at',None)]:
            d=self.fixture();d[key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):own_followup_answers(d,'task','plan')

if __name__=='__main__':unittest.main()

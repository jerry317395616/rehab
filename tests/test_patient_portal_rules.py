import unittest
from rehab.patient_portal_rules import allowed_request,contact_change,expiry,consent,digest,POLICY,page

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
    def test_phone_is_not_html(self):
        for v in ['<img src=x>','javascript:alert(1)','++','+()-','1\x0023','@evil']:
            with self.assertRaises(ValueError):contact_change(dict(mobile=v,phone='',reason='x'))
    def test_page_rejects_fraction_boolean_negative(self):
        for v in [True,0,-1,'1.5',1.5,'01',10001,None]:
            with self.assertRaises(ValueError):page(v)
    def test_page_accepts_transport_integer(self):self.assertEqual(page('2'),2)
    def test_portal_can_use_own_read_api(self):
        for method in ('get_dashboard','get_assessment_detail','get_assessment_comparison','get_treatment_history_detail'):
            self.assertTrue(allowed_request('/api/method/rehab.patient_portal_api.'+method))
        self.assertFalse(allowed_request('/api/method/rehab.assessment_api.get_task'))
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

if __name__=='__main__':unittest.main()

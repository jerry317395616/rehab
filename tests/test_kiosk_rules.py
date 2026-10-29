from datetime import datetime,timedelta
import copy,unittest
from rehab.kiosk_rules import station_content,parse,token,token_hash,valid_window,allowed_request,PREFIX
from rehab.patient_portal_rules import allowed_request as patient_request

class KioskRules(unittest.TestCase):
 def test_explicit_station_scope_and_expiry(self):
  v=dict(title='现场终端',company='Synthetic',kiosk_user='station@example.invalid',location='Synthetic only',expires_on='2026-10-30')
  self.assertEqual(station_content(v,'2026-10-29'),v)
  for change in ({'expires_on':'2026-10-28'},{'expires_on':'2028-10-29'},{'patient':'X'},{'kiosk_user':''}):
   a=copy.deepcopy(v);a.update(change)
   with self.subTest(change=change),self.assertRaises(ValueError):station_content(a,'2026-10-29')
 def test_credential_is_opaque_bounded_and_domain_separated(self):
  a=token('s'*32,'a'*64,['site','station','grant','task']);self.assertEqual(parse(a),a);self.assertEqual(len(a),len(PREFIX)+43);self.assertEqual(len(token_hash(a)),64)
  for binding in (['other','station','grant','task'],['site','other','grant','task'],['site','station','other','task'],['site','station','grant','other']):self.assertNotEqual(token('s'*32,'a'*64,binding),a)
  self.assertNotEqual(token('q'*32,'a'*64,['site','station','grant','task']),a)
 def test_invalid_credentials_and_urls_are_not_followed(self):
  for v in (None,'https://example.invalid/patient','PATIENT-1',PREFIX+'a'*44,PREFIX+'a'*42,PREFIX+'a'*42+'/',PREFIX+'a'*43+'\n'):
   with self.subTest(v=v),self.assertRaises(ValueError):parse(v)
 def test_missing_or_weak_secret_and_nonce_reject_generation(self):
  for s,n in [('', 'a'*64),('short','a'*64),('s'*32,'x'*64),('s'*32,'a'*63)]:
   with self.subTest(s=s,n=n),self.assertRaises(ValueError):token(s,n,[])
 def test_actual_window_is_one_minute_and_cannot_outlive_task(self):
  start=datetime(2026,10,29,10);end=start+timedelta(seconds=60);task=start+timedelta(minutes=30)
  self.assertTrue(valid_window(start,end,start+timedelta(seconds=59),task))
  for issue,expiry,now,last in [(start,end,end,task),(start,end,start-timedelta(seconds=1),task),(start,start,start,task),(start,end+timedelta(seconds=1),start,task),(start,end,start,end-timedelta(seconds=1))]:
   with self.subTest(expiry=expiry,now=now),self.assertRaises(ValueError):valid_window(issue,expiry,now,last)
 def test_dedicated_terminal_cannot_reach_general_patient_or_file_endpoints(self):
  for p in ('/api/resource/Patient','/api/v2/document/Patient','/api/method/frappe.client.get','/api/method/rehab.patient_portal_api.get_dashboard','/private/files/test.pdf','/files/a.png','/desk','/rehab-patient'):
   self.assertFalse(allowed_request(p),p)
  for p in ('/rehab-kiosk','/assets/rehab/js/kiosk.js','/api/method/rehab.kiosk_api.preview','/api/v1/method/rehab.kiosk_api.confirm','/api/v2/method/logout'):self.assertTrue(allowed_request(p),p)
 def test_conflicting_dispatcher_and_query_method_are_rejected(self):
  self.assertFalse(allowed_request('/api/method/rehab.kiosk_api.preview','logout'));self.assertFalse(allowed_request('/api/resource/Patient','logout'));self.assertFalse(allowed_request('/assets/harmless.js','frappe.client.get'))
 def test_patient_can_issue_own_pass_but_cannot_consume_as_a_terminal(self):
  for method in ('get_options','create_pass','get_state','cancel_pass'):self.assertTrue(patient_request('/api/method/rehab.arrival_pass_api.'+method))
  self.assertFalse(patient_request('/api/method/rehab.kiosk_api.confirm'));self.assertFalse(allowed_request('/api/method/rehab.arrival_pass_api.create_pass'))

if __name__=='__main__':unittest.main()

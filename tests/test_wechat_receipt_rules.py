import unittest,json
from unittest.mock import patch
from rehab import wechat_receipt_rules as R
from rehab.assessment_rules import digest

SETTINGS=dict(enabled=1,company='TEST hospital',app_id='wx0123456789abcdef',original_id='gh_test_account',token='fixtureCallbackToken',aes_key='A'*43)
NOW=1793250000
WHO='o_fixture_member_0123456789'


def event(status='success',at=NOW):
    return dict(ToUserName='gh_test_account',FromUserName=WHO,CreateTime=at,MsgType='event',Event='TEMPLATESENDJOBFINISH',MsgID=2106918981956616192,Status=status)


def row(status='success',at=NOW):
    v=R.normalized(event(status,at),'a'*64,NOW);v.update(company='TEST hospital',received_at='2026-10-29 12:00:00.123456',verifier_digest='b'*64,packet_digest='c'*64)
    v['event_digest']=digest(R.payload(v));return v


class WeChatReceiptRulesTests(unittest.TestCase):
    def test_disabled_receiver_is_inert(self):
        for v in (None,{},dict(enabled=0),dict(enabled=False)):self.assertIsNone(R.profile(v))

    def test_configuration_requires_real_key_and_account_shape(self):
        self.assertIsNotNone(R.profile(SETTINGS))
        for k,values in {'enabled':['1',2],'app_id':['wx_fake',None],'company':['',None],'original_id':['',None,'<x>'],'token':['',None,'with space','x'*33],'aes_key':['',None,'A'*42,'A'*42+'B','A'*43+'=']}.items():
            for v in values:
                with self.subTest(key=k,value=v),self.assertRaises(R.ConfigurationError):R.profile({**SETTINGS,k:v})

    def test_private_configuration_is_not_repr_and_account_identity_is_stable(self):
        p=R.profile(SETTINGS);self.assertNotIn(SETTINGS['token'],repr(p))
        changed=R.profile({**SETTINGS,'token':'rotatedCallbackToken'});self.assertNotEqual(p.fingerprint,changed.fingerprint)
        self.assertNotEqual(R.account_key('site','company','app'),R.account_key('other','company','app'))
        self.assertNotEqual(R.account_key('site','company','app'),R.account_key('site','other','app'))

    def test_signature_requires_fresh_timestamp_and_fixed_shape(self):
        import hashlib
        ts=str(NOW);nonce='fixture';sig=hashlib.sha1(''.join(sorted([SETTINGS['token'],ts,nonce])).encode()).hexdigest()
        R.check_signature(SETTINGS['token'],ts,nonce,sig,NOW)
        old=str(NOW-301);old_sig=hashlib.sha1(''.join(sorted([SETTINGS['token'],old,nonce])).encode()).hexdigest()
        for at,n,s in [(old,nonce,old_sig),(ts,'bad nonce',sig),(ts,nonce,'0'*40),(ts,nonce,True)]:
            with self.assertRaises(ValueError):R.check_signature(SETTINGS['token'],at,n,s,NOW)

    def test_bad_signature_never_reaches_decryption(self):
        raw=json.dumps({'ToUserName':SETTINGS['original_id'],'Encrypt':'AAAA'}).encode()
        with patch.object(R,'decrypt') as decrypt:
            with self.assertRaises(ValueError):R.authenticated_payload(raw,R.profile(SETTINGS),dict(encrypt_type='aes',timestamp=str(NOW),nonce='x',msg_signature='0'*40),NOW)
            decrypt.assert_not_called()

    def test_plaintext_cannot_be_used_as_receipt_evidence(self):
        with self.assertRaises(ValueError):R.authenticated_payload(json.dumps(event()).encode(),R.profile(SETTINGS),{},NOW)

    def test_json_and_xml_reject_duplicates_dtd_and_nested_fields(self):
        self.assertEqual(R.object_payload(b'<xml><Status><![CDATA[success]]></Status></xml>'),{'Status':'success'})
        for raw in (b'{"x":1,"x":2}',b'<xml><x>1</x><x>2</x></xml>',b'<!DOCTYPE xml [<!ENTITY x "abc">]><xml/>',b'<xml><x><y>z</y></x></xml>',b'\xff',b'x'*(R.LIMIT+1)):
            with self.subTest(raw=raw[:50]),self.assertRaises(ValueError):R.object_payload(raw)

    def test_only_template_delivery_event_is_persistable(self):
        self.assertIsNone(R.normalized({**event(),'Event':'subscribe'},'a'*64,NOW))
        self.assertIsNone(R.normalized({**event(),'MsgType':'text'},'a'*64,NOW))

    def test_provider_results_are_separate_from_read_status(self):
        for value,want in [('success','Delivered'),('failed:user block','Rejected'),('failed: system failed','Failed'),('<img src=x> private','Unknown')]:
            r=R.normalized(event(value),'a'*64,NOW);self.assertEqual(r['status'],want);self.assertNotIn('FromUserName',r);self.assertNotIn(value,str(r)) if want=='Unknown' else None
        self.assertEqual(row()['message_id'],'2106918981956616192')

    def test_event_time_identity_and_numeric_ids_are_strict(self):
        for key,values in {'FromUserName':['@all','a|b',None], 'CreateTime':[True,NOW+301,1.5], 'MsgID':[True,0,1.5,'001',2**64],'Status':[None,'','x'*257]}.items():
            for v in values:
                with self.subTest(key=key,value=v),self.assertRaises(ValueError):R.normalized({**event(),key:v},'a'*64,NOW)

    def test_retry_key_ignores_transport_serialization_and_random_cipher_prefix(self):
        a=R.normalized(event(),'a'*64,NOW);b=R.normalized({**event(),'CreateTime':str(NOW),'MsgID':str(event()['MsgID'])},'a'*64,NOW)
        self.assertEqual(a['receipt_key'],b['receipt_key'])
        self.assertNotEqual(a['receipt_key'],R.normalized(event('failed:user block'),'a'*64,NOW)['receipt_key'])

    def test_retained_receipt_payload_detects_changes(self):
        r=row();R.validate(r)
        with self.assertRaises(ValueError):R.validate({**r,'status':'Rejected'})
        bad={**r,'status_digest':'d'*64};bad['event_digest']=digest(R.payload(bad))
        with self.assertRaises(ValueError):R.validate(bad)

    def test_absent_conflicting_unknown_and_overflow_are_never_success(self):
        self.assertEqual(R.summarize([])['status'],'None')
        self.assertEqual(R.summarize([row()])['status'],'Delivered')
        self.assertEqual(R.summarize([row(),row('failed:user block')])['status'],'Conflict')
        self.assertEqual(R.summarize([row('unknown')])['status'],'Unknown')
        self.assertFalse(R.summarize([row()],True)['available'])

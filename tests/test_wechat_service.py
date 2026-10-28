import unittest
from datetime import datetime
from urllib.parse import urlsplit,parse_qs
from unittest.mock import patch
from rehab.wechat_service_rules import profile,ConfigurationError,openid,state,session_hash,authorization_url,response,message
from rehab import wechat_service_transport as transport

SETTINGS=dict(enabled=1,company='Hospital',app_id='wx0123456789abcdef',secret='fixture_secret_not_real',public_url='https://rehab.example.test',template_id='fixture_template_id',fields={'thing1':'notice','time2':'detected_datetime','character_string3':'reference'})
IDENTITY='o_fixture_member_0123456789'


class WeChatServiceTests(unittest.TestCase):
    def config(self,**values):return profile({**SETTINGS,**values},'rehab.example.test')

    def test_disabled_is_inert(self):
        for v in (None,{},dict(enabled=0),dict(enabled=False)):self.assertIsNone(profile(v,'site'))

    def test_configuration_requires_actual_template_and_only_safe_value_sources(self):
        for k,values in {'enabled':['1',2], 'app_id':['wx_fixture','bad',None], 'secret':['',None,'short'], 'public_url':[None,1,'http://rehab.example.test','https://other.test','https://u:p@rehab.example.test','https://rehab.example.test:bad','https://rehab.example.test/a'], 'template_id':['',None,'<bad>'], 'fields':[{},[],{'first':'notice'},{'thing1':'patient_name'},{'thing1':{}},{'bad.key':'notice'}]}.items():
            for v in values:
                with self.subTest(key=k,value=v),self.assertRaises(ConfigurationError):self.config(**{k:v})

    def test_configuration_changes_require_new_proof_and_never_repr_secrets(self):
        p=self.config();self.assertNotIn(SETTINGS['secret'],repr(p))
        for k,v in [('secret','changed_fixture_secret'),('template_id','new_fixture_template'),('company','Other'),('fields',{'thing1':'reference'})]:self.assertNotEqual(p.fingerprint,self.config(**{k:v}).fingerprint)

    def test_identity_and_opaque_state_are_single_values(self):
        self.assertEqual(openid(IDENTITY),IDENTITY);self.assertEqual(state('a'*64),'a'*64)
        for v in ('@all','a|b','x','has spaces 123456789'):
            with self.assertRaises(ValueError):openid(v)
        for v in ('a'*63,'A'*64,'x'*64,None):
            with self.assertRaises(ValueError):state(v)

    def test_oauth_is_base_scope_and_fixed_same_site_callback(self):
        u=urlsplit(authorization_url(self.config(),'a'*64));q=parse_qs(u.query)
        self.assertEqual(u.hostname,'open.weixin.qq.com');self.assertEqual(u.fragment,'wechat_redirect')
        self.assertEqual(q['scope'],['snsapi_base']);self.assertEqual(q['redirect_uri'],['https://rehab.example.test/rehab-wechat-verify'])
        self.assertNotIn(SETTINGS['secret'],u.geturl())

    def test_session_proof_is_bound_to_both_user_and_sid(self):
        p=session_hash('key','user','s'*32)
        for args in [('key','other','s'*32),('key','user','t'*32),('other','user','s'*32)]:self.assertNotEqual(p,session_hash(*args))
        for sid in ('Guest','',None,'x'):
            with self.assertRaises(ValueError):session_hash('key','user',sid)

    def test_message_contains_no_caller_clinical_text_and_provider_dedup_key(self):
        m=message(self.config(),IDENTITY,'0123456789abcdef',datetime(2026,10,29,10,20,30))
        self.assertEqual(m['data'],{'thing1':{'value':'有新的康复业务提示'},'time2':{'value':'2026-10-29 10:20'},'character_string3':{'value':'0123456789abcdef'}})
        self.assertEqual(m['client_msg_id'],'0123456789abcdef');self.assertEqual(m['url'],'https://rehab.example.test/app/rehab-alerts')
        self.assertEqual(set(m),{'touser','template_id','url','data','client_msg_id'})
        with self.assertRaises(ValueError):message(self.config(),IDENTITY,'Patient-123',datetime.now())

    def test_numeric_msgid_is_not_coerced_through_javascript_float(self):
        r=response(dict(errcode=0,msgid=2106918981956616192));self.assertEqual(r.status,'Accepted');self.assertEqual(r.message_id,'2106918981956616192')
        for v in ({},None,dict(errcode='0'),dict(errcode=False,msgid=1),dict(errcode=0,msgid=True),dict(errcode=0,msgid=1.5),dict(errcode=0,msgid='123')):self.assertEqual(response(v).status,'Unknown')
        r=response(dict(errcode=43004,errmsg='private openid'));self.assertEqual(r.status,'Failed');self.assertNotIn('private',repr(r))

    def test_stable_token_success_can_omit_errcode(self):
        with patch.object(transport,'request',return_value=dict(access_token='fixture',expires_in=7200)) as req:
            self.assertEqual(transport.token(self.config()),('fixture',7140));self.assertFalse(req.call_args.kwargs['payload']['force_refresh'])
        with patch.object(transport,'request',return_value=dict(errcode=40001,errmsg='private')):self.assertIsNone(transport.token(self.config()))

    def test_oauth_exchange_never_fetches_userinfo_or_exposes_tokens(self):
        with patch.object(transport,'request',return_value=dict(access_token='secret',expires_in=7200,openid=IDENTITY,scope='snsapi_base')) as req:
            self.assertEqual(transport.exchange(self.config(),'code'),(IDENTITY,'Verified'));self.assertEqual(req.call_count,1);self.assertEqual(req.call_args.args[0],'exchange')
        for v in (dict(errcode=40029),dict(access_token='a',expires_in=7200,openid=IDENTITY,scope='snsapi_userinfo'),dict(access_token='a',expires_in=7200,openid=IDENTITY,scope='snsapi_base',is_snapshotuser=1)):
            with patch.object(transport,'request',return_value=v):self.assertIsNone(transport.exchange(self.config(),'code')[0])

    def test_uncertain_exchange_and_send_are_not_retried(self):
        with patch.object(transport,'request',side_effect=TimeoutError('private token')) as req:
            self.assertEqual(transport.exchange(self.config(),'code'),(None,'Unknown'));self.assertEqual(req.call_count,1)
        with patch.object(transport,'request',side_effect=TimeoutError('private token')) as req:
            r=transport.send('token',{});self.assertEqual(r.status,'Unknown');self.assertEqual(req.call_count,1);self.assertNotIn('private',repr(r))

    def test_arbitrary_endpoints_are_rejected(self):
        with self.assertRaises(ValueError):transport.request('https://evil.test')

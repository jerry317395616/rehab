import unittest
from unittest.mock import patch
from rehab.wecom_rules import profile,ConfigurationError,response,message,code_hash
from rehab import wecom_transport as transport

SETTINGS=dict(enabled=1,company='Hospital',corp_id='ww_fixture',agent_id=10001,secret='fixture_secret_only',public_url='https://rehab.example.test')


class WeComRulesTests(unittest.TestCase):
    def config(self,**values):return profile({**SETTINGS,**values},'rehab.example.test')

    def test_disabled_is_inert_and_never_needs_credentials(self):
        for value in (None,{},dict(enabled=0),dict(enabled=False)):
            self.assertIsNone(profile(value,'site'))

    def test_invalid_config_fails_closed(self):
        for key,values in {'enabled':['1','true',2], 'corp_id':['',None,'a\nb'], 'secret':['',None,'short','with space secret'],
            'agent_id':[0,-1,True,'100'], 'company':['',None], 'public_url':['http://rehab.example.test','https://other.example.test','https://rehab.example.test:bad','https://u:p@rehab.example.test','https://rehab.example.test/a','https://rehab.example.test?q=1','https://rehab.example.test#x']}.items():
            for v in values:
                with self.subTest(key=key,value=v),self.assertRaises(ConfigurationError):self.config(**{key:v})

    def test_secrets_are_not_in_repr_and_rotation_invalidates_proof(self):
        p=self.config();self.assertNotIn(SETTINGS['secret'],repr(p))
        for k,v in [('secret','changed_fixture_secret'),('agent_id',10002),('corp_id','ww_other'),('company','Other')]:
            self.assertNotEqual(p.fingerprint,self.config(**{k:v}).fingerprint)

    def test_exactly_one_person_and_no_clinical_payload(self):
        p=self.config();m=message(p,'member_1',reference='0123456789abcdef')
        self.assertEqual(m['touser'],'member_1');self.assertEqual(m['agentid'],10001)
        self.assertEqual(m['enable_duplicate_check'],1);self.assertEqual(m['safe'],1)
        self.assertEqual(set(m),{'touser','msgtype','agentid','text','safe','enable_duplicate_check','duplicate_check_interval'})
        for who in ('@all','a|b','a,b','a;b'):
            with self.assertRaises(ValueError):message(p,who,reference='0123456789abcdef')
        for ref in ('Patient-123','0123','<script>',None):
            with self.assertRaises(ValueError):message(p,'member',reference=ref)

    def test_challenge_is_explicit_and_not_a_business_message(self):
        m=message(self.config(),'member',code='123456');self.assertIn('123456',m['text']['content']);self.assertNotIn('/app/',m['text']['content'])
        with self.assertRaises(ValueError):message(self.config(),'member',code='123456',reference='0123456789abcdef')
        with self.assertRaises(ValueError):message(self.config(),'member',code='abc123')

    def test_only_explicit_single_recipient_acceptance_is_accepted(self):
        self.assertEqual(response(dict(errcode=0,msgid='id-123')).status,'Accepted')
        for key in ('invaliduser','invalidparty','invalidtag','unlicenseduser'):
            self.assertEqual(response(dict(errcode=0,msgid='id',**{key:'rejected-private-id'})).status,'Failed')
        for value in (None,[],{},dict(errcode='0'),dict(errcode=False),dict(errcode=0),dict(errcode=0,msgid='<script>')):
            self.assertEqual(response(value).status,'Unknown')
        r=response(dict(errcode=40014,errmsg='sensitive details'))
        self.assertEqual(r.code,'PROVIDER_40014');self.assertNotIn('sensitive',repr(r))

    def test_hash_binds_site_person_and_challenge(self):
        a=code_hash('key','binding','challenge','123456')
        for args in [('key2','binding','challenge','123456'),('key','other','challenge','123456'),('key','binding','other','123456'),('key','binding','challenge','000000')]:self.assertNotEqual(a,code_hash(*args))

    def test_uncertain_post_is_never_retried(self):
        with patch.object(transport,'request',side_effect=TimeoutError('private token')) as req:
            result=transport.send('private-token',{'text':{}})
        self.assertEqual(req.call_count,1);self.assertEqual(result.status,'Unknown');self.assertNotIn('private',repr(result))

    def test_provider_rejection_does_not_retry(self):
        with patch.object(transport,'request',return_value=dict(errcode=42001,errmsg='private')) as req:
            self.assertEqual(transport.send('secret',{}).code,'PROVIDER_42001')
        self.assertEqual(req.call_count,1)

    def test_token_requires_typed_success_and_finite_lifetime(self):
        with patch.object(transport,'request',return_value=dict(errcode=0,access_token='fixture',expires_in=7200)):
            self.assertEqual(transport.token(self.config()),('fixture',7140))
        for value in ({},dict(errcode=0,access_token='a',expires_in=30),dict(errcode='0',access_token='a',expires_in=7200),dict(errcode=0,access_token='a',expires_in=True)):
            with patch.object(transport,'request',return_value=value):self.assertIsNone(transport.token(self.config()))

    def test_no_caller_controlled_urls_or_redirects(self):
        with self.assertRaises(ValueError):transport.request('https://evil.test',{})
        self.assertIsNone(transport.NoRedirect().redirect_request(None,None,302,'',{},'https://evil.test'))

import copy,json,unittest
from rehab.assistant_rules import normalize_policy,endpoint,retrieve,reply,model_messages

def policy():return dict(schema='rehab-ai-policy-v1',company='TEST Company',title='TEST authorization',valid_from='2026-10-01',valid_to='2026-10-31',review_due_on='2026-10-31',reference='TEST explicit model processing and book excerpt license',processing_location='Internal',modes=['Professional'],articles=['TEST knowledge'],allow_plan_processing=False)
def document(name='k1',title='肩关节活动知识',body='肩关节活动以医院已核对的康复安排为依据。'):
    return dict(name=name,version=2,digest='digest-'+name,content=dict(title=title,summary=title,blocks=[dict(kind='Paragraph',key='p1',text=body)]))

class AssistantRules(unittest.TestCase):
    def test_explicit_policy_round_trip(self):self.assertEqual(normalize_policy(policy()),policy())
    def test_plan_requires_processing_authorization(self):
        p=policy();p['modes'].append('Plan')
        with self.assertRaises(ValueError):normalize_policy(p)
    def test_plan_permission_cannot_silently_enable_other_mode(self):
        p=policy();p['allow_plan_processing']=True
        with self.assertRaises(ValueError):normalize_policy(p)
    def test_plan_with_explicit_authorization(self):
        p=policy();p['modes']=['Plan','Education'];p['allow_plan_processing']=True;self.assertTrue(normalize_policy(p)['allow_plan_processing'])
    def test_modes_cannot_repeat(self):
        p=policy();p['modes']*=2
        with self.assertRaises(ValueError):normalize_policy(p)
    def test_knowledge_version_cannot_repeat(self):
        p=policy();p['articles']*=2
        with self.assertRaises(ValueError):normalize_policy(p)
    def test_no_implicit_unlimited_knowledge(self):
        p=policy();p['articles']=[]
        with self.assertRaises(ValueError):normalize_policy(p)
    def test_review_date_limits_use(self):
        p=policy();p['review_due_on']='2026-11-01'
        with self.assertRaises(ValueError):normalize_policy(p)
    def test_unknown_policy_controls_rejected(self):
        p=policy();p['bypass_approval']=True
        with self.assertRaises(ValueError):normalize_policy(p)
    def test_boolean_not_truthy_string(self):
        p=policy();p['allow_plan_processing']='false'
        with self.assertRaises(ValueError):normalize_policy(p)
    def test_complete_policy_limit(self):
        p=policy();p['articles']=['k'+str(i) for i in range(201)]
        with self.assertRaises(ValueError):normalize_policy(p)
    def test_internal_loopback_address(self):self.assertEqual(endpoint('http://127.0.0.1:18000/v1/','Internal'),'http://127.0.0.1:18000/v1')
    def test_internal_private_address(self):self.assertEqual(endpoint('https://10.2.3.4/v1','Internal'),'https://10.2.3.4/v1')
    def test_public_domain_cannot_claim_internal(self):
        with self.assertRaises(ValueError):endpoint('https://model.example.com/v1','Internal')
    def test_external_transport_needs_tls(self):
        with self.assertRaises(ValueError):endpoint('http://model.example.com/v1','External')
    def test_url_embedded_secret_rejected(self):
        with self.assertRaises(ValueError):endpoint('https://user:password@example.com/v1','External')
    def test_query_url_rejected(self):
        with self.assertRaises(ValueError):endpoint('http://localhost/v1?next=https://example.com','Internal')
    def test_link_local_is_not_an_internal_model(self):
        with self.assertRaises(ValueError):endpoint('http://169.254.169.254/v1','Internal')
    def test_chinese_retrieval_is_source_bounded(self):
        p=retrieve('肩关节活动',[document(),document('k2','膝部知识','膝部练习内容。')]);self.assertTrue(p);self.assertEqual(p[0]['source'],'k1');self.assertEqual(p[0]['version'],2);self.assertEqual(p[0]['digest'],'digest-k1')
    def test_english_normalization(self):
        p=retrieve('ＳＨＯＵＬＤＥＲ',[document(title='shoulder guidance',body='Shoulder rehabilitation information.')]);self.assertTrue(p)
    def test_no_match_never_invents_source(self):self.assertEqual(retrieve('unrelated',[document()]),[])
    def test_empty_corpus(self):self.assertEqual(retrieve('肩关节',[]),[])
    def test_source_order_reproducible(self):
        a=document('a');b=document('b');self.assertEqual(retrieve('肩关节',[b,a]),retrieve('肩关节',[a,b]))
    def test_long_paragraph_end_is_searchable(self):
        d=document(body='甲'*2500+'可检索的腕关节安排');p=retrieve('腕关节',[d]);self.assertTrue(any('腕关节' in x['text'] for x in p));self.assertTrue(all(len(x['text'])<=1000 for x in p))
    def test_complete_source_limit_not_truncated(self):
        with self.assertRaises(ValueError):retrieve('肩关节',[document(str(i)) for i in range(201)])
    def test_complete_bytes_limit_not_truncated(self):
        with self.assertRaises(ValueError):retrieve('肩关节',[document(body='甲'*1500000)])
    def test_cited_reply_validates_current_ids(self):
        p=retrieve('肩关节',[document()]);v=reply(json.dumps(dict(answer='查看原有安排。',citations=['K1'],insufficient=False)),p);self.assertEqual(v['citations'],['K1'])
    def test_unknown_reply_citation_rejected(self):
        with self.assertRaises(ValueError):reply(json.dumps(dict(answer='content',citations=['K999'],insufficient=False)),retrieve('肩关节',[document()]))
    def test_uncited_positive_answer_rejected(self):
        with self.assertRaises(ValueError):reply(json.dumps(dict(answer='content',citations=[],insufficient=False)),[])
    def test_duplicate_citation_rejected(self):
        with self.assertRaises(ValueError):reply(json.dumps(dict(answer='content',citations=['K1','K1'],insufficient=False)),retrieve('肩关节',[document()]))
    def test_insufficient_answer_explicit(self):self.assertTrue(reply(json.dumps(dict(answer='当前资料不足。',citations=[],insufficient=True)),[])['insufficient'])
    def test_model_cannot_add_tool_or_url_fields(self):
        with self.assertRaises(ValueError):reply(json.dumps(dict(answer='content',citations=[],insufficient=True,tool='write_order')),[])
    def test_model_fence_not_mistaken_for_valid_structure(self):
        with self.assertRaises(ValueError):reply('```json\n{}\n```',[])
    def test_reply_text_is_literal(self):
        v=reply(json.dumps(dict(answer='<script>literal</script>',citations=[],insufficient=True)),[]);self.assertEqual(v['answer'],'<script>literal</script>')
    def test_request_contains_only_projected_source_content(self):
        p=retrieve('肩关节',[document()]);m=model_messages('问题',p,'Professional');body=json.loads(m[1]['content']);self.assertEqual(set(body['knowledge'][0]),{'id','title','text'});self.assertNotIn('digest-k1',m[1]['content'])
    def test_cited_plan_id_can_be_verified(self):
        v=reply(json.dumps(dict(answer='原计划次数。',citations=['P1'],insufficient=False)),[dict(id='P1')]);self.assertEqual(v['citations'],['P1'])
    def test_workflow_only_can_authorize_software_instructions(self):
        p=policy();p['modes']=['Workflow'];p['articles']=[];self.assertEqual(normalize_policy(p)['articles'],[])
    def test_software_workflow_sources_keep_real_navigation_identity(self):
        from rehab.assistant_guides import documents
        r=retrieve('如何改期转派治疗排程',documents());self.assertTrue(r);self.assertEqual(r[0]['source_type'],'Application Guide');self.assertTrue(any(p['source_route']=='rehab-schedule' for p in r))
    def test_software_guide_budget_does_not_expand_medical_corpus_limit(self):
        from rehab.assistant_guides import documents
        with self.assertRaises(ValueError):retrieve('排程',[document(str(i)) for i in range(201)]+documents())
    def test_plan_is_a_separate_projected_source(self):
        p=dict(id='P1',title='本人计划',text='{"sessions_planned":8}',source='PRIVATE_ORDER_ID',source_type='Rehab Order')
        data=json.loads(model_messages('本人的计划次数',[p],'Plan')[1]['content']);self.assertEqual(data['knowledge'],[]);self.assertEqual(data['own_plan'],[dict(id='P1',title='本人计划',text='{"sessions_planned":8}')]);self.assertNotIn('PRIVATE_ORDER_ID',str(data))
    def test_processing_contract_binds_system_instructions(self):
        from unittest.mock import patch
        from rehab.assistant_rules import contract_digest
        first=contract_digest()
        with patch('rehab.assistant_rules.SYSTEM','TEST changed handling constraints'):self.assertNotEqual(first,contract_digest())

if __name__=='__main__':unittest.main()

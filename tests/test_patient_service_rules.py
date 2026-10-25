import copy
import unittest
import json
from pathlib import Path
from rehab.patient_portal_rules import allowed_request, POLICY
from rehab.patient_service_rules import (make_code, parse_code, code_hash, normalize_form,
    answers, blueprint, distribution, visit_window, visit_ready, VISIT_POLICY, FEEDBACK_POLICY)


class PatientServiceRules(unittest.TestCase):
    def setUp(self):
        self.form = blueprint(); self.form['review_due_on'] = '2026-12-31'

    def test_code_is_opaque_and_deterministic_for_idempotent_retrieval(self):
        code = make_code('a'*44, 'b'*64, ['access', 'task', 'expiry'])
        self.assertEqual(parse_code(code), code)
        self.assertEqual(code, make_code('a'*44, 'b'*64, ['access', 'task', 'expiry']))
        self.assertNotIn('access', code); self.assertNotIn('task', code)
        self.assertEqual(len(code_hash(code)), 64)

    def test_code_changes_with_every_binding_component_and_site_secret(self):
        code = make_code('a'*44, 'b'*64, ['access', 'task', 'expiry'])
        for secret, nonce, binding in [('z'*44,'b'*64,['access','task','expiry']),
                ('a'*44,'c'*64,['access','task','expiry']),('a'*44,'b'*64,['other','task','expiry']),
                ('a'*44,'b'*64,['access','other','expiry']),('a'*44,'b'*64,['access','task','later'])]:
            self.assertNotEqual(code, make_code(secret, nonce, binding))

    def test_code_rejects_urls_html_native_barcodes_and_invalid_size(self):
        for value in ['https://evil.invalid/visit','javascript:alert(1)','<img src=x>','task-123','rehab-visit:v2:'+'a'*43,
                'rehab-visit:v1:'+'a'*42,'rehab-visit:v1:'+'a'*44,None,True,{'code':'a'}]:
            with self.subTest(value=value), self.assertRaises(ValueError):parse_code(value)

    def test_code_requires_secure_existing_key_and_random_source(self):
        for secret,nonce in [(None,'b'*64),('short','b'*64),('a'*44,'fixed'),('a'*44,'B'*64)]:
            with self.assertRaises(ValueError):make_code(secret,nonce,[])

    def test_site_binding_prevents_reusing_a_code_in_a_cloned_site(self):
        first=make_code('a'*44,'b'*64,['production-site','access','task','expiry'])
        second=make_code('a'*44,'b'*64,['test-site','access','task','expiry'])
        self.assertNotEqual(first,second)

    def test_arrival_uses_real_hospital_day_and_not_clinical_completion(self):
        self.assertTrue(visit_window('2026-10-25 10:00:00','2026-10-25 10:30:00','2026-10-25 08:00:00'))
        self.assertTrue(visit_window('2026-10-25 10:00:00','2026-10-25 10:30:00','2026-10-25 10:29:59'))

    def test_arrival_rejects_ended_future_day_prior_day_and_reversed_slot(self):
        for start,end,now in [('2026-10-25 10:00','2026-10-25 10:30','2026-10-25 10:30'),
                ('2026-10-26 10:00','2026-10-26 10:30','2026-10-25 08:00'),
                ('2026-10-24 23:30','2026-10-25 00:30','2026-10-25 00:05'),
                ('2026-10-25 11:00','2026-10-25 10:30','2026-10-25 08:00')]:
            with self.assertRaises(ValueError):visit_window(start,end,now)

    def test_reviewed_nonsubmittable_order_can_arrive_without_claiming_execution(self):
        source=dict(task=dict(status='Scheduled',starts_at='2026-10-25 10:00',ends_at='2026-10-25 10:30'),
            order=dict(docstatus='0',status='Awaiting Signature',reviewed_at='2026-10-25 08:00'))
        self.assertTrue(visit_ready(source,'2026-10-25 09:00'))
        for status in ('Pending Review','Draft','Cancelled','Rejected'):
            bad=copy.deepcopy(source);bad['order']['status']=status
            with self.assertRaises(ValueError):visit_ready(bad,'2026-10-25 09:00')

    def test_arrival_rejects_fake_native_submit_unreviewed_and_closed_tasks(self):
        source=dict(task=dict(status='Scheduled',starts_at='2026-10-25 10:00',ends_at='2026-10-25 10:30'),
            order=dict(docstatus='0',status='Authorized',reviewed_at='2026-10-25 08:00'))
        for mutate in [lambda s:s['order'].update(docstatus='1'),lambda s:s['order'].update(reviewed_at=None),lambda s:s['task'].update(status='Completed')]:
            bad=copy.deepcopy(source);mutate(bad)
            with self.assertRaises(ValueError):visit_ready(bad,'2026-10-25 09:00')

    def test_blueprint_is_a_fresh_draft_without_automatic_review_date(self):
        first=blueprint();first['questions'][0]['title']='changed'
        self.assertNotEqual(first['questions'][0]['title'],blueprint()['questions'][0]['title'])
        self.assertEqual(blueprint()['review_due_on'],'')
        with self.assertRaises(ValueError):normalize_form(blueprint())

    def test_form_requires_unique_keys_literal_labels_and_real_booleans(self):
        for mutate in [lambda f:f['questions'].append(copy.deepcopy(f['questions'][0])),
                lambda f:f['questions'][0].update(required='true'),
                lambda f:f['questions'][0].update(key='bad.key'),
                lambda f:f['questions'][0]['choices'].append(copy.deepcopy(f['questions'][0]['choices'][0]))]:
            f=copy.deepcopy(self.form);mutate(f)
            with self.assertRaises(ValueError):normalize_form(f)

    def test_form_rejects_unrecognized_structures_and_excessive_content(self):
        for value in [None,[],{**self.form,'score_formula':'invented'}, {**self.form,'questions':[]},
                {**self.form,'questions':[dict(key='q'+str(i),title='q',required=False,choices=[dict(key='a',label='a'),dict(key='b',label='b')]) for i in range(21)]}]:
            with self.assertRaises(ValueError):normalize_form(value)

    def test_answers_cannot_default_required_fields_or_accept_foreign_choices(self):
        choices={q['key']:'3' for q in self.form['questions']}
        for bad in [{}, {**choices,'overall':'999'}, {**choices,'extra':'3'}, {**choices,'overall':True}]:
            with self.assertRaises(ValueError):answers(self.form,dict(choices=bad,comment=''))

    def test_optional_question_is_unanswered_instead_of_assigned_a_score(self):
        self.form['questions'][0]['required']=False
        choices={q['key']:'3' for q in self.form['questions'][1:]}
        self.assertNotIn('attitude',answers(self.form,dict(choices=choices,comment=''))['choices'])

    def test_feedback_comment_is_literal_and_bounded(self):
        value=dict(choices={q['key']:'1' for q in self.form['questions']},comment='<img src=x onerror=alert(1)>')
        self.assertEqual(answers(self.form,value)['comment'],value['comment'])
        with self.assertRaises(ValueError):answers(self.form,{**value,'comment':'x'*2001})

    def test_distribution_counts_categories_without_invented_means(self):
        rows=[dict(choices={q['key']:key for q in self.form['questions']},comment='') for key in ['1','1','5']]
        result=distribution(self.form,rows)
        self.assertEqual(result['overall'],{'1':2,'2':0,'3':0,'4':0,'5':1})
        self.assertNotIn('average',result)

    def test_new_actions_use_separate_opt_in_instead_of_expanding_old_consent(self):
        self.assertNotIn('checkin',POLICY['scopes'])
        self.assertNotIn('feedback',POLICY['scopes'])
        self.assertNotEqual(VISIT_POLICY['version'],FEEDBACK_POLICY['version'])

    def test_patient_boundary_allows_only_explicit_patient_actions(self):
        for method in ['rehab.patient_visit_api.preview_code','rehab.patient_visit_api.confirm_checkin',
                'rehab.patient_feedback_api.submit_feedback','rehab.patient_feedback_api.withdraw_feedback',
                'rehab.patient_feedback_api.get_owned_feedback_handles']:
            self.assertTrue(allowed_request('/api/method/'+method))
        for method in ['rehab.patient_visit_api.issue_code','rehab.patient_visit_api.void_checkin',
                'rehab.patient_feedback_api.publish_form','rehab.patient_feedback_api.handle_feedback',
                'rehab.patient_feedback_api.get_summary','frappe.client.insert']:
            self.assertFalse(allowed_request('/api/method/'+method))

    def test_retained_service_documents_have_no_generic_mutation_export_or_portal_roles(self):
        root=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype'
        for slug in ('rehab_visit_code','rehab_visit_checkin','rehab_feedback_form','rehab_feedback_response','rehab_patient_service_event'):
            value=json.loads((root/slug/(slug+'.json')).read_text(encoding='utf-8'))
            self.assertFalse(value['allow_rename'])
            for row in value['permissions']:
                self.assertNotIn(row['role'],('Guest','All','Rehab Patient Portal'))
                self.assertEqual(row['read'],1)
                for key in ('write','create','delete','submit','cancel','amend','export','import','print','share','email'):
                    self.assertEqual(row[key],0,(slug,key))

    def test_code_secrets_have_no_generic_role_and_no_plaintext_token_field(self):
        root=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype/rehab_visit_code'
        value=json.loads((root/'rehab_visit_code.json').read_text(encoding='utf-8'))
        self.assertEqual(value['permissions'],[])
        fields={row['fieldname']:row for row in value['fields']}
        self.assertNotIn('value',fields);self.assertNotIn('token',fields)
        for key in ('nonce','token_hash'):
            self.assertEqual(fields[key]['permlevel'],9);self.assertEqual(fields[key]['hidden'],1)


if __name__=='__main__':unittest.main()

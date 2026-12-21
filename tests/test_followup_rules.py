import copy
from datetime import date, datetime
import unittest
from rehab.followup_rules import (normalize, expand, revision_nodes, record, canonical, day, timestamp, followup_operation, operation, bank_question_key)


def rules(mode='Combined'):
    return dict(schema='rehab-followup-v1', mode=mode, interval_days=7 if mode != 'Nodes' else None, repeat_count=3 if mode != 'Nodes' else None,
                nodes=[] if mode == 'Fixed' else [dict(key='n01', offset_days=7, label='指定节点'), dict(key='n02', offset_days=10, label='补充节点')],
                questions=[dict(key='q01', label='明确的是/否回答', kind='YesNo', required=True, choices=[]),
                           dict(key='q02', label='可选文字', kind='Text', required=False, choices=[]),
                           dict(key='q03', label='选择结果', kind='Choice', required=True, choices=['第一项', '第二项'])])


def values(**changes):
    result = dict(performed_at='2026-10-25 10:00:00', method='Telephone', outcome='Completed', respondent='Patient', relationship='', identity_confirmed=True,
                  answers={'q01': False, 'q03': '第二项'}, summary='实际记录', needs_action='No', action_plan='', early_reason='')
    result.update(changes)
    return result


class OutpatientTransitions(unittest.TestCase):
    active = dict(status="Active", due_on="2026-10-25", activated_at="2026-10-25 09:30:00")

    def change(self, plan, action, **data):
        from rehab.outpatient_followup_rules import transition
        return transition(plan, action, data, datetime(2026, 10, 25, 11), datetime(2026, 10, 24))

    def contact(self, plan, next_on=None, **edits):
        return self.change(plan, "contact", values=values(answers={}, **edits), next_on=next_on, confirmed=True)

    def test_no_answer_keeps_due_date_or_explicit_reschedule(self):
        missed = dict(outcome="NoAnswer", respondent="NotReached", identity_confirmed=False, needs_action="NotAssessed")
        self.assertEqual(self.contact(self.active, **missed)["due_on"], "2026-10-25")
        self.assertEqual(self.contact(self.active, "2026-10-28", **missed)["due_on"], "2026-10-28")
        with self.assertRaises(ValueError):
            self.contact(self.active, "2026-10-24", **missed)
        with self.assertRaises(ValueError):
            self.contact(self.active, "2026-10-26", **(missed | dict(outcome="Declined")))

    def test_history_and_revisit_cannot_be_overwritten(self):
        plan = self.active | dict(revisit_on="2026-10-28")
        self.assertEqual(self.contact(plan)["revisit_on"], "2026-10-28")
        with self.assertRaises(ValueError):
            self.contact(plan, needs_action="Yes", action_plan="线下复诊", revisit_on="2026-10-29")
        stopped = self.change(plan, "withdraw", reason="停止联系")
        self.assertIsNone(stopped["revisit_on"])
        self.assertIsNone(stopped["due_on"])
        with self.assertRaises(ValueError):
            self.change(stopped, "activate", confirmed=True)

    def test_early_contact_requires_explanation_and_chronological_time(self):
        plan = self.active | dict(due_on="2026-10-27")
        with self.assertRaises(ValueError):
            self.contact(plan)
        self.assertIsNone(self.contact(plan, early_reason="应要求提前联系")["due_on"])
        for when in ("2026-10-25 09:00:00", "2026-10-25 11:00:01"):
            with self.assertRaises(ValueError):
                self.contact(self.active, performed_at=when)
        with self.assertRaises(ValueError):
            self.contact(self.active | dict(last_contact="2026-10-25 10:00:00"))


class FollowupRulesTests(unittest.TestCase):
    def test_combined_same_day_retains_keys_and_does_not_double_contact(self):
        rows = expand(normalize(rules()), '2026-01-27')
        self.assertEqual([r['due_on'] for r in rows], ['2026-01-27', '2026-02-03', '2026-02-06', '2026-02-10'])
        self.assertEqual(rows[1]['keys'], ['f002', 'n01'])
        self.assertIn('指定节点', rows[1]['label'])

    def test_fixed_starts_at_the_explicit_start_day_including_leap_month(self):
        value = rules('Fixed'); value.update(interval_days=1, repeat_count=3)
        self.assertEqual([r['due_on'] for r in expand(normalize(value), '2028-02-28')], ['2028-02-28', '2028-02-29', '2028-03-01'])

    def test_node_only_does_not_invent_fixed_parameters(self):
        value = rules('Nodes')
        self.assertEqual(len(expand(normalize(value))), 2)
        value['interval_days'] = 7
        with self.assertRaises(ValueError): normalize(value)

    def test_schedule_rejects_bool_fraction_and_excessive_horizon(self):
        for change in ({'interval_days': True}, {'repeat_count': 2.5}, {'interval_days': 3660, 'repeat_count': 3}):
            with self.subTest(change=change), self.assertRaises(ValueError): normalize(rules() | change)

    def test_unknown_fields_and_duplicate_node_identity_fail(self):
        with self.assertRaises(ValueError): normalize(rules() | {'automatic_message': True})
        value = rules(); value['nodes'].append(copy.deepcopy(value['nodes'][0]))
        with self.assertRaises(ValueError): normalize(value)

    def test_question_choices_and_keys_are_versioned_and_strict(self):
        value = rules(); value['questions'][2]['choices'] = ['相同', '相同']
        with self.assertRaises(ValueError): normalize(value)
        value = rules(); value['questions'][1]['key'] = 'q01'
        with self.assertRaises(ValueError): normalize(value)

    def test_revisions_skip_successful_original_keys_even_when_dates_change(self):
        value = normalize(rules('Fixed')); value['interval_days'] = 9
        rows = revision_nodes(value, '2026-02-01', ['f001', 'f002'])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['keys'], ['f003'])

    def test_new_key_cannot_piggyback_on_a_completed_same_day_node(self):
        with self.assertRaises(ValueError): revision_nodes(normalize(rules()), '2026-02-01', ['f002'])

    def test_revisit_is_optional_and_only_for_recorded_follow_through(self):
        schema = normalize(rules())['questions']
        self.assertNotIn('revisit_on', record(values(), schema, complete=True))
        form = values(needs_action='Yes', action_plan='复诊核对', revisit_on='2026-10-25')
        self.assertEqual(record(form, schema, complete=True)['revisit_on'], '2026-10-25')
        for change in ({'revisit_on': '2026-10-24'}, {'revisit_on': '2026-02-30'},
                       {'outcome': 'NoAnswer'}, {'needs_action': 'No'}, {'revisit_on': None}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                record(form | change, schema)
        with self.assertRaises(ValueError):
            record(form | {'action_plan': ''}, schema, complete=True)

    def test_guidance_is_optional_but_requires_a_verified_contact_and_instructions(self):
        schema = normalize(rules())['questions']
        form = values()
        self.assertNotIn('home', record(form, schema, True))
        home = dict(program='实际沟通内容', precautions='注意事项', feedback='随访反馈')
        form['home'] = home
        self.assertEqual(record(form, schema, True)['home'], home)
        for change in ({'identity_confirmed': False}, {'outcome': 'Declined'}, {'respondent': 'NotReached'},
                       {'home': dict(home, send=True)}, {'home': dict(home, precautions='')},
                       {'home': dict(home, program='甲' * 2001)}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                record(form | change, schema, True)

    def test_negative_boolean_is_an_answer_and_blank_is_not(self):
        schema = normalize(rules())['questions']
        self.assertIs(record(values(), schema, complete=True)['answers']['q01'], False)
        with self.assertRaises(ValueError): record(values(answers={'q03': '第二项'}), schema, complete=True)

    def test_failed_contact_cannot_create_patient_answers_or_clinical_findings(self):
        schema = normalize(rules())['questions']
        unsuccessful = values(outcome='NoAnswer', identity_confirmed=False, respondent='NotReached', needs_action='NotAssessed', answers={})
        self.assertEqual(record(unsuccessful, schema, complete=True)['outcome'], 'NoAnswer')
        with self.assertRaises(ValueError): record(unsuccessful | {'answers': {'q01': False}}, schema, complete=True)
        with self.assertRaises(ValueError): record(unsuccessful | {'identity_confirmed': True}, schema, complete=True)

    def test_success_requires_verified_identity_and_explicit_disposition(self):
        schema = normalize(rules())['questions']
        for change in ({'identity_confirmed': False}, {'needs_action': 'NotAssessed'}, {'needs_action': 'Yes', 'action_plan': ''}, {'respondent': 'Guardian', 'relationship': ''}):
            with self.subTest(change=change), self.assertRaises(ValueError): record(values(**change), schema, complete=True)

    def test_empty_draft_never_fabricates_actual_time_or_negative_answers(self):
        value = values(performed_at=None, method=None, outcome=None, respondent=None, identity_confirmed=None, answers={}, summary='', needs_action=None)
        result = record(value, normalize(rules())['questions'])
        self.assertIsNone(result['performed_at']); self.assertIsNone(result['answers']['q01'])
        with self.assertRaises(ValueError): record(value, normalize(rules())['questions'], complete=True)

    def test_invalid_date_or_offset_timezone_does_not_silently_shift_days(self):
        for value in ('2026-02-29', '25/10/2026', datetime(2026, 10, 25)):
            with self.assertRaises(ValueError): day(value)
        with self.assertRaises(ValueError): timestamp('2026-10-25T10:00:00+08:00')
        self.assertEqual(day(date(2026, 10, 25)), date(2026, 10, 25))

    def test_context_does_not_leak_after_failure(self):
        self.assertIsNone(operation())
        with self.assertRaises(RuntimeError):
            with followup_operation('record_submit'):
                self.assertEqual(operation(), 'record_submit'); raise RuntimeError()
        self.assertIsNone(operation())

    def test_canonical_round_trip_preserves_schedule_and_answers(self):
        value = normalize(rules()); self.assertEqual(normalize(canonical(value)), value)
        with self.assertRaises(ValueError): record(values(answers={'q01': 'false', 'q03': '第二项'}), value['questions'], complete=True)

    def structured(self):
        value = rules('Fixed');value['schema'] = 'rehab-followup-v2'
        value['questions'] = [
            dict(key='qmultiple', label='实际选项', kind='MultiChoice', required=True, choices=['甲', '乙', '丙']),
            dict(key='qscore', label='实际自评', kind='Scale', required=True, choices=[],
                 scale=dict(minimum=0, maximum=10, step=0.5, unit='分', lower_label='最低', upper_label='最高')),
        ]
        return value

    def test_new_types_do_not_change_original_v1_bytes_or_digest_inputs(self):
        original = rules('Fixed')
        self.assertEqual(canonical(normalize(original)), canonical(original))
        value = self.structured();value['schema'] = 'rehab-followup-v1'
        with self.assertRaises(ValueError):normalize(value)

    def test_multiple_answers_are_checked_deduplicated_by_rejection_and_stably_ordered(self):
        schema = normalize(self.structured())['questions']
        result = record(values(answers={'qmultiple':['丙','甲'],'qscore':0}), schema, complete=True)
        self.assertEqual(result['answers'], {'qmultiple':['甲','丙'],'qscore':0})
        for answer in (['甲','甲'], ['未知'], '甲', [True], []):
            with self.subTest(answer=answer),self.assertRaises(ValueError):
                record(values(answers={'qmultiple':answer,'qscore':1}), schema, complete=True)

    def test_score_zero_is_answer_and_bad_range_step_bool_nonfinite_are_rejected(self):
        schema = normalize(self.structured())['questions']
        self.assertEqual(record(values(answers={'qmultiple':['乙'],'qscore':0}), schema, complete=True)['answers']['qscore'], 0)
        for score in (None, -1, 11, 0.3, True, float('nan'), float('inf'), '0'):
            with self.subTest(score=score),self.assertRaises(ValueError):
                record(values(answers={'qmultiple':['乙'],'qscore':score}), schema, complete=True)

    def test_unanswered_multi_and_score_stay_unanswered_and_cannot_be_fabricated_after_no_answer(self):
        schema = normalize(self.structured())['questions']
        value = values(outcome='NoAnswer', identity_confirmed=False, respondent='NotReached', needs_action='NotAssessed', answers={'qmultiple':[]})
        result = record(value, schema, complete=True)
        self.assertIsNone(result['answers']['qmultiple']);self.assertIsNone(result['answers']['qscore'])
        with self.assertRaises(ValueError):record(value | {'answers':{'qscore':0}}, schema, complete=True)

    def test_score_definition_and_source_provenance_cannot_be_malformed(self):
        for change in ({'minimum':10}, {'step':0}, {'step':0.3}, {'minimum':False}):
            value = self.structured();value['questions'][1]['scale'].update(change)
            with self.subTest(change=change),self.assertRaises(ValueError):normalize(value)
        value = self.structured();question = value['questions'][0]
        question['key'] = bank_question_key('source-question-version')
        question['source'] = dict(question='source-question-version', digest='a'*64, direct=False, questionnaires=[dict(name='original-questionnaire',digest='b'*64)])
        self.assertEqual(normalize(canonical(normalize(value))), normalize(value))
        question['key'] = 'qforged'
        with self.assertRaises(ValueError):normalize(value)


if __name__ == '__main__':
    unittest.main()

import copy,unittest
from datetime import datetime
from rehab.execution_draft_rules import content,end_time,validate,submission_digest,bind,template_result
from rehab.onsite_rules import canonical,digest


class EndDraftRules(unittest.TestCase):
    start=datetime(2026,11,4,9);now=datetime(2026,11,4,10)
    def test_incomplete_and_invalid_clinical_fields_are_preserved_as_input_only(self):
        raw=content(dict(amount='not yet measured',actual_end='2026-11-04T08:00',reaction=''))
        self.assertEqual(raw['amount'],'not yet measured');self.assertEqual(raw['actual_end'],'2026-11-04T08:00');self.assertEqual(raw['reaction'],'')

    def test_unknown_fields_objects_overlong_and_null_byte_are_rejected(self):
        for value in ({'patient':'OTHER'},{'amount':1},{'reaction':'x'*4001},{'result':'a\x00b'},'not-json'):
            with self.assertRaises(ValueError):content(value)

    def test_all_missing_fields_receive_field_errors_without_creating_facts(self):
        errors=validate({},self.start,self.now)
        self.assertEqual({e['field'] for e in errors},{'amount','unit','result','reaction'})
        self.assertTrue(all(e['message'] for e in errors))

    def test_error_time_and_reason_are_independently_reported(self):
        errors=validate(dict(time_mode='Recorded',actual_end='2026-11-04T08:00',amount='1',unit='次',result='x',reaction='y'),self.start,self.now)
        self.assertEqual({e['field'] for e in errors},{'actual_end','entry_reason'})

    def test_recorded_end_retains_actual_and_recording_times_separately(self):
        actual,reason=end_time(self.start,self.now,'Recorded','2026-11-04T09:37:00',' 患者转运后本人补录 ')
        self.assertEqual(actual,datetime(2026,11,4,9,37));self.assertEqual(reason,'患者转运后本人补录')
        self.assertEqual(end_time(self.start,self.now)[0],self.now)

    def test_future_inverted_equal_and_offset_times_cannot_submit(self):
        for time in ('2026-11-04T08:59','2026-11-04T09:00','2026-11-04T10:00:01','2026-11-04T09:37+08:00','bad'):
            with self.assertRaises(ValueError):end_time(self.start,self.now,'Recorded',time,'test reason')
        with self.assertRaises(ValueError):end_time(self.start,self.now,'Recorded','2026-11-04T09:37','')
        with self.assertRaises(ValueError):end_time(self.start,self.now,'Now','2026-11-04T09:37','test')

    def test_normal_and_interrupted_amount_rules_stay_distinct(self):
        raw=dict(amount='0',unit='次',result='未完整完成，交接',reaction='本人观察')
        self.assertEqual({e['field'] for e in validate(raw,self.start,self.now)}, {'amount'})
        self.assertEqual(validate(raw,self.start,self.now,True),[])

    def test_pre_existing_request_hash_is_preserved_and_backfill_binds_time_and_reason(self):
        old=digest(['E',2.0,'组','result','reaction',False])
        self.assertEqual(submission_digest('E',2.0,'组','result','reaction',False),old)
        self.assertEqual(submission_digest('E',2.0,'组','result','reaction',False,reason='   '),old)
        a=submission_digest('E',2.0,'组','result','reaction',False,'Recorded','2026-11-04T09:37','reason')
        self.assertEqual(a,submission_digest('E',2.0,'组','result','reaction',False,'Recorded','2026-11-04 09:37:00','reason'))
        self.assertNotEqual(a,old);self.assertNotEqual(a,submission_digest('E',2.0,'组','result','reaction',False,'Recorded','2026-11-04T09:38','reason'))

    def test_draft_is_bound_to_original_patient_visit_episode_actor_and_execution(self):
        run=dict(name='E',treatment_task='T',patient='P',company='C',rehab_order='O',episode='EP',encounter_key='ip:V',actor='therapist',context_digest='digest')
        raw=content({});row=dict(run,execution='E',content_json=canonical(raw),content_digest=digest(raw))
        self.assertEqual(bind(row,run),raw)
        for key in ('execution','patient','encounter_key','episode','actor','context_digest'):
            changed=copy.deepcopy(row);changed[key]='OTHER'
            with self.assertRaises(ValueError):bind(changed,run)
        row['content_json']=canonical(content({'reaction':'tampered'}))
        with self.assertRaises(ValueError):bind(row,run)

    def test_consumed_receipt_must_match_the_original_saved_end_request(self):
        raw=content(dict(amount='2',unit='组',result='本次结果',reaction='本次反应'))
        run=dict(name='E',treatment_task='T',patient='P',company='C',rehab_order='O',episode='EP',encounter_key='ip:V',actor='therapist',context_digest='digest',status='Ended',end_request_key=digest(['therapist','execution-finish','original-id']),end_request_digest=submission_digest('E',2.0,'组','本次结果','本次反应',False))
        row=dict(run,execution='E',status='Consumed',form_kind='End',submission_id='original-id',content_json=canonical(raw),content_digest=digest(raw))
        self.assertEqual(bind(row,run),raw)
        for key,value in [('submission_id','other-id'),('form_kind','Interrupt')]:
            changed=dict(row);changed[key]=value
            with self.assertRaises(ValueError):bind(changed,run)
        changed=content(dict(raw,reaction='changed receipt'));row.update(content_json=canonical(changed),content_digest=digest(changed))
        with self.assertRaises(ValueError):bind(row,run)

    def test_treatment_template_is_server_frozen_and_bound_to_end_receipt(self):
        frozen = dict(template='T1', title='治疗记录', revision=1, document_kind='Treatment',
                      body='内容：{{patient_name}}', rendered='内容：演示患者')
        with self.assertRaises(ValueError):
            content({'medical_template_snapshot': frozen})
        with self.assertRaisesRegex(ValueError, '补充完成内容'):
            template_result(frozen['rendered'], frozen)
        actual = frozen['rendered'] + '\n完成坐站训练'
        template_result(actual, frozen)
        raw = content(dict(amount='2', unit='组', result=actual, reaction='可耐受', medical_template='T1'))
        self.assertNotEqual(
            submission_digest('E', 2.0, '组', actual, '可耐受', False, medical_template='T1'),
            submission_digest('E', 2.0, '组', actual, '可耐受', False, medical_template='T2'),
        )
        raw['medical_template_snapshot'] = frozen
        run = dict(name='E', treatment_task='TASK', patient='P', company='C', rehab_order='O', episode='EP',
                   encounter_key='pe:V', actor='actor', context_digest='D', status='Ended',
                   end_request_key=digest(['actor', 'execution-finish', 'request']),
                   end_request_digest=submission_digest('E', 2.0, '组', actual, '可耐受', False, medical_template='T1'),
                   medical_template_snapshot=canonical(frozen))
        row = dict(run, execution='E', status='Consumed', form_kind='End', submission_id='request',
                   content_json=canonical(raw), content_digest=digest(raw))
        self.assertEqual(bind(row, run), raw)
        with self.assertRaises(ValueError):
            bind(row, dict(run, medical_template_snapshot=canonical(dict(frozen, revision=2))))


if __name__=='__main__':unittest.main()

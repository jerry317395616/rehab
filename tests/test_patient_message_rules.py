from datetime import datetime
import json,unittest
from rehab import patient_message_rules as R

class Record(dict):
    __getattr__=dict.get
    __setattr__=dict.__setitem__

class MessageReceiptRulesTests(unittest.TestCase):
    def setUp(self):
        self.clock='2026-10-29 10:00:00.123456'
        self.doc=Record(name='MESSAGE',access='ACCESS',patient='PATIENT',company='COMPANY',direction='Patient',sender='patient',recipient='doctor',sent_at=self.clock,body='实际留言',body_digest=R.digest('实际留言'))

    def test_initial_read_is_not_implied_by_getting_message(self):
        self.assertEqual(R.initial()['state'],'Unread');self.assertIsNone(R.initial()['read_at'])

    def test_recipient_read_then_handle_and_reopen_preserves_actual_first_read(self):
        read=R.advance(R.initial(),'Read','',self.clock,'Patient')
        handled=R.advance(read,'Handled','已完成本次留言沟通','2026-10-29 10:01:00','Patient')
        reopen=R.advance(handled,'Reopened','仍需继续联系','2026-10-29 10:02:00','Patient')
        self.assertEqual((read['state'],handled['state'],reopen['state']),('Read','Handled','Read'))
        self.assertEqual(reopen['read_at'],read['read_at']);self.assertIsNone(reopen['handled_at'])
        self.assertEqual((read['sequence'],handled['sequence'],reopen['sequence']),(1,2,3))
        self.assertEqual(handled['note'],'已完成本次留言沟通')

    def test_patient_reply_can_be_acknowledged_without_handling_clinical_tasks(self):
        read=R.advance(R.initial(),'Read','',self.clock,'Staff')
        self.assertEqual(read['state'],'Read')
        for action in ('Handled','Reopened'):
            with self.subTest(action=action),self.assertRaises(ValueError):R.advance(read,action,'不能代医院处理',self.clock,'Staff')

    def test_handling_requires_read_and_explicit_public_note(self):
        with self.assertRaises(ValueError):R.advance(R.initial(),'Handled','说明',self.clock,'Patient')
        read=R.advance(R.initial(),'Read','',self.clock,'Patient')
        for note in ('','  ',None,True,[],{},'x'*1001,'\x00'):
            with self.subTest(note=type(note).__name__),self.assertRaises(ValueError):R.advance(read,'Handled',note,self.clock,'Patient')

    def test_read_cannot_be_repeated_or_smuggle_a_note(self):
        with self.assertRaises(ValueError):R.advance(R.initial(),'Read','不自动回复',self.clock,'Patient')
        read=R.advance(R.initial(),'Read','',self.clock,'Patient')
        with self.assertRaises(ValueError):R.advance(read,'Read','',self.clock,'Patient')

    def test_reopen_requires_prior_handled_state(self):
        read=R.advance(R.initial(),'Read','',self.clock,'Patient')
        with self.assertRaises(ValueError):R.advance(read,'Reopened','说明',self.clock,'Patient')

    def test_clock_must_be_valid_native_naive_time_and_not_move_backwards(self):
        for value in ('not-time','2026-10-29T10:00:00+08:00',None,True):
            with self.subTest(value=value),self.assertRaises(ValueError):R.timestamp(value)
        read=R.advance(R.initial(),'Read','',self.clock,'Patient')
        with self.assertRaises(ValueError):R.advance(read,'Handled','说明','2026-10-29 09:59:00','Patient')

    def test_transport_time_forms_produce_same_fingerprint(self):
        first=R.source(self.doc);self.doc.sent_at=datetime.fromisoformat(self.clock)
        self.assertEqual(R.source(self.doc),first)

    def test_source_identity_body_and_parties_are_bound(self):
        original=R.source(self.doc)
        for key in ('name','access','patient','company','sender','recipient'):
            changed=Record(self.doc);changed[key]='OTHER'
            self.assertNotEqual(R.source(changed),original)
        self.doc.body='已被改写'
        with self.assertRaises(ValueError):R.source(self.doc)

    def test_command_rejects_filter_objects_and_boolean_versions(self):
        for action,note,version in (({},'',R.digest('x')),('Read',{},R.digest('x')),('Read','',True),('Read','',{'in':['x']}),('Read','', 'x'*64)):
            with self.subTest(action=action),self.assertRaises(ValueError):R.command(action,note,version)
        R.command('Read','',R.digest('current'))

    def event(self):
        value=R.advance(R.initial(),'Read','',self.clock,'Patient')
        e=Record(message='MESSAGE',access='ACCESS',patient='PATIENT',company='COMPANY',recipient='doctor',source_digest=R.source(self.doc),sequence=1,action='Read',actor='doctor',acted_at=self.clock,note='',snapshot_json=R.canonical(value),prior_digest=R.digest('initial'),request_key=R.digest('key'),request_digest=R.digest('request'),sequence_key=R.digest(['MESSAGE',1]))
        e.event_digest=R.digest(R.payload(e));return e,value

    def test_event_roundtrip_preserves_null_empty_note_and_native_datetime(self):
        event,value=self.event();self.assertEqual(R.verify(event),value)
        event.note=None;event.acted_at=datetime.fromisoformat(self.clock)
        self.assertEqual(R.verify(event),value)

    def test_note_or_snapshot_tampering_is_detected(self):
        event,_=self.event();event.note='伪造处理'
        with self.assertRaises(ValueError):R.verify(event)
        event,_=self.event();snapshot=json.loads(event.snapshot_json);snapshot['state']='Handled';event.snapshot_json=R.canonical(snapshot)
        with self.assertRaises(ValueError):R.verify(event)

    def test_sequence_uniqueness_is_bound_even_with_recomputed_payload_digest(self):
        event,_=self.event();event.sequence_key=R.digest(['MESSAGE',2])
        with self.assertRaises(ValueError):R.verify(event)

    def test_public_text_is_retained_verbatim_for_plain_text_rendering(self):
        note='<img src=x onerror=alert(1)>患者可见说明'
        read=R.advance(R.initial(),'Read','',self.clock,'Patient')
        self.assertEqual(R.advance(read,'Handled',note,self.clock,'Patient')['note'],note)

import copy
from datetime import datetime
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

from rehab.execution_document_rules import execution_source, capture_rows, binding_state
from rehab.execution_rules import SCHEMA
from rehab.onsite_rules import digest, canonical


def fixture():
    task = dict(name='T', patient='P', company='C', rehab_order='O', assigned_to='actor', therapy_type='PT',
        starts_at='2026-11-04 09:00:00', ends_at='2026-11-04 09:30:00', accepted_at='2026-11-04 08:59:00',
        status='Accepted', room='R', equipment=None, therapy_session=None)
    context = dict(schema='onsite-check-v1', task=dict(task), patient=dict(name='P'), order=dict(name='O'),
        episode=dict(name='E'), encounter='ip:V')
    run = dict(name='RUN', treatment_task='T', patient='P', company='C', rehab_order='O', actor='actor', episode='E',
        encounter_key='ip:V', schema_version=SCHEMA, status='Ended', actual_start='2026-11-04 09:05:00',
        actual_end='2026-11-04 09:40:00', ended_recorded_at='2026-11-04 09:42:00', recorded_at='2026-11-04 09:05:00',
        end_time_source='Recorded', end_entry_reason='原执行人实际时间说明', actual_location='床旁', amount=2, unit='组',
        result='实际结果', reaction='实际反应', identity_check='I', risk_check='K', context_digest=digest(context),
        snapshot_json=canonical(dict(context=context, risk={'private': True})))
    observation = dict(name='OBS', execution='RUN', treatment_task='T', patient='P', company='C', rehab_order='O', actor='actor',
        episode='E', encounter_key='ip:V', observed_at='2026-11-04 09:10:00', content='实际观察')
    return task, run, [observation], datetime(2026, 11, 4, 10)


class ExecutionDocumentTests(unittest.TestCase):
    def test_missing_restricted_stale_and_conflicting_binding_outcomes_are_distinct(self):
        self.assertEqual(binding_state(0, False, False, None), 'Missing')
        self.assertEqual(binding_state(1, False, True, None), 'Restricted')
        self.assertEqual(binding_state(1, False, True, {'fresh':False,'status':'Open'}), 'Stale')
        self.assertEqual(binding_state(2, False, True, {'fresh':True,'status':'Open'}), 'Ambiguous')
        self.assertEqual(binding_state(1, True, True, {'fresh':True,'status':'Open'}), 'Ambiguous')
        self.assertEqual(binding_state(0, True, False, None), 'Legacy')
        for status in ('Open','Collected','Declined','Withdrawn','Cancelled'):
            self.assertEqual(binding_state(1, False, True, {'fresh':True,'status':status}), status)

    def test_source_before_native_completion_keeps_actual_overrun_and_no_private_snapshot(self):
        task, run, observations, now = fixture()
        value = execution_source(task, run, observations, now)
        self.assertEqual(value['execution']['actual_end'], '2026-11-04 09:40:00')
        self.assertEqual(value['execution']['amount'], '2')
        self.assertEqual(value['encounter_key'], 'ip:V')
        self.assertNotIn('snapshot_json', canonical(value))
        self.assertNotIn('risk_check', canonical(value))
        self.assertNotIn('actor', value['execution'])
        self.assertEqual(value, execution_source(dict(task, status='Completed', therapy_session='NATIVE'), run, observations, now))

    def test_running_interrupted_or_changed_original_context_cannot_become_normal_signing(self):
        task, run, observations, now = fixture()
        for field, bad in [('status', 'Running'), ('status', 'Interrupted'), ('episode', 'OTHER'), ('patient', 'OTHER'),
                ('actual_end', None), ('amount', 0), ('reaction', ''), ('actual_location', ''),
                ('ended_recorded_at', '2026-11-04 09:39:59')]:
            with self.subTest(field=field, value=bad), self.assertRaises(ValueError):
                execution_source(task, dict(run, **{field: bad}), observations, now)

    def test_observation_cannot_cross_patient_visit_execution_or_actor(self):
        task, run, observations, now = fixture()
        for field in ('patient', 'episode', 'execution', 'actor', 'treatment_task', 'company', 'rehab_order', 'encounter_key'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                execution_source(task, run, [dict(observations[0], **{field: 'OTHER'})], now)
        with self.assertRaises(ValueError): execution_source(task, run, observations * 2, now)

    def test_actual_content_changes_change_document_digest(self):
        task, run, observations, now = fixture()
        original = digest(execution_source(task, run, observations, now))
        for field, value in [('amount', 3), ('result', '更正结果'), ('reaction', '更正反应'), ('actual_end', '2026-11-04 09:41:00')]:
            self.assertNotEqual(original, digest(execution_source(task, dict(run, **{field: value}), observations, now)))

    def test_template_version_is_frozen_in_signed_source_without_replacing_actual_result(self):
        task, run, observations, now = fixture()
        frozen = dict(template='MT1', title='治疗记录', revision=1, document_kind='Treatment',
                      body='治疗过程：', rendered='治疗过程：')
        original = execution_source(task, run, observations, now)
        versioned = execution_source(task, dict(run, medical_template_snapshot=canonical(frozen)), observations, now)
        self.assertNotIn('medical_template_snapshot', original['execution'])
        self.assertEqual(versioned['execution']['medical_template_snapshot'], frozen)
        self.assertEqual(versioned['execution']['result'], run['result'])
        self.assertNotEqual(digest(original), digest(versioned))

    def capture_fixture(self):
        snapshot = dict(participants={'Therapist': dict(user='actor', name='测试治疗师')})
        case = dict(name='DOC', snapshot_digest=digest(snapshot))
        value = dict(decision='Confirm', method='Typed', typed_name='测试治疗师', strokes=[], reason='', confirmed=True)
        row = dict(consent_case='DOC', party='Therapist', actor='actor', actor_name='测试治疗师', captured_at='2026-11-04 10:00:00',
            snapshot_digest=case['snapshot_digest'], capture=value, capture_digest=digest(value), signature_verified=0)
        return case, snapshot, row

    def test_real_capture_stays_unverified_and_distinct_from_signature(self):
        case, snapshot, row = self.capture_fixture()
        result = capture_rows(case, snapshot, [row])
        self.assertEqual(result[0]['name'], '测试治疗师')
        self.assertFalse(result[0]['verified'])
        self.assertEqual(capture_rows(case, snapshot, []), [])

    def test_capture_version_signer_party_and_forged_verified_flag_rejected(self):
        case, snapshot, row = self.capture_fixture()
        for field, bad in [('consent_case', 'OTHER'), ('party', 'Patient'), ('actor', 'OTHER'), ('actor_name', 'OTHER'),
                ('snapshot_digest', 'OTHER'), ('capture_digest', 'OTHER'), ('signature_verified', 1)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                capture_rows(case, snapshot, [dict(row, **{field: bad})])
        with self.assertRaises(ValueError): capture_rows(case, snapshot, [row, row])
        with self.assertRaises(ValueError): capture_rows(case, dict(snapshot, altered=True), [row])


class Row(dict):
    __getattr__ = dict.get
    def check_permission(self, *args): pass


class ExecutionInvoiceProofGateTests(unittest.TestCase):
    def setUp(self):
        self.db = types.SimpleNamespace(sql=lambda *a, **kw: [('TASK',)], get_value=lambda *a, **kw: None)
        def fail(message, *args): raise ValueError(message)
        fake = types.SimpleNamespace(db=self.db, throw=fail, get_doc=lambda *a, **kw: self.session)
        spec = importlib.util.spec_from_file_location('_execution_document_gate_test', Path(__file__).parents[1]/'rehab/execution_document_gate.py')
        self.module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'frappe': fake}): spec.loader.exec_module(self.module)
        self.invoice = Row(docstatus=1, patient='P', company='C', items=[Row(rehab_order='O', reference_dt='Therapy Session', reference_dn='S')])
        self.session = Row(name='S', docstatus=1, patient='P', company='C', rehab_order='O', therapy_type='PT', rehab_treatment_task='TASK')

    def test_draft_refund_and_unrelated_legacy_order_keep_native_flow(self):
        self.module.invoice_gate(dict(self.invoice, docstatus=0))
        self.module.invoice_gate(dict(self.invoice, is_return=1))
        self.db.sql = lambda *a, **kw: []
        self.module.invoice_gate(self.invoice)

    def test_removing_execution_reference_blocks_invoice(self):
        for kind, name in [('Therapy Plan', 'PLAN'), ('Therapy Type', 'TYPE'), ('', '')]:
            invoice = copy.deepcopy(self.invoice);invoice['items'][0].update(reference_dt=kind, reference_dn=name)
            with self.assertRaises(ValueError): self.module.invoice_gate(invoice)

    def test_completed_task_must_point_to_the_same_session_and_ended_run(self):
        task = Row(name='TASK', status='Completed', patient='P', company='C', rehab_order='O',
                   therapy_type='PT', therapy_session='S', modified='previous')
        run = Row(name='RUN', status='Ended')
        run_locks = []
        def require_run(task, ended=False, *, lock):
            run_locks.append(lock)
            self.assertTrue(ended)
            if run.status != 'Ended':
                raise ValueError('原执行未结束')
            return run
        modules = {
            'rehab.execution_api': types.SimpleNamespace(require_run=require_run),
            'rehab.scheduling_api': types.SimpleNamespace(_read=lambda name: task,
                _locked_task=lambda *args: (task, None)),
            'rehab.execution_history_rules': types.SimpleNamespace(
                run_period=lambda *args: 'period',
                match_native=lambda period, session: self.assertEqual((period, session.name), ('period','S'))),
            'rehab.protocol_api': types.SimpleNamespace(checked=lambda fn, *args: fn(*args)),
            'frappe.utils': types.SimpleNamespace(now_datetime=lambda: None),
        }
        import rehab
        with patch.dict(sys.modules, modules), patch.object(rehab, 'scheduling_api', modules['rehab.scheduling_api'], create=True):
            self.module.invoice_gate(self.invoice)
            with patch.object(modules['rehab.scheduling_api'], '_locked_task', side_effect=AssertionError("read locked task")):
                self.module.check_invoice_sources(self.invoice, lock=False)
            self.assertEqual(run_locks, [True, False])
            run['status'] = 'Interrupted'
            with self.assertRaisesRegex(ValueError, '原执行未结束'):
                self.module.check_invoice_sources(self.invoice, lock=False)
            with self.assertRaisesRegex(ValueError, '原执行未结束'):
                self.module.invoice_gate(self.invoice)
            task['therapy_session'] = 'OTHER'
            with self.assertRaisesRegex(ValueError, '原执行来源不一致'):
                self.module.invoice_gate(self.invoice)

    def test_exercise_cannot_be_invoiced(self):
        self.db.get_value = lambda *args: '【演练】治疗师工作站'
        with self.assertRaisesRegex(ValueError, '演练医嘱不能产生收费'):
            self.module.invoice_gate(self.invoice)

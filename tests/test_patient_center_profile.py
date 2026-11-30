import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class PatientProfileTests(unittest.TestCase):
    def load_module(self):
        frappe = types.ModuleType('frappe')
        frappe.local = types.SimpleNamespace()
        frappe.whitelist = lambda *args, **kwargs: lambda fn: fn
        frappe.get_meta = lambda name: types.SimpleNamespace(has_field=lambda field: field != 'phone')
        utils = types.ModuleType('frappe.utils')
        for name in ('getdate', 'get_datetime', 'now_datetime', 'nowdate', 'get_system_timezone'):
            setattr(utils, name, lambda *args: None)
        imports = {
            'rehab.permissions': {'has_app_permission': None, 'ROLES': set(), 'is_manager': None},
            'rehab.protocol_permissions': {'fields_allowed': None},
            'rehab.inpatient_context': {'readable_document': None, 'current_admission': None},
            'rehab.clinical_api': {'_text': None, '_page': None},
            'rehab.assessment_api': {'_visible_link': None},
        }
        modules = {'frappe': frappe, 'frappe.utils': utils}
        for name, values in imports.items():
            module = types.ModuleType(name)
            module.__dict__.update(values)
            modules[name] = module
        with patch.dict(sys.modules, modules):
            path = Path(__file__).resolve().parents[1] / 'rehab' / 'patient_center_api.py'
            spec = importlib.util.spec_from_file_location('patient_center_profile_test', path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        return module

    def test_profile_omits_unpermitted_and_unavailable_fields(self):
        module = self.load_module()
        class Patient(dict):
            def has_permission(self, permission):
                return permission == 'write'
        patient = Patient(patient_name='Patient', mobile='private-number', email='patient@example.invalid')
        module.access = lambda: None
        module.patient_doc = lambda name: patient
        module.fields_allowed = lambda doctype, fields: 'mobile' not in fields
        result = module.get_profile('patient')
        self.assertNotIn('mobile', result['groups']['contact'])
        self.assertNotIn('phone', result['groups']['contact'])
        self.assertEqual(result['groups']['contact']['email'], 'patient@example.invalid')
        self.assertNotIn('private-number', str(result))
        self.assertTrue(result['can_edit'])

    def test_assessment_view_is_exactly_scoped_without_changing_case_note_scope(self):
        module = self.load_module()
        module.allowed = lambda doctype, fields: True
        patient = types.SimpleNamespace(name='patient')
        for encounter, field, other in (
            ({'kind': 'Inpatient Record', 'name': 'stay'}, 'inpatient_record', 'patient_encounter'),
            ({'kind': 'Patient Encounter', 'name': 'visit'}, 'patient_encounter', 'inpatient_record'),
        ):
            with self.subTest(encounter=encounter):
                original = module.section_scope(patient, encounter, 'assessments')
                view = module.view_section_scope(patient, encounter, 'assessments')
                self.assertEqual(original['scope'], 'patient')
                self.assertEqual(view['scope'], 'encounter')
                self.assertEqual(view['filters'][field], encounter['name'])
                self.assertEqual(view['filters'][other], ['is', 'not set'])
        module.allowed = lambda doctype, fields: not ({'inpatient_record', 'patient_encounter'} <= fields)
        self.assertFalse(module.view_section_scope(patient, {'kind': 'Patient Encounter', 'name': 'visit'}, 'assessments')['accessible'])

    def test_outpatient_orders_and_tasks_use_only_explicit_order_binding(self):
        module = self.load_module()
        module.allowed = lambda doctype, fields: True
        patient = types.SimpleNamespace(name='patient')
        encounter = {'kind':'Patient Encounter','name':'visit','company':'hospital'}
        queries=[]
        def visible(doctype,filters,fields):
            queries.append((doctype,filters))
            return [types.SimpleNamespace(name='bound-order')]
        module.visible_rows=visible
        orders=module.view_section_scope(patient,encounter,'orders')
        tasks=module.view_section_scope(patient,encounter,'treatments')
        self.assertEqual(orders['filters']['patient_encounter'],'visit')
        self.assertEqual(orders['filters']['company'],'hospital')
        self.assertEqual(tasks['filters']['rehab_order'],['in',['bound-order']])
        self.assertEqual(queries[0][1]['inpatient_record'],['is','not set'])
        self.assertEqual(module.section_scope(patient,encounter,'orders')['scope'],'patient')

    def test_assigned_order_projects_only_minimal_context_without_native_encounter_permission(self):
        module=self.load_module()
        class Record(dict):
            __getattr__=dict.get
        person=Record(name='patient')
        module.fields_allowed=lambda dt,fields: dt!='Patient'
        module.allowed=lambda dt,fields: dt=='Rehab Order'
        module.visible_rows=lambda dt,filters,fields=None,**kwargs:[Record(company='hospital',patient_encounter='visit')]
        options,selected=module.encounter_context(person,'pe:visit')
        self.assertEqual(len(options),1)
        self.assertEqual(selected['key'],'pe:visit')
        self.assertEqual(selected['source_access'],False)
        self.assertIsNone(selected['department'])
        self.assertIsNone(selected['practitioner_name'])
        self.assertNotIn('encounter_date',selected)

    def test_episode_scope_uses_only_reviewed_sources_and_order_descendants(self):
        module=self.load_module()
        module.allowed=lambda dt,fields:True
        patient=types.SimpleNamespace(name='patient')
        episode={'sources':{'orders':['order-a'],'assessments':['assessment-a'],'followups':[],'cases':[]}}
        for section,expected in (('orders',{'name':['in',['order-a']]}),('assessments',{'name':['in',['assessment-a']]}),
                                 ('treatments',{'rehab_order':['in',['order-a']]}),('clinical_records',{'rehab_order':['in',['order-a']]})):
            with self.subTest(section=section):
                result=module.episode_scope(patient,section,episode)
                self.assertEqual(result['scope'],'episode')
                for key,value in expected.items():self.assertEqual(result['filters'][key],value)
        self.assertEqual(module.episode_scope(patient,'notes',episode)['reason'],'unlinked_type')
        self.assertEqual(module.episode_scope(patient,'followups',episode)['filters']['name'],['in',['__no_visible_episode_sources__']])

    def test_timeline_uses_authorized_transition_events_and_real_submission_time(self):
        module = self.load_module()
        class Row(dict):
            __getattr__ = dict.get
        patient = types.SimpleNamespace(name='patient')
        module.access = lambda: None
        module.patient_doc = lambda name: patient
        module._page = int
        module._text = lambda value, *args: value
        module.episode_context = lambda *args: ([], None, None)
        module.view_section_scope = lambda person, selected, key: {'scope': 'patient'}
        module.timeline_cases = lambda person, selected, episode=None: []
        module.allowed = lambda doctype, fields: doctype != 'Rehab Nursing Event'
        module.rows_for = lambda person, selected, key, *args, **kwargs: (
            ([Row(name='order', therapy_type='PT')] if key == 'orders' else
             [Row(name='assess', status='Completed', submitted_at='2026-01-01 10:00:00', assigned_to='clinician')] if key == 'assessments' else []), True)
        calls = []
        def visible(doctype, filters, fields, order):
            calls.append((doctype, filters))
            return [Row(name='event', rehab_order='order', action='Submitted', actor='clinician', event_time='2026-01-01 09:00:00')]
        module.visible_rows = visible
        result = module.get_timeline('patient', 'all')
        self.assertEqual([r['action'] for r in result['rows']], ['AssessmentSubmitted', 'Submitted'])
        self.assertEqual(calls[0][1]['rehab_order'], ['in', ['order']])
        self.assertIn(module.SPECS['nursing'][1], result['unavailable'])

    def test_timeline_case_notes_require_existing_participant_and_history_checks(self):
        import rehab
        module = self.load_module()
        fake = types.SimpleNamespace(PermissionError=PermissionError,local=types.SimpleNamespace(message_log=['existing']),
            get_all=lambda *args, **kwargs: ['visible', 'private'])
        module.frappe = fake
        cases = types.ModuleType('rehab.case_note_api')
        cases.NOTE = 'Rehab Case Note'
        def read(name):
            if name == 'private':
                fake.local.message_log.append('denied')
                raise PermissionError()
            return types.SimpleNamespace(name=name, encounter_key='ip:stay', kind='Summary'), None, None, None
        cases.read = read
        cases.get_history = lambda name: {'rows': [{'action':'Archived','actor':'clinician',
            'event_time':'2026-01-01 10:00:00','revision':2,'payload':{'body':'private clinical text'}}]}
        with patch.dict(sys.modules, {'rehab.case_note_api':cases}), patch.object(rehab, 'case_note_api', cases, create=True):
            result = module.timeline_cases(types.SimpleNamespace(name='patient'), {'key':'ip:stay'})
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['name'], 'visible')
        self.assertNotIn('private clinical text', str(result))
        self.assertNotIn('private', str(result))
        self.assertEqual(fake.local.message_log,['existing'])


if __name__ == '__main__':
    unittest.main()

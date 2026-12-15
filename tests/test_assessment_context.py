"""Assessment dates must respect real episode boundaries and hospital clock."""
import importlib.util
from datetime import datetime
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class Record(dict):
    __getattr__ = dict.get
    __setattr__ = dict.__setitem__


class AssessmentContextTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 10, 26, 12)
        self.ip = Record(name='IP', patient='P', company='C', docstatus=0, status='Admitted',
                         admitted_datetime='2026-10-20 08:00:00', discharge_datetime=None)
        self.pe = Record(name='PE', patient='P', company='C', docstatus=0, encounter_date='2026-10-26')
        self.visible = True
        self.roles = []
        self.fields_visible = None
        f = types.ModuleType('frappe');f.PermissionError = PermissionError;f.DoesNotExistError = KeyError
        def throw(message, error=ValueError): raise error(message)
        f.throw = throw;f.get_doc = lambda dt, name: self.ip if dt == 'Inpatient Record' else self.pe
        f.db = types.SimpleNamespace(get_value=lambda *args: 'IP', escape=lambda value: "'"+value.replace("'","''")+"'")
        f.session = types.SimpleNamespace(user='therapist')
        f.get_roles = lambda user=None: self.roles
        u = types.ModuleType('frappe.utils');u.now_datetime = lambda: self.now
        u.get_datetime = lambda value: value if isinstance(value, datetime) else datetime.fromisoformat(value)
        u.getdate = lambda value: value.date() if isinstance(value, datetime) else datetime.fromisoformat(value).date()
        a = types.ModuleType('rehab.assessment_api');a._visible_link = lambda *args: self.visible
        a._query_for = lambda *args: "select name from permitted" if self.visible else None
        p = types.ModuleType('rehab.protocol_permissions');p.fields_allowed = lambda *args: self.visible if self.fields_visible is None else self.fields_visible(args[0])
        self.modules = {'frappe': f, 'frappe.utils': u, 'rehab.assessment_api': a, 'rehab.protocol_permissions': p}
        spec = importlib.util.spec_from_file_location('_assessment_context_test', Path(__file__).parents[1]/'rehab/assessment_context.py')
        self.rules = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, self.modules):spec.loader.exec_module(self.rules)
        self.task = Record(patient='P', company='C', care_setting='Inpatient', inpatient_record='IP',
                           assessed_at='2026-10-26 11:00:00', context_schema=self.rules.SCHEMA)

    def binding(self, **kwargs):
        values = dict(patient='P', company='C', care_setting='Inpatient', inpatient_record='IP', assigning=True)
        values.update(kwargs)
        with patch.dict(sys.modules, self.modules):self.rules.validate_binding(**values)

    def test_valid_current_admission(self):self.binding()

    def test_patient_and_company_must_match(self):
        for field in ('patient', 'company'):
            with self.subTest(field=field),self.assertRaises(ValueError):self.binding(**{field:'OTHER'})

    def test_assignment_requires_active_current_admission(self):
        self.ip.status='Discharged'
        with self.assertRaises(ValueError):self.binding()

    def test_hidden_episode_cannot_be_bound(self):
        self.visible=False
        with self.assertRaises(PermissionError):self.binding()

    def test_ambiguous_or_wrong_care_setting_rejected(self):
        for change in ({'patient_encounter':'PE'}, {'care_setting':'Outpatient'}):
            with self.subTest(change=change),self.assertRaises(ValueError):self.binding(**change)

    def test_outpatient_binding(self):self.binding(care_setting='Outpatient',inpatient_record=None,patient_encounter='PE')

    def test_bound_episode_requires_current_source_permission_and_identity(self):
        with patch.dict(sys.modules,self.modules):
            self.assertTrue(self.rules.episode_access(self.task,'therapist'))
            self.visible=False;self.assertFalse(self.rules.episode_access(self.task,'therapist'))
            self.visible=True;self.ip.company='OTHER';self.assertFalse(self.rules.episode_access(self.task,'therapist'))

    def test_assigned_therapist_sees_only_matching_source_context(self):
        self.visible=False;self.fields_visible=lambda dt: dt=='Rehab Assessment Task'
        self.roles=['Rehab Therapist'];self.task.update(assigned_to='therapist',assigned_role='Rehab Therapist')
        with patch.dict(sys.modules,self.modules):
            self.assertTrue(self.rules.episode_access(self.task,'therapist'))
            self.assertFalse(self.rules.episode_access(self.task,'other'))
            self.roles=[];self.assertFalse(self.rules.episode_access(self.task,'therapist'))
            self.roles=['Rehab Therapist'];self.ip.company='OTHER'
            self.assertFalse(self.rules.episode_access(self.task,'therapist'))
            self.ip.company='C';self.ip.docstatus=2
            self.assertFalse(self.rules.episode_access(self.task,'therapist'))

    def test_projected_binding_only_for_selected_assignee_role(self):
        self.visible=False;self.fields_visible=lambda dt: dt=='Rehab Assessment Task'
        self.roles=['Rehab Nurse']
        self.binding(user='nurse',assigned_role='Rehab Nurse')
        with self.assertRaises(PermissionError):self.binding(user='nurse')
        with self.assertRaises(PermissionError):self.binding(user='nurse',assigned_role='Rehab Therapist')
        with self.assertRaises(ValueError):self.binding(user='nurse',assigned_role='Rehab Nurse',company='OTHER')

    def test_projection_query_requires_assignee_and_current_role(self):
        self.visible=False;self.fields_visible=lambda dt: dt=='Rehab Assessment Task'
        self.roles=['Rehab Therapist']
        with patch.dict(sys.modules,self.modules):
            query=self.rules.episode_query('therapist')
            self.assertIn("assigned_to='therapist'",query)
            self.assertIn("assigned_role in ('Rehab Therapist')",query)
            self.assertIn('episode_pe.patient=`tabRehab Assessment Task`.patient',query)
            self.assertIn('episode_ip.docstatus!=2',query)
            self.roles=[];self.assertNotIn("assigned_to='therapist'",self.rules.episode_query('therapist'))

    def test_document_projection_cannot_use_another_assignee(self):
        self.visible=False;self.fields_visible=lambda dt: dt=='Rehab Assessment Task'
        self.roles=['Rehab Therapist'];self.task.update(assigned_to='therapist',assigned_role='Rehab Therapist')
        with patch.dict(sys.modules,self.modules):
            self.rules.validate_document(self.task,'save')
            self.task.assigned_to='other'
            with self.assertRaises(PermissionError):self.rules.validate_document(self.task,'save')

    def test_unbound_history_and_wrong_context(self):
        with patch.dict(sys.modules,self.modules):
            self.task.inpatient_record=None;self.assertTrue(self.rules.episode_access(self.task,'therapist'))
            self.task.inpatient_record='IP';self.task.patient_encounter='PE';self.assertFalse(self.rules.episode_access(self.task,'therapist'))
            self.task.patient_encounter=None;self.task.care_setting='Outpatient';self.assertFalse(self.rules.episode_access(self.task,'therapist'))

    def test_exact_admission_time_allowed(self):
        self.task.assessed_at=self.ip.admitted_datetime;self.rules.validate_time(self.task,require=True)

    def test_before_admission_and_future_are_rejected(self):
        for time in ('2026-10-20 07:59:59','2026-10-26 12:00:01'):
            self.task.assessed_at=time
            with self.subTest(time=time),self.assertRaises(ValueError):self.rules.validate_time(self.task)

    def test_late_entry_for_discharge_remains_inside_episode(self):
        self.ip.update(status='Discharged',discharge_datetime='2026-10-25 14:00:00')
        self.task.assessed_at='2026-10-25 13:59:59';self.rules.validate_time(self.task)
        self.task.assessed_at='2026-10-25 14:00:01'
        with self.assertRaises(ValueError):self.rules.validate_time(self.task)

    def test_missing_actual_discharge_time_does_not_assume_a_bound(self):
        self.ip.status='Discharged'
        with self.assertRaises(ValueError):self.rules.validate_time(self.task)

    def test_outpatient_actual_day_matches_encounter(self):
        self.task.update(inpatient_record=None,patient_encounter='PE');self.rules.validate_time(self.task)
        self.task.assessed_at='2026-10-25 12:00:00'
        with self.assertRaises(ValueError):self.rules.validate_time(self.task)

    def test_only_current_explicit_reassessment_binding_accepts_another_outpatient_date(self):
        import json
        from rehab.patient_episode_rules import EPISODE, LINK, active_key, source_digest, source_identity
        self.task.update(name='T',stage='Interim',inpatient_record=None,patient_encounter='PE',
                         care_setting='Outpatient',status='In Progress',docstatus=0)
        self.pe.encounter_date='2026-10-24'
        identity=source_identity('assessments',self.task)
        link=Record(active_key=active_key(identity),status='Active',patient='P',company='C',
                    section='assessments',match_basis='Matched',source_name='T',source_json=json.dumps(identity),
                    source_digest=source_digest(identity),episode='E')
        episode=Record(name='E',status='Active',patient='P',company='C',encounter_key='pe:PE',
                       starts_on='2026-10-25',ends_on='2026-10-26')
        def source(dt,filters,fields,as_dict,for_update):
            self.assertTrue(for_update)
            row={LINK:link,EPISODE:episode}[dt]
            if all(row.get(k)==v for k,v in filters.items()):
                return row
        self.rules.frappe.db.get_value=source
        for stage in ('Interim','Final'):
            self.task.stage=stage
            self.rules.validate_time(self.task,require=True,writing=True)
        for row,changes in [
            (self.task,dict(stage='Initial',patient='other',company='other',name='another',context_schema=None)),
            (self.pe,dict(encounter_date='2026-10-27',docstatus=2)),
            (episode,dict(name='OTHER',patient='other',company='other',encounter_key='pe:OTHER',
                          status='Closed',starts_on='2026-10-27',ends_on='2026-10-25')),
            (link,dict(episode='OTHER',status='Withdrawn',source_digest='altered',source_json='{}',
                       active_key=None,match_basis='NeedsReview')),
        ]:
            for field,value in changes.items():
                with self.subTest(field=field,value=value),patch.dict(row,{field:value}),self.assertRaises(ValueError):
                    self.rules.validate_time(self.task,require=True,writing=True)

    def test_invalid_and_offset_datetimes_are_rejected(self):
        for time in ('nonsense','2026-10-26 10:00:00+04:00'):
            self.task.assessed_at=time
            with self.subTest(time=time),self.assertRaises(ValueError):self.rules.validate_time(self.task)

    def test_draft_can_be_partial_but_actual_time_required_for_new_submission(self):
        self.task.assessed_at=None;self.rules.validate_time(self.task)
        with self.assertRaises(ValueError):self.rules.validate_time(self.task,require=True)

    def test_historical_records_do_not_receive_an_invented_actual_time(self):
        self.task.update(context_schema=None,assessed_at=None,inpatient_record=None)
        with patch.dict(sys.modules,self.modules):self.rules.validate_document(self.task,'submit')
        self.assertIsNone(self.task.assessed_at)


if __name__=='__main__':unittest.main()

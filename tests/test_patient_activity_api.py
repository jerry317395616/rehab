"""Operational counts must not confuse distinct patients with source records."""
import importlib.util
from datetime import date,datetime,time
from pathlib import Path
import sys,types,unittest
from unittest.mock import patch

class Row(dict):
    __getattr__=dict.get

class PatientActivityTests(unittest.TestCase):
    def setUp(self):
        f=types.ModuleType('frappe');f.whitelist=lambda **kw:lambda fn:fn
        u=types.ModuleType('frappe.utils')
        u.getdate=lambda x:x if isinstance(x,date) and not isinstance(x,datetime) else date.fromisoformat(str(x)[:10])
        u.get_datetime=lambda x:x if isinstance(x,datetime) else datetime.fromisoformat(str(x))
        u.get_time=lambda x:x if isinstance(x,time) else time.fromisoformat(str(x))
        u.now_datetime=lambda:datetime(2026,11,1,12,0);u.nowdate=lambda:'2026-11-01';u.get_system_timezone=lambda:'Asia/Shanghai'
        pc=types.ModuleType('rehab.patient_center_api');pc.allowed=lambda *args:True
        assessment=types.ModuleType('rehab.assessment_api');assessment._visible_link=lambda *args:True
        inpatient=types.ModuleType('rehab.inpatient_context');inpatient.readable_document=lambda dt,name:None
        schedule=types.ModuleType('rehab.schedule_workbench_api');schedule.care_context=lambda task,order=None:{'care_setting':task.get('care','Unknown')}
        self.modules={'frappe':f,'frappe.utils':u,'rehab.patient_center_api':pc,'rehab.assessment_api':assessment,'rehab.inpatient_context':inpatient,'rehab.schedule_workbench_api':schedule}
        spec=importlib.util.spec_from_file_location('_patient_activity_test',Path(__file__).parents[1]/'rehab/patient_activity_api.py')
        self.api=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,self.modules):spec.loader.exec_module(self.api)
        self.rows={
          'Patient Appointment':[Row(name='a',patient='P',company='C',appointment_date='2026-10-31',status='Scheduled',docstatus=0),Row(name='b',patient='P',company='C',appointment_date='2026-10-31',status='Cancelled',docstatus=0),Row(name='c',patient='P',company='C',appointment_date='2026-10-31',status='No Show',docstatus=0)],
          'Patient Encounter':[Row(name='e1',patient='P',company='C',encounter_date='2026-10-31',status='Open'),Row(name='e2',patient='P',company='C',encounter_date='2026-10-31',status='Completed'),Row(name='e3',patient='P',company='C',encounter_date='2026-10-31',status='Cancelled')],
          'Inpatient Record':[Row(name='i',patient='P',company='C',medical_department='D',status='Admitted',admitted_datetime='2026-10-31 08:00:00')],
          'Rehab Treatment Task':[Row(name='t1',patient='P',company='C',department='D',therapy_type='T',assigned_to='U',starts_at='2026-10-31 09:00:00',ends_at='2026-10-31 10:00:00',status='Completed',rehab_order='o1',therapy_session='s1',care='Outpatient'),Row(name='t2',patient='P',company='C',department='D',therapy_type='T',assigned_to='U',starts_at='2026-10-31 11:00:00',ends_at='2026-10-31 12:00:00',status='Scheduled',rehab_order='o2',care='Bedside')],
          'Rehab Order':[Row(name='o1',patient='P',company='C',therapy_type='T',care_setting='Outpatient')],
          'Therapy Session':[Row(name='s1',patient='P',company='C',rehab_order='o1',rehab_treatment_task='t1',therapy_type='T',docstatus=1,start_date='2026-10-31',start_time='09:10:00',duration=30)]}
        self.allowed={k:True for k in self.rows}
        self.api._available=lambda dt,fields:self.allowed.get(dt,False)
        def rows(dt,fields,filters):
            values=self.rows.get(dt,[])
            if 'rehab_treatment_task' in filters:values=[r for r in values if r.get('rehab_treatment_task')==filters['rehab_treatment_task']]
            return values
        self.api._rows=rows
        self.api.readable_document=lambda dt,name:next((r for r in self.rows.get(dt,[]) if r.name==name),None)
        self.q=dict(company='C',starts_on='2026-10-31',ends_on='2026-10-31',department='',patient='',therapist='',therapy_type='',care_setting='')

    def test_count_sources_separately_and_deduplicate_patients(self):
        result,_=self.api._result(self.q);c=result['counts']
        self.assertEqual((c['appointments'],c['appointments_cancelled'],c['appointments_no_show']),(1,1,1))
        self.assertEqual((c['encounters'],c['encounter_patients']),(2,1))
        self.assertEqual((c['admissions'],c['inpatients']),(1,1))
        self.assertEqual((c['scheduled_tasks'],c['scheduled_patients']),(2,1))
        self.assertEqual((c['completed_services'],c['completed_patients']),(1,1))

    def test_mismatched_or_unreadable_order_cannot_count_as_verified(self):
        self.rows['Rehab Order'][0]['therapy_type']='OTHER'
        result,_=self.api._result(self.q)
        self.assertEqual(result['counts']['completed_services'],0)
        self.assertEqual(result['counts']['unreconciled_services'],1)
        self.allowed['Rehab Order']=False
        result,_=self.api._result(self.q)
        self.assertEqual(result['counts']['completed_services'],0)
        self.assertEqual(result['counts']['unreconciled_services'],1)

    def test_restricted_sources_are_unavailable_not_zero(self):
        self.allowed['Patient Encounter']=False;self.allowed['Therapy Session']=False
        result,_=self.api._result(self.q)
        self.assertIsNone(result['counts']['encounters'])
        self.assertIsNone(result['counts']['completed_services'])
        self.assertEqual(result['counts']['scheduled_patients'],1)

    def test_duplicate_submitted_session_is_not_counted_as_verified(self):
        self.rows['Therapy Session'].append(Row(**{**self.rows['Therapy Session'][0],'name':'s2'}))
        result,_=self.api._result(self.q)
        self.assertEqual(result['counts']['completed_services'],0)
        self.assertEqual(result['counts']['unreconciled_services'],2)

    def test_changed_source_invalidates_detail_digest(self):
        first,_=self.api._result(self.q)
        self.rows['Patient Encounter'][0].status='Cancelled'
        second,_=self.api._result(self.q)
        self.assertNotEqual(first['source_digest'],second['source_digest'])

if __name__=='__main__':unittest.main()

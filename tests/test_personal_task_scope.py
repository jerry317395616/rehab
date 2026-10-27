"""Personal task totals and patient names follow source-document permissions."""
from datetime import datetime
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class Row(dict):
    __getattr__ = dict.get


class Denied(Exception):
    pass


class Missing(Exception):
    pass


class PersonalTaskScopeTests(unittest.TestCase):
    def setUp(self):
        self.hidden=set();self.denied=set();self.missing_fields=set();self.rows={}
        fake=types.ModuleType('frappe');fake.PermissionError=Denied;fake.DoesNotExistError=Missing
        fake.session=types.SimpleNamespace(user='clinician')
        fake.has_permission=lambda dt,action,**kw:(dt,getattr(kw.get('doc'),'name',None)) not in self.denied and (dt,None) not in self.denied
        def get_list(dt,**kw):
            def matches(doc):
                for key,value in kw['filters'].items():
                    actual=doc.get(key)
                    if isinstance(value,list) and value[0]=='in':
                        if actual not in value[1]:return False
                    elif isinstance(value,list) and value[0]=='between':
                        if not value[1][0]<=str(actual)<=value[1][1]:return False
                    elif actual!=value:return False
                return True
            docs=sorted((x for x in self.rows.values() if x.doctype==dt and matches(x)),key=lambda x:(str(x.get('due_date') or x.get('starts_at') or x.get('due_at') or ''),x.name))
            return [Row(name=x.name) for x in docs[:kw['limit_page_length']]]
        fake.get_list=get_list
        fake.get_doc=lambda dt,name: Row(name=name,patient_name='当前姓名 '+name) if dt=='Patient' else self.rows[name]
        util=types.ModuleType('frappe.utils');util.getdate=lambda x:x;util.cint=lambda x:int(x or 0);util.get_system_timezone=lambda:'Asia/Shanghai';util.now_datetime=lambda:datetime(2026,10,28)
        perm=types.ModuleType('rehab.protocol_permissions');perm.fields_allowed=lambda dt,fields:not bool(set(fields)&self.missing_fields)
        assess=types.ModuleType('rehab.assessment_api');assess._visible_link=lambda dt,name:(dt,name) not in self.hidden
        arules=types.ModuleType('rehab.assessment_rules');arules.ACTIVE_STATES=('Assigned','In Progress')
        sched=types.ModuleType('rehab.scheduling_rules');sched.ACTIVE=('Scheduled','Accepted')
        nurse=types.ModuleType('rehab.nursing_api');nurse.ACTIVE=('Assigned','Verified','Mismatch')
        rperm=types.ModuleType('rehab.permissions');rperm.has_app_permission=lambda:True
        fake.whitelist=lambda *args,**kwargs:lambda fn:fn
        modules=patch.dict(sys.modules,{'frappe':fake,'frappe.utils':util,'rehab.protocol_permissions':perm,'rehab.assessment_api':assess,
            'rehab.assessment_rules':arules,'rehab.scheduling_rules':sched,'rehab.nursing_api':nurse,'rehab.permissions':rperm})
        modules.start();self.addCleanup(modules.stop)
        root=Path(__file__).parents[1]/'rehab'
        spec=importlib.util.spec_from_file_location('rehab.activity_metrics',root/'activity_metrics.py');self.activity=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.activity)
        self.activity_patch=patch.dict(sys.modules,{'rehab.activity_metrics':self.activity});self.activity_patch.start();self.addCleanup(self.activity_patch.stop)
        spec=importlib.util.spec_from_file_location('personal_task_under_test',root/'task_reminder_api.py');self.module=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.module)
        self.now=datetime(2026,10,28,12)

    def add(self,name,dt,**values):
        base=dict(name=name,doctype=dt,patient='p1',patient_name='过期快照',company='c',assigned_to='clinician',docstatus=0)
        base.update(values);self.rows[name]=Row(base)

    def test_assessments_count_only_visible_documents_and_current_patient_name(self):
        dt='Rehab Assessment Task'
        self.add('a1',dt,status='Assigned',assigned_role='Rehab Physician',stage='Initial',due_date='2026-10-28')
        self.add('a2',dt,status='Assigned',assigned_role='Rehab Physician',stage='Initial',due_date='2026-10-27',patient='p2')
        self.add('a3',dt,status='Completed',assigned_role='Rehab Physician',docstatus=1,submitted_at='2026-10-28 09:00:00')
        self.add('a4',dt,status='Completed',assigned_role='Rehab Physician',docstatus=1,submitted_at='2026-10-28 09:00:00',patient='p2')
        self.hidden.add(('Patient','p2'))
        group=self.module.section('assessments',{'Rehab Physician'},self.now)
        self.assertEqual((group['count'],group['today_count'],group['completed_today']),(1,1,1))
        self.assertEqual(group['rows'][0]['patient_name'],'当前姓名 p1')
        self.denied.add((dt,'a1'));self.assertEqual(self.module.section('assessments',{'Rehab Physician'},self.now)['count'],0)

    def test_nursing_check_only_excluded_and_completed_requires_actual_execution(self):
        dt='Rehab Nursing Task'
        self.add('n1',dt,status='Assigned',due_at='2026-10-28 10:00:00',requires_execution=0)
        self.add('n2',dt,status='Verified',due_at='2026-10-28 11:00:00',requires_execution=0)
        self.add('n3',dt,status='Verified',due_at='2026-10-28 12:00:00',requires_execution=1)
        self.add('n4',dt,status='Completed',completed_by='clinician',completed_at='2026-10-28 09:00:00',requires_execution=1)
        group=self.module.section('nursing',{'Rehab Nurse'},self.now)
        self.assertEqual((group['count'],group['today_count'],group['completed_today']),(2,2,1))
        self.assertEqual([r['name'] for r in group['rows']],['n1','n3'])

    def test_overflow_or_fields_unavailable_never_become_zero(self):
        dt='Rehab Treatment Task'
        for i in range(3):self.add('t'+str(i),dt,status='Scheduled',starts_at='2026-10-28 09:00:00')
        self.activity.MAX_SOURCE_ROWS=2
        group=self.module.section('treatments',{'Rehab Therapist'},self.now)
        self.assertFalse(group['available']);self.assertIsNone(group['count']);self.assertIn('超过',group['reason'])
        self.activity.MAX_SOURCE_ROWS=3000;self.missing_fields.add('patient_name')
        self.assertFalse(self.module.section('treatments',{'Rehab Therapist'},self.now)['available'])


if __name__ == '__main__':unittest.main()

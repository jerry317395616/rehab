"""Current-bed projections must respect both parent and child source fields."""
from datetime import datetime, timedelta
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class Doc(dict):
    def __init__(self, name, **values):
        super().__init__(values);self.name=name;self.docstatus=0
    def get_permlevel_access(self, kind):
        return [0,2]
    __getattr__ = dict.get


class CurrentBedPermissionTests(unittest.TestCase):
    def context(self, *, unit_visible=True, hidden_child=None, hidden_parent=None):
        now=datetime(2026,10,30,12,0)
        fake=types.ModuleType('frappe');fake.session=types.SimpleNamespace(user='clinical-user')
        fake.db=types.SimpleNamespace(get_value=lambda *args:'hospital')
        fake.get_meta=lambda name:types.SimpleNamespace(get_field=lambda field:types.SimpleNamespace(permlevel=9 if field==hidden_child else 0))
        utils=types.ModuleType('frappe.utils');utils.now_datetime=lambda:now;utils.get_datetime=lambda value:value
        path=Path(__file__).resolve().parents[1]/'rehab'/'inpatient_context.py'
        with patch.dict(sys.modules,{'frappe':fake,'frappe.utils':utils}):
            spec=importlib.util.spec_from_file_location('bed_permission_test',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        person=Doc('patient',inpatient_record='admission')
        record=Doc('admission',patient='patient',company='hospital',status='Admitted',inpatient_occupancies=[
            Doc('occupancy',left=0,service_unit='private-bed-id',check_in=now-timedelta(hours=1),check_out=None,transferred_for_procedure=0)])
        unit=Doc('private-bed-id',healthcare_service_unit_name='床位一') if unit_visible else None
        module.readable_document=lambda dt,name,**kwargs:{'Patient':person,'Inpatient Record':record,'Healthcare Service Unit':unit}[dt]
        module.field_read_allowed=lambda dt,field:not (dt=='Inpatient Record' and field==hidden_parent)
        return module.current_admission('patient','hospital','admission')

    def test_authorized_current_bed_is_visible(self):
        value=self.context();self.assertEqual(value['state'],'current');self.assertEqual(value['bed_name'],'床位一')

    def test_inaccessible_unit_does_not_leak_its_identifier(self):
        value=self.context(unit_visible=False);self.assertEqual(value['state'],'permission_denied')
        self.assertIsNone(value['bed']);self.assertIsNone(value['bed_name']);self.assertNotIn('private-bed-id',str(value))

    def test_hidden_occupancy_status_does_not_imply_an_active_bed(self):
        value=self.context(hidden_child='left');self.assertEqual(value['state'],'permission_denied');self.assertIsNone(value['bed_name'])

    def test_hidden_parent_occupancy_denies_projection(self):
        value=self.context(hidden_parent='inpatient_occupancies');self.assertEqual(value['state'],'permission_denied');self.assertIsNone(value['bed_name'])

import unittest
from datetime import date, datetime
from rehab.equipment_rules import answers, checklist, cycle_days, next_due, overlaps, equipment_operation, operation


class EquipmentRulesTests(unittest.TestCase):
    def test_missing_and_unknown_inspection_items_are_rejected(self):
        schema = checklist([{'label':'外观'}, {'label':'附件'}])
        for value in ({}, {'c1':{'result':'Pass'}}, {'c1':{'result':'Pass'},'c2':{'result':'Pass'},'extra':{}}):
            with self.assertRaises(ValueError): answers(schema, value)

    def test_failure_and_na_need_reasons_and_all_na_cannot_clear_due(self):
        schema = checklist([{'label':'检查'}])
        for row in ({'result':'Fail'}, {'result':'NA'}, {'result':'NA','note':'无此附件'}):
            with self.assertRaises(ValueError): answers(schema, {'c1':row})
        normalized, result = answers(schema, {'c1':{'result':'Fail','note':'无法自检'}})
        self.assertEqual(result,'Failed'); self.assertEqual(normalized['c1']['note'],'无法自检')

    def test_mixed_pass_and_documented_na_is_valid(self):
        schema = checklist([{'label':'检查'}, {'label':'电源'}])
        self.assertEqual(answers(schema, {'c1':{'result':'Pass'},'c2':{'result':'NA','note':'非电动设备'}})[1],'Passed')

    def test_cycle_and_due_uses_actual_pass_day_with_leap_boundary(self):
        for value in (0,367,'1.5',True):
            with self.assertRaises(ValueError): cycle_days(value)
        self.assertEqual(next_due(date(2028,2,28),1,datetime(2028,2,28,23)),date(2028,2,29))
        self.assertEqual(next_due(date(2028,3,10),1,datetime(2028,2,28,23)),date(2028,3,10))

    def test_half_open_downtime_boundaries_and_indefinite_fault(self):
        point=lambda h:datetime(2026,10,24,h)
        self.assertFalse(overlaps(point(8),point(9),point(9),point(10)))
        self.assertFalse(overlaps(point(10),point(11),point(9),point(10)))
        self.assertTrue(overlaps(point(9),point(11),point(10)))

    def test_duplicate_checklist_and_operation_context_are_safe(self):
        with self.assertRaises(ValueError): checklist([{'label':'检查'},{'label':'检查'}])
        with self.assertRaises(RuntimeError):
            with equipment_operation('inspection'):
                self.assertEqual(operation.get(),'inspection');raise RuntimeError()
        self.assertIsNone(operation.get())

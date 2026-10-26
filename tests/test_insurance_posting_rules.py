import unittest
from decimal import localcontext,Inexact
from rehab.insurance_posting_rules import stored,transition,delta


def counters():return dict(status='Partly Invoiced',qty='3',qty_invoiced='1',coverage_amount='24',coverage_amount_invoiced='8',coverage='80',discount='0',price_list_rate='10',amount='30',patient_payable='6')

class NativePostingAmounts(unittest.TestCase):
    def test_native_storage_handles_float_percentage_artifact(self):self.assertEqual(str(stored(6.408000000000001)),'6.408000000')
    def test_native_decimal_half_up_storage_is_explicit(self):self.assertEqual(str(stored('-1.0000000005')),'-1.000000001')
    def test_nonfinite_boolean_or_out_of_range_source_is_rejected(self):
        for v in (True,None,'NaN','Infinity','1000000000000'):self.assertRaises(ValueError,stored,v)
    def test_exact_increment(self):self.assertEqual(transition(counters(),'1','8'),dict(status='Partly Invoiced',qty_invoiced='2',coverage_amount_invoiced='16'))
    def test_exhaustion_and_refund_status(self):
        self.assertEqual(transition(counters(),'2','16')['status'],'Invoiced');self.assertEqual(transition(counters(),'-1','-8')['status'],'Approved')
    def test_capacity_is_shared_across_all_rows(self):self.assertRaises(ValueError,transition,counters(),'3','24')
    def test_amount_cap_is_independent_of_quantity_cap(self):self.assertRaises(ValueError,transition,counters(),'1','17')
    def test_no_negative_usage_after_return_or_cancel(self):
        for q,a in [('-2','-8'),('-1','-9')]:self.assertRaises(ValueError,transition,counters(),q,a)
    def test_cancel_of_credit_note_restores_usage_and_cannot_overfill(self):
        c=counters();c.update(status='Invoiced',qty_invoiced='3',coverage_amount_invoiced='24');q,a=delta([dict(qty='-1',insurance_coverage_amount='-8')],'Cancel');self.assertEqual((q,a),('1','8'));self.assertRaises(ValueError,transition,c,q,a)
    def test_cancel_of_original_charge_releases_exact_usage(self):
        q,a=delta([dict(qty='1',insurance_coverage_amount='8')],'Cancel');self.assertEqual(transition(counters(),q,a)['qty_invoiced'],'0')
    def test_ambient_decimal_context_cannot_round_budget(self):
        with localcontext() as c:
            c.prec=2;c.traps[Inexact]=True
            r=transition(counters(),'0.000000001','0.000000001')
        self.assertEqual(r['qty_invoiced'],'1.000000001');self.assertEqual(r['coverage_amount_invoiced'],'8.000000001')

if __name__=='__main__':unittest.main()

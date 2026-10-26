import unittest
from decimal import localcontext,Inexact
from rehab.insurance_reservation_rules import quote,capacity,state_transition

def source():return dict(status='Approved',qty='3',qty_invoiced='0',coverage_amount='24',coverage_amount_invoiced='0',coverage='80',discount='0',price_list_rate='10',amount='30',patient_payable='6')
def hold(n='h',task='t',amount='8'):return dict(name=n,task=task,qty='1',coverage_amount=amount)

class QuotaReservations(unittest.TestCase):
    def test_quote_uses_explicit_native_price_discount_and_coverage(self):self.assertEqual(quote(source()),dict(qty='1',coverage_amount='8'))
    def test_discount_quote_is_exact(self):
        s=source();s.update(discount='10',price_list_rate='12.345');self.assertEqual(quote(s)['coverage_amount'],'8.8884')
    def test_holds_reduce_both_shared_dimensions(self):self.assertEqual(capacity(source(),[hold()]),dict(held_qty='1',held_coverage_amount='8',available_qty='2',available_coverage_amount='16'))
    def test_other_invoice_cannot_spend_held_amount(self):
        s=source();s.update(status='Partly Invoiced',qty_invoiced='2',coverage_amount_invoiced='16');self.assertRaises(ValueError,capacity,s,[hold(),hold('h2','t2')])
    def test_amount_cap_is_independent(self):self.assertRaises(ValueError,capacity,source(),[hold(amount='25')])
    def test_same_actual_task_cannot_be_counted_twice(self):self.assertRaises(ValueError,capacity,source(),[hold(),hold('h2')])
    def test_duplicate_identity_is_not_summed(self):self.assertRaises(ValueError,capacity,source(),[hold(),hold(task='t2')])
    def test_settlement_exchanges_a_hold_for_billed_usage(self):
        s=source();s.update(status='Partly Invoiced',qty_invoiced='1',coverage_amount_invoiced='8');self.assertEqual(capacity(s,[])['available_qty'],capacity(source(),[hold()])['available_qty'])
    def test_cancel_invoice_restores_the_same_unbilled_hold(self):self.assertEqual(state_transition('Settled','Held'),'Held')
    def test_unclosed_treatment_cannot_erase_a_settled_hold(self):self.assertRaises(ValueError,state_transition,'Settled','Released')
    def test_released_slot_must_have_a_new_hold_transition(self):self.assertEqual(state_transition('Released','Held'),'Held')
    def test_precision_is_independent_of_another_app(self):
        with localcontext() as c:
            c.prec=2;c.traps[Inexact]=True
            s=source();s['price_list_rate']='12.345';self.assertEqual(quote(s)['coverage_amount'],'9.876')
    def test_invalid_and_nonpositive_hold_values_are_rejected(self):
        for q,a in [('2','8'),('1','0'),('1','-1')]:
            h=hold();h.update(qty=q,coverage_amount=a);self.assertRaises(ValueError,capacity,source(),[h])

if __name__=='__main__':unittest.main()

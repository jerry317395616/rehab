import unittest
from decimal import localcontext,Inexact
from rehab.insurance_reservation_rules import capacity,state_transition

def source():return dict(status='Approved',qty='3',qty_invoiced='0',coverage_amount='24',coverage_amount_invoiced='0',coverage='80',discount='0',price_list_rate='10',amount='30',patient_payable='6')
def hold(n='h',task='t',amount='8'):return dict(name=n,task=task,qty='1',coverage_amount=amount)

class QuotaReservations(unittest.TestCase):
    def test_native_currency_rounded_hold_reduces_the_actual_budget(self):
        s=source();s.update(coverage_amount='26.67',amount='33.33',patient_payable='6.66');self.assertEqual(capacity(s,[hold(amount='8.89')])['available_coverage_amount'],'17.78')
    def test_old_submitted_budget_is_not_assumed_repriced(self):
        s=source();s.update(coverage_amount='26.6652',amount='33.3315',patient_payable='6.6663');self.assertRaises(ValueError,capacity,s,[hold(amount='8.89'),hold('h2','t2','8.89'),hold('h3','t3','8.89')])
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
            s=source();s.update(coverage_amount='29.628',amount='37.035',patient_payable='7.407');self.assertEqual(capacity(s,[hold(amount='9.876')])['available_coverage_amount'],'19.752')
    def test_invalid_and_nonpositive_hold_values_are_rejected(self):
        for q,a in [('2','8'),('1','0'),('1','-1')]:
            h=hold();h.update(qty=q,coverage_amount=a);self.assertRaises(ValueError,capacity,source(),[h])

if __name__=='__main__':unittest.main()

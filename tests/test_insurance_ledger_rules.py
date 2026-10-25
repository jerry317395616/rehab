import unittest
from decimal import localcontext,Inexact
from rehab.insurance_ledger_rules import reconcile,MAX_ROWS


def context():return dict(coverage='COV',company='CO',patient='PAT',customer='CUS',item_code='ITEM',payor='PAYER',currency='CNY',billing_uom='Unit',must_be_whole_number=True,counters=dict(status='Partly Invoiced',qty='3',qty_invoiced='1',coverage_amount='24',coverage_amount_invoiced='8',coverage='80',discount='0',price_list_rate='10',amount='30',patient_payable='6'))

def row(**changes):
    r=dict(name='ROW',invoice='INV',docstatus='1',item_docstatus='1',posting_date='2026-10-01',company='CO',patient='PAT',customer='CUS',item_code='ITEM',insurance_payor='PAYER',insurance_coverage='COV',currency='CNY',uom='Unit',stock_uom='Unit',conversion_factor='1',qty='1',stock_qty='1',net_amount='10',insurance_coverage_amount='8',is_return='0',return_against=None,sales_invoice_item=None);r.update(changes);return r

def refund(**changes):return row(**{**dict(name='RET_ROW',invoice='RET',is_return='1',qty='-1',stock_qty='-1',net_amount='-10',insurance_coverage_amount='-8',return_against='INV',sales_invoice_item='ROW'),**changes})

class InvoiceReconciliation(unittest.TestCase):
    def test_exact_match_has_no_action_authority(self):
        r=reconcile(context(),[row()]);self.assertTrue(r['reconciled']);self.assertEqual(r['reconciled_unbilled_qty'],'2');self.assertEqual(r['reconciled_unbilled_coverage_amount'],'16')
        for k in ('billing_authorized','clinical_execution_authorized','quota_reserved','insurance_rule_check_performed'):self.assertFalse(r[k])
    def test_empty_complete_history_cannot_erase_native_usage(self):
        r=reconcile(context(),[]);self.assertFalse(r['reconciled']);self.assertEqual(r['quantity_difference'],'1');self.assertIsNone(r['reconciled_unbilled_qty'])
    def test_exact_amount_mismatch_is_not_rounded_to_pass(self):
        r=reconcile(context(),[row(insurance_coverage_amount='7.999999999')]);self.assertFalse(r['reconciled']);self.assertEqual(r['coverage_amount_difference'],'0.000000001')
    def test_external_decimal_context_does_not_round_sum(self):
        with localcontext() as c:
            c.prec=2;c.traps[Inexact]=True
            r=reconcile(context(),[row(insurance_coverage_amount='7.999999999')])
        self.assertEqual(r['coverage_amount_difference'],'0.000000001')
    def test_drafts_and_cancelled_rows_are_retained_but_not_summed(self):
        r=reconcile(context(),[row(),row(name='DRAFT',invoice='D',docstatus='0',item_docstatus='0'),row(name='CANCEL',invoice='C',docstatus='2',item_docstatus='2')]);self.assertTrue(r['reconciled']);self.assertEqual(r['row_counts'],{'0':1,'1':1,'2':1})
    def test_actual_return_reduces_only_submitted_net_usage(self):
        c=context();c['counters'].update(status='Approved',qty_invoiced='0',coverage_amount_invoiced='0');r=reconcile(c,[row(),refund()]);self.assertTrue(r['reconciled']);self.assertEqual(r['submitted_net_qty'],'0')
    def test_cancelled_return_does_not_restore_quota_twice(self):
        r=reconcile(context(),[row(),refund(docstatus='2',item_docstatus='2')]);self.assertTrue(r['reconciled']);self.assertEqual(r['submitted_net_qty'],'1')
    def test_fully_cancelled_original_and_return_remain_readable_history(self):
        c=context();c['counters'].update(status='Approved',qty_invoiced='0',coverage_amount_invoiced='0')
        r=reconcile(c,[row(docstatus='2',item_docstatus='2'),refund(docstatus='2',item_docstatus='2')]);self.assertTrue(r['reconciled']);self.assertEqual(r['row_counts']['2'],2)
    def test_duplicate_or_child_parent_state_conflict_is_rejected(self):
        for rows in ([row(),row()],[row(item_docstatus='0')]):self.assertRaises(ValueError,reconcile,context(),rows)
    def test_patient_company_customer_item_payor_and_pool_must_match(self):
        for k in ('patient','company','customer','item_code','insurance_payor','insurance_coverage'):self.assertRaises(ValueError,reconcile,context(),[row(**{k:'OTHER'})])
    def test_no_implicit_currency_or_quantity_conversion(self):
        for p in ({'currency':'USD'},{'uom':'Box'},{'stock_uom':'Box'},{'conversion_factor':'2'},{'stock_qty':'2'}):self.assertRaises(ValueError,reconcile,context(),[row(**p)])
    def test_integer_unit_rejects_fractional_invoice_usage(self):self.assertRaises(ValueError,reconcile,context(),[row(qty='0.5',stock_qty='0.5')])
    def test_return_must_retain_original_row_and_same_submitted_invoice(self):
        for changes in ({'sales_invoice_item':None},{'return_against':'OTHER'},{'sales_invoice_item':'OTHER'}):
            r=refund();r.update(changes);self.assertRaises(ValueError,reconcile,context(),[row(),r])
        self.assertRaises(ValueError,reconcile,context(),[row(docstatus='2',item_docstatus='2'),refund()])
    def test_return_cannot_remove_coverage_or_reverse_amount_sign(self):
        for changes in ({'insurance_coverage':None},{'insurance_coverage_amount':'8'},{'qty':'1','stock_qty':'1'},{'posting_date':'2026-09-30'}):
            r=refund();r.update(changes);self.assertRaises(ValueError,reconcile,context(),[row(),r])
    def test_original_refund_limits_cannot_be_hidden_by_other_charges(self):
        self.assertRaises(ValueError,reconcile,context(),[row(),refund(),row(name='OTHER',invoice='OTHER'),refund(name='RET2',invoice='RET2')])
    def test_native_and_ledger_caps_are_both_enforced(self):
        self.assertRaises(ValueError,reconcile,context(),[row(qty='4',stock_qty='4',insurance_coverage_amount='32',net_amount='40')])
        c=context();c['counters']['qty_invoiced']='4';self.assertRaises(ValueError,reconcile,c,[row()])
    def test_partial_history_is_never_a_complete_reconciliation(self):self.assertRaises(ValueError,reconcile,context(),[row()]* (MAX_ROWS+1))

if __name__=='__main__':unittest.main()

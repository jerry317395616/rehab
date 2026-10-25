import unittest
from decimal import localcontext,Inexact
from rehab.insurance_coverage_rules import normalize_link,balance,decimal,mutation_fields

def link():return dict(schema='rehab-insurance-coverage-link-v1',company='TEST_COMPANY',patient='TEST_PATIENT',insurance_case='TEST_CASE',therapy_type='TEST_THERAPY',coverage='TEST_COVERAGE',billing_uom='TEST_UOM',currency='TST',valid_from='2026-10-01',valid_to='2026-10-31',reference='TEST actual association and units evidence')
def row(**kw):return dict(status='Partly Invoiced',qty='3',qty_invoiced='1',coverage_amount='0.30',coverage_amount_invoiced='0.10',coverage='50',discount='0',price_list_rate='0.20',amount='0.60',patient_payable='0.30',**kw)

class NativeCoverageContracts(unittest.TestCase):
    def test_association_has_no_implied_units_currency_period_or_reference(self):
        self.assertEqual(normalize_link(link()),link())
        for changes in ({'billing_uom':''},{'currency':''},{'reference':''},{'coverage':''},{'valid_to':'2026-09-01'},{'clinical_execution_authorized':True}):self.assertRaises(ValueError,normalize_link,{**link(),**changes})
    def test_no_float_counter_approximations(self):
        for value in (True,1.1,None,'NaN','Infinity','-1','0.0000000001'):self.assertRaises(ValueError,decimal,value)
        self.assertEqual(str(decimal('0.100000000000')),'0.100000000000');self.assertEqual(str(decimal('0.000000001')),'1E-9')
    def test_exact_native_remaining_values(self):
        r=balance(row());self.assertEqual(r['remaining_qty'],'2');self.assertEqual(r['remaining_coverage_amount'],'0.2');self.assertFalse(r['exhausted'])
    def test_unrelated_decimal_context_cannot_round_native_balances(self):
        with localcontext() as c:
            c.prec=3;c.traps[Inexact]=True
            r=balance({**row(),'qty':'100000000000.001','qty_invoiced':'0.001'})
        self.assertEqual(r['remaining_qty'],'100000000000')
    def test_negative_or_excessive_native_counters_are_not_available_budget(self):
        for changes in ({'qty_invoiced':'-1'},{'coverage_amount_invoiced':'-0.01'},{'qty_invoiced':'4'},{'coverage_amount_invoiced':'0.31'},{'qty':None},{'price_list_rate':'0'},{'coverage':'101'},{'discount':'101'}):self.assertRaises(ValueError,balance,{**row(),**changes})
    def test_native_status_cannot_override_counters(self):
        for changes in ({'status':'Approved'},{'status':'Invoiced'},{'status':'Draft'},{'status':'Rejected'},{'status':'Cancelled'}):self.assertRaises(ValueError,balance,{**row(),**changes})
    def test_actual_exhaustion_preserves_zero_without_defaulting(self):
        r=balance({**row(),'status':'Invoiced','qty_invoiced':'3','coverage_amount_invoiced':'0.30'});self.assertEqual(r['remaining_qty'],'0');self.assertEqual(r['remaining_coverage_amount'],'0');self.assertTrue(r['exhausted'])
    def test_partial_copay_is_not_full_payer_authorization(self):
        r=balance(row());self.assertNotIn('insurance_approved',r);self.assertNotIn('clinical_execution_authorized',r)
    def test_withdrawal_cannot_erase_existing_independent_review(self):
        fields=mutation_fields('Verified','Withdrawn','Verified',{'content_json'})
        self.assertEqual(fields,{'status','withdraw_reason'});self.assertNotIn('reviewed_at',fields);self.assertNotIn('reviewed_by',fields)
    def test_submission_cannot_change_source_or_content_in_same_transition(self):
        self.assertEqual(mutation_fields('Draft','Pending Review','Verified',{'content_json'}),{'status','reviewer','submitted_at'})
    def test_review_cannot_change_reviewer_or_original_source(self):
        self.assertEqual(mutation_fields('Pending Review','Published','Published',{'source_json'}),{'status','reviewed_by','reviewed_at','review_note'})
    def test_terminal_rejection_cannot_be_restored(self):
        for a,b in [('Rejected','Draft'),('Withdrawn','Verified'),('Verified','Draft')]:self.assertRaises(ValueError,mutation_fields,a,b,'Verified',set())

if __name__=='__main__':unittest.main()

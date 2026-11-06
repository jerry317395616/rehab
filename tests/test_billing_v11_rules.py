import unittest
from decimal import Decimal,localcontext
from rehab.billing_v11_rules import decimal,total,receipt,refund_balance,refund_amount,compare,dates

class BillingRules(unittest.TestCase):
    def payload(self):return dict(request='req',fee='fee',execution='run',quantity='2',amount='16.80',currency='CNY')
    def final(self,status='Posted'):
        return dict(self.payload(),status=status,provider_receipt='HIS-1',occurred_at='2026-11-06 10:00:00',final=True)
    def row(self,**kw):return dict(dict(fee='f1',execution='e1',quantity='1',amount='8.40',currency='CNY',status='Posted'),**kw)
    def test_gateway_acceptance_does_not_mean_posted(self):self.assertEqual(receipt(self.payload(),{'status':'Pending'},'charge'),'Pending')
    def test_unknown_result_is_not_failed(self):self.assertEqual(receipt(self.payload(),{'status':'Unknown'},'charge'),'Unknown')
    def test_final_requires_request_execution_and_amount_identity(self):
        for field,value in [('request','other'),('fee','other'),('execution','other'),('quantity','3'),('amount','16.81'),('currency','USD')]:
            response=self.final();response[field]=value
            with self.subTest(field=field):self.assertRaises(ValueError,receipt,self.payload(),response,'charge')
    def test_final_requires_receipt_evidence(self):
        for field in ('provider_receipt','occurred_at'):
            response=self.final();response.pop(field);self.assertRaises(ValueError,receipt,self.payload(),response,'charge')
    def test_failed_transport_without_final_nonposting_proof_is_unknown(self):
        r=self.final('Failed');r['final']=False;self.assertRaises(ValueError,receipt,self.payload(),r,'charge')
    def test_refund_cannot_accept_positive_charge_success(self):self.assertRaises(ValueError,receipt,self.payload(),self.final(),'refund')
    def test_refund_requires_reversal_business_receipt(self):self.assertEqual(receipt(self.payload(),self.final('Reversed'),'refund'),'Reversed')
    def test_reserved_pending_refund_reduces_available_quantity(self):
        r=refund_balance(dict(quantity='3',amount='25.20'),[dict(name='r1',quantity='1',status='Pending Review'),dict(name='r2',quantity='1',status='Reversed')]);self.assertEqual(r['remaining'],'1')
    def test_unknown_refund_keeps_capacity_reserved(self):self.assertEqual(refund_balance(dict(quantity='2',amount='8'),[dict(quantity='2',status='Unknown')])['remaining'],'0')
    def test_returned_refund_releases_only_application_capacity(self):self.assertEqual(refund_balance(dict(quantity='2',amount='8'),[dict(quantity='1',status='Returned')])['remaining'],'2')
    def test_overdrawn_refund_history_never_hidden(self):self.assertRaises(ValueError,refund_balance,dict(quantity='1',amount='8'),[dict(quantity='2',status='Reversed')])
    def test_exclude_current_refund_does_not_double_count(self):self.assertEqual(refund_balance(dict(quantity='1',amount='8'),[dict(name='r',quantity='1',status='Approved')],'r')['remaining'],'1')
    def test_date_project_do_not_prove_duplicate(self):
        r=compare([self.row(),self.row(fee='f2',execution='e2')],[self.row(),self.row(fee='f2',execution='e2')]);self.assertEqual(r['differences'],[])
    def test_same_fee_multiple_external_lines_retained(self):
        r=compare([self.row()],[self.row(),self.row()]);self.assertEqual(len(r['differences'][0]['external']),2);self.assertIn('Possible Duplicate',r['differences'][0]['kinds'])
    def test_amount_quantity_status_independently_compared(self):
        r=compare([self.row()],[self.row(quantity='2',amount='8.41',status='Pending')]);self.assertEqual(set(r['differences'][0]['kinds']),{'Quantity','Amount','Status'})
    def test_absent_receipt_is_not_zero_charge(self):self.assertEqual(compare([self.row()],[])['differences'][0]['kinds'],['Count'])
    def test_currency_totals_never_combine(self):
        r=compare([self.row(),self.row(fee='f2',currency='USD')],[]);self.assertEqual(set(r['local_totals']),{'CNY','USD'})
    def test_refund_rounds_by_original_his_precision_and_preserves_final_remainder(self):
        original=dict(quantity='3',amount='10.00',mapping=dict(amount_precision=2,rounding='HALF_UP'));previous=[]
        for expected in ('3.33','3.34','3.33'):
            actual=refund_amount(original,'1',previous);self.assertEqual(actual,expected);previous.append(dict(quantity='1',amount=actual))
    def test_refund_cannot_guess_precision(self):
        self.assertRaises(ValueError,refund_amount,dict(quantity='2',amount='10.00'),'1',[])
    def test_refund_honors_source_half_even(self):
        original=dict(quantity='2',amount='0.05',mapping=dict(amount_precision=2,rounding='HALF_EVEN'))
        self.assertEqual(refund_amount(original,'1',[]),'0.02')
        self.assertEqual(refund_amount(original,'1',[dict(quantity='1',amount='0.02')]),'0.03')
    def test_refund_total_is_negative_without_overwriting_original_charge(self):
        original=self.row();reversal=self.row(fee='r1',kind='Refund',status='Reversed',quantity='0.5',amount='4.20')
        result=compare([original,reversal],[]);self.assertEqual(result['local_totals']['CNY'],dict(quantity='0.5',amount='4.20'));self.assertEqual(original['amount'],'8.40')
    def test_exact_decimal_arithmetic_ignores_ambient_context(self):
        with localcontext() as ctx:
            ctx.prec=2;self.assertEqual(total('3','8.41'),'25.23');self.assertEqual(compare([self.row(),self.row(fee='f2')],[])['local_totals']['CNY']['amount'],'16.80')
    def test_no_nonfinite_or_binary_float_money(self):
        for value in (True,0.1,'NaN','-1','1.000000001'):
            self.assertRaises(ValueError,decimal,value)
    def test_complete_statement_period(self):
        self.assertEqual(dates('2026-11-01','2026-11-06'),('2026-11-01','2026-11-06'))
        self.assertRaises(ValueError,dates,'2026-11-06','2026-11-01');self.assertRaises(ValueError,dates,'2026-01-01','2026-11-06')

if __name__=='__main__':unittest.main()

import copy,unittest
from rehab.insurance_history_rules import assemble,source_kind


def fixture():
    context=dict(patient='P',company='C',customer='CUS',as_of='2026-10-26 12:00:00')
    records=dict(orders=[dict(name='O',patient='P',company='C',therapy_type='T',care_setting='Outpatient',clinical_department='D',inpatient_record=None,requested_by='doctor',reviewed_by='reviewer',status='Authorized')],tasks=[dict(name='K',patient='P',company='C',rehab_order='O',therapy_type='T',department='D',assigned_to='therapist',starts_at='2026-10-26 10:00:00',ends_at='2026-10-26 10:30:00',status='Completed',therapy_session='S')],sessions=[dict(name='S',patient='P',company='C',rehab_order='O',rehab_treatment_task='K',therapy_type='T',practitioner='H',docstatus='1',start_date='2026-10-26',start_time='10:00:00',duration='30')],invoices=[dict(name='I',patient='P',company='C',customer='CUS',currency='TST',docstatus='1',is_return='0',return_against=None,posting_date='2026-10-26')],items=[dict(name='L',parent='I',parenttype='Sales Invoice',parentfield='items',docstatus='1',item_code='ITEM',qty='1',stock_qty='1',uom='Unit',stock_uom='Unit',conversion_factor='1',amount='10',net_amount='9',insurance_coverage_amount='7.2',insurance_coverage='POOL',insurance_payor='PAYOR',sales_invoice_item=None,reference_dt='Therapy Session',reference_dn='S',rehab_order='O')],therapies=[dict(name='T',item='ITEM',disabled='0')],admissions=[],departments=[dict(name='D')])
    return context,records


def credit(records,name='R',qty='-1',amount='-10',net='-9',coverage='-7.2',state='1'):
    h=copy.deepcopy(records['invoices'][0]);h.update(name=name,docstatus=state,is_return='1',return_against='I');records['invoices'].append(h)
    row=copy.deepcopy(records['items'][0]);row.update(name=name+'L',parent=name,docstatus=state,qty=qty,stock_qty=qty,amount=amount,net_amount=net,insurance_coverage_amount=coverage,sales_invoice_item='L');records['items'].append(row)


class HistoryRules(unittest.TestCase):
    def run_value(self,edit=lambda c,r:None):
        c,r=fixture();edit(c,r);return assemble(c,r)
    def incomplete(self,edit,code):
        h=self.run_value(edit);self.assertFalse(h['source_complete']);self.assertIsNone(h['financial_totals']);self.assertTrue(any(i['code']==code for i in h['issues']));return h
    def test_actual_service_and_billing_are_separate(self):
        h=self.run_value();self.assertTrue(h['source_complete']);self.assertEqual(h['counts']['actual_services'],1);self.assertEqual(h['counts']['active_plans'],0);self.assertEqual(h['financial_totals'][0]['submitted_net_amount'],'9')
        self.assertFalse(h['insurance_rule_check_performed']);self.assertFalse(h['clinical_execution_authorized'])
    def test_fractional_native_minutes_keep_the_actual_microsecond_interval(self):
        h=self.run_value(lambda c,r:r['sessions'][0].update(duration='5.616666667'))
        self.assertTrue(h['source_complete']);self.assertEqual(h['services'][0]['ends_at'],'2026-10-26 10:05:37')
        self.assertEqual(h['counts']['actual_services'],1)
    def test_full_credit_does_not_erase_the_performed_service(self):
        h=self.run_value(lambda c,r:credit(r));self.assertTrue(h['source_complete']);self.assertEqual(h['counts']['actual_services'],1);self.assertEqual(h['counts']['financial_rows'],2);self.assertEqual(h['financial_totals'][0]['submitted_net_qty'],'0');self.assertEqual(h['financial_totals'][0]['submitted_net_insurance_amount'],'0')
    def test_partial_credit_keeps_exact_signed_native_values(self):
        h=self.run_value(lambda c,r:credit(r,qty='-0.5',amount='-5',net='-4.5',coverage='-3.6'));self.assertTrue(h['source_complete']);self.assertEqual(h['financial_totals'][0]['submitted_net_qty'],'0.5');self.assertEqual(h['financial_totals'][0]['submitted_net_amount'],'4.5');self.assertEqual(h['charges'][1]['posting_time_precision'],'Date')
    def test_draft_credit_does_not_reduce_posted_usage(self):
        h=self.run_value(lambda c,r:credit(r,state='0'));self.assertTrue(h['source_complete']);self.assertEqual(h['financial_totals'][0]['submitted_net_qty'],'1')
    def test_cancelled_credit_does_not_reduce_posted_usage(self):
        h=self.run_value(lambda c,r:credit(r,state='2'));self.assertTrue(h['source_complete']);self.assertEqual(h['financial_totals'][0]['submitted_net_amount'],'9')
    def test_unbilled_service_still_counts_once(self):
        h=self.run_value(lambda c,r:(r['items'].clear(),r['invoices'].clear()));self.assertTrue(h['source_complete']);self.assertEqual(h['counts']['actual_services'],1);self.assertEqual(h['financial_totals'],[])
    def test_draft_treatment_is_not_actual_execution(self):
        def edit(c,r):r['sessions'][0]['docstatus']='0';r['tasks'][0].update(status='Accepted',therapy_session=None);r['items'].clear();r['invoices'].clear()
        h=self.run_value(edit);self.assertFalse(h['source_complete']);self.assertEqual(h['counts']['actual_services'],0);self.assertEqual(h['counts']['active_plans'],1);self.assertEqual(h['counts']['draft_sessions'],1);self.assertEqual(h['clinical_documents'][0]['name'],'S')
    def test_a_submitted_session_removes_its_plan_without_double_counting(self):
        h=self.run_value(lambda c,r:r['tasks'][0].update(status='Accepted',therapy_session=None));self.assertTrue(h['source_complete']);self.assertEqual(h['counts']['actual_services'],1);self.assertEqual(h['counts']['active_plans'],0)
    def test_completed_task_needs_actual_submitted_source(self):
        self.incomplete(lambda c,r:r['sessions'][0].update(docstatus='2'),'missing_actual_execution')
    def test_cancelled_clinical_record_never_proves_zero_performed_services(self):
        def edit(c,r):r['sessions'][0]['docstatus']='2';r['tasks'][0].update(status='Cancelled');r['items'].clear();r['invoices'].clear()
        h=self.incomplete(edit,'cancelled_clinical_source');self.assertEqual(h['clinical_documents'][0]['docstatus'],'2');self.assertEqual(h['counts']['cancelled_sessions'],1)
    def test_duplicate_actual_records_are_preserved_and_flagged(self):
        def edit(c,r):s=copy.deepcopy(r['sessions'][0]);s['name']='S2';r['sessions'].append(s)
        h=self.incomplete(edit,'duplicate_actual_task');self.assertEqual(h['counts']['actual_services'],2)
    def test_cancelled_task_does_not_hide_an_actual_service(self):
        h=self.incomplete(lambda c,r:r['tasks'][0].update(status='Cancelled'),'task_state_mismatch');self.assertEqual(h['counts']['actual_services'],1)
    def test_missing_order_is_not_inferred_from_patient(self):self.incomplete(lambda c,r:r['orders'].clear(),'unbound_order')
    def test_wrong_patient_context_is_detected(self):self.incomplete(lambda c,r:r['sessions'][0].update(patient='OTHER'),'context_mismatch')
    def test_wrong_billing_customer_is_not_remapped(self):self.incomplete(lambda c,r:r['invoices'][0].update(customer='OTHER'),'customer_mismatch')
    def test_plan_based_precharge_is_not_invented_actual_execution(self):self.incomplete(lambda c,r:r['items'][0].update(reference_dt='Therapy Plan'),'unbound_actual_charge')
    def test_unmapped_patient_fee_is_preserved_as_unknown_instead_of_zero(self):
        def edit(c,r):x=copy.deepcopy(r['items'][0]);x.update(name='UNMAPPED',item_code='OTHER',reference_dt=None,reference_dn=None,rehab_order=None);r['items'].append(x)
        h=self.incomplete(edit,'unbound_actual_charge');self.assertEqual(h['counts']['financial_rows'],2)
    def test_fee_item_must_match_actual_native_project(self):self.incomplete(lambda c,r:r['items'][0].update(item_code='OTHER'),'charge_project_mismatch')
    def test_orphan_credit_cannot_be_offset_by_other_fees(self):
        def edit(c,r):credit(r);r['items'][-1]['sales_invoice_item']='MISSING'
        self.incomplete(edit,'invalid_return_graph')
    def test_each_original_limits_cumulative_credits(self):self.incomplete(lambda c,r:(credit(r),credit(r,name='R2')),'invalid_return_graph')
    def test_credit_cannot_precede_original_posting_day(self):
        def edit(c,r):credit(r);r['invoices'][-1]['posting_date']='2026-10-25'
        self.incomplete(edit,'invalid_return_graph')
    def test_submitted_credit_cannot_reference_cancelled_original(self):
        def edit(c,r):credit(r);r['invoices'][0]['docstatus']=r['items'][0]['docstatus']='2'
        self.incomplete(edit,'invalid_return_graph')
    def test_parent_child_status_disagreement_is_not_counted_as_zero(self):self.incomplete(lambda c,r:r['items'][0].update(docstatus='0'),'invoice_parent_mismatch')
    def test_exact_unit_conversion_is_required(self):self.incomplete(lambda c,r:r['items'][0].update(stock_qty='2'),'invalid_charge')
    def test_insurance_cannot_exceed_line_net_amount(self):self.incomplete(lambda c,r:r['items'][0].update(insurance_coverage_amount='10'),'invalid_charge')
    def test_return_currency_change_is_rejected(self):
        def edit(c,r):credit(r);r['invoices'][-1]['currency']='OTH'
        self.incomplete(edit,'invalid_return_graph')
    def test_future_actual_end_is_not_accepted_as_performed(self):self.incomplete(lambda c,r:r['sessions'][0].update(start_time='12:00:00'),'actual_time_unknown')
    def test_missing_actual_clock_is_not_defaulted_to_midnight(self):self.incomplete(lambda c,r:r['sessions'][0].update(start_time=None),'actual_time_unknown')
    def test_native_one_digit_hours_are_normalized(self):
        h=self.run_value(lambda c,r:r['sessions'][0].update(start_time='9:00:00'));self.assertTrue(h['source_complete']);self.assertEqual(h['services'][0]['starts_at'],'2026-10-26 09:00:00')
    def test_fractional_native_minutes_are_exact(self):
        h=self.run_value(lambda c,r:r['sessions'][0].update(duration='0.5'));self.assertEqual(h['services'][0]['ends_at'],'2026-10-26 10:00:30')
    def test_current_discharge_status_does_not_erase_historical_time(self):
        def edit(c,r):r['orders'][0].update(care_setting='Inpatient',inpatient_record='IP');r['admissions'].append(dict(name='IP',patient='P',company='C',admitted_datetime='2026-10-26 00:00:00',discharge_datetime='2026-10-26 11:00:00',status='Discharged'))
        self.assertTrue(self.run_value(edit)['source_complete'])
    def test_actual_time_outside_admission_is_reported(self):
        def edit(c,r):r['orders'][0].update(care_setting='Bedside',inpatient_record='IP');r['admissions'].append(dict(name='IP',patient='P',company='C',admitted_datetime='2026-10-26 11:00:00',discharge_datetime=None,status='Admitted'))
        self.incomplete(edit,'actual_time_unknown')
    def test_duplicate_primary_source_ids_are_rejected(self):
        c,r=fixture();r['items'].append(copy.deepcopy(r['items'][0]));self.assertRaises(ValueError,assemble,c,r)
    def test_source_kind_is_a_strict_allowlist(self):
        for value in ('User','unknown',{},None):self.assertRaises(ValueError,source_kind,value)
    def test_currencies_are_never_combined_or_converted(self):
        def edit(c,r):
            t=copy.deepcopy(r['tasks'][0]);t.update(name='K2',therapy_session='S2');r['tasks'].append(t)
            s=copy.deepcopy(r['sessions'][0]);s.update(name='S2',rehab_treatment_task='K2');r['sessions'].append(s)
            h=copy.deepcopy(r['invoices'][0]);h.update(name='I2',currency='OTH');r['invoices'].append(h)
            i=copy.deepcopy(r['items'][0]);i.update(name='L2',parent='I2',reference_dn='S2');r['items'].append(i)
        h=self.run_value(edit);self.assertTrue(h['source_complete']);self.assertEqual(len(h['financial_totals']),2);self.assertEqual({x['currency'] for x in h['financial_totals']},{'TST','OTH'})

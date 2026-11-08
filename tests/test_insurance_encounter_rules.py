"""Visit counting must preserve actual native identity across calendar periods."""
import copy
import unittest
from test_insurance_v2_rules import policy,service,charge,credit,facts,combination,money
from rehab.insurance_rules import normalize_policy,evaluate,period_window
from rehab.insurance_v2_rules import evaluate_v2


def context(name='visit-1',doctype='Patient Encounter',**changes):
    return dict(doctype=doctype,name=name,patient='TEST_PATIENT',company='TEST_COMPANY',**changes)


def scoped(row,name='visit-1',doctype='Patient Encounter'):
    row['encounter']=context(name,doctype);return row


def rule(p=None):
    p=copy.deepcopy(p or policy(stage='Execution'))
    p['rules'][0]['params'].update(period='Encounter',time_basis='Service')
    return p


class EncounterCounting(unittest.TestCase):
    def outcome(self,p,rows,history=None,stage='Execution'):
        return evaluate(p,facts(rows,history or [],stage=stage))
    def test_distinct_visits_of_one_patient_do_not_accumulate(self):
        p=rule();p['rules'][0]['params']['maximum']='1'
        result=self.outcome(p,[scoped(service())],[scoped(service('old'),'visit-2')])
        self.assertEqual(result['status'],'Pass');self.assertEqual(result['findings'][-1]['observed'],'1')
    def test_same_visit_accumulates_across_day_month_and_year(self):
        p=rule();p['rules'][0]['params']['maximum']='1'
        for start in ('2026-10-24 10:00:00','2026-09-25 10:00:00','2025-12-31 10:00:00'):
            result=self.outcome(p,[scoped(service())],[scoped(service('old',start=start))])
            self.assertEqual(result['status'],'Blocked');self.assertEqual(result['findings'][-1]['observed'],'2')
    def test_ward_and_bedside_share_original_admission(self):
        p=rule();p['catalog'][0]['care_settings']=['Inpatient','Bedside'];p['rules'][0]['params']['maximum']='1'
        result=self.outcome(p,[scoped(service(care_setting='Bedside'),doctype='Inpatient Record')],[scoped(service('old',care_setting='Inpatient'),doctype='Inpatient Record')])
        self.assertEqual(result['status'],'Blocked')
    def test_same_text_id_in_different_native_types_is_not_one_visit(self):
        p=rule();p['rules'][0]['params']['maximum']='1'
        self.assertEqual(self.outcome(p,[scoped(service())],[scoped(service('old'),doctype='Inpatient Record')])['status'],'Pass')
    def test_missing_current_or_history_identity_is_unknown(self):
        for current,history in (([service()],[]),([scoped(service())],[service('old')]),([scoped(service())],[dict(service('old'),encounter=None)])):
            result=self.outcome(rule(),current,history)
            self.assertEqual(result['status'],'Blocked');self.assertTrue(any(r['status']=='Unknown' for r in result['findings']))
    def test_foreign_company_is_never_skipped_as_another_visit(self):
        other=scoped(service('old'),'visit-2');other['encounter']['company']='FOREIGN'
        self.assertEqual(self.outcome(rule(),[scoped(service())],[other])['status'],'Blocked')
    def test_contradictory_patient_for_one_native_visit_is_unknown(self):
        other=scoped(service('old'));other['encounter']['patient']='OTHER_PATIENT'
        self.assertEqual(self.outcome(rule(),[scoped(service())],[other])['status'],'Blocked')
    def test_patient_and_course_ids_cannot_replace_encounter_types(self):
        for dt in ('Patient','Rehab Care Course','Patient Appointment'):
            self.assertEqual(self.outcome(rule(),[scoped(service(),doctype=dt)])['status'],'Blocked')
    def test_missing_mapping_in_other_known_visit_does_not_contaminate_this_visit(self):
        other=scoped(service('old',item_code='UNMAPPED'),'visit-2')
        self.assertEqual(self.outcome(rule(),[scoped(service())],[other])['status'],'Pass')
        other['encounter']=context()
        self.assertEqual(self.outcome(rule(),[scoped(service())],[other])['status'],'Blocked')
    def test_mutual_exclusion_is_within_one_visit_even_on_different_days(self):
        p=rule(combination());p['rules'][0]['stages']=['Execution']
        old=scoped(service('old','b',start='2026-10-24 10:00:00'))
        self.assertEqual(self.outcome(p,[scoped(service())],[old])['status'],'Blocked')
        old['encounter']=context('visit-2')
        self.assertEqual(self.outcome(p,[scoped(service())],[old])['status'],'Pass')
    def test_days_are_distinct_service_dates_within_original_visit(self):
        p=rule(policy('max_days',params=dict(period='CalendarDay',time_basis='Service',include_planned=False,maximum=1),stage='Execution'))
        self.assertEqual(self.outcome(p,[scoped(service())],[scoped(service('old',start='2026-10-24 10:00:00'))])['status'],'Blocked')
    def test_credit_stays_in_the_original_visit_and_does_not_undo_other_visit(self):
        p=rule(money('NetCharges'))
        current=scoped(charge());old=scoped(charge('old'));refund=scoped(credit())
        result=self.outcome(p,[current],[old,refund],stage='Billing')
        self.assertEqual(result['status'],'Pass');self.assertEqual(result['findings'][-1]['observed'],'1E+2')
        refund['encounter']=context('visit-2')
        self.assertEqual(self.outcome(p,[current],[old,refund],stage='Billing')['status'],'Blocked')
    def test_excluded_plans_do_not_require_an_identity_or_count_as_execution(self):
        self.assertEqual(self.outcome(rule(),[scoped(service())],[service('plan',planned=True)])['status'],'Pass')
        p=rule();p['rules'][0]['params'].update(include_planned=True,maximum='1')
        self.assertEqual(self.outcome(p,[scoped(service())],[service('plan',planned=True)])['status'],'Blocked')
    def test_planned_peers_are_counted_only_within_their_own_visit(self):
        p=rule(policy(stage='Schedule'));p['rules'][0]['params']['maximum']='1'
        f=facts([scoped(service('a',planned=True)),scoped(service('b',planned=True),'visit-2')],stage='Schedule')
        self.assertEqual(evaluate_v2(p,f)['status'],'Pass')
        f['current'][1]['encounter']=context()
        self.assertEqual(evaluate_v2(p,f)['status'],'Blocked')
    def test_posting_or_a_calendar_window_cannot_invent_visit_identity(self):
        p=rule();p['rules'][0]['params']['time_basis']='Posting'
        self.assertRaises(ValueError,normalize_policy,p)
        self.assertRaises(ValueError,period_window,dict(period='Encounter'),'2026-10-25 10:00:00')
    def test_calendar_policies_and_fact_payloads_stay_byte_compatible(self):
        p=policy(stage='Execution');f=facts(stage='Execution');before=copy.deepcopy((p,f))
        self.assertEqual(evaluate(p,f)['status'],'Pass');self.assertEqual((p,f),before)
    def test_ahead_warning_uses_only_the_current_visit(self):
        p=rule();p['rules'][0].update(ahead=dict(remaining='1'))
        result=self.outcome(p,[scoped(service())],[scoped(service('old'),'visit-2')])
        self.assertEqual(result['status'],'Risk');self.assertEqual(result['findings'][-1]['remaining'],'1')


if __name__=='__main__':unittest.main()

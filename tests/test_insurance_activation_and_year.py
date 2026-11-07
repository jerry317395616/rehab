"""Policy changes use explicit software samples, never assumed payer limits."""
import copy
from datetime import datetime
import unittest

from rehab.insurance_rules import evaluate, normalize_policy, period_window
from test_insurance_v2_rules import facts, policy, service, charge, money


class ActivationYearAndAhead(unittest.TestCase):
    def test_legacy_snapshot_stays_byte_equivalent(self):
        value=policy()
        self.assertEqual(normalize_policy(value),value)
        self.assertNotIn('enabled',normalize_policy(value)['rules'][0])

    def test_disabled_rule_has_no_findings_or_positive_compliance_claim(self):
        value=policy();value['rules'][0]['enabled']=False
        result=evaluate(value,facts())
        self.assertEqual(result['status'],'NotAssessed')
        self.assertFalse(result['can_declare_compliant'])
        self.assertEqual(result['applied_checks'],0)
        value['rules'][0]['enabled']=True
        self.assertEqual(evaluate(value,facts())['applied_checks'],1)

    def test_annual_window_uses_hospital_calendar_and_not_rolling_days(self):
        start,end,rolling=period_window({'period':'CalendarYear'},datetime(2024,2,29,12))
        self.assertEqual((str(start),str(end),rolling),('2024-01-01 00:00:00','2025-01-01 00:00:00',False))
        value=policy();value['rules'][0]['params'].update(period='CalendarYear',maximum='1')
        self.assertEqual(evaluate(value,facts(history=[service('previous_year',start='2025-12-31 23:00:00')]))['status'],'Pass')
        self.assertEqual(evaluate(value,facts(history=[service('this_year',start='2026-01-01 00:00:00')]))['status'],'Blocked')

    def test_advance_warning_does_not_turn_a_warning_into_a_block_or_relax_exceeded_limit(self):
        value=policy();value['rules'][0]['params']['maximum']='2';value['rules'][0]['ahead']={'remaining':'1'}
        result=evaluate(value,facts())
        self.assertEqual(result['status'],'Risk')
        finding=next(x for x in result['findings'] if x['rule']=='test_rule')
        self.assertEqual((finding['remaining'],finding['severity']),('1','Warn'))
        self.assertEqual(evaluate(value,facts(history=[service('second'),service('third')]))['status'],'Blocked')
        self.assertEqual(evaluate(value,facts(history_complete=False))['status'],'Blocked')

    def test_advance_warning_handles_net_credit_without_an_invalid_negative_quantity_error(self):
        value=money(maximum='100');value['rules'][0]['params']['financial_basis']='NetCharges';value['rules'][0]['ahead']={'remaining':'1'}
        history=[charge('credit',qty='-2',net='-200',insurance='-120',direction='Credit')]
        result=evaluate(value,facts(current=[charge(net='10',insurance='5')],history=history))
        self.assertEqual(result['status'],'Pass')
        finding=next(x for x in result['findings'] if x['rule']=='test_rule')
        self.assertEqual(finding['remaining'],'2.9E+2')

    def test_invalid_thresholds_flags_and_unknown_fields_are_rejected(self):
        for change in [{'enabled':1},{'ahead':{'remaining':'3'}},{'ahead':{'remaining':'NaN'}},{'ahead':{'remaining':'1','approval':True}},{'unexpected':True}]:
            value=policy();value['rules'][0].update(change)
            with self.subTest(change=change),self.assertRaises(ValueError):normalize_policy(value)
        value=policy('department',params={'departments':['TEST_DEPT']});value['rules'][0]['ahead']={'remaining':'1'}
        with self.assertRaises(ValueError):normalize_policy(value)


if __name__=='__main__':unittest.main()

import unittest
from datetime import datetime,timedelta,timezone
from rehab.alert_delivery_rules import channel,confirmed,external_id,identity_key,due,outcome,delivery_operation,operation

class AlertDeliveryRulesTests(unittest.TestCase):
    def test_recipient_never_allows_broadcast_or_multiple_accounts(self):
        self.assertEqual(external_id('alice_123'),'alice_123')
        for value in ('@all','Alice|Bob','a,b','a;b','a\nb','<script>','',None):
            with self.subTest(value=value),self.assertRaises(ValueError):external_id(value)

    def test_channel_is_explicit(self):
        self.assertEqual(channel('WeCom'),'WeCom')
        with self.assertRaises(ValueError):channel('arbitrary-webhook')
        self.assertEqual(identity_key('hospital','WeCom','ALICE'),identity_key('hospital','WeCom','alice'))
        self.assertNotEqual(identity_key('hospital','WeChat Service Account','ALICE'),identity_key('hospital','WeChat Service Account','alice'))

    def test_explicit_consent_handles_browser_form_encoding_only(self):
        self.assertTrue(confirmed(True));self.assertTrue(confirmed('true'))
        for value in (False,None,0,1,'false','1','True',''):
            with self.subTest(value=value),self.assertRaises(ValueError):confirmed(value)

    def test_only_current_unresolved_alerts_after_consent_are_eligible(self):
        now=datetime(2026,10,27,12);consent=now-timedelta(hours=2);alert=now-timedelta(hours=1)
        self.assertTrue(due('Open',alert,consent,now));self.assertTrue(due('Acknowledged',alert,consent,now))
        for args in [('Resolved',alert,consent,now),('Open',consent-timedelta(seconds=1),consent,now),('Open',now+timedelta(seconds=1),consent,now),('Open',now-timedelta(days=8),now-timedelta(days=9),now)]:
            self.assertFalse(due(*args))
        with self.assertRaises(ValueError):due('Open',alert.replace(tzinfo=timezone.utc),consent,now)

    def test_uncertain_transport_never_becomes_success_or_auto_retry(self):
        self.assertEqual(outcome('unknown'),'Unknown');self.assertEqual(outcome('accepted'),'Accepted')
        with self.assertRaises(ValueError):outcome('delivered')

    def test_operation_context_restores_even_on_exception(self):
        self.assertIsNone(operation())
        with self.assertRaises(RuntimeError):
            with delivery_operation('test'):
                self.assertEqual(operation(),'test');raise RuntimeError()
        self.assertIsNone(operation())

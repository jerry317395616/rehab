import unittest
from rehab.patient_episode_rules import active_key,compatibility,context,order_closeable,source_digest,source_identity
from rehab.state import content_digest


class PatientEpisodeRulesTests(unittest.TestCase):
    def test_close_reads_dates_from_native_order_document(self):
        # Frappe Document exposes get(field) but does not support subscripting.
        class NativeOrder:
            def get(self, field):
                return {'status': 'Authorized', 'end_date': '2026-11-30', 'sessions_planned': 2}.get(field)

        self.assertFalse(order_closeable(NativeOrder(), 1, '2026-11-30'))
        self.assertTrue(order_closeable(NativeOrder(), 2, '2026-11-30'))

    def episode(self,key='pe:visit'):
        return dict(patient='patient',company='hospital',encounter_key=key)

    def order(self,**changes):
        value=dict(name='order',patient='patient',company='hospital',care_setting='Outpatient',
                   patient_encounter='visit',inpatient_record=None,content_schema='rehab-order-v4',status='Draft')
        value.update(changes)
        return value

    def test_outpatient_and_bedside_are_bound_by_real_encounter_identity(self):
        outpatient=source_identity('orders',self.order())
        self.assertEqual(compatibility(self.episode(),outpatient),'Matched')
        bedside=source_identity('assessments',dict(name='assessment',patient='patient',company='hospital',
            care_setting='Bedside',inpatient_record='admission',context_schema='episode-time-v1'))
        self.assertEqual(compatibility(self.episode('ip:admission'),bedside),'Matched')
        with self.assertRaises(ValueError):compatibility(self.episode('pe:other'),outpatient)

    def test_cross_patient_company_and_cross_setting_are_rejected(self):
        for changes in ({'patient':'other'},{'company':'other'}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                compatibility(self.episode(),source_identity('orders',self.order(**changes)))
        for changes in ({'care_setting':'Bedside'},{'inpatient_record':'admission'}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):source_identity('orders',self.order(**changes))

    def test_unlinked_and_unverified_historical_sources_require_review(self):
        old=source_identity('orders',self.order(patient_encounter=None,content_schema='rehab-order-v3'))
        self.assertEqual(compatibility(self.episode(),old),'NeedsReview')
        old_assessment=source_identity('assessments',dict(name='old',patient='patient',company='hospital',
            care_setting='Outpatient',patient_encounter='visit',context_schema=None))
        self.assertEqual(compatibility(self.episode(),old_assessment),'NeedsReview')

    def test_unsigned_retroactive_context_on_old_order_is_never_accepted(self):
        for changes in ({'content_schema':'rehab-order-v3'}, {'content_schema':'rehab-order-v1','care_setting':'Inpatient','patient_encounter':None,'inpatient_record':'admission'}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):source_identity('orders',self.order(**changes))

    def test_signed_order_must_still_match_its_original_digest(self):
        value=self.order(status='Pending Review');value['order_digest']=content_digest(value)
        self.assertEqual(compatibility(self.episode(),source_identity('orders',value)),'Matched')
        value['clinical_notes']='tampered'
        with self.assertRaises(ValueError):source_identity('orders',value)

    def test_cancelled_unsigned_draft_retains_context_but_signed_evidence_cannot_lose_digest(self):
        order=self.order(status='Cancelled')
        self.assertEqual(compatibility(self.episode(),source_identity('orders',order)),'Matched')
        order['submitted_at']='2026-10-31 10:00:00'
        with self.assertRaises(ValueError):source_identity('orders',order)

    def test_case_and_followup_context_are_not_inferred(self):
        common=dict(name='note',patient='patient',company='hospital')
        self.assertEqual(compatibility(self.episode(),source_identity('cases',{**common,'encounter_key':'all'})),'NeedsReview')
        self.assertEqual(compatibility(self.episode(),source_identity('cases',{**common,'encounter_key':'pe:visit'})),'Matched')
        followup=source_identity('followups',{**common,'inpatient_record':'admission'})
        self.assertEqual(compatibility(self.episode('ip:admission'),followup),'Matched')

    def test_identity_digest_excludes_clinical_text_and_key_ignores_episode(self):
        first=source_identity('orders',self.order(clinical_notes='private-one'))
        second=source_identity('orders',self.order(clinical_notes='private-two'))
        self.assertEqual(first,second);self.assertEqual(source_digest(first),source_digest(second))
        self.assertEqual(active_key(first),active_key(second))
        self.assertNotIn('private',str(first))

    def test_invalid_context_and_unknown_source_rejected(self):
        for value in ('all','pe:','other:visit','pe: visit','pe:visit\n'):
            with self.subTest(value=value),self.assertRaises(ValueError):context(value)
        with self.assertRaises(ValueError):source_identity('unknown',self.order())

    def test_close_requires_orders_closed_expired_or_fully_executed(self):
        base=dict(status='Authorized',end_date='2026-11-05',sessions_planned=3)
        self.assertFalse(order_closeable(base,2,'2026-10-31'))
        self.assertTrue(order_closeable(base,3,'2026-10-31'))
        self.assertFalse(order_closeable(base,4,'2026-10-31'))
        self.assertTrue(order_closeable({**base,'end_date':'2026-10-30'},2,'2026-10-31'))
        self.assertFalse(order_closeable({**base,'end_date':'2026-10-31'},2,'2026-10-31'))
        self.assertTrue(order_closeable({**base,'status':'Cancelled'},0,'2026-10-31'))
        self.assertFalse(order_closeable({**base,'status':'Pending Review'},3,'2026-10-31'))


if __name__=='__main__':unittest.main()

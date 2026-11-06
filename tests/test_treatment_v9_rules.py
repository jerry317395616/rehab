"""Treatment facts must keep identity, time and actual quantity boundaries."""
import unittest
from datetime import datetime

from rehab.treatment_v9_rules import (
    actual_period, export_fields, independent_review, quantity,
)


class TreatmentTimeRules(unittest.TestCase):
    def test_cross_day_fact_retains_actual_dates(self):
        start, end = actual_period('2026-11-05 23:50:00', '2026-11-06 00:20:00', '2026-11-06 09:00:00')
        self.assertEqual(start.date().isoformat(), '2026-11-05')
        self.assertEqual(end.date().isoformat(), '2026-11-06')
        self.assertEqual((end-start).total_seconds(), 1800)

    def test_future_end_is_not_a_recorded_fact(self):
        with self.assertRaises(ValueError):
            actual_period('2026-11-06 09:00:00', '2026-11-06 10:00:00', '2026-11-06 09:01:00')

    def test_empty_or_reversed_period_is_rejected(self):
        for end in ('2026-11-06 09:00:00', '2026-11-06 08:59:00'):
            with self.subTest(end=end), self.assertRaises(ValueError):
                actual_period('2026-11-06 09:00:00', end, '2026-11-06 10:00:00')

    def test_client_timezone_does_not_silently_shift_hospital_time(self):
        for stamp in ('2026-11-06T09:00:00+04:00', '2026-11-06T09:00:00Z'):
            with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                actual_period(stamp, '2026-11-06 09:30:00', '2026-11-06 10:00:00')

    def test_datetime_inputs_preserve_precision(self):
        start=datetime(2026,11,6,9,0,1); end=datetime(2026,11,6,9,0,2)
        self.assertEqual(actual_period(start,end,end), (start,end))


class TreatmentQuantityRules(unittest.TestCase):
    def test_zero_is_distinct_from_missing_quantity(self):
        self.assertEqual(quantity(0,'分钟'), ('0','分钟'))
        for missing in (None, '', ' '):
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                quantity(missing,'分钟')

    def test_non_finite_negative_and_bool_quantities_are_rejected(self):
        for amount in ('NaN','Infinity','-Infinity',-1,True,False,100001):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                quantity(amount,'次')

    def test_fractional_actual_quantity_is_not_rounded_to_plan(self):
        self.assertEqual(quantity('12.50','分钟'), ('12.50','分钟'))

    def test_quantity_requires_explicit_unit(self):
        for unit in ('',None,'   '):
            with self.subTest(unit=unit), self.assertRaises(ValueError):
                quantity(1,unit)


class TreatmentReviewRules(unittest.TestCase):
    def test_designated_independent_reviewer_can_review(self):
        self.assertIsNone(independent_review('therapist','reviewer','reviewer','Pending Review'))

    def test_author_cannot_self_review(self):
        with self.assertRaises(ValueError):
            independent_review('therapist','therapist','therapist','Pending Review')

    def test_different_doctor_cannot_take_assigned_review(self):
        with self.assertRaises(ValueError):
            independent_review('therapist','reviewer','other_doctor','Pending Review')

    def test_closed_or_draft_version_cannot_be_approved(self):
        for state in ('Draft','Returned','Completed','Pending Signature'):
            with self.subTest(state=state), self.assertRaises(ValueError):
                independent_review('therapist','reviewer','reviewer',state)


class TreatmentExportRules(unittest.TestCase):
    def test_ledger_default_has_task_traceability(self):
        fields=['patient','task','therapy_type','actual_start','actual_end','amount','unit','status']
        self.assertEqual(export_fields(fields), fields)

    def test_incomplete_reason_can_be_exported_with_original_task(self):
        self.assertEqual(export_fields(['task','status','reason']), ['task','status','reason'])

    def test_sensitive_attachments_and_signature_body_are_not_ordinary_fields(self):
        for field in ('signature','signature_body','private_file','id_card','password','sql'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                export_fields(['patient',field])

    def test_missing_duplicate_or_non_list_field_selection_rejected(self):
        for fields in ([],['patient','patient'],None,'patient'):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                export_fields(fields)


if __name__ == '__main__':
    unittest.main()

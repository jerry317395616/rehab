import unittest
from rehab.state import authorization_error, content_digest, is_trusted_transition, trusted_transition, CONTENT_FIELDS_V1,CONTENT_FIELDS_V2, CURRENT_CONTENT_SCHEMA,PREVIOUS_CONTENT_SCHEMA


class AuthorizationPolicyTests(unittest.TestCase):
    def test_v1_digest_is_byte_compatible_with_original_payload(self):
        import hashlib,json
        value=self.evidence()
        original={key:str(value.get(key) or "") for key in CONTENT_FIELDS_V1}
        original.update(order_name=str(value.get("name") or ""),schema_version="rehab-order-v1")
        expected=hashlib.sha256(json.dumps(original,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        self.assertEqual(content_digest(value),expected)

    def test_v2_includes_duration_class_and_admission_in_signed_content(self):
        value=self.evidence();value.update(content_schema=PREVIOUS_CONTENT_SCHEMA,order_term="Long Term",inpatient_record="TEST-ADMISSION")
        value['order_digest']=content_digest(value)
        self.assertIsNone(authorization_error(value))
        for field in ('order_term','inpatient_record','content_schema'):
            changed=dict(value);changed[field]='tampered'
            self.assertIsNotNone(authorization_error(changed))

    def test_legacy_signature_cannot_gain_unsigned_classification_or_admission(self):
        for field in ('order_term','inpatient_record'):
            value=self.evidence();value[field]='forged'
            self.assertIsNotNone(authorization_error(value))

    def test_unknown_digest_schema_cannot_be_used(self):
        value=self.evidence();value['content_schema']='future-unknown'
        self.assertIsNotNone(authorization_error(value))
        with self.assertRaises(ValueError):content_digest(value)

    def test_v2_digest_remains_byte_compatible_without_structured_backfill(self):
        import hashlib,json
        value=self.evidence();value.update(content_schema=PREVIOUS_CONTENT_SCHEMA,order_term='Temporary')
        original={key:str(value.get(key) or '') for key in CONTENT_FIELDS_V2}
        original.update(order_name=str(value.get('name') or ''),schema_version=PREVIOUS_CONTENT_SCHEMA)
        expected=hashlib.sha256(json.dumps(original,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        self.assertEqual(content_digest(value),expected)
        value['order_digest']=expected;self.assertIsNone(authorization_error(value))
        value['prescription_json']='{}';self.assertIsNotNone(authorization_error(value))

    def evidence(self):
        # Synthetic inputs only: no such signing provider exists in production.
        value = dict(patient="test", company="test", therapy_type="test", status="Authorized",
                     clinical_reviewer="doctor", reviewed_by="doctor", signed_by="doctor",
                     reviewed_at="2026-10-22", submitted_at="2026-10-22", signed_at="2026-10-22",
                     signature_verified=1, signature_provider="unit-test", signature_reference="proof")
        value["order_digest"] = content_digest(value)
        return value

    def test_complete_matching_evidence(self):
        self.assertIsNone(authorization_error(self.evidence()))

    def test_every_unsigned_or_closed_state_blocks(self):
        for status in ("Draft", "Pending Review", "Awaiting Signature", "Rejected", "Cancelled"):
            with self.subTest(status=status):
                doc = self.evidence(); doc["status"] = status
                self.assertIsNotNone(authorization_error(doc))

    def test_missing_clinical_confirmation_blocks(self):
        for field in ("reviewed_by", "reviewed_at", "submitted_at", "order_digest"):
            with self.subTest(field=field):
                doc = self.evidence(); doc[field] = None
                self.assertIsNotNone(authorization_error(doc))

    def test_confirmed_order_does_not_require_external_signature_fields(self):
        value = self.evidence()
        for field in ("signature_verified", "signature_reference", "signature_provider", "signed_by", "signed_at"):
            value.pop(field)
        self.assertIsNone(authorization_error(value))
        self.assertIsNotNone(authorization_error(dict(value, reviewed_by="other-doctor")))

    def test_tampered_clinical_content_blocks(self):
        for field in ("patient", "company", "therapy_type", "sessions_planned", "clinical_notes", "clinical_reviewer"):
            with self.subTest(field=field):
                doc = self.evidence(); doc[field] = "tampered"
                self.assertIsNotNone(authorization_error(doc))

    def test_exception_cannot_leak_transition_capability(self):
        with self.assertRaises(RuntimeError):
            with trusted_transition():
                self.assertTrue(is_trusted_transition())
                raise RuntimeError()
        self.assertFalse(is_trusted_transition())


if __name__ == "__main__":
    unittest.main()

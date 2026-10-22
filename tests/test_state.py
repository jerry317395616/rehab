import unittest
from rehab.state import authorization_error, content_digest, is_trusted_transition, trusted_transition


class AuthorizationPolicyTests(unittest.TestCase):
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

    def test_missing_evidence_or_wrong_signer_blocks(self):
        for field in ("reviewed_by", "reviewed_at", "submitted_at", "signature_verified",
                      "signature_reference", "signature_provider", "signed_by", "signed_at"):
            with self.subTest(field=field):
                doc = self.evidence(); doc[field] = None
                self.assertIsNotNone(authorization_error(doc))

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

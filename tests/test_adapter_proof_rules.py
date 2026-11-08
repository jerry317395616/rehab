import copy
import unittest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from rehab import adapter_proof_rules as R
from rehab.patient_portal_rules import digest


def payload():
    return dict(schema=R.SCHEMA,scope='Demonstration',site='TEST_SITE',company='【演示】TEST',patient='DEMO_PATIENT',source_doctype='Rehab Order',source_name='DEMO_ORDER',source_digest=digest(['original native order']),actor='demo@example.invalid',party='Physician',signed_at='2026-11-08 10:00:00.123456')


class ScopedProofs(unittest.TestCase):
    def setUp(self):self.key=Ed25519PrivateKey.generate();self.v=payload();self.proof=R.sign(self.v,self.key.private_bytes_raw())
    def test_real_ed25519_signature_verifies_canonical_payload(self):
        before=copy.deepcopy((self.v,self.proof));result=R.verify(self.v,self.proof,self.key.public_key().public_bytes_raw())
        self.assertTrue(result['verified']);self.assertEqual(result['scope'],'Demonstration');self.assertEqual((self.v,self.proof),before)
    def test_every_identity_scope_and_source_field_is_bound(self):
        for field in ('site','company','patient','source_name','actor','party','signed_at'):
            value=dict(self.v);value[field]+='X'
            with self.subTest(field=field):self.assertRaises(ValueError,R.verify,value,self.proof,self.key.public_key().public_bytes_raw())
        value=dict(self.v,source_digest='0'*64);self.assertRaises(ValueError,R.verify,value,self.proof,self.key.public_key().public_bytes_raw())
    def test_a_different_actor_key_cannot_verify_the_same_receipt(self):
        other=Ed25519PrivateKey.generate();self.assertRaises(ValueError,R.verify,self.v,self.proof,other.public_key().public_bytes_raw())
    def test_signatures_and_hash_flags_are_not_interchangeable(self):
        for signature in ('',self.proof['payload_digest'],'not-a-signature','AAAA'):
            proof=dict(self.proof,signature=signature);self.assertRaises(ValueError,R.verify,self.v,proof,self.key.public_key().public_bytes_raw())
    def test_wrong_algorithm_or_untrusted_fields_cannot_pass(self):
        for proof in (dict(self.proof,algorithm='none'),dict(self.proof,verified=True),dict(self.proof,payload_digest='0'*64)):
            self.assertRaises(ValueError,R.verify,self.v,proof,self.key.public_key().public_bytes_raw())
    def test_demo_receipt_never_claims_clinical_ca_scope(self):
        for scope in ('Clinical','HospitalCA','',True):self.assertRaises(ValueError,R.sign,dict(self.v,scope=scope),self.key.private_bytes_raw())
    def test_unknown_source_cannot_turn_an_arbitrary_url_into_a_signing_request(self):
        self.assertRaises(ValueError,R.sign,dict(self.v,source_doctype='https://example.invalid/'),self.key.private_bytes_raw())
    def test_duplicate_payload_is_canonical_across_dictionary_key_order(self):
        value=dict(reversed(list(self.v.items())));self.assertTrue(R.verify(value,self.proof,self.key.public_key().public_bytes_raw())['verified'])


if __name__=='__main__':unittest.main()

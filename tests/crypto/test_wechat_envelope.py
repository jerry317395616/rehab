"""Run separately with site packages enabled; uses the official published vector."""
from pathlib import Path
import base64,hashlib,json,struct,unittest
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher,algorithms,modes
from rehab import wechat_receipt_rules as R

V=json.loads((Path(__file__).resolve().parents[1]/'fixtures/wechat_encryption_vector.json').read_text(encoding='utf-8'))
C=R.Profile('TEST',V['app_id'],V['original_id'],V['token'],V['aes_key'])


def encrypt(raw,appid=None,payload_length=None,invalid_padding=False):
    full=b'0123456789abcdef'+struct.pack('!I',len(raw) if payload_length is None else payload_length)+raw+(appid or C.app_id).encode()
    padder=padding.PKCS7(256).padder();full=padder.update(full)+padder.finalize()
    if invalid_padding:full=full[:-1]+b'\x00'
    key=base64.b64decode(C.aes_key+'=');e=Cipher(algorithms.AES(key),modes.CBC(key[:16])).encryptor()
    return base64.b64encode(e.update(full)+e.finalize()).decode()


def envelope(raw,outer_xml=False):
    encrypted=encrypt(raw)
    body=(f'<xml><ToUserName>{C.original_id}</ToUserName><Encrypt>{encrypted}</Encrypt></xml>'.encode() if outer_xml else json.dumps(dict(ToUserName=C.original_id,Encrypt=encrypted)).encode())
    sig=hashlib.sha1(''.join(sorted([C.token,V['timestamp'],V['nonce'],encrypted])).encode()).hexdigest()
    return body,dict(timestamp=V['timestamp'],nonce=V['nonce'],msg_signature=sig,encrypt_type='aes')


class WeChatEnvelopeTests(unittest.TestCase):
    def test_official_known_answer_vector_signature_and_decryption(self):
        R.check_signature(C.token,V['timestamp'],V['nonce'],V['signature'],int(V['timestamp']),V['encrypted'])
        self.assertEqual(json.loads(R.decrypt(V['encrypted'],C)),V['expected'])

    def test_official_vector_works_through_json_envelope(self):
        raw=json.dumps(dict(ToUserName=C.original_id,Encrypt=V['encrypted'])).encode()
        body,_=R.authenticated_payload(raw,C,dict(timestamp=V['timestamp'],nonce=V['nonce'],msg_signature=V['signature'],encrypt_type='aes'),int(V['timestamp']))
        self.assertEqual(body,V['expected'])

    def test_xml_and_json_are_both_verified_and_decrypted(self):
        content=json.dumps(dict(ToUserName=C.original_id,MsgType='event',Event='TEMPLATESENDJOBFINISH')).encode()
        for xml in (True,False):
            raw,params=envelope(content,xml);body,_=R.authenticated_payload(raw,C,params,int(V['timestamp']));self.assertEqual(body['Event'],'TEMPLATESENDJOBFINISH')

    def test_decrypted_xml_is_parsed_without_losing_cdata(self):
        raw,params=envelope(f'<xml><ToUserName>{C.original_id}</ToUserName><Status><![CDATA[success]]></Status></xml>'.encode())
        body,_=R.authenticated_payload(raw,C,params,int(V['timestamp']));self.assertEqual(body['Status'],'success')

    def test_wrong_app_id_cannot_authenticate(self):
        other=R.Profile(C.company,'wx0123456789abcdef',C.original_id,C.token,C.aes_key)
        with self.assertRaises(ValueError):R.decrypt(V['encrypted'],other)

    def test_malformed_padding_and_message_length_are_rejected(self):
        for encrypted in (encrypt(b'abc',invalid_padding=True),encrypt(b'abc',payload_length=4096)):
            with self.assertRaises(ValueError):R.decrypt(encrypted,C)

    def test_ciphertext_block_length_and_base64_are_rejected(self):
        for encrypted in ('AAAA','<script>','A'*100,''):
            with self.assertRaises(ValueError):R.decrypt(encrypted,C)

    def test_signed_payload_with_wrong_inner_account_is_rejected(self):
        raw,params=envelope(b'{"ToUserName":"gh_wrong_account"}')
        with self.assertRaises(ValueError):R.authenticated_payload(raw,C,params,int(V['timestamp']))

    def test_signed_dtd_is_rejected_after_authenticated_decryption(self):
        raw,params=envelope(b'<!DOCTYPE xml [<!ENTITY x "a">]><xml/>')
        with self.assertRaises(ValueError):R.authenticated_payload(raw,C,params,int(V['timestamp']))

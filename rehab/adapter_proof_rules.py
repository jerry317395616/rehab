"""Canonical, scoped software signatures; no image or database flag is proof."""
import base64
import hashlib
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey,Ed25519PublicKey
from rehab.patient_portal_rules import canonical,digest,text

SCHEMA='rehab-adapter-proof-v1'
DEMO_SCOPE='Demonstration'
SOURCES=('Rehab Order','Rehab Consent Signature','Rehab Demo HIS Entry')


def payload(value):
    fields={'schema','scope','site','company','patient','source_doctype','source_name','source_digest','actor','party','signed_at'}
    if not isinstance(value,dict) or set(value)!=fields or value['schema']!=SCHEMA or value['scope']!=DEMO_SCOPE:raise ValueError('本地软件证明的版本或演示范围无效。')
    result={k:text(value[k],k,140) for k in fields}
    if result['source_doctype'] not in SOURCES:raise ValueError('本地软件证明来源不受支持。')
    if len(result['source_digest'])!=64 or any(c not in '0123456789abcdef' for c in result['source_digest']):raise ValueError('证明须绑定完整原文摘要。')
    from datetime import datetime
    moment=datetime.fromisoformat(result['signed_at'])
    if moment.tzinfo is not None:raise ValueError('软件证明使用明确的站点本地时间，不接受混合时区。')
    return result


def sign(value,private_key):
    value=payload(value);key=Ed25519PrivateKey.from_private_bytes(private_key)
    public=key.public_key().public_bytes_raw()
    return dict(algorithm='Ed25519',key_id=hashlib.sha256(public).hexdigest(),signature=base64.b64encode(key.sign(canonical(value).encode())).decode(),payload_digest=digest(value))


def verify(value,proof,public_key):
    value=payload(value)
    if not isinstance(proof,dict) or set(proof)!={'algorithm','key_id','signature','payload_digest'} or proof['algorithm']!='Ed25519':raise ValueError('软件证明算法或字段无效。')
    if proof['key_id']!=hashlib.sha256(public_key).hexdigest() or proof['payload_digest']!=digest(value):raise ValueError('软件证明密钥或原文摘要不一致。')
    try:
        signature=base64.b64decode(proof['signature'],validate=True)
        if len(signature)!=64:raise ValueError('软件签名长度无效。')
        Ed25519PublicKey.from_public_bytes(public_key).verify(signature,canonical(value).encode())
    except (InvalidSignature,TypeError,ValueError):raise ValueError('本地软件证明验签失败。') from None
    return dict(verified=True,scope=DEMO_SCOPE,source_digest=value['source_digest'],actor=value['actor'])

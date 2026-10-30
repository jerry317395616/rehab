"""Bounded user-supplied PDF copies; no authenticity claim or network access."""
import base64,binascii
from rehab.quality_discovery_rules import MAX_BYTES
from rehab.screening_rules import text

METHODS=('Fetched','Provided Copy')

def method(value):
    value=value or 'Fetched'
    if value not in METHODS:raise ValueError('来源获取方式无效。')
    return value

def source_note(value):
    value=text(value,'副本来源说明',1000)
    if any((ord(c)<32 and c not in '\n\t') or ord(c)==127 for c in value):raise ValueError('副本来源说明包含无效字符。')
    return value

def pdf_bytes(value):
    if not isinstance(value,str) or not value or len(value)>4*((MAX_BYTES+2)//3):raise ValueError('PDF 内容无效或超过 8 MiB。')
    try:data=base64.b64decode(value,validate=True)
    except (binascii.Error,ValueError,UnicodeError) as exc:raise ValueError('PDF 编码无效。') from exc
    if not 0<len(data)<=MAX_BYTES or not data.startswith(b'%PDF-'):raise ValueError('文件不是有效 PDF 或超过 8 MiB。')
    return data

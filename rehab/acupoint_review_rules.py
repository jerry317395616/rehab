"""Bounded explicit selection and stable previews for dictionary review."""
import json
from rehab.assessment_rules import digest

MAX_REVIEW=100
FIELDS=('name','company','entry_kind','standard_code','entry_name','meridian','aliases','pinyin','source_reference','source_version','modified')

def selection(value):
    if isinstance(value,str):
        try:value=json.loads(value)
        except ValueError:raise ValueError('请选择有效的待核验词条。') from None
    if not isinstance(value,list) or not 1<=len(value)<=MAX_REVIEW:
        raise ValueError('每批须选择1至100个待核验词条。')
    if any(not isinstance(x,str) or not x or len(x)>140 or x!=x.strip() or any(ord(c)<32 for c in x) for x in value):
        raise ValueError('词条编号无效。')
    if len(set(value))!=len(value):raise ValueError('词条不能重复选择。')
    return sorted(value)

def batch_digest(rows):
    return digest({'schema':'rehab-acupoint-review-v1','rows':rows})

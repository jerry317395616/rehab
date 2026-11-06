"""Bounded explicit selection and stable previews for dictionary review."""
import json
from rehab.assessment_rules import digest

MAX_REVIEW=100
DETAIL_FIELDS=('meridian_course','related_zangfu','clinical_effects')
FIELDS=('name','company','entry_kind','standard_code','entry_name','meridian','location','aliases','pinyin','source_reference','source_version','modified',*DETAIL_FIELDS)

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
    # Existing reviewed entries and old empty-location previews retain their
    # original representation. New professional location text is part of review.
    normalized=[{k:v for k,v in row.items() if k not in ('location', *DETAIL_FIELDS) or v} for row in rows]
    if any(row.get(key) for row in rows for key in DETAIL_FIELDS):
        schema='rehab-acupoint-review-v3'
    else:
        schema='rehab-acupoint-review-v2' if any(row.get('location') for row in rows) else 'rehab-acupoint-review-v1'
    return digest({'schema':schema,'rows':normalized})

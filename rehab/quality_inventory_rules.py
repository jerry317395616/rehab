"""Canonical inventory of hospital-authored criteria and frozen report identities.

The inventory is a review work product, never a grade or a claim of compliance.
The caller is responsible for current native source permissions and freshness.
"""
import json
import re
from rehab.quality_review_pack import normalize_criteria,selected_names
from rehab.screening_rules import text

INVENTORY='Rehab Quality Review Inventory'
EVENT='Rehab Quality Review Inventory Event'
CHILD='Rehab Quality Review Inventory Report'
SCHEMA='rehab-quality-review-inventory-v1'

def normalize(company, reports, criteria):
    company=text(company,'机构',140)
    if isinstance(reports,str):reports=json.loads(reports)
    if not isinstance(reports,list):raise ValueError('报表来源无效。')
    names=selected_names([r.get('name') if isinstance(r,dict) else None for r in reports])
    by_name={r['name']:r for r in reports}
    result=[]
    for name in names:
        row=by_name[name]
        if set(row)!={'name','content_digest','definition_digest'}:raise ValueError('报表摘要字段无效。')
        if any(not isinstance(row[k],str) or not re.fullmatch('[0-9a-f]{64}',row[k]) for k in ('content_digest','definition_digest')):raise ValueError('报表摘要无效。')
        result.append(dict(name=name,content_digest=row['content_digest'],definition_digest=row['definition_digest']))
    clean=normalize_criteria(criteria,names)
    if clean is None:raise ValueError('请填写评审条款清单。')
    return dict(schema=SCHEMA,company=company,reports=result,criteria=clean)

def validate(value,company):
    if not isinstance(value,dict) or set(value)!={'schema','company','reports','criteria'} or value.get('schema')!=SCHEMA or value.get('company')!=company:raise ValueError('评审清单快照无效。')
    expected=normalize(company,value['reports'],value['criteria'])
    if expected!=value:raise ValueError('评审清单快照不一致。')
    return expected

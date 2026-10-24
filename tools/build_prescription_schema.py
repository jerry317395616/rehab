"""Add Rehab-owned structured content without filling existing patient rows."""
from pathlib import Path
import json
root=Path(__file__).resolve().parents[1]
path=root/'rehab/rehab/doctype/rehab_order/rehab_order.json'
value=json.loads(path.read_text(encoding='utf-8'))
extra=[{'fieldname':'prescription_section','fieldtype':'Section Break','label':'结构化治疗规则与临床风险'},
    {'fieldname':'prescription_summary','fieldtype':'HTML','label':'结构化医嘱摘要'},
    {'fieldname':'prescription_json','fieldtype':'Code','options':'JSON','label':'签署的结构化治疗规则','hidden':1,'read_only':1,'no_copy':1}]
names={r['fieldname'] for r in extra};value['fields']=[r for r in value['fields'] if r['fieldname'] not in names]
index=next(i for i,r in enumerate(value['fields']) if r['fieldname']=='workflow_section');value['fields'][index:index]=extra
value['field_order']=[r['fieldname'] for r in value['fields']]
path.write_text(json.dumps(value,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')

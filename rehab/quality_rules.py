from datetime import date
from decimal import Decimal,ROUND_HALF_UP
import json
from rehab.quality_catalog import VERSION,VARIABLES,METRICS,SUBSETS,PDF_SHA,SOURCE_PAGE,PDF_URL

REPORT='Rehab Quality Report'
EVENT='Rehab Quality Event'
CHECK='Rehab Quality Source Check'

# Closed, explicit units: averages divide two nonnegative integer totals.
# A percent alone denotes a subset; averages may exceed one.
UNIT_MULTIPLIERS={'%':Decimal(100),'X:1':Decimal(1),'次/人':Decimal(1),'天/人':Decimal(1)}


def normalize(value,definition=None):
    definition=definition or frozen_definition();variables=definition['variables']
    if isinstance(value,str):value=json.loads(value)
    if not isinstance(value,dict) or set(value)!={'schema','title','start','end','scope','basis','catalog_version','variables','source_note'}:raise ValueError('质控内容字段无效。')
    out=dict(value)
    if value['schema']!='rehab-quality-v1' or value['catalog_version']!=definition['version']:raise ValueError('质控定义版本无效。')
    for k,maximum in (('title',200),('scope',2000),('basis',2000),('source_note',2000)):
        if not isinstance(value[k],str) or not value[k].strip() or len(value[k])>maximum or '\x00' in value[k]:raise ValueError('须明确填写标题、范围、统计口径与来源说明。')
        out[k]=value[k].strip()
    start=date.fromisoformat(value['start']);end=date.fromisoformat(value['end'])
    if start>end or (end-start).days>366 or str(start)!=value['start'] or str(end)!=value['end']:raise ValueError('统计期间须为有效且不超过366天的日期范围。')
    if not isinstance(value['variables'],dict) or set(value['variables'])!=set(variables):raise ValueError('质控原始量缺失或包含额外字段。')
    out['variables']={}
    for key,row in value['variables'].items():
        if not isinstance(row,dict) or set(row)!={'value','reference'}:raise ValueError('原始量格式无效。')
        v=row['value'];ref=row['reference']
        if v is not None and (type(v) is not int or not 0<=v<=100000000):raise ValueError('原始量须为非负整数，未提供须留空。')
        if not isinstance(ref,str) or len(ref)>2000 or '\x00' in ref or (v is not None and not ref.strip()):raise ValueError('已填原始量必须登记可核对的来源。')
        out['variables'][key]=dict(value=v,reference=ref.strip())
    for child,parent in definition['subsets']:
        a=out['variables'][child]['value'];b=out['variables'][parent]['value']
        if a is not None and b is not None and a>b:raise ValueError(variables[child]+'不能超过'+variables[parent]+'。')
    return out


def calculate(value,definition=None):
    rows=[]
    for m in (definition or frozen_definition())['metrics']:
        unit=m.get('unit')
        if not isinstance(unit,str) or unit not in UNIT_MULTIPLIERS:raise ValueError('质控指标单位或计算类型无效。')
        n=value['variables'][m['numerator']]['value'];d=value['variables'][m['denominator']]['value'];result=None
        state='Missing' if n is None or d is None else 'NoBase' if d==0 else 'Calculated'
        if state=='Calculated':result=str((Decimal(n)/Decimal(d)*UNIT_MULTIPLIERS[unit]).quantize(Decimal('.0001'),rounding=ROUND_HALF_UP))
        rows.append(dict(**m,n=n,d=d,result=result,state=state))
    return rows


def frozen_definition():
    return dict(version=VERSION,source_sha256=PDF_SHA,source_page=SOURCE_PAGE,source_pdf=PDF_URL,variables=VARIABLES,metrics=METRICS,subsets=SUBSETS)

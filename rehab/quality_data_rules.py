"""Frozen native cohorts, explicit period resources, and reproducible report operands."""
from datetime import date,timedelta
import json
from rehab.assessment_rules import digest
from rehab.knowledge_rules import text
from rehab.quality_catalog import VARIABLES
from rehab.quality_case_rules import population_summary
from rehab.quality_rules import frozen_definition

LEDGER='Rehab Quality Resource Ledger'
DATASET='Rehab Quality Dataset'
EVENT='Rehab Quality Data Event'
RESOURCES={k:VARIABLES[k] for k in ('beds_rehab','beds_hospital','physicians','nurses','therapists')}

def period(start,end):
    a=date.fromisoformat(start);b=date.fromisoformat(end)
    if str(a)!=start or str(b)!=end or a>b or (b-a).days>=366 or b==date.max:raise ValueError('期间须为有效、包含首末日且不超过366天的日期范围。')
    return str(a),str(b),str(b+timedelta(days=1))

def resource_content(value):
    if isinstance(value,str):value=json.loads(value)
    if not isinstance(value,dict) or set(value)!={'schema','start','end','basis','source_note','variables'} or value['schema']!='rehab-quality-resources-v1':raise ValueError('资源台账字段或版本无效。')
    a,b,_=period(value['start'],value['end']);out=dict(schema=value['schema'],start=a,end=b,basis=text(value['basis'],'同期床位及人员统计口径',2000),source_note=text(value['source_note'],'期间资源核验来源',2000),variables={})
    if not isinstance(value['variables'],dict) or set(value['variables'])!=set(RESOURCES):raise ValueError('须明确提供五类资源原始量，未知留空。')
    for key,row in value['variables'].items():
        if not isinstance(row,dict) or set(row)!={'value','reference'}:raise ValueError('资源原始量格式无效。')
        n=row['value']
        if n is not None and (type(n) is not int or not 0<=n<=100000000):raise ValueError('资源量须为非负整数，不能用默认零替代未知。')
        out['variables'][key]=dict(value=n,reference=text(row['reference'],'资源逐项来源',2000,required=n is not None))
    a=out['variables']['beds_rehab']['value'];b=out['variables']['beds_hospital']['value']
    if a is not None and b is not None and a>b:raise ValueError('康复开放床位不能超过医院开放床位。')
    return out

def summarize(rows,resource=None):
    result=population_summary(rows)
    for key in RESOURCES:
        row=(resource or {}).get('variables',{}).get(key,{})
        result['variables'][key]=dict(value=row.get('value'),confirmed=None,unknown=None,reference=row.get('reference',''))
    result['missing']=[k for k,v in result['variables'].items() if v['value'] is None]
    return result

def snapshot_digest(data,refs):return digest([data,refs])

def report_content(data,name,data_digest):
    variables={}
    for key,row in data['summary']['variables'].items():variables[key]=dict(value=row['value'],reference='冻结数据集 '+name+' / '+key+' / '+data_digest)
    mode='实际入院日期' if data['mode']=='Admissions' else '实际出院日期'
    return dict(schema='rehab-quality-v1',title='康复质控 '+data['start']+' 至 '+data['end'],start=data['start'],end=data['end'],
        scope='机构全院住院队列 / '+data['company'],basis='quality-native-patient-or-v1 / 按'+mode+' / 各指标逐患者去重；多次住院任一次确证阳性计一人，否则保留未知',
        catalog_version=data['definition']['version'],variables=variables,
        source_note='病例来源及资源按冻结快照计算。采集截至 '+data['as_of']+'；全院范围核对依据：'+data['coverage_reference'])

def new_data(company,start,end,mode,department,as_of,rows,resource,coverage_reference,complete_scope):
    return dict(schema='rehab-quality-dataset-v1',company=company,start=start,end=end,mode=mode,department=department or '',as_of=str(as_of),
        rows=rows,resources=resource,coverage_reference=coverage_reference,complete_scope=bool(complete_scope),summary=summarize(rows,resource),definition=frozen_definition())

def ready(data):
    return bool(not data['department'] and data['complete_scope'] and data['coverage_reference'] and not data['summary']['missing'])

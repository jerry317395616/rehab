"""Explicit reviewed-version mappings onto known frozen dataset operands.

These pure rules do not establish approval, authority or data freshness. The
server workflow must check those independently before a mapping is used.
"""
import re
import json
from datetime import date
from rehab.assessment_rules import digest
from rehab.knowledge_rules import text
from rehab.quality_data_rules import report_content
from rehab.quality_rules import normalize
from rehab.quality_version_rules import period_allowed

SCHEMA='rehab-quality-operand-map-v1'
DATASET_SCHEMA='rehab-quality-dataset-v1'
MAPPING='Rehab Quality Operand Mapping'
EVENT='Rehab Quality Operand Mapping Event'

def _definition(value,label):
    if not isinstance(value,dict) or not isinstance(value.get('variables'),dict) or not value['variables']:
        raise ValueError(label+'定义不完整。')
    if any(not isinstance(k,str) or not isinstance(v,str) or not v.strip() for k,v in value['variables'].items()):
        raise ValueError(label+'原始量定义无效。')
    return value

def normalize_mapping(value,company,catalog_name,catalog,source_definition):
    """Bind a complete, manually explained mapping to exact definition bytes."""
    company=text(company,'机构',140);catalog_name=text(catalog_name,'指标版本',140)
    catalog=_definition(catalog,'指标版本');source_definition=_definition(source_definition,'冻结数据集')
    if catalog.get('decimal_variables'):raise ValueError('当前冻结数据集仅提供整数病例计数，不能映射为小数总天数；请使用人工核验汇总。')
    if not isinstance(catalog.get('version'),str) or not catalog['version']:
        raise ValueError('指标版本编号无效。')
    if isinstance(value,str):value=json.loads(value)
    if not isinstance(value,dict) or set(value)!={'schema','purpose','bindings'} or value['schema']!=SCHEMA:
        raise ValueError('映射字段或版本无效。')
    bindings=value['bindings']
    if not isinstance(bindings,dict) or set(bindings)!=set(catalog['variables']):
        raise ValueError('须逐项映射指标版本的全部原始量，不能遗漏或增加。')
    output={}
    for target in sorted(bindings):
        row=bindings[target]
        if not isinstance(row,dict) or set(row)!={'source','rationale'}:
            raise ValueError('每项映射须明确来源原始量和适用依据。')
        source=row['source']
        if not isinstance(source,str) or source not in source_definition['variables']:
            raise ValueError('只能选择该冻结数据集定义中已有的原始量。')
        output[target]=dict(source=source,rationale=text(row['rationale'],'该项映射的口径核对依据',2000),
                            target_label=catalog['variables'][target],source_label=source_definition['variables'][source])
    return dict(schema=SCHEMA,company=company,catalog=catalog_name,catalog_version=catalog['version'],
                catalog_digest=digest(catalog),dataset_schema=DATASET_SCHEMA,
                source_definition_digest=digest(source_definition),purpose=text(value['purpose'],'映射适用范围和口径',2000),bindings=output)

def validate_mapping(mapping,company,catalog_name,catalog,source_definition):
    """Reconstruct the canonical mapping so labels and fingerprints cannot drift."""
    if not isinstance(mapping,dict) or not isinstance(mapping.get('bindings'),dict):raise ValueError('映射快照无效。')
    try:
        draft=dict(schema=mapping['schema'],purpose=mapping['purpose'],bindings={k:dict(source=v['source'],rationale=v['rationale']) for k,v in mapping['bindings'].items()})
    except (KeyError,TypeError) as exc:raise ValueError('映射快照字段不完整。') from exc
    expected=normalize_mapping(draft,company,catalog_name,catalog,source_definition)
    if mapping!=expected:raise ValueError('映射机构、定义摘要、来源或逐项口径已变化。')
    return expected

def mapped_report_content(data,dataset_name,dataset_digest,mapping_name,mapping,catalog_name,catalog):
    """Preserve frozen values, including None; never create or approve a report."""
    dataset_name=text(dataset_name,'冻结数据集编号',140);mapping_name=text(mapping_name,'映射编号',140)
    if not isinstance(dataset_digest,str) or not re.fullmatch(r'[a-f0-9]{64}',dataset_digest):raise ValueError('冻结数据集摘要无效。')
    if not isinstance(data,dict) or data.get('schema')!=DATASET_SCHEMA or not isinstance(data.get('definition'),dict):
        raise ValueError('冻结数据集版本或定义无效。')
    if data.get('mode') not in ('Admissions','Discharges') or not all(isinstance(data.get(k),str) and data[k] for k in ('start','end','as_of','coverage_reference')):
        raise ValueError('冻结数据集期间、队列口径或覆盖依据无效。')
    try:
        start=date.fromisoformat(data['start']);end=date.fromisoformat(data['end'])
        if str(start)!=data['start'] or str(end)!=data['end'] or start>end:raise ValueError()
    except ValueError as exc:raise ValueError('冻结数据集日期无效。') from exc
    company=text(data.get('company'),'机构',140)
    value=validate_mapping(mapping,company,catalog_name,catalog,data['definition'])
    if not period_allowed(catalog,data.get('start'),data.get('end')):raise ValueError('指标版本不适用于数据集期间。')
    summary=data.get('summary')
    if not isinstance(summary,dict) or not isinstance(summary.get('variables'),dict) or set(summary['variables'])!=set(data['definition']['variables']):
        raise ValueError('冻结数据集原始量与来源定义不一致。')
    result=report_content(data,dataset_name,dataset_digest);result['catalog_version']=catalog['version'];result['variables']={}
    for target,binding in value['bindings'].items():
        source=binding['source'];row=summary['variables'][source]
        if not isinstance(row,dict) or 'value' not in row:raise ValueError('冻结来源原始量无效。')
        v=row['value']
        if v is not None and (type(v) is not int or not 0<=v<=100000000):raise ValueError('冻结来源原始量无效。')
        result['variables'][target]=dict(value=v,reference='冻结数据集 '+dataset_name+' / '+source+' / '+dataset_digest+'；审核映射 '+mapping_name+' / '+digest(value))
    return normalize(result,catalog)

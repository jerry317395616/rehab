"""Explicit hospital-reviewed diagnosis groups; absence never means a negative finding."""
from datetime import date
import json
from rehab.knowledge_rules import text
from rehab.quality_case_rules import CLASSIFICATIONS

MAP='Rehab Quality Diagnosis Map'
EVENT='Rehab Quality Diagnosis Event'
GROUPS={k:v for k,v in CLASSIFICATIONS.items() if k!='rehab'}

def normalize(value):
    if isinstance(value,str):value=json.loads(value)
    if not isinstance(value,dict) or set(value)!={'schema','version','valid_from','valid_to','basis','rows'} or value['schema']!='rehab-quality-diagnosis-v1':raise ValueError('病种映射字段或版本无效。')
    dates={}
    for key in ('valid_from','valid_to'):
        at=date.fromisoformat(value[key])
        if str(at)!=value[key]:raise ValueError('适用日期无效。')
        dates[key]=str(at)
    if dates['valid_from']>dates['valid_to']:raise ValueError('适用入院日期起止无效。')
    rows=value['rows']
    if not isinstance(rows,list) or not 1<=len(rows)<=500:raise ValueError('每版须有1至500条明确诊断映射。')
    result=[];seen=set()
    for row in rows:
        if not isinstance(row,dict) or set(row) not in ({'diagnosis','group','reference'},{'diagnosis','group','reference','diagnosis_text'}) or row['group'] not in GROUPS:raise ValueError('诊断映射行无效。')
        diagnosis=text(row['diagnosis'],'原生诊断编号',140);key=(diagnosis,row['group'])
        if key in seen:raise ValueError('同一诊断和病种不能重复。')
        seen.add(key);result.append(dict(diagnosis=diagnosis,diagnosis_text=text(row.get('diagnosis_text',''),'诊断名称快照',140,required=False),group=row['group'],reference=text(row['reference'],'逐项临床映射依据',2000)))
    for diagnosis,group in seen:
        if group=='spinal_bladder' and (diagnosis,'spinal') not in seen:raise ValueError('神经源性膀胱亚组须同时明确同诊断的脊髓损伤映射。')
    return dict(schema=value['schema'],version=text(value['version'],'院内映射版本',80),**dates,basis=text(value['basis'],'适用范围和临床依据',4000),rows=sorted(result,key=lambda r:(r['diagnosis'],r['group'])))


def matches(definition,diagnoses):
    names=set(diagnoses)
    return [row for row in definition['rows'] if row['diagnosis'] in names]


def snapshot(doc,admission):
    from rehab.assessment_rules import digest
    definition=normalize(doc.get('definition_json'));day=str(admission['admitted_at'])[:10]
    if (doc.get('status')!='Approved' or doc.get('company')!=admission['company'] or
        not definition['valid_from']<=day<=definition['valid_to'] or digest(definition)!=doc.get('definition_digest')):
        raise ValueError('映射须已独立审核、属于本机构且适用于实际入院日期。')
    found=matches(definition,admission['diagnoses'])
    if not found:raise ValueError('所选映射未匹配本次住院明确登记的诊断。')
    return dict(name=doc.get('name'),company=doc.get('company'),version=definition['version'],definition_digest=doc.get('definition_digest'),
        reviewed_by=doc.get('reviewed_by'),reviewed_at=str(doc.get('reviewed_at')),definition=definition,matches=found)

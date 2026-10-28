"""Deterministic draft extraction: ambiguous sources remain unresolved."""
import json
from rehab.knowledge_rules import text
from rehab.quality_case_rules import CLASSIFICATIONS,FACTS,TIMES,ASSESSMENTS

BATCH='Rehab Quality Case Batch'

def parameters(value):
    if isinstance(value,str):value=json.loads(value)
    if not isinstance(value,dict) or set(value)!={'schema','admissions','diagnosis_map','scale_maps','note'} or value['schema']!='rehab-quality-case-batch-v1':raise ValueError('批量采集参数无效。')
    admissions=value['admissions'];maps=value['scale_maps']
    if not isinstance(admissions,list) or not 1<=len(admissions)<=20:raise ValueError('每批须明确选择1至20次实际住院。')
    if not isinstance(maps,list) or len(maps)>8:raise ValueError('每批最多选择8份量表映射。')
    def names(rows,label):
        result=[text(n,label,140) for n in rows]
        if len(result)!=len(set(result)):raise ValueError(label+'不能重复。')
        return sorted(result)
    out=dict(schema=value['schema'],admissions=names(admissions,'实际住院编号'),diagnosis_map=text(value['diagnosis_map'],'病种映射版本',140,required=False),scale_maps=names(maps,'量表映射版本'),note=text(value['note'],'采集范围及临床核对说明',2000))
    if not out['diagnosis_map'] and not out['scale_maps']:raise ValueError('须选择至少一份已审核病种或量表映射。')
    return out


def blank(note):
    return dict(schema='rehab-quality-case-v5',diagnosis_map='',classification={k:dict(state='Unknown',reference='') for k in CLASSIFICATIONS},facts={k:dict(state='Unknown',reference='') for k in FACTS},
        times={k:dict(at=None,reference='') for k in TIMES},assessments={k:dict(state='Unknown',reference='') for k in ASSESSMENTS},bindings=[],
        adl=dict(direction='Unknown',minimum_change=None,reference=''),first_intervention=dict(state='Unknown',at=None,reference='',therapy_session='',assessment_task=''),
        note='按审核映射采集草稿；缺失和歧义保留未知，首次诊疗及全院范围须临床核对。\n'+note)


def extract_scales(content,collections):
    purposes={};warnings=[]
    for collection in collections:
        source=collection['source'];rows=collection['rows']
        for row in source['definition']['purposes']:
            if row['purpose'] in purposes:raise ValueError('同一质控用途不能同时选用多个映射版本，请先明确口径。')
            purposes[row['purpose']]=(source,rows)
        if collection.get('issues'):warnings.append(source['version']+'：存在需核对的归档来源。')
    for purpose,(source,rows) in sorted(purposes.items()):
        selected=[]
        if purpose=='ADL':
            initial=[r for r in rows if r['stage']=='Initial'];final=[r for r in rows if r['stage']=='Final']
            if len(initial)==len(final)==1 and initial[0]['observed_at']<final[0]['observed_at']:selected=[initial[0],final[0]]
            else:warnings.append('ADL：初末期缺失、多份或实际时间顺序需人工核对。')
        elif len(rows)==1:selected=rows
        else:warnings.append(({'Motor':'运动功能','Speech':'言语功能','Swallow':'吞咽功能','Joint':'关节功能','SpinalLevel':'神经损伤平面','ASIA':'ASIA分级','SpinalCombined':'神经平面及ASIA综合评定'}.get(purpose,purpose))+'：没有唯一归档来源，须人工核对。')
        for row in selected:
            content['bindings'].append(dict(purpose=purpose,task=row['name'],observed_at=row['observed_at'],reference='审核量表映射 '+source['version']+' / '+source['name']+' / '+source['definition_digest'],scale_map=source['name']))
        if purpose=='ADL' and selected:content['adl']=dict(source['definition']['adl'])
    used={row['purpose'] for row in content['bindings']}
    keys={'Motor':'motor','Speech':'speech','Swallow':'swallow','Joint':'joint','ADL':'adl'}
    for purpose,key in keys.items():
        if purpose in used:content['assessments'][key]=dict(state='Done',reference='按审核用途绑定当前住院的唯一归档来源；仍须独立临床核验。')
    if 'SpinalCombined' in used or {'SpinalLevel','ASIA'}<=used:content['assessments']['spinal']=dict(state='Done',reference='已绑定神经平面与ASIA完整用途来源，仍须独立临床核验。')
    return warnings


def references(rows):
    assessments={}
    for row in rows:
        for collection in row.get('analysis',[]):
            for source in collection['sources']:
                item={k:source[k] for k in ('name','patient','company','department','admission')}
                if item['name'] in assessments and assessments[item['name']]!=item:raise ValueError('采集期间评估来源身份发生变化。')
                assessments[item['name']]=item
    return dict(admissions=[{k:r[k] for k in ('admission','patient','company','department')} for r in rows],cases=[dict(name=r['case'],admission=r['admission'],patient=r['patient'],company=r['company']) for r in rows],assessments=[assessments[k] for k in sorted(assessments)])

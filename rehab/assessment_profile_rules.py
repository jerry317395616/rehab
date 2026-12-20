"""Explicit hospital-authored integer scoring. No clinical scale or threshold defaults."""
import json
from rehab.assessment_rules import integer,digest,base_snapshot
from rehab.patient_portal_rules import text,canonical

PROFILE='Rehab Assessment Profile'
EVENT='Rehab Assessment Profile Event'
NATIVE_FIELD='rehab_scoring_profile_json'
ALGORITHM='sum-options-integer-v2'
SCHEMA='rehab-assessment-profile-v1'
MAX_CONTENT=2000000


def unpack(value):
    if isinstance(value,str):
        if len(value)>MAX_CONTENT:raise ValueError('逐项评分定义过大，请减少说明内容。')
        try:value=json.loads(value)
        except (ValueError,TypeError):raise ValueError('评分定义不是有效JSON。') from None
    return value


def base_from_snapshot(value):
    try:
        rebuilt=base_snapshot(dict(name=value['template'],assessment_description=value['description'],scale_min=value['scale_min'],scale_max=value['scale_max'],parameters=[dict(assessment_parameter=r['parameter']) for r in value['parameters']]))
    except (KeyError,TypeError):raise ValueError('原生量表快照无效。') from None
    if rebuilt!=value:raise ValueError('原生量表版本快照无效。')
    return rebuilt


def normalize(value):
    value=unpack(value)
    keys={'schema','title','source_reference','base_snapshot','base_digest','items'}
    if not isinstance(value,dict) or (not keys.issubset(value) or set(value)-keys-{"rules","self_report"}) or value['schema']!=SCHEMA:raise ValueError('逐项评分定义字段或版本无效。')
    base=base_from_snapshot(value['base_snapshot'])
    if digest(base)!=value['base_digest']:raise ValueError('逐项评分依据与原生量表版本不一致。')
    items=unpack(value['items'])
    if not isinstance(items,list) or len(items)!=len(base['parameters']):raise ValueError('须逐项定义原生量表的全部评分项目。')
    rows=[]
    for source,row in zip(base['parameters'],items):
        if not isinstance(row,dict) or set(row)!={'idx','parameter','description','kind','minimum','maximum','options'}:raise ValueError('逐项评分字段不完整。')
        if type(row['idx']) is not int or row['idx']!=source['idx'] or row['parameter']!=source['parameter']:raise ValueError('评分项目或顺序与原生量表不一致。')
        out=dict(idx=row['idx'],parameter=source['parameter'],description=text(row['description'],'逐项评分说明',3000),kind=row['kind'])
        if row['kind']=='Range':
            low=integer(row['minimum'],'逐项最低分');high=integer(row['maximum'],'逐项最高分')
            if low>high or row['options']!=[]:raise ValueError('整数区间起止无效或混入选项。')
            out.update(minimum=low,maximum=high,options=[])
        elif row['kind']=='Choices':
            if row['minimum'] is not None or row['maximum'] is not None or not isinstance(row['options'],list) or not 1<=len(row['options'])<=30:raise ValueError('选项评分须提供1至30个明确选项，不混入区间。')
            choices=[];seen=set()
            for option in row['options']:
                if not isinstance(option,dict) or set(option)!={'score','label'}:raise ValueError('评分选项须包含分值和说明。')
                score=integer(option['score'],'选项分值')
                if score in seen:raise ValueError('同一项目的选项分值不能重复，须能唯一确定评分说明。')
                seen.add(score);choices.append(dict(score=score,label=text(option['label'],'选项评分说明',500)))
            out.update(minimum=None,maximum=None,options=choices)
        else:raise ValueError('逐项评分仅支持明确整数区间或指定选项。')
        rows.append(out)
    result=dict(schema=SCHEMA,title=text(value['title'],'评分规则名称',200),source_reference=text(value['source_reference'],'实际评分依据及权属',4000),base_snapshot=base,base_digest=digest(base),items=rows)
    if "self_report" in value:
        if type(value["self_report"]) is not bool:
            raise ValueError("请明确是否允许患者自评。")
        if value["self_report"]:
            for item in rows:
                labels=[o["label"].strip() for o in item["options"]]
                if item["kind"]!="Choices" or len(labels)<2 or len(set(labels))!=len(labels):
                    raise ValueError("患者自评的每道题须提供至少两个说明不同的选项，不支持区间评分。")
        result["self_report"]=value["self_report"]
    if 'rules' in value:
        from rehab.assessment_advanced import normalize as advanced_rules
        parameters = [dict(parameter=row['parameter'], minimum_score=min(o['score'] for o in row['options']) if row['options'] else row['minimum'],
                           maximum_score=max(o['score'] for o in row['options']) if row['options'] else row['maximum'])
                      for row in rows]
        result['rules'] = advanced_rules(value['rules'], parameters)
    if any(c in result['title'] for c in '<>'):raise ValueError('评分规则名称不能包含尖括号。')
    if len(canonical(result))>MAX_CONTENT:raise ValueError('逐项评分定义过大，请减少说明内容。')
    return result


def exported(content,name,version):
    result=normalize(content)
    if type(version) is not int or not 1<=version<=100:raise ValueError('评分规则版本无效。')
    return dict(schema=SCHEMA,definition=text(name,'审核评分版本编号'),version=version,content=result,content_digest=digest(result))


def profile(value):
    value=unpack(value)
    if isinstance(value,dict) and value.get('schema')=='rehab-assessment-profile-disabled-v1':raise ValueError('该量表的逐项评分规则已停用，请核定新版后再派工；不能静默回退旧分值。')
    if not isinstance(value,dict) or set(value)!={'schema','definition','version','content','content_digest'} or value['schema']!=SCHEMA:raise ValueError('已审核评分版本结构无效。')
    result=exported(value['content'],value['definition'],value['version'])
    if result!=value:raise ValueError('已审核评分版本摘要无效。')
    return result


def apply_profile(base,value):
    value=profile(value);content=value['content']
    if base!=content['base_snapshot']:raise ValueError('原生量表已改变，须重新核对并审核逐项评分规则，不能沿用旧定义。')
    rows=[]
    for row in content['items']:
        choices=row['options'];scores=[o['score'] for o in choices]
        rows.append(dict(idx=row['idx'],parameter=row['parameter'],description=row['description'],minimum_score=min(scores) if scores else row['minimum'],maximum_score=max(scores) if scores else row['maximum'],allowed_scores=choices))
    return dict(template=base['template'],description=base['description'],algorithm=ALGORITHM,scale_min=min(r['minimum_score'] for r in rows),scale_max=max(r['maximum_score'] for r in rows),parameters=rows,scoring_profile=value)


def frozen_snapshot(value):
    if not isinstance(value,dict):raise ValueError('量表版本快照无效。')
    if value.get('algorithm')!=ALGORITHM:return base_from_snapshot(value)
    scoring=profile(value.get('scoring_profile'));expected=apply_profile(scoring['content']['base_snapshot'],scoring)
    if expected!=value:raise ValueError('逐项评分快照与冻结审核版本不一致。')
    return expected


def score_options(row):
    if row.get('allowed_scores_json') in (None,''):return []
    value=unpack(row.get('allowed_scores_json'))
    if not isinstance(value,list):raise ValueError('冻结评分选项格式无效。')
    return value

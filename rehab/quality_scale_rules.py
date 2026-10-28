"""Reviewed scale versions and explicitly declared quality purposes."""
from datetime import date
import json
from rehab.knowledge_rules import text
from rehab.assessment_rules import build_snapshot,digest
from rehab.quality_case_rules import PURPOSES

MAP='Rehab Quality Scale Map'
EVENT='Rehab Quality Scale Event'
TEMPLATE='Patient Assessment Template'
TEMPLATE_FIELDS={'scale_min','scale_max','assessment_description','parameters'}


def normalize(value):
    if isinstance(value,str):value=json.loads(value)
    keys={'schema','version','template','valid_from','valid_to','basis','purposes','adl'}
    if not isinstance(value,dict) or set(value) not in (keys,keys|{'template_snapshot','template_digest'}) or value['schema']!='rehab-quality-scale-v1':raise ValueError('量表映射字段或版本无效。')
    dates={}
    for key in ('valid_from','valid_to'):
        at=date.fromisoformat(value[key])
        if str(at)!=value[key]:raise ValueError('适用评估日期无效。')
        dates[key]=str(at)
    if dates['valid_from']>dates['valid_to']:raise ValueError('适用评估日期起止无效。')
    rows=value['purposes'];seen=set();purposes=[]
    if not isinstance(rows,list) or not 1<=len(rows)<=len(PURPOSES):raise ValueError('须明确选择1至8项质控用途。')
    for row in rows:
        if not isinstance(row,dict) or set(row)!={'purpose','reference'} or row['purpose'] not in PURPOSES or row['purpose'] in seen:raise ValueError('量表质控用途无效或重复。')
        seen.add(row['purpose']);purposes.append(dict(purpose=row['purpose'],reference=text(row['reference'],'量表用途临床依据',2000)))
    adl=value['adl']
    if not isinstance(adl,dict) or set(adl)!={'direction','minimum_change','reference'}:raise ValueError('ADL判据字段无效。')
    if 'ADL' in seen:
        if adl['direction'] not in ('Higher','Lower') or type(adl['minimum_change']) is not int or not 1<=adl['minimum_change']<=100000:raise ValueError('ADL用途须明确改善方向及有依据的正整数最小变化量。')
        adl=dict(direction=adl['direction'],minimum_change=adl['minimum_change'],reference=text(adl['reference'],'ADL改善判据依据',2000))
    else:
        if adl!={'direction':'Unknown','minimum_change':None,'reference':''}:raise ValueError('未配置ADL用途时不能附带改善判据。')
        adl=dict(adl)
    out=dict(schema=value['schema'],version=text(value['version'],'院内量表映射版本',80),template=text(value['template'],'原生量表',140),**dates,
        basis=text(value['basis'],'量表适用范围及临床依据',4000),purposes=sorted(purposes,key=lambda r:r['purpose']),adl=adl)
    if 'template_snapshot' in value:
        raw=value['template_snapshot']
        try:rebuilt=build_snapshot(dict(name=out['template'],assessment_description=raw['description'],scale_min=raw['scale_min'],scale_max=raw['scale_max'],parameters=[dict(assessment_parameter=r['parameter']) for r in raw['parameters']]))
        except (KeyError,TypeError):raise ValueError('量表版本快照无效。')
        if rebuilt!=raw or digest(raw)!=value['template_digest']:raise ValueError('量表版本与摘要不一致。')
        out.update(template_snapshot=rebuilt,template_digest=value['template_digest'])
    return out


def snapshot(doc):
    c=normalize(doc.get('definition_json'))
    if ('template_snapshot' not in c or doc.get('status')!='Approved' or digest(c)!=doc.get('definition_digest') or
        any(str(doc.get(k))!=c[k] for k in ('template','version','valid_from','valid_to'))):raise ValueError('量表映射须已独立审核且版本摘要一致。')
    return dict(name=doc.get('name'),company=doc.get('company'),version=c['version'],definition_digest=doc.get('definition_digest'),
        reviewed_by=doc.get('reviewed_by'),reviewed_at=str(doc.get('reviewed_at')),definition=c)


def check_binding(source,assessment,purpose,adl=None):
    c=source['definition'];actual=assessment.get('assessed_at');purposes={row['purpose'] for row in c['purposes']}
    if (purpose not in purposes or source['company']!=assessment['company'] or not actual or
        assessment['template_digest']!=c['template_digest'] or assessment['template']!=c['template'] or
        not c['valid_from']<=str(actual)[:10]<=c['valid_to']):raise ValueError('实际评估须匹配同机构、完整量表版本、质控用途及适用评估日期。')
    if purpose=='ADL' and adl is not None and adl!=c['adl']:raise ValueError('病例ADL改善判据须与所绑定的审核版一致；需要人工改判时先取消映射关联。')

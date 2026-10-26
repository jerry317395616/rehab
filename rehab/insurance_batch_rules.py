"""Compile server-collected proposals; never accept client policy or history."""
import copy
from rehab.patient_portal_rules import digest
from rehab.insurance_action_rules import fingerprint
from rehab.insurance_v2_rules import evaluate_v2


def unique(rows):
    return list({digest(row):row for row in rows}.values())


def remaining_history(history,current):
    ids={e['id'] for e in current};occurrences={e['occurrence'] for e in current if e['domain']=='Service'}
    return [e for e in history if e['id'] not in ids and not (e['domain']=='Service' and e['occurrence'] in occurrences)]


def compile_batch(collected):
    """All peer intents bind every group receipt; all peer events count.

    Different versions may govern different service dates, but a group checks
    only its own targets. Its period and conversion rules still apply to the
    full native history and every current peer. Missing applicable peer mapping
    produces Unknown in the engine. Mixed payment or payer scopes remain
    explicit errors until their counting basis is independently specified.
    """
    if len(collected)>100:raise ValueError('实时医保批次超过100项完整在线核验范围。')
    scopes={};keys=set();identities=set()
    for key,result in collected:
        v=copy.deepcopy(result['value']);i=v['intent'];identity=(i['doctype'],i.get('native_name') or i['name'])
        if key in keys or identity in identities:raise ValueError('同批不能重复或改写同一个原生操作来源。')
        keys.add(key);identities.add(identity)
        scopes.setdefault((v['company'],v['patient']),[]).append((key,v))
    compiled={}
    for values in scopes.values():
        values.sort(key=lambda x:(x[1]['intent']['doctype'],x[1]['intent']['name'],x[0]));first=values[0][1]
        if any((v['actor'],v['stage'],v['control'],v['history_scope'],v['clock'][:10])!=(first['actor'],first['stage'],first['control'],first['history_scope'],first['clock'][:10]) for _,v in values):raise ValueError('同患者批次的人员、环节、配置、来源范围或核验日期不一致。')
        insured=[v for _,v in values if v['facts'] is not None]
        if insured and len(insured)!=len(values):raise ValueError('同一患者批次混合医保与自费，须先明确跨支付分类的统计依据。')
        if any(digest(v['evidence'])!=digest(first['evidence']) for _,v in values):raise ValueError('同批核验期间原始患者来源发生变化，不能按不一致快照保存。')
        if insured and len({(v['facts']['payor'],v['facts']['jurisdiction'],v['facts']['time_zone']) for v in insured})!=1:raise ValueError('同患者批次跨支付方、统筹区或时区，须先明确跨范围的统计依据。')
        grouped={}
        for key,v in values:
            policies=tuple(p['name'] for p in v['policies'])
            if len(policies)!=(1 if insured else 0):raise ValueError('每项原生操作须有唯一适用政策或明确自费归属。')
            grouped.setdefault(policies,[]).append((key,v))
        if len(grouped)>1 and (first['stage']!='Schedule' or any(v['intent']['doctype']!='Rehab Treatment Task' for _,v in values)):raise ValueError('跨版本整批核验目前须使用明确服务日的原生排程；复杂混合收费须分别核验。')
        if len(values)==1:
            key,v=values[0];compiled[key]=dict(value=v,fingerprint=fingerprint(v));continue
        intents=[v['intent'] for _,v in values];current=[e for _,v in values for e in (v['facts'] or {}).get('current',[])]
        if len({e['id'] for e in current})!=len(current):raise ValueError('整批当前事件来源重复，不能合并为多次服务。')
        refs={}
        for _,v in values:
            for p in v['policies']:
                if p['name'] in refs and refs[p['name']]!=p:raise ValueError('同批医保版本的审核摘要发生变化。')
                refs[p['name']]=p
        policies=[refs[n] for n in sorted(refs)];routes=[r for _,v in values for r in v['routes']];qualifications=[q for _,v in values for q in v['qualifications']]
        for index,(_,group) in enumerate(sorted(grouped.items()),1):
            v=group[0][1];targets=[e['id'] for _,x in group for e in (x['facts'] or {}).get('current',[])]
            own_policy=copy.deepcopy(v['policies']);context=dict(schema='rehab-insurance-batch-v1',group_index=index,group_count=len(grouped),intent_count=len(intents),target_intent_count=len(group),target_ids=targets,policy=own_policy)
            v['intent']={**v['intent'],'name':'batch:'+digest([intents,context]),'batch':intents}
            v.update(batch_context=context,policies=policies,routes=routes,qualifications=qualifications)
            if insured:
                # Each group's history is projected under its own policy's
                # reviewed exclusions. Differences beyond replaced current
                # peers cannot be silently discarded in favour of a first row.
                reference=digest(remaining_history(v['facts']['history'],current))
                if any(digest(x['policy_content'])!=digest(v['policy_content']) or digest(remaining_history(x['facts']['history'],current))!=reference for _,x in group):raise ValueError('同版批次的完整历史或审核规则不一致，不能合并核验。')
                v['facts']['current']=copy.deepcopy(current);v['facts']['history_complete']=all(x['facts']['history_complete'] for _,x in group)
                for field in ('resolved_exclusions','unresolved_issues'):v[field]=unique([row for _,x in group for row in x.get(field,[])])
                v['result']=evaluate_v2(v['policy_content'],v['facts'],targets)
            result=dict(value=v,fingerprint=fingerprint(v))
            for key,_ in group:compiled[key]=result
    return compiled

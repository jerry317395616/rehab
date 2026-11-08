"""Explicit service, intent and posting measures; never infer clinical permission."""
from datetime import datetime
from decimal import Decimal
from fractions import Fraction
from rehab.insurance_rules import normalize_policy,obj,instant,day,decimal,boolean,strings,SETTINGS,STAGES,ROLES,in_period,exact_arithmetic
from rehab.insurance_rules import time_decimal,time_fraction
from rehab.insurance_ledger_rules import signed
from rehab.patient_portal_rules import text,digest

FACT_SCHEMA='rehab-insurance-facts-v2'
EVENT_FIELDS=('id','occurrence','domain','therapy_type','item_code','care_setting','department','service_at','service_precision','ends_at','posting_date','planned','sessions','minutes','quantity','quantity_uom','net_amount','insurance_amount','currency','direction','order_sessions','actors')


@exact_arithmetic
def event(v,current=False):
    obj(v,(*EVENT_FIELDS,*(['encounter'] if isinstance(v,dict) and 'encounter' in v else [])));r={k:text(v[k],k) for k in ('id','occurrence','therapy_type','item_code','department')}
    if 'encounter' in v:
        context=v['encounter']
        if context is not None:
            obj(context,('doctype','name','patient','company'))
            if context['doctype'] not in ('Inpatient Record','Patient Encounter'):raise ValueError('单次就诊须有实际住院或门诊接诊标识，不能使用患者或疗程号代替。')
            context={k:text(context[k],k) for k in ('doctype','name','patient','company')}
        r['encounter']=context
    if v['domain'] not in ('Order','Service','Charge') or v['care_setting'] not in SETTINGS:raise ValueError('服务或财务来源类型、场景不明确。')
    r.update(domain=v['domain'],care_setting=v['care_setting'],planned=boolean(v['planned']))
    if v['service_precision'] not in ('Date','Exact'):raise ValueError('须保留原始服务时间精度。')
    r['service_precision']=v['service_precision'];r['service_at']=day(v['service_at']) if v['service_precision']=='Date' else instant(v['service_at']);r['ends_at']=instant(v['ends_at']) if v['ends_at'] else None
    r['posting_date']=day(v['posting_date']) if v['posting_date'] else None
    for k in ('sessions','minutes','order_sessions'):r[k]=(time_decimal(v[k]) if k=='minutes' else decimal(v[k])) if v[k] is not None else None
    for k in ('quantity','net_amount','insurance_amount'):r[k]=signed(v[k]) if v[k] is not None else None
    for k in ('quantity_uom','currency','direction'):r[k]=text(v[k],k,140,True) if v[k] is not None else None
    r['actors']={}
    if not isinstance(v['actors'],dict) or not set(v['actors'])<=set(ROLES):raise ValueError('岗位资质来源结构无效。')
    for role,a in v['actors'].items():
        obj(a,('active','complete','qualification_codes'));r['actors'][role]=dict(active=boolean(a['active']),complete=boolean(a['complete']),qualification_codes=strings(a['qualification_codes'],'资质类型',minimum=0,maximum=100))
    if r['domain']=='Order':
        if not r['planned'] or r['service_precision']!='Date' or r['order_sessions'] is None or r['order_sessions']<=0:raise ValueError('医嘱总量必须来自明确的计划次数和日期，不伪造逐次治疗时刻。')
    elif r['domain']=='Service':
        if r['service_precision']!='Exact' or not r['ends_at'] or r['ends_at']<=r['service_at'] or r['sessions']!=1 or r['minutes'] is None or r['minutes']<=0:raise ValueError('实际或拟执行服务须明确唯一发生次数及完整时段。')
        delta=r['ends_at']-r['service_at']
        micros=Decimal(delta.days*86400000000+delta.seconds*1000000+delta.microseconds)
        if abs(micros-r['minutes']*60000000)>Decimal('0.031'):raise ValueError('服务开始、结束和实际分钟数须一致。')
        r['minutes']=micros/60000000
    else:
        if r['service_precision']!='Exact' or not r['ends_at'] or r['ends_at']<=r['service_at']:raise ValueError('计费须关联明确的原实际治疗时段。')
        if r['planned'] or not r['posting_date'] or not r['currency'] or not r['quantity_uom'] or r['quantity'] is None or r['net_amount'] is None or r['insurance_amount'] is None:raise ValueError('计费必须有原生实际明细、币种、单位及过账日。')
        if r['direction']=='Debit':
            if r['quantity']<=0 or r['net_amount']<0 or r['insurance_amount']<0:raise ValueError('正向费用的原始数量或金额不合法。')
        elif r['direction']=='Credit':
            if current or r['quantity']>=0 or r['net_amount']>0 or r['insurance_amount']>0:raise ValueError('退费只作明确原单的历史冲正，不当作本次新增服务。')
        else:raise ValueError('费用方向不明确。')
    return r


def point(e,basis):
    if basis=='Posting':return datetime.combine(e['posting_date'],datetime.min.time()) if e['posting_date'] else None
    return e['service_at'] if isinstance(e['service_at'],datetime) else datetime.combine(e['service_at'],datetime.min.time())


def preferred(rows,domain):
    have={e['occurrence'] for e in rows if e['domain']==domain}
    return [e for e in rows if e['domain']==domain or e['occurrence'] not in have]


@exact_arithmetic
def evaluate_v2(policy,facts,target_ids=None):
    p=normalize_policy(policy);findings=[];applied=0
    def add(rule,entry,status,message,severity='Block',**values):findings.append(dict(rule=rule,entry=entry,status=status,message=message,severity=severity,**values))
    def unknown(message,rule='source',entry=None):add(rule,entry,'Unknown',message)
    try:
        obj(facts,('schema','company','payor','jurisdiction','stage','clock','time_zone','history_complete','current','history'))
        if p['schema']!='rehab-insurance-policy-v2' or facts['schema']!=FACT_SCHEMA:raise ValueError('实际规则及事实结构版本不一致。')
        if (facts['company'],facts['payor'],facts['jurisdiction'])!=(p['company'],p['payor'],p['jurisdiction']):raise ValueError('实际支付依据与审核政策范围不一致。')
        clock=instant(facts['clock']);text(facts['time_zone'],'原生时区');stage=facts['stage']
        if stage not in STAGES:raise ValueError('规则核验环节不受支持。')
        if clock.date()>day(p['review_due_on']):raise ValueError('本版本已超过院方复核截止日期。')
        if not boolean(facts['history_complete']):unknown('原始来源或其明确归属尚未完整核对，不能以零历史放行。')
        if not isinstance(facts['current'],list) or not 1<=len(facts['current'])<=1000 or not isinstance(facts['history'],list) or len(facts['history'])>10000:raise ValueError('当前或历史集合超出完整在线范围。')
        current=[event(e,True) for e in facts['current']];history=[event(e) for e in facts['history']]
        encounters={};occurrence_context={}
        for e in current+history:
            context=e.get('encounter')
            if not context:continue
            identity=(context['doctype'],context['name']);scope=(context['company'],context['patient'])
            if context['company']!=p['company'] or identity in encounters and encounters[identity]!=scope:raise ValueError('原生就诊机构或患者归属矛盾，不能拆分或合并计算。')
            encounters[identity]=scope
            if e['occurrence'] in occurrence_context and occurrence_context[e['occurrence']]!=context:raise ValueError('同一实际服务及其费用冲正的原就诊归属矛盾。')
            occurrence_context[e['occurrence']]=context
        if any(len({e['id'] for e in rows})!=len(rows) for rows in (current,history)):raise ValueError('原始事件身份重复，须在来源层核对。')
        ids={e['id'] for e in current};history=[e for e in history if e['id'] not in ids]
        # Only the private native batch compiler supplies targets. Peers stay
        # current (including planned peers), while applicability belongs to
        # each target's own independently reviewed policy version.
        if target_ids is None:target_ids=ids
        elif not isinstance(target_ids,(list,tuple,set)) or not target_ids or any(not isinstance(k,str) for k in target_ids) or len(target_ids)!=len(set(target_ids)) or not set(target_ids)<=ids:raise ValueError('本版批次核验目标须为当前完整集合内的唯一非空来源。')
        target_ids=set(target_ids);target_current=[e for e in current if e['id'] in target_ids]
        occurrences={e['occurrence'] for e in current if e['domain']=='Service'}
        history=[e for e in history if e['domain']!='Service' or e['occurrence'] not in occurrences]
        for rows in (current,history):
            services=[e['occurrence'] for e in rows if e['domain']=='Service']
            if len(services)!=len(set(services)):raise ValueError('同一原生治疗发生来源重复，不能按多次治疗计数。')
        catalog={(c['therapy_type'],c['item_code']):c for c in p['catalog']}
        mapping=lambda e:catalog.get((e['therapy_type'],e['item_code']))
        for e in current:
            if stage=='Order' and e['domain']!='Order' or stage in ('Schedule','Execution') and e['domain']!='Service' or stage=='Billing' and e['domain']=='Order':unknown('本次来源类型与实际核验环节不一致。','source',e['id'])
            if stage=='Schedule' and not e['planned']:unknown('排程核验须保留当前拟执行服务的计划性质。','source',e['id'])
            service_day=e['service_at'].date() if isinstance(e['service_at'],datetime) else e['service_at']
            if e['id'] in target_ids:
                if not day(p['valid_from'])<=service_day<=day(p['valid_to']) or service_day>day(p['review_due_on']):unknown('实际服务或医嘱核对日不在本版适用及已复核期间。','catalog',e['id'])
                c=mapping(e)
                if not c:unknown('当前原生治疗及收费项目没有唯一的本版编码映射。','catalog',e['id'])
                elif e['care_setting'] not in c['care_settings']:add('catalog',e['id'],'Risk','实际服务场景不在本版目录范围。')
                else:add('catalog',e['id'],'Pass','原生项目及场景匹配本版目录。',code_value=c['code_value'])
            if stage in ('Execution','Billing') and isinstance(e['service_at'],datetime) and e['service_at']>clock:unknown('执行或计费不得使用尚未开始的未来实际服务。','source',e['id'])
            if stage=='Execution' and e['planned']:unknown('执行核验须使用实际治疗，不能把排程计划当作已执行来源。','source',e['id'])
            if stage=='Billing' and (e['planned'] or e['domain']=='Service' and e['ends_at']>clock):unknown('计费须有已发生的实际服务，不能用计划或尚未结束的记录代替。','source',e['id'])
        relevant_rules=[r for r in p['rules'] if r.get('enabled',True) and stage in r['stages']]
        if len(target_current)*(len(current)+len(history))*len(relevant_rules)>500000:raise ValueError('规则集合超过完整在线计算预算，不能抽样判定通过。')
        for r in relevant_rules:
            kind=r['kind'];q=r['params'];entries=set(r['entries']);base=[e for e in target_current if mapping(e) and mapping(e)['key'] in entries]
            if kind=='order_total':targets=[e for e in base if e['domain']=='Order']
            elif kind=='max_amount' or kind=='combination' and q['presence_basis']!='PerformedServices':targets=preferred(base,'Charge')
            elif kind=='max_units':
                targets=[]
                for entry in entries:
                    rows=[e for e in base if mapping(e)['key']==entry];domain='Charge' if next(c for c in p['catalog'] if c['key']==entry)['unit_basis']=='InvoiceQuantity' else 'Service';targets+=preferred(rows,domain)
            else:targets=preferred(base,'Service')
            # Non-applicable domains are never counted twice. A missing required
            # source domain remains a target and produces Unknown below.
            for e in targets:
                applied+=1;c=mapping(e);issue=None;failed=False;values={}
                if kind=='qualification':
                    for role in q['roles']:
                        a=e['actors'].get(role)
                        if not a or not a['complete']:issue='所需岗位的原生身份或实际资质核验来源不足。';break
                        codes=set(a['qualification_codes']);needed=set(q['codes']);failed|=not a['active'] or not (needed<=codes if q['match']=='All' else bool(needed&codes))
                elif kind=='department':failed=e['department'] not in q['departments']
                elif kind=='order_total':
                    if e['domain']!='Order' or e['order_sessions'] is None:issue='缺少本医嘱实际计划总次数。'
                    else:
                        observed=e['order_sessions']*decimal(c['units_per_basis'],True);failed=observed>decimal(q['maximum'],True);values=dict(observed=str(observed.normalize()),maximum=q['maximum'])
                else:
                    allrows=current+[x for x in history if not x['planned'] or q.get('include_planned',False)]
                    if kind=='min_gap':
                        allrows=[x for x in allrows if x['domain']=='Service']
                        if e['domain']!='Service' or e['service_precision']!='Exact':issue='间隔核验须有明确的实际或拟执行时段，不能补造零点。'
                        distances=[]
                        for x in allrows:
                            if x['occurrence']==e['occurrence']:continue
                            if x['service_precision']!='Exact' or not x['ends_at']:issue='历史治疗缺少明确开始或结束时刻。';continue
                            if e['domain']!='Service':continue
                            if q['gap_basis']=='StartToStart':delta=abs(x['service_at']-e['service_at'])
                            else:delta=e['service_at']-x['ends_at'] if x['service_at']<=e['service_at'] else x['service_at']-e['ends_at']
                            distance=Decimal(delta.days*86400000000+delta.seconds*1000000+delta.microseconds)/60000000
                            mc=mapping(x)
                            if not mc:
                                # A missing project mapping matters only if this actual
                                # interval could violate the configured minimum. The
                                # exact boundary itself is permitted by this rule.
                                if distance<q['minutes']:issue='可能违反间隔要求的历史治疗缺少本版项目映射。'
                                continue
                            if mc['key'] not in entries:continue
                            distances.append(distance)
                        failed=bool(distances) and min(distances)<q['minutes'];values['nearest_minutes']=str(min(distances).normalize()) if distances else None
                    else:
                        def domain_for(x):
                            if kind=='max_amount' or kind=='combination' and q['presence_basis']!='PerformedServices':return 'Charge'
                            if kind=='max_units' and mapping(x) and mapping(x)['unit_basis']=='InvoiceQuantity':return 'Charge'
                            return 'Service'
                        desired=domain_for(e)
                        if e['domain']!=desired:issue='本环节尚无该条件所需的实际服务或计费明细，不采用计划估价或默认数量。'
                        if q['period']=='RollingDays' and q['time_basis']=='Posting':issue='原生过账来源只有日期精度，不能补造滚动24小时时刻。'
                        reference=point(e,q['time_basis'])
                        if reference is None:issue='本次缺少所选时间口径的原始时间。'
                        eligible=[]
                        for x in allrows:
                            if x['domain']!=domain_for(x):continue
                            if q['period']=='Encounter':
                                if not e.get('encounter') or not x.get('encounter'):issue='单次就诊统计缺少当前或相关历史的原生就诊标识，不能按零历史放行。';continue
                                if x['encounter']!=e['encounter']:continue
                            mc=mapping(x)
                            timestamp=point(x,q['time_basis'])
                            if timestamp is None:issue='相关历史缺少所选时间口径的原始时间。';continue
                            if reference is None or q['period']!='Encounter' and not in_period(q,timestamp,reference):continue
                            if not mc:issue='本统计周期内的原始来源缺少本版映射。';continue
                            if mc['key'] in entries:eligible.append(x)
                        if kind=='max_days':
                            observed=len({x['service_at'].date() for x in eligible})
                            failed=observed>q['maximum'];values=dict(observed=str(observed),maximum=str(q['maximum']))
                        elif kind=='combination':
                            if q['presence_basis']=='PerformedServices':present={mapping(x)['key'] for x in eligible}
                            else:
                                amounts={}
                                for x in eligible:
                                    if x['quantity_uom']!=mapping(x)['source_uom']:issue='计费组合的原生单位与明确目录单位不一致。';continue
                                    if q['presence_basis']=='GrossBilled' and x['direction']=='Credit':continue
                                    k=(mapping(x)['key'],x['occurrence']);amounts[k]=amounts.get(k,Decimal(0))+x['quantity']
                                present={k[0] for k,v in amounts.items() if v>0}
                            failed=len(present)>=2 if q['mode']=='AnyPair' else entries<=present
                        else:
                            total=Fraction(0) if kind=='max_units' else Decimal(0)
                            for x in eligible:
                                mc=mapping(x)
                                if kind=='max_amount':
                                    if x['domain']!='Charge' or x['currency']!=q['currency']:issue='实际计费金额或币种来源不完整，不能自行换算。';continue
                                    if q['financial_basis']=='GrossDebits' and x['direction']=='Credit':continue
                                    total+=x['net_amount'] if q['amount_basis']=='LineNetAmount' else x['insurance_amount']
                                elif mc['unit_basis']=='InvoiceQuantity':
                                    if x['domain']!='Charge' or x['quantity_uom']!=mc['source_uom']:issue='原生计费数量或计量单位与本版明确依据不一致。';continue
                                    if q['financial_basis']=='GrossDebits' and x['direction']=='Credit':continue
                                    total+=Fraction(x['quantity'])*Fraction(decimal(mc['units_per_basis'],True))
                                else:
                                    quantity=x['sessions'] if mc['unit_basis']=='Session' else x['minutes']
                                    if x['domain']!='Service' or quantity is None:issue='治疗次数或实际分钟数来源不足。';continue
                                    total+=(time_fraction(quantity) if mc['unit_basis']=='Minute' else Fraction(quantity))*Fraction(decimal(mc['units_per_basis'],True))
                            failed=total>decimal(q['maximum'],True)
                            display=Decimal(total.numerator)/Decimal(total.denominator) if isinstance(total,Fraction) else total
                            values=dict(observed=str(display.normalize()),maximum=q['maximum'])
                if issue:unknown(issue,r['key'],e['id'])
                else:
                    ahead=False
                    if r.get('ahead') and 'observed' in values:
                        measure=total if kind in ('max_units','max_amount') else Fraction(values['observed'])
                        remaining=Fraction(decimal(values['maximum'],True))-Fraction(measure)
                        values['remaining']=str((Decimal(remaining.numerator)/Decimal(remaining.denominator)).normalize())
                        ahead=not failed and remaining<=Fraction(decimal(r['ahead']['remaining']))
                    message='：触发明确配置的条件。' if failed else '：已达到配置的提前提醒余量。' if ahead else '：本次未触发配置条件。'
                    add(r['key'],e['id'],'Risk' if failed or ahead else 'Pass',r['title']+message,'Warn' if ahead else r['severity'],**values)
    except (ValueError,TypeError,KeyError,OverflowError) as ex:unknown(str(ex) if isinstance(ex,ValueError) else '实际规则事实结构无效，不能按默认值判定通过。')
    blocked=any(x['status']=='Unknown' or x['status']=='Risk' and x['severity']=='Block' for x in findings)
    status='Blocked' if blocked else 'Risk' if any(x['status']=='Risk' for x in findings) else 'Pass' if applied else 'NotAssessed'
    return dict(status=status,findings=findings,applied_checks=applied,policy_digest=digest(p),can_declare_compliant=status=='Pass',clinical_execution_authorized=False,scope='仅核对本版明确配置的条件，不代表外部参保待遇、医保结算审批或临床执行许可。')

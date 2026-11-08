"""Deterministic, unconfigured insurance contracts; never medical or payer policy defaults.

Facts must be assembled from permission-checked native records by a server collector.
This module has no HTTP endpoint, database writes, arbitrary expressions or authorization.
"""
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation, localcontext, Context,ROUND_HALF_UP
from fractions import Fraction
from functools import wraps
import json
import re
from rehab.patient_portal_rules import canonical, digest, text

POLICY='Rehab Insurance Policy'
CREDENTIAL='Rehab Insurance Credential'
EVENT='Rehab Insurance Event'
STAGES=('Order','Schedule','Execution','Billing')
SETTINGS=('Outpatient','Inpatient','Bedside')
KINDS=('qualification','department','max_units','max_amount','min_gap','combination')
PERIODS=('CalendarDay','CalendarWeek','CalendarMonth','RollingDays')
ROLES=('requester','reviewer','therapist')


def obj(value, keys):
    if not isinstance(value,dict) or set(value)!=set(keys):raise ValueError('医保资料字段不完整或含未支持字段。')
    return value


def key(value):
    value=text(value,'规则或目录标识',64)
    if not re.fullmatch('[a-z][a-z0-9_]{0,63}',value):raise ValueError('标识须以小写字母开头，仅含小写字母、数字和下划线。')
    return value


def decimal(value, positive=False):
    if isinstance(value,bool) or isinstance(value,float) or not isinstance(value,(str,int,Decimal)):raise ValueError('数量和金额须使用明确的十进制值。')
    try:
        result=Decimal(value)
        if not result.is_finite() or result.copy_abs()>Decimal('1000000000000'):raise ValueError()
        if not result:
            if positive:raise ValueError()
            return Decimal(0)
        parts=result.as_tuple();digits=list(parts.digits);exponent=parts.exponent
        while digits and digits[-1]==0:digits.pop();exponent+=1
        if exponent < -8:raise ValueError()
        if result<0 or (positive and result<=0):raise ValueError()
    except (InvalidOperation,ValueError):raise ValueError('数量或金额无效，不接受负数、非有限值或超过8位小数。') from None
    return result


def number(value, positive=False):
    value=decimal(value,positive)
    if not value:return '0'
    s=format(value,'f')
    return s.rstrip('0').rstrip('.') if '.' in s else s


def time_decimal(value):
    """Clinical time permits microsecond/minute quotients; money stays at8dp."""
    if isinstance(value,(bool,float)) or not isinstance(value,(str,int,Decimal)):raise ValueError('实际分钟须使用明确的十进制时间值。')
    try:
        result=Decimal(value)
        if not result.is_finite() or result<0 or result>Decimal('1000000000000') or result.as_tuple().exponent < -60:raise ValueError()
        return result
    except (InvalidOperation,ValueError):raise ValueError('实际分钟无效或超过可表示时间精度。') from None

def time_fraction(value):
    value=time_decimal(value)
    if value.normalize().as_tuple().exponent>=-8:return Fraction(value)
    micros=value*60000000;rounded=micros.quantize(Decimal(1),rounding=ROUND_HALF_UP)
    if abs(micros-rounded)>Decimal('0.031'):raise ValueError('实际分钟与微秒级时间来源不一致。')
    return Fraction(int(rounded),60000000)

def exact_arithmetic(fn):
    @wraps(fn)
    def run(*args,**kw):
        with localcontext(Context(prec=48)):
            return fn(*args,**kw)
    return run


def integer(value, low, high):
    if isinstance(value,bool) or not isinstance(value,int) or not low<=value<=high:raise ValueError('整数参数超出允许范围。')
    return value


def boolean(value):
    if type(value) is not bool:raise ValueError('布尔参数须为真实勾选值。')
    return value


def day(value):
    try:
        if not isinstance(value,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',value):raise ValueError()
        return date.fromisoformat(value)
    except (ValueError,TypeError):raise ValueError('日期须为明确的公历年月日。') from None


def instant(value):
    try:
        d=value if isinstance(value,datetime) else datetime.fromisoformat(value)
        if d.tzinfo is not None:raise ValueError()
        return d
    except (ValueError,TypeError):raise ValueError('须提供已转换为医院时区的明确时间。') from None


def strings(value,label,minimum=1,maximum=100,allowed=None):
    if not isinstance(value,list) or not minimum<=len(value)<=maximum:raise ValueError(label+'数量无效。')
    result=[text(x,label) for x in value]
    if len(result)!=len(set(result)) or (allowed is not None and not set(result)<=set(allowed)):raise ValueError(label+'重复或含未支持值。')
    return result


def period_params(value,version2=False):
    if not isinstance(value,dict) or value.get('period') not in (*PERIODS,*(['RollingCalendarDays','CalendarYear','Encounter'] if version2 else [])):raise ValueError('须明确统计周期。')
    fields={'period','time_basis','include_planned'}
    if value['period']=='CalendarWeek':fields.add('week_starts_on')
    if value['period'] in ('RollingDays','RollingCalendarDays'):fields.add('days')
    obj(value,fields)
    if value['time_basis'] not in ('Service','Posting'):raise ValueError('须明确按服务时间还是过账时间统计。')
    if value['period']=='Encounter' and value['time_basis']!='Service':raise ValueError('单次就诊须按原服务关联的实际就诊归属统计，不能按过账日期猜测。')
    result=dict(period=value['period'],time_basis=value['time_basis'],include_planned=boolean(value['include_planned']))
    if result['include_planned'] and result['time_basis']=='Posting':raise ValueError('未过账的计划不能作为已过账费用。')
    if 'week_starts_on' in value:result['week_starts_on']=integer(value['week_starts_on'],0,6)
    if 'days' in value:result['days']=integer(value['days'],1,366)
    return result


def normalize_catalog(rows,version2=False):
    if not isinstance(rows,list) or not 1<=len(rows)<=1000:raise ValueError('每版本目录须为1至1000项，不能静默截断。')
    catalog=[];keys=set();pairs=set()
    for row in rows:
        obj(row,('key','therapy_type','item_code','code_system','code_value','unit','unit_basis','units_per_basis','care_settings',*(['source_uom'] if version2 else [])))
        k=key(row['key']);pair=(text(row['therapy_type'],'原生治疗项目'),text(row['item_code'],'原生收费项目'))
        if k in keys or pair in pairs:raise ValueError('目录标识或治疗/收费映射重复，不能产生歧义。')
        keys.add(k);pairs.add(pair)
        if row['unit_basis'] not in ('Session','Minute','InvoiceQuantity'):raise ValueError('须明确目录计量依据。')
        catalog.append(dict(key=k,therapy_type=pair[0],item_code=pair[1],code_system=text(row['code_system'],'原生编码系统'),code_value=text(row['code_value'],'原生标准编码'),unit=text(row['unit'],'医保计量单位',100),unit_basis=row['unit_basis'],units_per_basis=number(row['units_per_basis'],True),care_settings=strings(row['care_settings'],'适用场景',maximum=3,allowed=SETTINGS)))
        if version2:catalog[-1]['source_uom']=text(row['source_uom'],'明确的原生计费单位',140)
    return catalog


def normalize_policy(value):
    if isinstance(value,str):
        if len(value)>2000000:raise ValueError('医保版本内容过大。')
        try:value=json.loads(value)
        except (ValueError,TypeError):raise ValueError('医保版本不是有效JSON。') from None
    version2=value.get('schema')=='rehab-insurance-policy-v2' if isinstance(value,dict) else False
    obj(value,('schema','title','company','payor','jurisdiction','source_reference','valid_from','valid_to','review_due_on','catalog','rules',*(['excluded_items'] if version2 else [])))
    if value['schema'] not in ('rehab-insurance-policy-v1','rehab-insurance-policy-v2'):raise ValueError('不支持此医保版本结构。')
    first,last,review=map(day,(value['valid_from'],value['valid_to'],value['review_due_on']))
    if first>last or review<first:raise ValueError('须明确服务适用起止日期及院方复核日期。')
    result=dict(schema=value['schema'],title=text(value['title'],'医保版本名称',300),company=text(value['company'],'机构'),payor=text(value['payor'],'原生医保支付方'),jurisdiction=text(value['jurisdiction'],'统筹地区',200),source_reference=text(value['source_reference'],'实际政策依据及版本',2000),valid_from=str(first),valid_to=str(last),review_due_on=str(review))
    catalog=normalize_catalog(value['catalog'],version2);keys={r['key'] for r in catalog}
    if not isinstance(value['rules'],list) or not 1<=len(value['rules'])<=200:raise ValueError('每版本须明确配置1至200条规则。')
    rules=[];used=set()
    for row in value['rules']:
        optional=set(row)&{'enabled','ahead'} if isinstance(row,dict) and version2 else set()
        obj(row,('key','title','kind','entries','stages','severity','params',*optional))
        k=key(row['key']);kind=row['kind']
        if k in used or kind not in (*KINDS,*(['order_total','max_days'] if version2 else [])):raise ValueError('规则标识重复或条件类型不受支持。')
        used.add(k);entries=strings(row['entries'],'规则目录项',maximum=1000)
        if not set(entries)<=keys:raise ValueError('规则只能引用本版本已登记目录项。')
        stages=strings(row['stages'],'触发环节',maximum=4,allowed=STAGES)
        if row['severity'] not in ('Block','Warn'):raise ValueError('须明确提示或阻断级别。')
        p=row['params']
        if kind=='qualification':
            obj(p,('roles','codes','match'));q=dict(roles=strings(p['roles'],'核验岗位',maximum=3,allowed=ROLES),codes=strings(p['codes'],'院方核验资质类型',maximum=30),match=p['match'])
            if q['match'] not in ('All','Any'):raise ValueError('须明确资质匹配方式。')
        elif kind=='department':
            obj(p,('departments',));q=dict(departments=strings(p['departments'],'允许科室',maximum=100))
        elif kind=='order_total':
            obj(p,('maximum',));q=dict(maximum=number(p['maximum'],True))
            if stages!=['Order'] or any(x['unit_basis']!='Session' for x in catalog if x['key'] in entries):raise ValueError('医嘱总量只核对开立环节的实际计划次数，目录计量依据须为单次治疗。')
        elif kind=='min_gap':
            obj(p,('minutes','include_planned',*(['gap_basis'] if version2 else [])));q=dict(minutes=integer(p['minutes'],1,527040),include_planned=boolean(p['include_planned']))
            if version2:
                if p['gap_basis'] not in ('StartToStart','EndToStart'):raise ValueError('须明确开始至开始或结束至下次开始的间隔口径。')
                q['gap_basis']=p['gap_basis']
        elif kind=='max_days':
            if not isinstance(p,dict) or 'maximum' not in p:raise ValueError('须明确周期内不同治疗日期上限。')
            q=period_params({k:v for k,v in p.items() if k!='maximum'},True)
            q['maximum']=integer(p['maximum'],1,10000)
            if q['time_basis']!='Service' or 'Order' in stages:raise ValueError('治疗日期上限须按实际或拟执行服务时间核验，不能使用过账日期或医嘱日期。')
        else:
            if not isinstance(p,dict):raise ValueError('规则条件无效。')
            extra={'maximum'} if kind in ('max_units','max_amount') else {'mode'}
            if kind=='max_amount':extra.add('currency')
            if version2:
                extra|={'financial_basis'} if kind in ('max_units','max_amount') else {'presence_basis'}
                if kind=='max_amount':extra.add('amount_basis')
            base={x:y for x,y in p.items() if x not in extra};q=period_params(base,version2)
            if set(p)!=set(base)|extra:raise ValueError('规则阈值字段无效。')
            if kind in ('max_units','max_amount'):q['maximum']=number(p['maximum'],True)
            if kind=='max_amount':
                if stages!=['Billing'] or q['include_planned']:raise ValueError('金额限制只用于实际计费环节，不能把计划估价当作费用。')
                currency=text(p['currency'],'币种',3)
                if not re.fullmatch('[A-Z]{3}',currency):raise ValueError('币种须匹配原生三位币种编号。')
                q['currency']=currency
            if kind=='combination':
                if len(entries)<2 or p['mode'] not in ('AllTogether','AnyPair'):raise ValueError('组合条件须明确至少两项及组合匹配方式。')
                q['mode']=p['mode']
            if version2:
                if kind in ('max_units','max_amount'):
                    required=kind=='max_amount' or any(x['unit_basis']=='InvoiceQuantity' for x in catalog if x['key'] in entries)
                    if p.get('financial_basis') not in (('GrossDebits','NetCharges') if required else ('NotApplicable',)):raise ValueError('须明确是否按正向计费或扣除原退费后的净计费统计；纯治疗计量须选不涉及财务。')
                    q['financial_basis']=p['financial_basis']
                    if kind=='max_units' and required and stages!=['Billing']:raise ValueError('原生计费数量只能在有实际发票明细的计费环节核验，不能以计划估计。')
                if kind=='max_amount':
                    if p.get('amount_basis') not in ('LineNetAmount','InsuranceAmount'):raise ValueError('须明确按原生未税净额或医保承担金额统计。')
                    q['amount_basis']=p['amount_basis']
                if kind=='combination':
                    if p.get('presence_basis') not in ('PerformedServices','GrossBilled','NetBilled'):raise ValueError('须明确按治疗发生、正向计费或净计费判断组合。')
                    q['presence_basis']=p['presence_basis']
                    if q['presence_basis']!='PerformedServices' and (stages!=['Billing'] or q['include_planned']):raise ValueError('计费组合仅在实际计费环节核对，不计入未过账计划。')
                if q['time_basis']=='Posting' and (kind=='max_units' and any(x['unit_basis']!='InvoiceQuantity' for x in catalog if x['key'] in entries) or kind=='combination' and q['presence_basis']=='PerformedServices'):raise ValueError('治疗发生数量、时长和治疗组合不能用缺失的过账时刻近似。')
        if version2:
            if kind in ('max_units','min_gap','combination') and 'Order' in stages:raise ValueError('医嘱尚无实际排程时刻，次数周期、间隔及组合应在排程、执行或计费环节核对；开立总次数另设医嘱总量条件。')
            if kind in ('max_units','order_total') and len({x['unit'] for x in catalog if x['key'] in entries})!=1:raise ValueError('同一数量上限须使用同一种明确的医保计量单位。')
        normalized=dict(key=k,title=text(row['title'],'规则名称',300),kind=kind,entries=entries,stages=stages,severity=row['severity'],params=q)
        if 'enabled' in optional:normalized['enabled']=boolean(row['enabled'])
        if 'ahead' in optional:
            if kind not in ('max_units','max_amount','max_days','order_total'):raise ValueError('仅数量、金额、医嘱次数或治疗天数上限可设置提前提醒。')
            ahead=obj(row['ahead'],('remaining',));remaining=decimal(ahead['remaining'])
            if remaining>decimal(q['maximum'],True):raise ValueError('提前提醒余量不能超过本条件的上限。')
            if kind=='max_days' and remaining!=remaining.to_integral_value():raise ValueError('治疗天数的提前提醒余量须为整数。')
            normalized['ahead']=dict(remaining=number(remaining))
        rules.append(normalized)
    result.update(catalog=catalog,rules=rules)
    if version2:
        result['excluded_items']=strings(value['excluded_items'],'经独立审核的非康复费用物料',minimum=0,maximum=1000)
        if set(result['excluded_items'])&{x['item_code'] for x in catalog}:raise ValueError('本版康复目录项目不能同时列为非康复费用排除项。')
    return result


def normalize_credential(value):
    if isinstance(value,str):
        try:value=json.loads(value)
        except (ValueError,TypeError):raise ValueError('资质核验资料不是有效JSON。') from None
    obj(value,('schema','company','practitioner','qualification_code','verification_reference','valid_from','valid_to'))
    if value['schema']!='rehab-insurance-credential-v1':raise ValueError('资质核验结构无效。')
    first,last=map(day,(value['valid_from'],value['valid_to']))
    if first>last:raise ValueError('资质有效起止日期无效。')
    return dict(schema=value['schema'],company=text(value['company'],'机构'),practitioner=text(value['practitioner'],'原生医务人员'),qualification_code=text(value['qualification_code'],'院方资质类型',100),verification_reference=text(value['verification_reference'],'实际核验档案依据',2000),valid_from=str(first),valid_to=str(last))


def period_window(params,point):
    if params['period']=='Encounter':raise ValueError('单次就诊按原生就诊标识分组，没有可推测的日历窗口。')
    point=instant(point);start=datetime.combine(point.date(),time.min)
    if params['period']=='CalendarYear':return start.replace(month=1,day=1),start.replace(year=start.year+1,month=1,day=1),False
    if params['period']=='CalendarDay':return start,start+timedelta(days=1),False
    if params['period']=='CalendarWeek':
        start-=timedelta(days=(start.weekday()-params['week_starts_on'])%7)
        return start,start+timedelta(days=7),False
    if params['period']=='CalendarMonth':
        start=start.replace(day=1)
        end=start.replace(year=start.year+1,month=1) if start.month==12 else start.replace(month=start.month+1)
        return start,end,False
    if params['period']=='RollingCalendarDays':return start-timedelta(days=params['days']-1),start+timedelta(days=1),False
    return point-timedelta(days=params['days']),point,True


def in_period(params,point,reference):
    a,b,rolling=period_window(params,reference);point=instant(point)
    return a<point<=b if rolling else a<=point<b


def event(value):
    obj(value,('id','therapy_type','item_code','care_setting','department','service_at','posting_at','sessions','minutes','quantity','amount','currency','planned','actors'))
    result={k:text(value[k],k) for k in ('id','therapy_type','item_code')}
    if value['care_setting'] not in SETTINGS:raise ValueError('服务场景无效。')
    result.update(care_setting=value['care_setting'],department=text(value['department'],'实际科室'),service_at=instant(value['service_at']),posting_at=instant(value['posting_at']) if value['posting_at'] is not None else None,planned=boolean(value['planned']),currency=text(value['currency'],'实际币种',3,True) if value['currency'] is not None else None)
    for k in ('sessions','minutes','quantity','amount'):result[k]=(time_decimal(value[k]) if k=='minutes' else decimal(value[k])) if value[k] is not None else None
    if not isinstance(value['actors'],dict) or not set(value['actors'])<=set(ROLES):raise ValueError('资质来源岗位无效。')
    actors={}
    for role,a in value['actors'].items():
        obj(a,('active','complete','qualification_codes'))
        actors[role]=dict(active=boolean(a['active']),complete=boolean(a['complete']),qualification_codes=strings(a['qualification_codes'],'已核验资质',minimum=0,maximum=100))
    result['actors']=actors
    return result


@exact_arithmetic
def evaluate(policy,facts):
    """Source facts only. Pass means no issue in configured checks, never payer approval."""
    policy=normalize_policy(policy)
    if policy['schema']=='rehab-insurance-policy-v2':
        from rehab.insurance_v2_rules import evaluate_v2
        return evaluate_v2(policy,facts)
    findings=[];applied=0
    def finding(rule,entry,status,message,**values):
        findings.append(dict(rule=rule,entry=entry,status=status,message=message,**values))
    def unknown(message,rule='source',entry=None):finding(rule,entry,'Unknown',message,severity='Block')
    try:
        obj(facts,('company','payor','jurisdiction','stage','clock','history_complete','current','history'))
        clock=instant(facts['clock']);stage=facts['stage'];complete=boolean(facts['history_complete'])
        if stage not in STAGES:raise ValueError('核验环节无效。')
        if (facts['company'],facts['payor'],facts['jurisdiction'])!=(policy['company'],policy['payor'],policy['jurisdiction']):raise ValueError('实际机构、支付方或统筹地区与政策范围不一致。')
        if clock.date()>day(policy['review_due_on']):raise ValueError('本版本已超过院方复核日期。')
        if not isinstance(facts['current'],list) or not 1<=len(facts['current'])<=1000 or not isinstance(facts['history'],list) or len(facts['history'])>10000:raise ValueError('实际服务集合无效或超过核验上限，不能抽样后判定通过。')
        current=[event(x) for x in facts['current']];history=[event(x) for x in facts['history']]
        for e in current:
            if not day(policy['valid_from'])<=e['service_at'].date()<=day(policy['valid_to']):raise ValueError('实际或计划服务日期不在本版本适用期间。')
            if e['service_at'].date()>day(policy['review_due_on']):raise ValueError('计划服务超过本版本已复核范围，须后续复核。')
            if stage in ('Execution','Billing') and (e['planned'] or e['service_at']>clock):raise ValueError('实际执行或计费不能使用未来服务或计划估计值。')
        for rows in (current,history):
            if len({x['id'] for x in rows})!=len(rows):raise ValueError('服务来源重复，须由来源层消重核对。')
        ids={x['id'] for x in current};history=[x for x in history if x['id'] not in ids]
        catalog={(x['therapy_type'],x['item_code']):x for x in policy['catalog']}
        def mapping(e):return catalog.get((e['therapy_type'],e['item_code']))
        def units(e):
            c=mapping(e)
            if c is None:return None
            n=e[{'Session':'sessions','Minute':'minutes','InvoiceQuantity':'quantity'}[c['unit_basis']]]
            return None if n is None or n<=0 else (time_fraction(n) if c['unit_basis']=='Minute' else Fraction(n))*Fraction(decimal(c['units_per_basis'],True))
        for e in current:
            c=mapping(e)
            if not c:unknown('当前治疗与收费项目没有本版本标准编码映射。','catalog',e['id'])
            elif e['care_setting'] not in c['care_settings']:finding('catalog',e['id'],'Risk','实际服务场景不在该目录项允许范围。',severity='Block')
            else:finding('catalog',e['id'],'Pass','实际治疗/收费映射及场景匹配本版本目录。',severity='Block',code_value=c['code_value'])
        work=sum(sum(1 for e in current if mapping(e) and mapping(e)['key'] in r['entries'])*(len(current)+len(history)) for r in policy['rules'] if stage in r['stages'] and r['kind'] in ('max_units','max_amount','min_gap','combination'))
        if work>500000:raise ValueError('核验集合超过在线计算预算，须完整后台核验，不能抽样判定通过。')
        for r in policy['rules']:
            if stage not in r['stages']:continue
            targets=[e for e in current if mapping(e) and mapping(e)['key'] in r['entries']]
            for e in targets:
                applied+=1;p=r['params'];kind=r['kind'];failed=False;issue=None;values={}
                if kind=='qualification':
                    for role in p['roles']:
                        a=e['actors'].get(role)
                        if a is None or not a['complete']:issue='所需岗位的原生身份或院方核验资质来源不足。';break
                        codes=set(a['qualification_codes']);required=set(p['codes'])
                        failed|=not a['active'] or not (required<=codes if p['match']=='All' else bool(required&codes))
                elif kind=='department':failed=e['department'] not in p['departments']
                else:
                    if not complete:issue='原生历史资料的当前读取范围或完整性不足，不能按零记录计算。'
                    selected=current+[x for x in history if not x['planned'] or p['include_planned']]
                    if any(mapping(x) is None for x in selected):issue='历史康复服务存在未映射项目，须核对目录与来源覆盖。'
                    selected=[x for x in selected if mapping(x) and mapping(x)['key'] in r['entries']]
                    if kind=='min_gap':
                        def distance(x):
                            d=abs(x['service_at']-e['service_at'])
                            return Decimal(d.days*86400000000+d.seconds*1000000+d.microseconds)/Decimal(60000000)
                        nearest=[distance(x) for x in selected if x['id']!=e['id']]
                        failed=bool(nearest) and min(nearest)<p['minutes']
                        values['nearest_minutes']=None if not nearest else format(Decimal(str(min(nearest))).normalize(),'f')
                    else:
                        timestamp='service_at' if p['time_basis']=='Service' else 'posting_at'
                        reference=e[timestamp]
                        if reference is None or any(x[timestamp] is None for x in selected):issue='所选时间口径缺少实际来源时间。';eligible=[]
                        else:eligible=[x for x in selected if in_period(p,x[timestamp],reference)]
                        if kind=='combination':
                            present={mapping(x)['key'] for x in eligible}
                            failed=len(present)>=2 if p['mode']=='AnyPair' else set(r['entries'])<=present
                        else:
                            amounts=[units(x) for x in eligible] if kind=='max_units' else [x['amount'] for x in eligible]
                            if any(x is None for x in amounts):issue='实际数量或金额来源不足，不能使用默认值。'
                            elif kind=='max_amount' and any(x['currency']!=p['currency'] for x in eligible):issue='原生金额币种不一致，不能自行折算。'
                            else:
                                total=sum(amounts,Fraction(0) if kind=='max_units' else Decimal(0));failed=total>decimal(p['maximum'],True)
                                display=Decimal(total.numerator)/Decimal(total.denominator) if isinstance(total,Fraction) else total
                                values.update(observed=format(display.normalize(),'f'),maximum=p['maximum'])
                if issue:unknown(issue,r['key'],e['id'])
                else:finding(r['key'],e['id'],'Risk' if failed else 'Pass',r['title']+('：触发已配置条件。' if failed else '：本次未触发已配置条件。'),severity=r['severity'],**values)
    except (ValueError,TypeError,KeyError,OverflowError) as exc:unknown(str(exc) if isinstance(exc,ValueError) else '实际来源结构无效，不能判定通过。')
    blocking=any(x['status']=='Unknown' or (x['status']=='Risk' and x['severity']=='Block') for x in findings)
    status='Blocked' if blocking else 'Risk' if any(x['status']=='Risk' for x in findings) else 'Pass' if applied else 'NotAssessed'
    return dict(status=status,findings=findings,applied_checks=applied,policy_digest=digest(policy),can_declare_compliant=status=='Pass',scope='仅核对本版本已配置条件；不代表医保结算审批、外部资质联网验证、临床授权或收费许可。')

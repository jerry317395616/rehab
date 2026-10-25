"""Explicit hospital funding classification; never an insurer approval or exemption."""
from rehab.insurance_rules import obj,day,integer,SETTINGS
from rehab.patient_portal_rules import text,canonical,digest

SCOPE='Rehab Insurance Scope'
CASE='Rehab Insurance Case'
EPISODES=('Inpatient Record','Patient Appointment','Patient Encounter')


def payload(value):
    import json
    if isinstance(value,str):
        if len(value)>500000:raise ValueError('医保适用配置过大。')
        try:value=json.loads(value)
        except (ValueError,TypeError):raise ValueError('医保适用配置无效。') from None
    return value


def dates(value,review=False):
    start,end=day(value['valid_from']),day(value['valid_to'])
    if start>end:raise ValueError('适用结束日期不能早于开始日期。')
    result=dict(valid_from=str(start),valid_to=str(end))
    if review:
        due=day(value['review_due_on'])
        if due<start:raise ValueError('复核截止日期不能早于适用开始日期。')
        result['review_due_on']=str(due)
    return result


def normalize_scope(value):
    value=payload(value);obj(value,('schema','company','title','source_reference','valid_from','valid_to','review_due_on','bindings'))
    if value['schema']!='rehab-insurance-scope-v1':raise ValueError('不支持此机构医保适用配置。')
    result=dict(schema=value['schema'],company=text(value['company'],'机构'),title=text(value['title'],'适用配置名称',300),source_reference=text(value['source_reference'],'机构适用范围的实际核对依据',2000),**dates(value,True))
    if not isinstance(value['bindings'],list) or not 0<=len(value['bindings'])<=100:raise ValueError('机构配置最多支持100项明确的支付方及统筹地区映射。')
    rows=[];seen=set()
    for raw in value['bindings']:
        obj(raw,('payor','jurisdiction','policy_anchor'))
        row={k:text(raw[k],label,200 if k=='jurisdiction' else 140) for k,label in [('payor','原生支付方'),('jurisdiction','统筹地区'),('policy_anchor','医保目录系列记录')]}
        identity=(row['payor'],row['jurisdiction'])
        if identity in seen:raise ValueError('同一支付方及统筹地区不能同时指向不同目录系列。')
        seen.add(identity);rows.append(row)
    result['bindings']=rows;return result


def normalize_case(value):
    value=payload(value);obj(value,('schema','company','patient','episode_type','episode','mode','jurisdiction','scope','insurance_policy','contract','valid_from','valid_to','reference'))
    if value['schema']!='rehab-insurance-case-v1' or value['episode_type'] not in EPISODES:raise ValueError('须绑定支持的原生就诊或住院记录。')
    if value['mode'] not in ('Insured','Self Pay'):raise ValueError('须明确医保或院方核对的自费分类。')
    result=dict(schema=value['schema'],episode_type=value['episode_type'],mode=value['mode'],**dates(value))
    for k,label,maximum in [('company','机构',140),('patient','患者',140),('episode','原生就诊记录',140),('scope','机构适用配置',140),('reference','本次实际资费分类及期间核对依据',2000)]:result[k]=text(value[k],label,maximum)
    for k,label,maximum in [('jurisdiction','统筹地区',200),('insurance_policy','原生患者保单',140),('contract','原生支付方合同',140)]:
        result[k]=text(value[k],label,maximum,blank=result['mode']=='Self Pay')
        if result['mode']=='Self Pay' and result[k]:raise ValueError('自费分类不能携带医保支付依据或统筹地区。')
    return result


def episode_key(value):return digest([value['company'],value['patient'],value['episode_type'],value['episode']])


def select_version(rows,service_on,clock_on,accepted='Published',require_review=False):
    """Do not fall back through withdrawals/expired replacements or future versions."""
    service,clock=day(service_on),day(clock_on);eligible=[];seen=set()
    for row in rows:
        if row['status'] not in (accepted,'Withdrawn'):continue
        # Withdrawing an unapproved pending draft does not revoke an older
        # approved version. Approved withdrawals retain their review evidence.
        if row['status']=='Withdrawn' and not row.get('reviewed_at'):continue
        if not row.get('reviewed_at'):raise ValueError('已审核版本缺少实际审核证据。')
        number=integer(row['version'],1,1000000000)
        if number in seen:raise ValueError('已审核版本序号不唯一，不能解析适用版本。')
        seen.add(number)
        if day(str(row['valid_from']))<=service:eligible.append(row)
    if not eligible:raise ValueError('实际服务日期没有已审核的适用版本。')
    selected=max(eligible,key=lambda r:r['version'])
    if selected['status']=='Withdrawn':raise ValueError('该服务日期的最新适用版本已停止使用，不能回退旧版。')
    if service>day(str(selected['valid_to'])):raise ValueError('该服务日期位于适用版本空档或已超过期限。')
    if require_review and (clock>day(str(selected['review_due_on'])) or service>day(str(selected['review_due_on']))):raise ValueError('本次服务超出院方已复核期间，须重新复核。')
    return selected

"""Bounded rule and interface validators; no network or database side effects."""
import hashlib
import json
from datetime import datetime


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),default=str).encode()).hexdigest()


def configuration(data):
    domain=data.get('domain');cfg=data.get('configuration') or {}
    if domain not in {'医嘱','筛查','消息','排程'} or not isinstance(cfg,dict):raise ValueError('请选择有效业务域及规则配置。')
    if any(cfg.get(k) for k in ('bypass_qualification','ignore_hard_conflicts')):raise ValueError('不可绕过资质或资源硬冲突。')
    if any(cfg.get(k) is False for k in ('require_clinical_review','require_qualification','require_capacity')):raise ValueError('临床与资源硬门禁必须保留。')
    if domain=='医嘱':
        if cfg.get('approval_mode','ClinicalConfirmation') not in ('ClinicalConfirmation','ClinicalAndCA'):
            raise ValueError('医嘱须由指定医生本人确认。')
        cfg = dict(cfg, approval_mode='ClinicalConfirmation')
        for field in ('require_verified_signature','bypass_signature'):
            cfg.pop(field, None)
    if domain=='排程':
        for key,maximum in (('max_per_day',1000),('window_days',366),('page_size',200)):
            if cfg.get(key) is not None and (type(cfg[key]) is not int or not 1<=cfg[key]<=maximum):raise ValueError('排程次数、默认天数及每页条数须为允许范围的正整数。')
        if cfg.get('hard_conflict','Block')!='Block' or cfg.get('soft_conflict','AuthorizedReason')!='AuthorizedReason':raise ValueError('硬冲突必须阻断，软偏好调整必须核验授权和说明。')
    if domain=='消息':
        if cfg.get('event_type','Rehab Alert')!='Rehab Alert':raise ValueError('请选择已接通的康复业务预警事件。')
        channels=cfg.get('channels',['In App'])
        if not isinstance(channels,list) or not channels or len(set(channels))!=len(channels) or set(channels)-{'In App','WeCom','WeChat Service Account'}:raise ValueError('消息渠道无效。')
        if 'In App' not in channels:raise ValueError('不能关闭原始站内业务待办。')
        if cfg.get('recipient_mode','Original')!='Original' or cfg.get('deduplicate') is not True or cfg.get('unknown_result','QueryFirst')!='QueryFirst':raise ValueError('消息须使用原业务接收人、原事件去重，未知结果先查询。')
    if domain=='筛查' and cfg.get('screening_content') is not None:
        from rehab.screening_rules import normalize
        normalize(cfg['screening_content'])
    return cfg


def simulate(data,cases):
    cfg=configuration(data);domain=data['domain']
    if not isinstance(cases,list) or not 1<=len(cases)<=100:raise ValueError('请提供1至100条带明确预期的测试样例。')
    results=[]
    for index,case in enumerate(cases,1):
        if not isinstance(case,dict) or not isinstance(case.get('input'),dict):raise ValueError('每个样例须包含结构化输入。')
        inp=case['input'];expected=case.get('expected')
        if expected not in {'Allow','Block','Review'}:raise ValueError('预期结果须为允许、阻断或人工复核。')
        reason='满足当前规则；仍须原生业务服务核验实际对象。'
        if domain=='医嘱' and inp.get('clinical_reviewed') is not True:actual='Block';reason='须由指定医生完成临床确认。'
        elif any(inp.get(k) is False for k in ('qualification_valid','capacity_available')) or inp.get('hard_conflict') is True:actual='Block';reason='原生硬门禁或资源硬冲突阻断。'
        elif domain=='筛查':
            from rehab.screening_rules import normalize,evaluate
            if not cfg.get('screening_content'):raise ValueError('筛查模拟须使用完整原生筛查配置。')
            if not isinstance(inp.get('facts'),dict) or not inp.get('as_of'):raise ValueError('筛查样例须包含facts原始事实及as_of核对时间，不能仅填风险通过标志。')
            at=datetime.fromisoformat(str(inp['as_of']))
            if at.tzinfo:raise ValueError('样例时间须使用站点本地时间。')
            evaluation=evaluate(normalize(cfg['screening_content']),inp['facts'],at)
            actual={'Matched':'Allow','NotMatched':'Block','Unknown':'Review'}[evaluation['state']]
            reason='；'.join(evaluation['reasons']+evaluation['missing']+evaluation['unmatched'])
        elif inp.get('excluded') is True:actual='Block';reason='命中已确认的排除条件。'
        elif domain=='排程' and inp.get('soft_conflict') is True and (inp.get('exception_authorized') is not True or not str(inp.get('reason') or '').strip()):actual='Block';reason='软冲突调整未取得独立授权或缺少说明。'
        elif domain=='排程' and cfg.get('max_per_day') and int(inp.get('count',0))>=cfg['max_per_day']:actual='Block';reason='达到本范围已审核每日次数。'
        elif domain=='消息' and inp.get('same_business_key') is True:actual='Block';reason='原事件已存在，复用既有消息与任务。'
        elif domain=='消息' and inp.get('channel_timeout') is True:actual='Review';reason='渠道结果未知，只查询原请求，不能重建任务。'
        else:actual='Allow'
        # window_days and page_size intentionally never block actual scheduling.
        results.append(dict(row=index,name=case.get('name') or f'样例{index}',input=inp,expected=expected,actual=actual,passed=expected==actual,reason=reason))
    return results


def mapping_preview(mapping,cases):
    if not isinstance(mapping,list) or not 1<=len(mapping)<=100:raise ValueError('请提供有界字段映射。')
    seen=set()
    for row in mapping:
        if not isinstance(row,dict) or not row.get('source') or not row.get('target'):raise ValueError('映射必须明确来源字段与目标字段。')
        if row['target'] in seen:raise ValueError('多个来源不得覆盖同一目标字段。')
        if row['target'] in {'signature_verified','signature_valid','signed_by','signed_at','Authorized','clinical_reviewer','reviewed_by','status','docstatus'}:raise ValueError('字段映射不得直接赋予验签、审核或业务授权状态；原系统状态请映射至source_status保留。')
        seen.add(row['target'])
    if not isinstance(cases,list) or not 1<=len(cases)<=100:raise ValueError('请提供真实协议样例和预期输出。')
    out=[]
    for index,case in enumerate(cases,1):
        if not isinstance(case,dict) or not isinstance(case.get('input'),dict) or not isinstance(case.get('expected'),dict):raise ValueError('映射样例须包含输入与预期字段对象。')
        actual={row['target']:case['input'].get(row['source']) for row in mapping}
        missing=[row['target'] for row in mapping if row.get('required',True) and actual[row['target']] in (None,'')]
        out.append(dict(row=index,name=case.get('name') or f'样例{index}',input=case['input'],expected=case['expected'],actual=actual,missing=missing,passed=not missing and actual==case['expected']))
    return out


def migration_preview(data):
    rows=data.get('source_rows')
    if not isinstance(rows,list) or not 1<=len(rows)<=500:raise ValueError('隔离验证须载入1至500条来源索引行，不允许空报告。')
    if not data.get('isolated_target') or data.get('isolated_target')=='rehab.myyr.top':raise ValueError('请选择明确的隔离验证目标，不能指向生产站点。')
    identities={};results=[]
    for index,row in enumerate(rows,1):
        if not isinstance(row,dict) or not row.get('source_id') or row.get('kind') not in {'patient','encounter','episode','document','execution','fee'}:raise ValueError('来源行须包括唯一源标识及明确对象类型。')
        key=(row['kind'],row['source_id']);errors=[]
        if key in identities:errors.append('同类型源标识重复')
        identities[key]=row
        results.append(dict(row=index,name=row['source_id'],kind=row['kind'],errors=errors,passed=False))
    for row,result in zip(rows,results):
        if row['kind']!='patient' and ('patient',row.get('patient_id')) not in identities:result['errors'].append('患者主索引关系缺失')
        if row['kind'] in {'episode','document','execution','fee'}:
            encounter=identities.get(('encounter',row.get('encounter_id')))
            if not encounter or encounter.get('patient_id')!=row.get('patient_id'):result['errors'].append('就诊关系缺失或患者不一致')
        if row['kind'] in {'document','execution','fee'}:
            episode=identities.get(('episode',row.get('episode_id')))
            if not episode or episode.get('encounter_id')!=row.get('encounter_id'):result['errors'].append('疗程关系缺失或混入其他就诊')
        if row['kind']=='document':
            if not row.get('attachment_reference'):result['errors'].append('源附件缺失')
            if not row.get('signature_reference'):result['errors'].append('原签署证据缺失')
        result['passed']=not result['errors'];result['evidence']='；'.join(result['errors']) if result['errors'] else '源标识及索引关系通过；附件内容与签名仍须原件核验'
    return results

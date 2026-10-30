"""Reviewed management-accounting allocations, never clinical or payer authority."""
from datetime import date,timedelta
from decimal import Decimal,localcontext
from rehab.patient_portal_rules import text,digest
from rehab.insurance_rules import obj,day,boolean,decimal,exact_arithmetic

POLICY='Rehab Economics Policy';CLOSE='Rehab Economics Close';EVENT='Rehab Economics Event'
TIME_DIMENSIONS={'day','week','month','year'}
DIMENSIONS=('department','therapist','therapy_type','equipment','care_setting','team','area','day','week','month','year')
COST_DIMENSIONS={'department','equipment','therapist','therapy_type'}|TIME_DIMENSIONS
DETAILED_COST_DIMENSIONS={'therapist','therapy_type'}
COST_KINDS=('Depreciation','Consumables','Maintenance','Staff','Other')


def number(v):
    if isinstance(v,(bool,float)):raise ValueError('数量须使用明确的十进制文本或整数。')
    try:d=Decimal(str(v))
    except Exception:raise ValueError('数量须为明确的十进制数。') from None
    if not d.is_finite() or abs(d)>Decimal('1e18') or d.as_tuple().exponent < -12:raise ValueError('数值超出完整精度范围。')
    return d


def n(v):
    value=format(v,'f') if v else '0'
    return value.rstrip('0').rstrip('.') if '.' in value else value


def percent(v):
    d=number(v)
    if not 0<=d<=100:raise ValueError('分摊比例须在0至100之间。')
    return n(d)


def dates(start,end):
    a,b=day(start),day(end)
    if not a<=b or (b-a).days>365:raise ValueError('查询期间须为包含首尾日且不超过366天的医院本地日期。')
    return str(a),str(b)


def normalize_policy(v):
    obj(v,('schema','company','title','valid_from','valid_to','review_due_on','reference','therapies','costs'))
    if v['schema'] not in ('rehab-economics-policy-v1','rehab-economics-policy-v2'):raise ValueError('运营核算口径版本无效。')
    a,b=dates(v['valid_from'],v['valid_to']);review=str(day(v['review_due_on']))
    if not a<=review<=b:raise ValueError('口径复核截止须位于本版适用期间内。')
    r=dict(schema=v['schema'],company=text(v['company'],'机构'),title=text(v['title'],'口径名称',200),valid_from=a,valid_to=b,review_due_on=review,reference=text(v['reference'],'院内核算依据',4000),therapies=[],costs=[])
    if not isinstance(v['therapies'],list) or not 1<=len(v['therapies'])<=500:raise ValueError('须明确1至500项原生治疗项目的核算口径。')
    seen=set()
    for x in v['therapies']:
        obj(x,('therapy_type','workload_basis','points_per_basis','equipment_percent'))
        name=text(x['therapy_type'],'原生治疗项目')
        if name in seen or x['workload_basis'] not in ('Session','Minute'):raise ValueError('项目不能重复，且须明确按实际次数或实际分钟计工作量。')
        seen.add(name);points=number(x['points_per_basis'])
        if points<0:raise ValueError('工作量积分不能为负数。')
        r['therapies'].append(dict(therapy_type=name,workload_basis=x['workload_basis'],points_per_basis=n(points),equipment_percent=percent(x['equipment_percent'])))
    if not isinstance(v['costs'],list) or len(v['costs'])>1000:raise ValueError('费用分配口径最多1000项，不能截断后审核。')
    seen=set()
    with localcontext() as ctx:
        ctx.prec=100
        for x in v['costs']:
            obj(x,('account','cost_center','cost_kind','outside_rehab','allocations','reference'))
            account=text(x['account'],'原生费用科目');center=text(x['cost_center'],'原生成本中心',140,True);key=(account,center)
            if key in seen or x['cost_kind'] not in COST_KINDS:raise ValueError('费用科目与成本中心组合不能重复，费用分类须明确。')
            seen.add(key);outside=boolean(x['outside_rehab']);allocations=[]
            if not isinstance(x['allocations'],list) or (outside and x['allocations']) or (not outside and not 1<=len(x['allocations'])<=100):raise ValueError('费用须明确分配对象，或经审核明确属于康复范围以外。')
            targets=set()
            for target in x['allocations']:
                detailed=v['schema']=='rehab-economics-policy-v2'
                obj(target,('department','equipment','therapist','therapy_type','percent') if detailed else ('department','equipment','percent'))
                department=text(target['department'],'临床科室');equipment=text(target['equipment'],'康复设备',140,True);share=percent(target['percent'])
                therapist=text(target['therapist'],'执行人员',140,True) if detailed else ''
                therapy_type=text(target['therapy_type'],'治疗项目',140,True) if detailed else ''
                if therapy_type and therapy_type not in {t['therapy_type'] for t in r['therapies']}:raise ValueError('费用归属项目须属于本版已登记的治疗项目。')
                key=(department,equipment,therapist,therapy_type)
                if number(share)<=0 or key in targets:raise ValueError('费用分配对象不能重复，比例须大于零。')
                targets.add(key);allocation=dict(department=department,equipment=equipment,percent=share)
                if detailed:allocation.update(therapist=therapist,therapy_type=therapy_type)
                allocations.append(allocation)
            if not outside and sum((number(t['percent']) for t in allocations),Decimal(0))!=100:raise ValueError('每项费用的分配比例须精确合计100%。')
            r['costs'].append(dict(account=account,cost_center=center,cost_kind=x['cost_kind'],outside_rehab=outside,allocations=allocations,reference=text(x['reference'],'费用归属或排除依据',2000)))
    return r


def normalize_close(v):
    if not isinstance(v,dict) or v.get('schema') not in ('rehab-economics-close-v1','rehab-economics-close-v2'):raise ValueError('期间核对结构版本无效。')
    detailed=v['schema']=='rehab-economics-close-v2'
    obj(v,('schema','company','starts_on','ends_on','reference','department_costs_complete','equipment_costs_complete','therapist_costs_complete','therapy_type_costs_complete') if detailed else ('schema','company','starts_on','ends_on','reference','department_costs_complete','equipment_costs_complete'))
    a,b=dates(v['starts_on'],v['ends_on'])
    if not boolean(v['department_costs_complete']):raise ValueError('须由实际财务人员明确确认本期间科室费用完整归属。')
    result=dict(schema=v['schema'],company=text(v['company'],'机构'),starts_on=a,ends_on=b,reference=text(v['reference'],'期间完整性核对依据',4000),department_costs_complete=True,equipment_costs_complete=boolean(v['equipment_costs_complete']))
    if detailed:result.update(therapist_costs_complete=boolean(v['therapist_costs_complete']),therapy_type_costs_complete=boolean(v['therapy_type_costs_complete']))
    return result


def allocation_complete(dataset,axes):
    # Unassigned public expenses are never silently treated as zero for a
    # detailed personnel or project group, even if a user attests completion.
    required=set(axes)&DETAILED_COST_DIMENSIONS
    return all(all(all(a.get(k) for k in required) for a in row.get('allocations',[])) and bool(row.get('allocations'))
               for row in dataset['costs'] if not row.get('outside_rehab')) if required else True


def request(company,starts_on,ends_on,dimensions,filters=None):
    import json
    if isinstance(dimensions,str):
        try:dimensions=json.loads(dimensions)
        except ValueError:raise ValueError('分析维度无效。') from None
    if not isinstance(dimensions,list) or not 1<=len(dimensions)<=3 or any(not isinstance(d,str) or d not in DIMENSIONS for d in dimensions) or len(set(dimensions))!=len(dimensions):raise ValueError('请选择1至3个不重复的受支持维度。')
    filters={} if filters is None else filters
    if isinstance(filters,str):
        try:filters=json.loads(filters)
        except ValueError:raise ValueError('筛选条件无效。') from None
    if not isinstance(filters,dict) or not set(filters)<=set(DIMENSIONS)-TIME_DIMENSIONS:raise ValueError('筛选条件包含未支持字段。')
    a,b=dates(starts_on,ends_on)
    return dict(company=text(company,'机构'),starts_on=a,ends_on=b,dimensions=dimensions,filters={k:text(v,'筛选值') for k,v in filters.items() if v})


def context(row,on):
    actual=day(on);iso=actual.isocalendar()
    return {k:row.get(k) or '' for k in DIMENSIONS if k not in TIME_DIMENSIONS}|dict(day=on,week=f'{iso.year:04d}-W{iso.week:02d}',month=on[:7],year=on[:4])


@exact_arithmetic
def aggregate(dataset,query,financial=False,certified=None):
    """Counts reflect actual services; credits change income, never work done.

    Financial income is posted native invoice line net in company currency.
    Costs are native GL debits less credits; repairs/capitalized amounts are
    not added again. Allocation is management accounting, not a GL write.
    """
    dimensions=query['dimensions'];filters=query['filters'];groups={};patients={};sources=[]
    requested_axes=set(dimensions)|set(filters)
    cost_supported=requested_axes<=COST_DIMENSIONS and allocation_complete(dataset,requested_axes)
    complete=not dataset['issues'];unknown_points=set();unknown_equipment=set()
    def group(values):
        if any(values.get(k)!=v for k,v in filters.items()):return None
        key=tuple(values.get(k) or '' for k in dimensions)
        if key not in groups:
            groups[key]=dict(dimensions=dict(zip(dimensions,key)),scheduled=0,accepted=0,cancelled=0,not_completed=0,planned_minutes=Decimal(0),completed=0,actual_minutes=Decimal(0),income=Decimal(0),equipment_income=Decimal(0),allocated_cost=Decimal(0),points=Decimal(0),cost_by_kind={k:Decimal(0) for k in COST_KINDS});patients[key]=set()
        return key,groups[key]
    for row in dataset['reservations']:
        match=group(context(row,row['day']))
        if not match:continue
        key,g=match;field={'Scheduled':'scheduled','Accepted':'accepted','Cancelled':'cancelled','Not Completed':'not_completed'}.get(row['status'])
        if field:g[field]+=1
        if row['status'] in ('Scheduled','Accepted'):g['planned_minutes']+=number(row['minutes'])
    for row in dataset['services']:
        if not query['starts_on']<=row['day']<=query['ends_on']:continue
        match=group(context(row,row['day']))
        if not match:continue
        key,g=match;g['completed']+=1;g['actual_minutes']+=number(row['minutes']);patients[key].add(row['patient'])
        if financial:
            rule=row.get('rule')
            if not rule:unknown_points.add(key)
            else:g['points']+=number(rule['points_per_basis'])*(number(row['minutes']) if rule['workload_basis']=='Minute' else 1)
    if financial:
        for row in dataset['charges']:
            match=group(context(row,row['day']))
            if not match:continue
            key,g=match;amount=number(row['amount']);g['income']+=amount
            if row.get('equipment'):
                if row.get('rule'):g['equipment_income']+=amount*number(row['rule']['equipment_percent'])/100
                else:unknown_equipment.add(key)
        for row in dataset['costs'] if cost_supported else []:
            if row.get('outside_rehab'):continue
            for allocation in row.get('allocations',[]):
                match=group(context(allocation,row['day']))
                if not match:continue
                key,g=match;amount=number(row['amount'])*number(allocation['percent'])/100;g['allocated_cost']+=amount;g['cost_by_kind'][row['cost_kind']]+=amount
    result=[]
    for key,g in sorted(groups.items()):
        g['patients']=len(patients[key]);g['actual_minutes']=n(g['actual_minutes']);g['planned_minutes']=n(g['planned_minutes'])
        if financial:
            equipment='equipment' in dimensions or bool(filters.get('equipment'))
            cert_axes=bool(certified and all(certified.get(axis+'_costs_complete',False) for axis in requested_axes&DETAILED_COST_DIMENSIONS))
            valid_equipment=not ('equipment' in dimensions and not g['dimensions'].get('equipment'))
            allowed=bool(complete and certified and cost_supported and cert_axes and valid_equipment and (certified['equipment_costs_complete'] if equipment else certified['department_costs_complete']) and key not in unknown_equipment)
            g['profit']=n((g['equipment_income'] if equipment else g['income'])-g['allocated_cost']) if allowed else None
            g['points']=None if key in unknown_points else n(g['points']);g['income']=n(g['income']);g['equipment_income']=None if key in unknown_equipment else n(g['equipment_income']);g['allocated_cost']=n(g['allocated_cost']) if cost_supported else None;g['cost_by_kind']={k:n(v) for k,v in g['cost_by_kind'].items()} if cost_supported else None
        else:
            for field in ('income','equipment_income','allocated_cost','cost_by_kind','points'):g.pop(field)
        result.append(g)
    if len(result)>1000:raise ValueError('完整分组超过1000项，请缩小查询范围；不能截断后导出。')
    totals=dict(completed=sum(g['completed'] for g in result),actual_minutes=n(sum((number(g['actual_minutes']) for g in result),Decimal(0))),patients=len(set().union(*patients.values())) if patients else 0,planned_minutes=n(sum((number(g['planned_minutes']) for g in result),Decimal(0))))
    if financial:
        for field in ('income','equipment_income','allocated_cost','points'):
            totals[field]=None if any(g[field] is None for g in result) or field=='allocated_cost' and not cost_supported else n(sum((number(g[field]) for g in result),Decimal(0)))
        totals['profit']=n(sum((number(g['profit']) for g in result),Decimal(0))) if result and all(g['profit'] is not None for g in result) else None
    basis='实际服务按实际开始日归期；预约分钟按与查询期间交集统计。收费按已提交原生发票过账日及本位币未税净额归期，退费只冲减收入。费用按已过账原生总账借方减贷方归期，不含期初和期间结转，不重复加计维修单或资本化金额。' if financial else '仅当前原生任务及关联治疗的授权范围；实际工作量只计身份及唯一关联已核对的已完成任务与已提交治疗，不含计划、草稿或取消的治疗。'
    if set(dimensions)&{'week','year'}:basis+='周按 ISO 周年与周数（周一至周日）；周、年分组仅含所选查询日期范围，边界分组可能不完整。'
    return dict(rows=result,totals=totals,dimensions=dimensions,source_complete=complete,issues=dataset['issues'],cost_dimensions_supported=cost_supported if financial else None,certified=bool(certified),basis=basis)

"""Transform reconciled native history, preserving service and posting domains."""
from rehab.insurance_rules import normalize_policy
from rehab.insurance_v2_rules import FACT_SCHEMA,EVENT_FIELDS


def service_occurrence(source,planned=False):
    return ('task:' if planned else 'clinical:' if source.get('source_type')=='Rehab Clinical Record' else 'session:')+source['source_name']


def assemble_facts(policy,collected,actors=None):
    p=normalize_policy(policy)
    if p['schema']!='rehab-insurance-policy-v2':raise ValueError('实际来源核验须使用明确统计口径的二版规则，请先独立审核替代版本。')
    h=collected['history'];a=collected['anchor'];records=collected['evidence']['records'];orders={r['name']:r for r in records.get('Rehab Order',[])};items={r['name']:r for r in records.get('Sales Invoice Item',[])};therapies=records.get('Therapy Type',[])
    if (h['company'],h['patient'])!=(a['company'],a['patient']) or h['company']!=p['company']:raise ValueError('原始历史、当前来源和审核规则的机构或患者不一致。')
    # Exclusions are separately reviewed in the active policy and checked
    # against the full native therapy dictionary by policy_sources. Only
    # genuinely unbound finance rows qualify; no clinical issue is resolved.
    mapped={r.get('item') for r in therapies};excluded=set()
    def safe_exclusion(name,seen=None):
        r=items.get(name);seen=set() if seen is None else seen
        if not r or name in seen or r.get('item_code') not in p['excluded_items'] or r.get('item_code') in mapped or any(r.get(k) for k in ('rehab_order','reference_dt','reference_dn')):return False
        seen.add(name)
        return not r.get('sales_invoice_item') or safe_exclusion(r['sales_invoice_item'],seen)
    for name in items:
        if safe_exclusion(name):excluded.add(name)
    resolved=[i for i in h['issues'] if i['code']=='unbound_actual_charge' and i['source_type']=='Sales Invoice Item' and i['source_name'] in excluded]
    unresolved=[i for i in h['issues'] if i not in resolved]
    def service(s,planned=False):
        e=dict.fromkeys(EVENT_FIELDS);e.update(id=s['id'],occurrence=service_occurrence(s,planned),domain='Service',therapy_type=s['therapy_type'],item_code=s['item_code'],care_setting=s['care_setting'],department=s['department'],service_at=s['starts_at'],service_precision='Exact',ends_at=s['ends_at'],planned=planned,sessions='1',minutes=s['minutes'],actors={})
        return e
    actual={s['source_name']:s for s in h['services']};source_events={service_occurrence(s):s for s in h['services']};source_events.update({service_occurrence(s,True):s for s in h['plans']});events=[service(s) for s in h['services']]+[service(s,True) for s in h['plans']]
    charges=[]
    for c in h['charges']:
        if c['source_name'] in excluded:continue
        s=actual.get(c['session'])
        if not s:continue # Its unresolved canonical issue blocks the result.
        e=service(s);e.update(id=c['id'],domain='Charge',posting_date=c['posting_date'],sessions=None,minutes=None,quantity=c['qty'],quantity_uom=c['uom'],net_amount=c['net_amount'],insurance_amount=c['insurance_coverage_amount'],currency=c['currency'],direction=c['direction']);charges.append((c,e))
    events+=[e for c,e in charges if c['docstatus']=='1']
    if a['kind']=='order':
        from rehab.insurance_rules import day
        o=collected['proposal'];e=dict.fromkeys(EVENT_FIELDS);e.update(id='order:'+a['name'],occurrence='order:'+a['name'],domain='Order',therapy_type=o['therapy_type'],item_code=next((r['item'] for r in therapies if r['name']==o['therapy_type']),None),care_setting=o['care_setting'],department=o['clinical_department'],service_at=str(max(day(o['start_date']),day(h['as_of'][:10]))),service_precision='Date',planned=True,order_sessions=str(o['sessions_planned']),actors=(actors or {}).get('order:'+a['name'],{}));current=[e];stage='Order'
    elif a['kind']=='task':
        current=[service(s,True) for s in h['plans'] if s['source_name']==a['name']];stage='Schedule'
    elif a['kind'] in ('session','clinical'):
        current=[service(s) for s in h['services'] if s['source_name']==a['name']];stage='Execution'
    else:
        parents=[r for r in records.get('Sales Invoice',[]) if r['name']==a['name']]
        if len(parents)!=1 or parents[0]['docstatus'] not in ('0','1') or parents[0]['is_return']!='0':raise ValueError('新增计费规则核验须使用实际正向发票；退费应核对原单及完整冲正图。')
        current=[e for c,e in charges if c['invoice']==a['name'] and c['direction']=='Debit' and c['docstatus'] in ('0','1')];stage='Billing'
        companions={c['session'] for c,e in charges if c['invoice']==a['name']}
        current+=[service(actual[n]) for n in sorted(companions) if n in actual]
    if not current:raise ValueError('当前来源没有可核验的有效排程、已提交实际治疗或实际康复计费明细。')
    current_orders={}
    for e in current:
        if e['domain']=='Order':current_orders[e['id']]=a['name'];continue
        s=source_events.get(e['occurrence'])
        if not s or s.get('rehab_order') not in orders:raise ValueError('当前来源没有唯一原医嘱，不能猜测适用医保或资质。')
        order=orders[s['rehab_order']];current_orders[e['id']]=order['name'];e['actors']=(actors or {}).get(e['occurrence'],{})
    return dict(facts=dict(schema=FACT_SCHEMA,company=p['company'],payor=p['payor'],jurisdiction=p['jurisdiction'],stage=stage,clock=h['as_of'],time_zone=h['time_zone'],history_complete=not unresolved,current=current,history=events),current_orders=current_orders,resolved_exclusions=resolved,unresolved_issues=unresolved,excluded_items=sorted(excluded))

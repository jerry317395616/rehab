"""Treatment quota is distinct from native billed usage and clinical approval."""
from decimal import Decimal
from rehab.insurance_coverage_rules import exact,decimal,number,balance
from rehab.insurance_posting_rules import stored

RESERVATION='Rehab Insurance Reservation'
EVENT='Rehab Insurance Reservation Event'
MAX_HOLDS=5000
TASK_FIELDS=('name','rehab_order','patient','company','therapy_type','assigned_to','starts_at','ends_at')


@exact
def quote(counters):
    balance(counters)
    # Existing structured therapy billing charges exactly one native stock unit
    # for one actual session. No guessed session/UOM conversion or FX.
    rate=decimal(counters['price_list_rate']);discount=decimal(counters['discount']);coverage=decimal(counters['coverage'])
    amount=stored(rate*(Decimal(100)-discount)/100*coverage/100)
    if amount<=0:raise ValueError('实际保障参数不能形成正数的单次医保预留金额。')
    return dict(qty='1',coverage_amount=number(amount))


@exact
def capacity(counters,holds):
    remaining=balance(counters)
    if len(holds)>MAX_HOLDS:raise ValueError('当前预留超过完整在线核对上限，不能截断后确认余额。')
    names=set();tasks=set();q=Decimal(0);a=Decimal(0)
    for r in holds:
        if not r.get('name') or r['name'] in names or not r.get('task') or r['task'] in tasks:raise ValueError('共享池存在重复或身份不完整的有效预留。')
        names.add(r['name']);tasks.add(r['task']);rq=decimal(r['qty']);ra=decimal(r['coverage_amount'])
        if rq!=1 or ra<=0:raise ValueError('单次治疗预留数量或金额无效。')
        q+=rq;a+=ra
    freeq=decimal(remaining['remaining_qty'])-q;freea=decimal(remaining['remaining_coverage_amount'])-a
    if freeq<0 or freea<0:raise ValueError('已计费与未计费预留合计超过共享保障额度，本次操作已阻止。')
    return dict(held_qty=number(q),held_coverage_amount=number(a),available_qty=number(freeq),available_coverage_amount=number(freea))


def state_transition(old,new):
    if (old,new) not in {(None,'Held'),('Released','Held'),('Held','Released'),('Held','Settled'),('Settled','Held')}:
        raise ValueError('医保预留状态转换无效。')
    return new

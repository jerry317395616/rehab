"""Exact native storage deltas; a posting receipt is not a medical policy approval."""
from decimal import Decimal,InvalidOperation,ROUND_HALF_UP
from rehab.insurance_coverage_rules import exact,decimal,number,balance
from rehab.insurance_ledger_rules import signed

RECEIPT='Rehab Insurance Posting'
COUNTERS=('status','qty','qty_invoiced','coverage_amount','coverage_amount_invoiced','coverage','discount','price_list_rate','amount','patient_payable')


@exact
def stored(value):
    if isinstance(value,bool) or not isinstance(value,(str,int,float,Decimal)):raise ValueError('原生过账数量或金额无效。')
    try:
        d=Decimal(str(value))
        if not d.is_finite() or abs(d)>=Decimal('1000000000000'):raise ValueError()
        # MariaDB native source columns are decimal(21,9). This models their
        # storage, including float artifacts from native percentage calculation.
        return d.quantize(Decimal('0.000000001'),rounding=ROUND_HALF_UP)
    except (InvalidOperation,ValueError):raise ValueError('原生过账值超出数据库可精确保存的范围。') from None


@exact
def transition(counters,delta_qty,delta_amount):
    balance(counters);q=signed(counters['qty_invoiced'])+signed(delta_qty);a=signed(counters['coverage_amount_invoiced'])+signed(delta_amount)
    if q<0 or a<0 or q>decimal(counters['qty']) or a>decimal(counters['coverage_amount']):raise ValueError('本次过账会使共享保障池超额或产生负数计费量，已阻止提交。')
    status='Approved' if q==0 else 'Partly Invoiced' if q<decimal(counters['qty']) else 'Invoiced'
    return dict(qty_invoiced=number(q),coverage_amount_invoiced=number(a),status=status)


@exact
def delta(rows,action):
    if action not in ('Submit','Cancel'):raise ValueError('保障过账动作无效。')
    sign=1 if action=='Submit' else -1
    return number(sum((signed(r['qty'])*sign for r in rows),Decimal(0))),number(sum((signed(r['insurance_coverage_amount'])*sign for r in rows),Decimal(0)))

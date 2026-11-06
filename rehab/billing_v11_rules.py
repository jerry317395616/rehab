"""Exact financial comparisons and receipt contracts; no implicit success."""
from datetime import date
from decimal import Decimal,InvalidOperation,localcontext,ROUND_HALF_UP,ROUND_HALF_EVEN,ROUND_DOWN

TERMINAL={'Posted','Reversed','Not Posted','Failed'}
def decimal(value,positive=False):
    if isinstance(value,(bool,float)) or not isinstance(value,(str,int,Decimal)):raise ValueError('数量和金额须为明确十进制值。')
    try:n=Decimal(value)
    except (InvalidOperation,ValueError):raise ValueError('数量或金额无效。') from None
    if not n.is_finite() or n<0 or n>Decimal('1000000000000') or n.as_tuple().exponent < -8 or positive and not n:raise ValueError('数量或金额超出范围。')
    return n
def number(value):return format(value,'f')
def total(qty,price):
    with localcontext() as ctx:
        ctx.prec=48;return number(decimal(qty,True)*decimal(price))
def dates(start,end):
    try:a=date.fromisoformat(start);b=date.fromisoformat(end)
    except (ValueError,TypeError):raise ValueError('请填写有效业务日期。') from None
    if a>b or (b-a).days>31:raise ValueError('对账期间须为连续且不超过31天的完整账单期间。')
    return start,end
def receipt(payload,response,operation):
    if not isinstance(response,dict):raise ValueError('外部回执格式无效。')
    state=response.get('status')
    if state not in ('Pending','Unknown','Not Posted','Failed','Posted','Reversed'):raise ValueError('外部回执结果未定义。')
    if state in TERMINAL:
        required=('provider_receipt','occurred_at','request','fee','execution','quantity','amount','currency')
        if any(response.get(k) in (None,'') for k in required):raise ValueError('最终业务回执缺少完整原请求及金额证据。')
        if any(str(response[k])!=str(payload[k]) for k in ('request','fee','execution','currency')):raise ValueError('业务回执与原请求身份不一致。')
        if decimal(response['quantity'])!=decimal(payload['quantity']) or decimal(response['amount'])!=decimal(payload['amount']):raise ValueError('业务回执数量或金额与原请求不一致。')
        if state=='Posted' and operation!='charge' or state=='Reversed' and operation!='refund':raise ValueError('回执业务方向不一致。')
        if state in ('Not Posted','Failed') and response.get('final') is not True:raise ValueError('未取得最终未入账依据，不能按明确失败处理。')
    return state
def refund_balance(original,refunds,exclude=''):
    qty=decimal(original['quantity'],True);amount=decimal(original['amount']);done=Decimal(0);pending=Decimal(0)
    for row in refunds:
        if row.get('name')==exclude or row['status'] in ('Draft','Returned','Rejected','Cancelled','Failed','Not Posted'):continue
        q=decimal(row['quantity'],True)
        if row['status']=='Reversed':done+=q
        else:pending+=q
    if done+pending>qty:raise ValueError('历史已退和在途数量超过原费用，须先核对。')
    return dict(original_quantity=number(qty),refunded=number(done),pending=number(pending),remaining=number(qty-done-pending),original_amount=number(amount))
def refund_amount(original,quantity,previous):
    mapping=original.get('mapping') or {};precision=mapping.get('amount_precision');mode=mapping.get('rounding')
    if isinstance(precision,bool) or not isinstance(precision,int) or not 0<=precision<=6 or mode not in ('HALF_UP','HALF_EVEN','DOWN'):raise ValueError('原费用缺少HIS来源的金额精度和舍入依据，不能猜测退费分摊。')
    with localcontext() as ctx:
        ctx.prec=48;qty=decimal(original['quantity'],True);amount=decimal(original['amount']);new=decimal(quantity,True)
        old_qty=sum((decimal(r['quantity'],True) for r in previous),Decimal(0));old_amount=sum((decimal(r['amount']) for r in previous),Decimal(0))
        if old_qty+new>qty or old_amount>amount:raise ValueError('既有退费或本次退费超出原费用。')
        expected=amount if old_qty+new==qty else (amount*(old_qty+new)/qty).quantize(Decimal(1).scaleb(-precision),rounding={'HALF_UP':ROUND_HALF_UP,'HALF_EVEN':ROUND_HALF_EVEN,'DOWN':ROUND_DOWN}[mode])
        value=expected-old_amount
        if value<0:raise ValueError('历史退费尾差与原费用不一致，须先核对。')
        return number(value)
def compare(local,external):
    """Preserve all lines; match only immutable fee identity, never date/project."""
    left={};right={}
    for target,rows in ((left,local),(right,external)):
        for row in rows:
            if not isinstance(row,dict) or not row.get('fee'):raise ValueError('账单缺少明确原费用标识。')
            decimal(row['quantity']);decimal(row['amount']);target.setdefault(row['fee'],[]).append(row)
    differences=[]
    for key in sorted(set(left)|set(right)):
        a=left.get(key,[]);b=right.get(key,[]);issues=[]
        if len(a)!=len(b):issues.append('Count')
        if len(a)>1 or len(b)>1:issues.append('Possible Duplicate')
        if a and b and len(a)==len(b)==1:
            if a[0]['execution']!=b[0]['execution']:issues.append('Execution')
            for field in ('quantity','amount'):
                if decimal(a[0][field])!=decimal(b[0][field]):issues.append(field.title())
            for field in ('status','currency'):
                if a[0][field]!=b[0][field]:issues.append(field.title())
        if issues:differences.append(dict(fee=key,kinds=issues,local=a,external=b))
    def totals(rows):
        out={}
        with localcontext() as ctx:
            ctx.prec=48
            for row in rows:
                currency=row['currency'];v=out.setdefault(currency,dict(quantity=Decimal(0),amount=Decimal(0)))
                sign=Decimal(-1) if row.get('kind')=='Refund' or row.get('status')=='Reversed' else Decimal(1)
                v['quantity']+=sign*decimal(row['quantity']);v['amount']+=sign*decimal(row['amount'])
        return {key:{k:number(v) for k,v in values.items()} for key,values in out.items()}
    return dict(local_count=len(local),external_count=len(external),local_totals=totals(local),external_totals=totals(external),differences=differences)

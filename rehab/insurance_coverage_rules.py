"""Exact native coverage balances and reviewed episode associations, not payer approval."""
from decimal import Decimal,InvalidOperation,Context,localcontext
from functools import wraps
import json,re
from rehab.insurance_rules import obj,day,integer
from rehab.patient_portal_rules import text,canonical,digest

LINK='Rehab Insurance Coverage Link'


def normalize_link(value):
    if isinstance(value,str):
        if len(value)>100000:raise ValueError('项目保障关联内容过大。')
        try:value=json.loads(value)
        except (ValueError,TypeError):raise ValueError('项目保障关联不是有效JSON。') from None
    obj(value,('schema','company','patient','insurance_case','therapy_type','coverage','billing_uom','currency','valid_from','valid_to','reference'))
    if value['schema']!='rehab-insurance-coverage-link-v1':raise ValueError('不支持此项目保障关联结构。')
    first,last=day(value['valid_from']),day(value['valid_to'])
    if first>last:raise ValueError('项目保障适用结束日期不能早于开始日期。')
    result=dict(schema=value['schema'],valid_from=str(first),valid_to=str(last))
    for key,label,maximum in [('company','机构',140),('patient','患者',140),('insurance_case','已核对资费分类',140),('therapy_type','原生治疗项目',140),('coverage','原生患者保障单',140),('billing_uom','原生计量单位',140),('currency','价目表币种',3),('reference','本次就诊、项目、计量及币种关联的实际核对依据',2000)]:result[key]=text(value[key],label,maximum)
    if not re.fullmatch('[A-Z]{3}',result['currency']):raise ValueError('币种须为明确的原生三位编号。')
    return result


def family(case_family,therapy_type):return digest([case_family,therapy_type])


def decimal(value):
    # Frappe Float/Currency source columns carry decimal(21,9). SQL casts to
    # CHAR preserve their actual stored values without an ORM float round-trip.
    if isinstance(value,(bool,float)) or not isinstance(value,(str,int,Decimal)):raise ValueError('须使用实际来源的精确十进制值。')
    try:
        d=Decimal(value)
        if not d.is_finite() or d<0 or d>Decimal('1000000000000'):raise ValueError()
        if d:
            p=d.as_tuple();digits=list(p.digits);exponent=p.exponent
            while digits and digits[-1]==0:digits.pop();exponent+=1
            if exponent < -9:raise ValueError()
    except (ValueError,InvalidOperation):raise ValueError('原生数量或金额无效，不能按默认值或浮点近似处理。') from None
    return d


def exact(fn):
    @wraps(fn)
    def run(*a,**kw):
        with localcontext(Context(prec=64)):return fn(*a,**kw)
    return run


def number(d):
    if not d:return '0'
    s=format(d,'f');return s.rstrip('0').rstrip('.') if '.' in s else s


@exact
def balance(value):
    obj(value,('status','qty','qty_invoiced','coverage_amount','coverage_amount_invoiced','coverage','discount','price_list_rate','amount','patient_payable'))
    if value['status'] not in ('Approved','Partly Invoiced','Invoiced'):raise ValueError('原生保障单尚未批准或已停止使用。')
    n={k:decimal(v) for k,v in value.items() if k!='status'}
    if n['qty']<=0 or not 0<n['coverage']<=100 or n['discount']>100 or n['price_list_rate']<=0:raise ValueError('原生保障的数量、比例或价目来源不完整。')
    if n['qty_invoiced']>n['qty'] or n['coverage_amount_invoiced']>n['coverage_amount']:raise ValueError('原生已计费数量或金额超过登记额度。')
    expected='Approved' if n['qty_invoiced']==0 else 'Partly Invoiced' if n['qty_invoiced']<n['qty'] else 'Invoiced'
    if value['status']!=expected:raise ValueError('原生保障状态与实际计费数量不一致，须先核对原单。')
    if n['coverage_amount']>n['amount'] or n['patient_payable']>n['amount']:raise ValueError('原生保障金额或个人支付金额超过项目金额。')
    return dict(remaining_qty=number(n['qty']-n['qty_invoiced']),remaining_coverage_amount=number(n['coverage_amount']-n['coverage_amount_invoiced']),exhausted=n['qty_invoiced']==n['qty'],
        original_qty=number(n['qty']),invoiced_qty=number(n['qty_invoiced']),original_coverage_amount=number(n['coverage_amount']),invoiced_coverage_amount=number(n['coverage_amount_invoiced']))


def mutation_fields(old_status,new_status,accepted,draft_fields):
    allowed={'Draft':{'Draft','Pending Review'},'Pending Review':{accepted,'Rejected','Withdrawn'},accepted:{'Withdrawn'}}
    if new_status not in allowed.get(old_status,set()):raise ValueError('医保审核状态转换无效。')
    result={'status'}
    if old_status=='Draft' and new_status=='Draft':result|=set(draft_fields)
    elif new_status=='Pending Review':result|={'reviewer','submitted_at'}
    elif new_status in (accepted,'Rejected'):result|={'reviewed_by','reviewed_at','review_note'}
    elif new_status=='Withdrawn':result|={'withdraw_reason'}
    return result

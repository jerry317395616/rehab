"""Exact, complete shared-pool invoice reconciliation; no clinical authorization."""
from rehab.insurance_coverage_rules import decimal,number,exact,balance
from rehab.insurance_rules import day

MAX_ROWS=5000


def signed(value):
    if isinstance(value,str) and value.startswith('-'):return -decimal(value[1:])
    if isinstance(value,int) and not isinstance(value,bool) and value<0:return -decimal(-value)
    return decimal(value)


@exact
def reconcile(context,rows):
    if not isinstance(rows,list) or len(rows)>MAX_ROWS:raise ValueError('收费来源超过在线完整核对范围，不能按部分记录计算余额。')
    native=balance(context['counters']);seen=set();originals={};returns=[];qty=decimal(0);amount=decimal(0)
    counts={str(n):0 for n in range(3)};invoices={str(n):set() for n in range(3)}
    for r in rows:
        key=r['name'];state=str(r['docstatus'])
        if not key or key in seen or state not in counts or str(r['item_docstatus'])!=state:raise ValueError('原生收费明细重复或父子提交状态矛盾。')
        seen.add(key);counts[state]+=1;invoices[state].add(r['invoice']);day(r['posting_date'])
        if (r['company'],r['patient'],r['customer'],r['item_code'],r['insurance_payor'],r['insurance_coverage'])!=(context['company'],context['patient'],context['customer'],context['item_code'],context['payor'],context['coverage']):raise ValueError('共享保障池的收费来源患者、机构、客户、项目或支付依据矛盾。')
        if r['currency']!=context['currency']:raise ValueError('收费币种与保障价目表币种不同，不能猜测汇率后对账。')
        q=signed(r['qty']);a=signed(r['insurance_coverage_amount']);net=signed(r['net_amount'])
        if (r['uom'],r['stock_uom'])!=(context['billing_uom'],context['billing_uom']) or decimal(r['conversion_factor'])!=1 or signed(r['stock_qty'])!=q:raise ValueError('收费数量并非已核对的基本单位，不能猜测保障数量换算。')
        if context['must_be_whole_number'] and q!=q.to_integral_value():raise ValueError('收费数量与保障项目整数计量要求矛盾。')
        if str(r['is_return'])=='1':
            if q>=0 or a>0 or net>0 or abs(a)>abs(net) or not r['return_against'] or not r['sales_invoice_item']:raise ValueError('退费须保留负数数量、保障金额及明确原发票明细。')
            returns.append((r,q,a))
        elif str(r['is_return'])=='0':
            if q<=0 or a<0 or net<0 or a>net or r['return_against'] or r['sales_invoice_item']:raise ValueError('正常收费明细的数量、保障金额或原单标记矛盾。')
            originals[key]=(r,q,a)
        else:raise ValueError('收费单据的退费状态不明确。')
        if state=='1':qty+=q;amount+=a
    used={}
    for r,q,a in returns:
        origin=originals.get(r['sales_invoice_item'])
        if not origin or origin[0]['invoice']!=r['return_against'] or not (str(origin[0]['docstatus'])=='1' or str(r['docstatus'])=='2' and str(origin[0]['docstatus'])=='2'):raise ValueError('退费未关联同一保障池中已提交的原正常收费明细。')
        if day(r['posting_date'])<day(origin[0]['posting_date']):raise ValueError('退费过账日期早于原收费日期。')
        if abs(q)>origin[1] or abs(a)>origin[2]:raise ValueError('单次退费超过原收费明细的数量或保障金额。')
        if str(r['docstatus'])=='1':
            old=used.setdefault(r['sales_invoice_item'],[decimal(0),decimal(0)]);old[0]-=q;old[1]-=a
            if old[0]>origin[1] or old[1]>origin[2]:raise ValueError('累计已提交退费超过原收费明细，不能被其他收费抵消。')
    maximum_qty=decimal(native['original_qty']);maximum_amount=decimal(native['original_coverage_amount'])
    if qty<0 or amount<0 or qty>maximum_qty or amount>maximum_amount:raise ValueError('实际已提交收费净数量或保障金额超过共享保障池范围。')
    nq=decimal(native['invoiced_qty']);na=decimal(native['invoiced_coverage_amount']);same=qty==nq and amount==na
    return dict(schema='rehab-insurance-ledger-v1',reconciled=same,source_complete=True,pool_key=context['coverage'],source_row_count=len(rows),
        row_counts=counts,invoice_counts={k:len(v) for k,v in invoices.items()},
        submitted_net_qty=number(qty),submitted_net_coverage_amount=number(amount),
        native_invoiced_qty=number(nq),native_invoiced_coverage_amount=number(na),
        quantity_difference=number(nq-qty),coverage_amount_difference=number(na-amount),
        reconciled_unbilled_qty=number(maximum_qty-qty) if same else None,reconciled_unbilled_coverage_amount=number(maximum_amount-amount) if same else None,
        clinical_execution_authorized=False,billing_authorized=False,insurance_rule_check_performed=False,quota_reserved=False)

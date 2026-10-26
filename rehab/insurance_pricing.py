"""Native fixed-contract pricing with one monetary representation through posting."""
import inspect
import json
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal,localcontext,Context
import frappe
from frappe.utils import flt,rounded
from rehab.insurance_coverage_rules import exact,decimal,number
from rehab.insurance_posting_rules import stored
from rehab.patient_portal_rules import digest

ROW=('qty','price_list_rate','rate','discount_percentage','discount_amount','amount','net_amount','coverage_percentage','coverage_rate','coverage_qty','insurance_coverage_amount')
MONEY=('price_list_rate','rate','discount_amount','amount','net_amount','insurance_coverage_amount')
HEADER=('net_total','base_net_total','grand_total','base_grand_total','rounded_total','base_rounded_total','rounding_adjustment','base_rounding_adjustment','total_taxes_and_charges','total_insurance_coverage_amount')
_scope=ContextVar('rehab_invoice_pricing_scope',default=None)


@contextmanager
def pricing_scope(document):
    current=_scope.get()
    if current and current['document'] is document:
        yield;return
    token=_scope.set(dict(document=document,return_plan=None))
    try:yield
    finally:_scope.reset(token)


def value(v):return number(stored(v or 0))


def _field_basis(dt,fields):
    """Reject stale native metadata instead of silently calculating in two modes."""
    meta=frappe.get_meta(dt);result={}
    for name in fields:
        df=meta.get_field(name)
        if not df:frappe.throw('原生计价字段结构已变化，须更新适配后使用。')
        records=frappe.db.sql('select `fieldtype`,`options`,`precision` from tabDocField where parent=%s and fieldname=%s lock in share mode',(dt,name),as_dict=True)
        records+=frappe.db.sql('select `fieldtype`,`options`,`precision` from `tabCustom Field` where dt=%s and fieldname=%s lock in share mode',(dt,name),as_dict=True)
        if len(records)!=1:frappe.throw('原生计价字段来源不唯一，不能确认舍入规则。')
        basis=dict(records[0]);overrides=frappe.db.sql("select property,value from `tabProperty Setter` where doc_type=%s and field_name=%s and doctype_or_field='DocField' and property in ('fieldtype','options','precision') order by name lock in share mode",(dt,name),as_dict=True)
        seen=set()
        for row in overrides:
            if row.property in seen:frappe.throw('原生计价字段存在重复覆盖，须先核对。')
            seen.add(row.property);basis[row.property]=row.value
        normalized={k:str(v or '') for k,v in basis.items()}
        if normalized!={k:str(df.get(k) or '') for k in basis}:frappe.throw('原生计价字段缓存与当前设置不一致，请刷新事务及配置缓存后重试。')
        result[name]=normalized
    return result


def _settings():
    keys=('currency_precision','float_precision','number_format')
    rows=frappe.db.sql('select defkey,defvalue from tabDefaultValue where parent=%s and defkey in %s order by defkey,name lock in share mode',('__default',keys),as_dict=True)
    settings={k:None for k in keys}
    for k in keys:
        selected=[r.defvalue for r in rows if r.defkey==k]
        if len(selected)>1:frappe.throw('原生全局计价精度设置不唯一。')
        settings[k]=selected[0] if selected else None
        if str(settings[k] or '')!=str(frappe.db.get_default(k) or ''):frappe.throw('原生计价精度缓存与当前设置不一致，请刷新后重试。')
    keys=('rounding_method','use_number_format_from_currency')
    rows=frappe.db.sql('select field,value from tabSingles where doctype=%s and field in %s order by field lock in share mode',('System Settings',keys),as_dict=True)
    for k in keys:
        selected=[r.value for r in rows if r.field==k]
        if len(selected)>1:frappe.throw('原生舍入设置不唯一。')
        actual=selected[0] if selected else None;cached=frappe.get_system_settings(k)
        if k=='use_number_format_from_currency':actual=str(int(actual or 0));cached=str(int(cached or 0))
        if str(actual or '')!=str(cached or ''):frappe.throw('原生舍入缓存与当前设置不一致，请刷新后重试。')
        settings[k]=actual
    settings['effective_rounding_method']=settings['rounding_method'] or "Banker's Rounding (legacy)"
    return settings


def environment(doc,row):
    settings=_settings();precisions={k:row.precision(k) for k in MONEY}
    if any(isinstance(v,bool) or not isinstance(v,int) or not 0<=v<=9 for v in precisions.values()):frappe.throw('原生计价精度超出精确存储范围。')
    header_precisions={k:doc.precision(k) for k in ('total_insurance_coverage_amount','patient_payable_amount')}
    account=frappe.get_doc(dict(doctype='Journal Entry Account',account_currency=doc.currency))
    ledger=frappe.get_doc(dict(doctype='GL Entry',company=doc.company,account_currency=doc.currency))
    posting_precisions={**{'journal_'+k:account.precision(k) for k in ('debit_in_account_currency','credit_in_account_currency')},**{'ledger_'+k:ledger.precision(k) for k in ('debit','credit')}}
    if any(v is None or v<precisions['insurance_coverage_amount'] for v in [*header_precisions.values(),*posting_precisions.values()]):frappe.throw('原生保险明细、合计与财务凭证的精度不兼容，不能预留或过账。')
    from erpnext.controllers.taxes_and_totals import calculate_taxes_and_totals
    from healthcare.healthcare.custom_doctype.sales_invoice import SalesInvoiceMixin
    native_digest=digest([inspect.getsource(fn).replace('\r\n','\n') for fn in (calculate_taxes_and_totals.calculate_item_rate,calculate_taxes_and_totals.calculate_item_values,SalesInvoiceMixin.calculate_patient_insurance_coverage,flt,rounded,native_quote)])
    fields=dict(invoice_item=_field_basis('Sales Invoice Item',ROW),invoice=_field_basis('Sales Invoice',('total_insurance_coverage_amount','patient_payable_amount')),journal=_field_basis('Journal Entry Account',('debit_in_account_currency','credit_in_account_currency')),ledger=_field_basis('GL Entry',('debit','credit')))
    return dict(schema='rehab-native-pricing-environment-v1',settings=settings,precisions=precisions,header_precisions=header_precisions,posting_precisions=posting_precisions,field_basis=fields,native_code_digest=native_digest)


@exact
def native_quote(source,billing_uom,currency):
    """Never inserts an invoice, runs clinical validation, or creates GL entries."""
    if not billing_uom or not currency:frappe.throw('计价缺少实际单位或币种。')
    current_currency=frappe.db.sql('select default_currency from tabCompany where name=%s lock in share mode',(source['company'],))
    if len(current_currency)!=1 or current_currency[0][0]!=currency:frappe.throw('康复保险计价尚无已核对的外币换算适配。')
    row=dict(item_code=source['item_code'],qty=1,stock_qty=1,uom=billing_uom,stock_uom=billing_uom,conversion_factor=1,price_list_rate=source['price_list_rate'],rate=0,discount_percentage=source['discount'],coverage_percentage=source['coverage'],coverage_rate=source['price_list_rate'],coverage_qty=source['qty'],insurance_coverage=source.get('name'),insurance_payor=source['insurance_payor'])
    d=frappe.get_doc(dict(doctype='Sales Invoice',company=source['company'],patient=source['patient'],currency=currency,conversion_rate=1,price_list_currency=currency,plc_conversion_rate=1,selling_price_list=source['price_list'],ignore_pricing_rule=1,items=[row]))
    d.calculate_taxes_and_totals();d.calculate_patient_insurance_coverage();r=d.items[0];env=environment(d,r)
    r.insurance_coverage_amount=flt(r.insurance_coverage_amount,r.precision('insurance_coverage_amount'))
    if stored(r.amount)<=0 or stored(r.insurance_coverage_amount)<=0:frappe.throw('按原生精度计算后，单次收费或保险承担金额不是正数。')
    return dict(schema='rehab-native-contract-price-v1',company=source['company'],currency=currency,billing_uom=billing_uom,item_code=source['item_code'],price_list=source['price_list'],insurance_payor=source['insurance_payor'],coverage=source.get('name'),row={k:value(r.get(k)) for k in ROW},environment=env,medical_policy_authorized=False,clinical_execution_authorized=False)


@exact
def normalize_new_coverage(d):
    old=d.get_doc_before_save()
    if old and old.docstatus==1:return
    if d.mode_of_approval!='Automatic' or d.status!='Approved' or not d.item_code:return
    if not frappe.db.sql('select name from `tabTherapy Type` where item=%s limit 1 lock in share mode',(d.item_code,)):return
    rows=frappe.db.sql('select currency from `tabPrice List` where name=%s lock in share mode',(d.price_list,))
    company=frappe.db.sql('select default_currency from tabCompany where name=%s lock in share mode',(d.company,))
    if len(rows)!=1 or len(company)!=1 or rows[0][0]!=company[0][0]:return
    uom=frappe.db.sql('select stock_uom from tabItem where name=%s lock in share mode',(d.item_code,))
    if len(uom)!=1:frappe.throw('原生保障单缺少实际计价单位。')
    source={k:str(d.get(k)) if d.get(k) is not None else None for k in ('name','company','patient','item_code','price_list','insurance_payor','price_list_rate','discount','coverage','qty')}
    q=native_quote(source,uom[0][0],rows[0][0]);rate=q['row'];money_precision=q['environment']['precisions']['insurance_coverage_amount']
    for k in ('discount_amount','amount','coverage_amount','patient_payable'):
        if d.precision(k)<money_precision:frappe.throw('原生保障金额精度不能完整保存实际收费金额，须先核对配置。')
    qty=decimal(source['qty'])
    d.price_list_rate=rate['price_list_rate'];d.discount=rate['discount_percentage']
    d.discount_amount=flt(decimal(rate['discount_amount'])*qty,d.precision('discount_amount'))
    d.amount=flt(decimal(rate['amount'])*qty,d.precision('amount'))
    d.coverage_amount=flt(decimal(rate['insurance_coverage_amount'])*qty,d.precision('coverage_amount'))
    d.patient_payable=flt(stored(d.amount)-stored(d.coverage_amount),d.precision('patient_payable'))


def _managed_invoice(d):
    from rehab.insurance_posting import managed
    return any(r.get('insurance_coverage') and managed(r.insurance_coverage) for r in d.get('items') or [])


@exact
def canonical_money(d,method=None):
    if not _managed_invoice(d):return
    # One invoice has one insurance total and one native currency. All insured
    # rows in a mixed rehab invoice must be representable by its actual JEs.
    context=_scope.get();plan=context['return_plan'] if context and context['document'] is d else None
    for r in d.items:
        if not r.get('insurance_coverage'):continue
        env=environment(d,r)
        allocated=plan['rows'].get(id(r)) if plan else None
        if allocated:
            if min(env['precisions']['insurance_coverage_amount'],*env['header_precisions'].values(),*env['posting_precisions'].values())<plan['precision']:frappe.throw('当前财务精度不能完整冲回原票据金额，须先核对历史精度。')
            if stored(r.amount)!=-stored(allocated['amount']) or stored(r.net_amount)!=-stored(allocated['amount']):frappe.throw('原生计算未能精确表达本次退费分摊，不能近似冲销。')
            r.insurance_coverage_amount=-stored(allocated['insurance'])
        else:r.insurance_coverage_amount=flt(r.insurance_coverage_amount,r.precision('insurance_coverage_amount'))
    if plan:
        if d.get('is_pos') or d.get('payments') or stored(d.get('paid_amount') or 0):frappe.throw('本退费分摊仅适用于原生应收结算，现金收付须按真实凭证另行办理。')
        target=-stored(plan['cash'])
        if plan['cash_rounding_enabled']:
            d.disable_rounded_total=0;d.rounded_total=target;d.base_rounded_total=target
            d.rounding_adjustment=target-stored(d.grand_total);d.base_rounding_adjustment=d.rounding_adjustment
        else:
            d.disable_rounded_total=1
            if stored(d.grand_total)!=target:frappe.throw('原票据未启用整单舍入，当前退费不能产生额外尾差。')
        d.outstanding_amount=target
        d.set_total_in_words()
    total=sum((stored(r.get('insurance_coverage_amount')) for r in d.items if r.get('insurance_coverage')),stored(0))
    d.total_insurance_coverage_amount=flt(total,d.precision('total_insurance_coverage_amount'))
    d.patient_payable_amount=flt(stored(d.outstanding_amount)-stored(d.total_insurance_coverage_amount),d.precision('patient_payable_amount'))


def verify_hold_pricing(d,source):
    content=json.loads(d.content_json);saved=content.get('pricing')
    if not saved:frappe.throw('本任务的旧预留未封存原生计价依据，须保留历史并重新核对。')
    current=native_quote(source,d.billing_uom,d.currency)
    if digest(saved)!=digest(current):frappe.throw('原生计价、精度或舍入依据已变化，不能沿用旧预留。')
    return saved


def validate_reserved_prices(d,method=None):
    if d.get('is_return'):return
    from rehab.insurance_reservation import by_task,raw_pool
    for row in d.get('items') or []:
        if row.get('reference_dt')!='Therapy Session' or not row.get('reference_dn'):continue
        tasks=frappe.db.sql('select rehab_treatment_task from `tabTherapy Session` where name=%s lock in share mode',(row.reference_dn,))
        r=by_task(tasks[0][0]) if tasks and tasks[0][0] else None
        if not r:continue
        saved=verify_hold_pricing(r,raw_pool(r.coverage))
        if d.currency!=saved['currency'] or d.selling_price_list!=saved['price_list'] or row.item_code!=saved['item_code'] or row.uom!=saved['billing_uom'] or row.stock_uom!=saved['billing_uom'] or stored(row.conversion_factor)!=1:frappe.throw('实际收费未沿用预留的项目、价目表、币种或单位。')
        if d.get('taxes') or stored(d.get('discount_amount') or 0) or stored(d.get('additional_discount_percentage') or 0):frappe.throw('本预留尚无额外税费或整单折扣的已核对报价，不能在收费时追加或改写。')
        if any(stored(row.get(k))!=stored(saved['row'][k]) for k in ROW):frappe.throw('实际收费的价格、折扣、金额或保障比例与预留计价不一致，请按已核对预留建立收费。')


def posting_prices(document):
    result=[]
    for r in document.items:
        if r.get('insurance_coverage'):result.append(dict(line=r.name,amount=value(r.insurance_coverage_amount),money_precision=r.precision('insurance_coverage_amount'),row={k:value(r.get(k)) for k in ROW},environment=environment(document,r)))
    context=_scope.get();plan=context['return_plan'] if context and context['document'] is document else None
    allocation=dict(original=plan['original'],original_pricing_digest=plan['source_digest'],precision=plan['precision'],cash=plan['cash'],rows=list(plan['rows'].values())) if plan else None
    return dict(schema='rehab-native-invoice-prices-v2',header={k:value(document.get(k)) for k in HEADER},cash_rounding_enabled=not bool(document.get('disable_rounded_total')),lines=result,refund_allocation=allocation)


def _original_pricing(original):
    from rehab.insurance_posting_rules import RECEIPT
    from rehab.insurance_sources import own_fields,deny
    from rehab.protocol_permissions import fields_allowed
    from frappe.model import get_permitted_fields
    required={'name','payload_json','payload_digest','invoice','action'}
    child=set(get_permitted_fields('Sales Invoice Item',parenttype='Sales Invoice',user=frappe.session.user,permission_type='read'))
    if not own_fields(RECEIPT,required) or not set(ROW).issubset(child) or not fields_allowed('Sales Invoice',set(HEADER)|{'items','disable_rounded_total'}):deny('退费分摊须具备原票据实际金额、计价明细及回执的完整读取权限。')
    receipts=frappe.get_all(RECEIPT,filters={'invoice':original.name,'action':'Submit'},fields=['payload_json','payload_digest'],limit_page_length=501)
    if len(receipts)>500:frappe.throw('原票据回执超出完整核对范围。')
    found=[]
    from rehab.patient_portal_rules import canonical
    for row in receipts:
        payload=json.loads(row.payload_json)
        if digest(payload)!=row.payload_digest or canonical(payload)!=row.payload_json:frappe.throw('原收费回执的冻结摘要不一致。')
        pricing=payload.get('pricing')
        if pricing and pricing.get('schema')=='rehab-native-invoice-prices-v2':found.append(pricing)
    if not found:return None
    if len({digest(p) for p in found})!=1:frappe.throw('原票据计价回执不一致，须由财务核对。')
    pricing=found[0]
    if pricing['header']!={k:value(original.get(k)) for k in HEADER} or pricing['cash_rounding_enabled']!=not_rounding_disabled(original):frappe.throw('原票据的当前实际金额与冻结计价回执不一致。')
    items={r.name:r for r in original.items}
    for row in pricing['lines']:
        if row['line'] not in items or row['row']!={k:value(items[row['line']].get(k)) for k in ROW}:frappe.throw('原收费明细已经变化，不能按旧回执分摊。')
    return pricing


def not_rounding_disabled(document):return not bool(document.get('disable_rounded_total'))


@exact
def prepare_return_prices(d,method=None):
    """Allocate native money cumulatively; final credit takes the exact remainder.

    Applies to a source-proven single insured service with no tax/POS/additional
    discount. The native ERP calculates effective return rates and normal GL;
    its original invoice rounding is allocated rather than repeated per credit.
    """
    context=_scope.get()
    if not context or context['document'] is not d or not d.get('is_return') or not _managed_invoice(d):return
    context['return_plan']=None
    from rehab.guards import validate_sales_invoice,_read
    from rehab.assessment_api import _visible_link
    validate_sales_invoice(d);original=_read('Sales Invoice',d.return_against)
    pricing=_original_pricing(original)
    if not pricing or len(original.items)!=1 or len(pricing['lines'])!=1:return
    if original.get('taxes') or original.get('is_pos') or stored(original.get('discount_amount') or 0) or stored(original.get('additional_discount_percentage') or 0):return
    if d.get('taxes') or stored(d.get('discount_amount') or 0) or stored(d.get('additional_discount_percentage') or 0):frappe.throw('不能在已冻结的原单退费分摊中追加税费或整单折扣。')
    source=original.items[0];frozen=pricing['lines'][0]
    if not source.get('insurance_coverage') or frozen['line']!=source.name:return
    if any(r.get('sales_invoice_item')!=source.name or r.get('insurance_coverage')!=source.insurance_coverage for r in d.items):frappe.throw('本次退费包含未归属原收费明细的项目，不能分摊原单。')
    if original.currency!=d.currency or stored(original.conversion_rate)!=1 or stored(d.conversion_rate)!=1:frappe.throw('本退费分摊尚无已核对的外币适配。')
    rows=frappe.db.sql("select i.parent,cast(i.qty as char) as qty,cast(i.amount as char) as amount,cast(i.insurance_coverage_amount as char) as insurance,p.disable_rounded_total,cast(p.grand_total as char) as grand_total,cast(p.rounded_total as char) as rounded_total from `tabSales Invoice Item` i join `tabSales Invoice` p on p.name=i.parent where i.sales_invoice_item=%s and p.return_against=%s and p.is_return=1 and p.docstatus=1 and i.docstatus=1 and p.name!=%s order by i.parent,i.name limit 5001 for update nowait",(source.name,original.name,d.name or ''),as_dict=True)
    if len(rows)>5000:frappe.throw('原单已过账退费超出完整在线核对范围。')
    if any(not _visible_link('Sales Invoice',r.parent) for r in rows):frappe.throw('不能读取完整的原单退费历史，不能把隐藏退费当作零。',frappe.PermissionError)
    precision=int(frozen['money_precision']);method=frozen['environment']['settings']['effective_rounding_method']
    prior_qty=-sum((stored(r.qty) for r in rows),stored(0));prior_amount=-sum((stored(r.amount) for r in rows),stored(0));prior_insurance=-sum((stored(r.insurance) for r in rows),stored(0))
    parents={r.parent:r for r in rows};prior_cash=-sum((stored(r.grand_total if r.disable_rounded_total else r.rounded_total) for r in parents.values()),stored(0))
    total_qty=stored(source.qty);total_amount=stored(source.amount);total_insurance=stored(source.insurance_coverage_amount);total_cash=stored(original.rounded_total if pricing['cash_rounding_enabled'] else original.grand_total)
    def allocated(total,already,quantity):
        if total_qty<=0 or already<0 or already>total or quantity<0 or quantity>total_qty:frappe.throw('原票据的已退数量或金额超过完整来源，不能继续退费。')
        target=total if quantity==total_qty else stored(flt(total*quantity/total_qty,precision,rounding_method=method))
        if target<already or target>total:frappe.throw('本次退费不能按剩余金额完成分摊。')
        return target-already
    plan={};base_qty=prior_qty
    with localcontext(Context(prec=64)):
        for row in d.items:
            qty=-stored(row.qty)
            if qty<=0:frappe.throw('按原收费数量退费时，须提供真实的正数退费数量。')
            base_qty+=qty
            a=allocated(total_amount,prior_amount,base_qty);b=allocated(total_insurance,prior_insurance,base_qty)
            if a<=0 or b<=0:frappe.throw('本次分摊未形成可过账的正数金额，请合并本次退费数量。')
            plan[id(row)]=dict(original_line=source.name,qty=number(qty),amount=number(a),insurance=number(b))
            # Native return validation still forbids a rate above the original.
            # Keep the original rate when its normal rounding represents the
            # target; otherwise use the lower effective rate. canonical_money
            # must prove the ERP actually calculated the exact allocated amount.
            row.rate=number(min(stored(source.rate),a/qty));row.discount_percentage=0;row.discount_amount=0
            prior_amount+=a;prior_insurance+=b
        cash=allocated(total_cash,prior_cash,base_qty)
    context['return_plan']=dict(original=original.name,source_digest=digest(pricing),precision=precision,cash=number(cash),rows=plan,cash_rounding_enabled=pricing['cash_rounding_enabled'])

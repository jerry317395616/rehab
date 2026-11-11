"""Transaction-bound native invoice accounting for shared rehabilitation coverage pools."""
from contextvars import ContextVar
from dataclasses import dataclass,field
import uuid
import frappe
from frappe.exceptions import QueryTimeoutError,QueryDeadlockError
from frappe.utils import now_datetime
from rehab.insurance_coverage_sources import read_native,visible_current
from rehab.insurance_ledger_sources import read_pool,CHILD
from rehab.protocol_permissions import fields_allowed
from frappe.model import get_permitted_fields
from rehab.insurance_posting_rules import RECEIPT,COUNTERS,stored,transition,delta,number
from rehab.patient_portal_rules import canonical,digest
from rehab.protocol_api import checked
from rehab.insurance_coverage_rules import exact
from rehab.screening_rules import screening_operation

_scope=ContextVar('rehab_insurance_posting',default=None)
cancel_reason=ContextVar('rehab_insurance_cancel_reason',default=None)
ROW_FIELDS=(CHILD-{'parent','parenttype','parentfield','docstatus'})|{'idx','reference_dt','reference_dn','rehab_order'}
NUMBERS={'qty','stock_qty','conversion_factor','net_amount','insurance_coverage_amount'}
HEADER_FIELDS=('name','company','patient','customer','currency','is_return','return_against','posting_date','docstatus')


def managed(name):
    rows=frappe.db.sql('select item_code from `tabPatient Insurance Coverage` where name=%s lock in share mode',(name,))
    if not rows:return False
    from rehab.charge_billing import extra_item_codes
    return bool(extra_item_codes([rows[0][0]]) or frappe.db.sql('select name from `tabTherapy Type` where item=%s limit 1 lock in share mode',(rows[0][0],)) or frappe.db.sql('select name from `tabRehab Insurance Coverage Link` where coverage=%s limit 1 lock in share mode',(name,)) or frappe.db.sql(f'select name from `tab{RECEIPT}` where coverage=%s limit 1 lock in share mode',(name,)))


def facts(name,current=True):
    suffix=' for update nowait' if current else ''
    headers=frappe.db.sql('select '+','.join('`'+k+'`' for k in HEADER_FIELDS)+' from `tabSales Invoice` where name=%s'+suffix,(name,),as_dict=True)
    if len(headers)!=1:frappe.throw('保障过账缺少真实已保存发票。')
    select=','.join(('cast(`'+k+'` as char)' if k in NUMBERS else '`'+k+'`')+' as `'+k+'`' for k in sorted(ROW_FIELDS))
    rows=frappe.db.sql('select '+select+' from `tabSales Invoice Item` where parent=%s and parenttype=%s and parentfield=%s order by idx,name'+suffix,(name,'Sales Invoice','items'),as_dict=True)
    return {k:str(v) if v is not None else None for k,v in headers[0].items()},[{k:str(v) if v is not None else None for k,v in r.items()} for r in rows]


@dataclass
class Posting:
    document:object
    action:str
    prepared:bool=False
    header:dict=field(default_factory=dict)
    rows:list=field(default_factory=list)
    queue:list=field(default_factory=list)
    consumed:list=field(default_factory=list)
    pools:dict=field(default_factory=dict)


def prepare(ctx):
    if ctx.prepared:return
    ctx.header,ctx.rows=facts(ctx.document.name)
    expected='1' if ctx.action=='Submit' else '2'
    if ctx.header['docstatus']!=expected:frappe.throw('保障过账动作与实际发票提交状态不一致。')
    candidates=sorted({r['insurance_coverage'] for r in ctx.rows if r['insurance_coverage']})
    for name in candidates:frappe.db.sql('select name from `tabPatient Insurance Coverage` where name=%s for update nowait',(name,))
    names=[name for name in candidates if managed(name)]
    if names:
        if not fields_allowed('Company',{'name','default_currency'}) or not visible_current('Company',ctx.header['company']):frappe.throw('没有实际机构币种来源的读取权限。',frappe.PermissionError)
        currency=frappe.db.sql('select default_currency from tabCompany where name=%s lock in share mode',(ctx.header['company'],))[0][0]
        if currency!=ctx.header['currency']:frappe.throw('康复保险过账尚无已核对的外币转账换算来源，不能自动记账。')
    for name in names:
        source=read_native('Patient Insurance Coverage',name,current=True)
        item=read_native('Item',source['item_code'],current=True)
        if not source['price_list']:frappe.throw('保障单缺少实际销售价目表币种，不能过账。')
        price=read_native('Price List',source['price_list'],current=True)
        value=dict(coverage=name,company=source['company'],patient=source['patient'],billing_uom=item['stock_uom'],currency=price['currency'])
        # Native callbacks run after the invoice status is written. Reconstruct
        # only this invoice's pre-effect state while retaining all other current
        # source rows, including changes committed after an RR snapshot began.
        before,evidence=read_pool(value,current=True,invoice_state=(ctx.document.name,0 if ctx.action=='Submit' else 1))
        if not before['reconciled']:frappe.throw('保障池原生计数与完整收费台账不一致，须先核对，不能继续过账。')
        selected=[r for r in ctx.rows if r['insurance_coverage']==name];q,a=checked(delta,selected,ctx.action)
        after=checked(transition,{k:source[k] for k in COUNTERS},q,a)
        ctx.pools[name]=dict(value=value,before={k:source[k] for k in COUNTERS},expected=after,delta_qty=q,delta_amount=a,before_ledger_digest=digest([before,evidence]))
    ctx.queue=[r for r in ctx.rows if r['insurance_coverage'] in ctx.pools]
    from rehab.insurance_reservation import prepare_posting
    prepare_posting(ctx)
    ctx.prepared=True


@exact
def update(coverage,qty,amount):
    ctx=_scope.get()
    if not ctx:frappe.throw('康复保障计数仅能随真实发票提交、退费或取消事务更新，不能直接增减。',frappe.PermissionError)
    prepare(ctx)
    index=len(ctx.consumed)
    if index>=len(ctx.queue):frappe.throw('原生保障回调重复或未纳入实际发票计划。')
    row=ctx.queue[index];sign=1 if ctx.action=='Submit' else -1
    if row['insurance_coverage']!=coverage.name:frappe.throw('原生保障回调顺序或来源保障单不一致。')
    q=stored(row['qty'])*sign;a=stored(row['insurance_coverage_amount'])*sign
    if checked(stored,qty)!=q or checked(stored,amount)!=a:frappe.throw('原生回调数量、金额与数据库实际发票明细不一致。')
    current=read_native('Patient Insurance Coverage',coverage.name,current=True)
    changed=checked(transition,{k:current[k] for k in COUNTERS},number(q),number(a))
    # Native ORM instances may contain an old snapshot. Only this locking/current
    # SQL source and exact saved invoice values participate in the increment.
    coverage.db_set(changed)
    journal=insurance_transfer(ctx.document.name,row['name'],ctx.header['company'],(1,) if ctx.action=='Submit' else (2,),expected_amount=row['insurance_coverage_amount'] if ctx.action=='Submit' else None)
    ctx.consumed.append(dict(row=row['name'],coverage=coverage.name,delta_qty=number(q),delta_amount=number(a),journal_entry=journal))


@exact
def insurance_transfer(invoice,line,company,states,expected_amount=None):
    needed={'name','company','docstatus','accounts'}
    child={'parent','reference_type','reference_name','reference_detail_no','debit_in_account_currency','credit_in_account_currency'}
    allowed=set(get_permitted_fields('Journal Entry Account',parenttype='Journal Entry',user=frappe.session.user,permission_type='read'))
    if not fields_allowed('Journal Entry',needed) or not child.issubset(allowed):frappe.throw('保障过账须能核对实际保险转账凭证及明细。',frappe.PermissionError)
    found=frappe.db.sql('select distinct a.parent from `tabJournal Entry Account` a join `tabJournal Entry` p on p.name=a.parent where p.company=%s and p.docstatus in %s and a.reference_type=%s and a.reference_name=%s and a.reference_detail_no=%s for update nowait',(company,tuple(states),'Sales Invoice',invoice,line))
    if len(found)!=1 or not visible_current('Journal Entry',found[0][0]):frappe.throw('实际保险转账凭证缺失、不唯一或当前不可读。')
    if expected_amount is not None:
        amounts=frappe.db.sql('select cast(debit_in_account_currency as char),cast(credit_in_account_currency as char) from `tabJournal Entry Account` where parent=%s and reference_type=%s and reference_name=%s and reference_detail_no=%s for update nowait',(found[0][0],'Sales Invoice',invoice,line))
        if len(amounts)!=1 or checked(stored,amounts[0][1])-checked(stored,amounts[0][0])!=checked(stored,expected_amount):frappe.throw('保险明细金额与实际保险转账不一致，整笔过账已回滚。')
    return found[0][0]


def finish(ctx):
    prepare(ctx)
    if not ctx.pools:return
    header,rows=facts(ctx.document.name)
    if header!=ctx.header or rows!=ctx.rows or len(ctx.consumed)!=len(ctx.queue):frappe.throw('保障事务未完整执行，或实际发票依据在原生回调后发生变化。')
    results=[]
    for name,pool in sorted(ctx.pools.items()):
        current=read_native('Patient Insurance Coverage',name,current=True)
        if any(current[k]!=str(v) and (k=='status' or checked(stored,current[k])!=checked(stored,v)) for k,v in pool['expected'].items()):frappe.throw('保障事务最终计数与已核对的完整过账增减不一致。')
        after,evidence=read_pool(pool['value'],current=True)
        if not after['reconciled']:frappe.throw('保障过账后收费台账与计数不一致，整笔事务已拒绝。')
        results.append(dict(coverage=name,billing_uom=pool['value']['billing_uom'],currency=pool['value']['currency'],delta_qty=pool['delta_qty'],delta_amount=pool['delta_amount'],before={k:pool['before'][k] for k in ('qty_invoiced','coverage_amount_invoiced','status')},after=pool['expected'],before_ledger_digest=pool['before_ledger_digest'],after_ledger_digest=digest([after,evidence])))
    from rehab.insurance_reservation import apply_posting
    apply_posting(ctx)
    from rehab.insurance_pricing import posting_prices
    payload=dict(schema='rehab-insurance-posting-v1',invoice=header,action=ctx.action,actor=frappe.session.user,invoice_facts_digest=digest([header,rows]),pools=results,lines=ctx.consumed,pricing=posting_prices(ctx.document),cancel_reason=cancel_reason.get() if ctx.action=='Cancel' else None,medical_policy_authorized=False,clinical_execution_authorized=False)
    with screening_operation('insurance-posting'):
        for name in sorted(ctx.pools):
            frappe.get_doc(dict(doctype=RECEIPT,invoice=ctx.document.name,coverage=name,company=header['company'],patient=header['patient'],action=ctx.action,actor=frappe.session.user,posted_at=now_datetime(),posting_key=digest([ctx.document.name,ctx.action,name]),payload_json=canonical(payload),payload_digest=digest(payload))).insert(ignore_permissions=True)


def run(document,call):
    active=_scope.get()
    if active and active.document is document:return call()
    state=int(document.docstatus or 0)
    if state not in (1,2):return call()
    point='insurance_post_'+uuid.uuid4().hex;frappe.db.savepoint(point)
    try:
        old=frappe.db.sql('select docstatus from `tabSales Invoice` where name=%s for update nowait',(document.name,)) if document.name else []
        action='Submit' if state==1 and (not old or old[0][0]==0) else 'Cancel' if state==2 and old and old[0][0]==1 else None
        if not action:return call()
        names={r.get('insurance_coverage') for r in document.get('items') or [] if r.get('insurance_coverage')}
        from rehab.insurance_reservation import candidate_pools
        names.update(candidate_pools(document))
        if document.get('is_return') and document.get('return_against'):
            from rehab.assessment_api import _visible_link
            if not _visible_link('Sales Invoice',document.return_against):frappe.throw('无权读取退费原发票的保障依据。',frappe.PermissionError)
            originals=frappe.db.sql('select insurance_coverage from `tabSales Invoice Item` where parent=%s and parenttype=%s and parentfield=%s lock in share mode',(document.return_against,'Sales Invoice','items'))
            names.update(r[0] for r in originals if r[0])
        if len(names)>500:frappe.throw('单次发票涉及的保障池过多，不能进行完整原子核对。')
        # Acquire the pool mutex before this invoice's child rows or financial
        # entries are written. A competing submit cannot hold uncommitted item
        # rows while waiting for the same pool, avoiding lock-order inversions.
        for name in sorted(names):
            frappe.db.sql('select name from `tabPatient Insurance Coverage` where name=%s for update nowait',(name,))
            if managed(name):read_native('Patient Insurance Coverage',name,current=True)
        ctx=Posting(document,action);token=_scope.set(ctx)
        try:
            result=call();finish(ctx);return result
        finally:_scope.reset(token)
    except Exception as error:
        try:frappe.db.rollback(save_point=point)
        except Exception:frappe.db.rollback()
        frappe.local.document_cache={}
        if isinstance(error,(QueryTimeoutError,QueryDeadlockError)):
            cause=getattr(error,'__cause__',None)
            if getattr(cause,'args',()) and cause.args[0]==1020:frappe.throw('事务读取版本已经变化，本次过账已完整回滚，请刷新并在新事务中重新核对。')
            frappe.throw('共享保障池或关联财务记录正在处理，本次过账已回滚，请刷新后重试。')
        raise


class InvoicePostingMixin:
    def _save(self,*args,**kwargs):
        from rehab.insurance_pricing import pricing_scope
        with pricing_scope(self):return run(self,lambda:super(InvoicePostingMixin,self)._save(*args,**kwargs))
    def insert(self,*args,**kwargs):
        from rehab.insurance_pricing import pricing_scope
        with pricing_scope(self):return run(self,lambda:super(InvoicePostingMixin,self).insert(*args,**kwargs))


class CoveragePostingMixin:
    def validate(self):
        super().validate()
        from rehab.insurance_pricing import normalize_new_coverage
        normalize_new_coverage(self)
        self._protect_managed_usage()
    def before_update_after_submit(self):
        inherited=getattr(super(),'before_update_after_submit',None)
        if inherited:inherited()
        self._protect_managed_usage()
    def _protect_managed_usage(self):
        from rehab.insurance_reservation import protect_pool
        protect_pool(self)
        old=self.get_doc_before_save()
        if old and old.docstatus==1 and managed(self.name):
            if any(checked(stored,self.get(k))!=checked(stored,old.get(k)) for k in ('qty_invoiced','coverage_amount_invoiced')):frappe.throw('康复保障使用计数只能由真实发票过账更新，不能通过保存或导入改写。',frappe.PermissionError)
            # Native automatic coverage validation resets status to Approved on
            # ordinary claim updates. Retain its actual invoicing state instead.
            if self.status!=old.status:
                if self.mode_of_approval!='Automatic' or self.status!='Approved':frappe.throw('不能直接改变已提交康复保障的计费状态。',frappe.PermissionError)
                self.status=old.status;self.set_title()
    def update_invoice_details(self,qty,amount):
        ctx=_scope.get()
        if ctx:
            prepare(ctx)
            if self.name in ctx.pools:return update(self,qty,amount)
        if managed(self.name):frappe.throw('康复保障更新缺少同一原生发票事务的实际明细。',frappe.PermissionError)
        return super().update_invoice_details(qty,amount)

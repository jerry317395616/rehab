"""Native therapy credit notes retain original facts and transactional billing markers."""
import frappe
from frappe.model import get_permitted_fields
from rehab.guards import validate_sales_invoice,_read,_number
from rehab.assessment_api import _visible_link
from rehab.protocol_permissions import fields_allowed
from rehab.insurance_coverage_rules import exact,decimal
from rehab.insurance_ledger_rules import signed,MAX_ROWS

COPY=('insurance_coverage','insurance_payor','patient_insurance_policy','coverage_rate','coverage_qty','coverage_percentage')


def therapy_rows(doc):
    if not doc.get('is_return'):return []
    return [r for r in doc.get('items') or [] if r.get('reference_dt')=='Therapy Session' and r.get('reference_dn')]


def normalize_original_insurance(doc,method=None):
    rows=therapy_rows(doc)
    if not rows:return
    # This repeats the authoritative original-line, completed-treatment,
    # identity, signed digest and CA checks before copying any financial data.
    validate_sales_invoice(doc)
    original=_read('Sales Invoice',doc.return_against);user=frappe.session.user
    allowed=set(get_permitted_fields('Sales Invoice Item',parenttype='Sales Invoice',user=user,permission_type='read'))
    if not _visible_link('Sales Invoice',original.name,user) or not fields_allowed('Sales Invoice',{'name','items','patient','company','customer','docstatus'},user) or not (set(COPY)|{'name','reference_dt','reference_dn','rehab_order'}).issubset(allowed):frappe.throw('退费须具备原收费单及原明细保险依据的当前读取权限。',frappe.PermissionError)
    originals={r.name:r for r in original.items}
    if doc.get('currency')!=original.get('currency'):frappe.throw('康复退费须沿用原收费币种，不能猜测汇率换算。')
    for row in rows:
        source=originals.get(row.get('sales_invoice_item'))
        if not source:frappe.throw('退费缺少原收费明细，不能带入保障依据。')
        if (row.get('uom'),row.get('stock_uom'))!=(source.get('uom'),source.get('stock_uom')) or _number(row.get('conversion_factor'))!=_number(source.get('conversion_factor')):frappe.throw('康复退费须沿用原收费明细计量单位及换算关系。')
        for key in COPY:
            supplied=row.get(key);actual=source.get(key)
            different=_number(supplied)!=_number(actual) if key in ('coverage_rate','coverage_qty','coverage_percentage') else str(supplied)!=str(actual)
            if supplied not in (None,'',0) and different:frappe.throw('康复退费不能更换原明细的保障、支付方、比例或批准价量。')
            row.set(key,actual)
        if not source.get('insurance_coverage') and _number(row.get('insurance_coverage_amount'))!=0:frappe.throw('原收费无保险承担，退费不能补写保险金额。')


@exact
def calculate_return_totals(doc,method=None):
    if not therapy_rows(doc):return
    total=sum((_number(r.get('insurance_coverage_amount')) for r in doc.items if r.get('insurance_coverage')),decimal(0))
    if total>0:frappe.throw('康复贷项发票的保险承担合计不能为正数。')
    doc.total_insurance_coverage_amount=total
    doc.patient_payable_amount=_number(doc.get('outstanding_amount'))-total


def prepare_native_return(doc,method=None):
    rows=therapy_rows(doc)
    if not rows:return
    validate_sales_invoice(doc)
    assert_current_refund_limits(doc,rows)
    # Healthcare's submit hook treats every referenced service as a fresh
    # charge, including returns. Only already-validated credit notes temporarily
    # clear its marker under the same locked SQL transaction. Other transactions
    # retain the committed marker; failed submissions roll back with Frappe.
    for name in sorted({r.reference_dn for r in rows}):
        frappe.db.sql('select name from `tabTherapy Session` where name=%s for update nowait',(name,))
        frappe.db.set_value('Therapy Session',name,'invoiced',0,update_modified=False)


@exact
def assert_current_refund_limits(doc,rows):
    # A locking/current read avoids using a pre-lock repeatable-read snapshot
    # when concurrent credit notes target the same original invoice line.
    pending={}
    for row in rows:
        key=row.sales_invoice_item;q,a=pending.setdefault(key,[decimal(0),decimal(0)])
        pending[key]=[q-_number(row.qty),a-_number(row.get('insurance_coverage_amount'))]
    for key,(q,a) in pending.items():
        source=frappe.db.sql('select cast(qty as char) as qty,cast(insurance_coverage_amount as char) as amount from `tabSales Invoice Item` where name=%s and parent=%s and docstatus=1 for update nowait',(key,doc.return_against),as_dict=True)
        if len(source)!=1 or q<=0 or a<0:frappe.throw('原收费明细或本次退费的数量、保障金额无效。')
        prior=frappe.db.sql('select i.parent,i.docstatus,p.is_return,p.return_against,p.currency,cast(i.qty as char) as qty,cast(i.insurance_coverage_amount as char) as amount from `tabSales Invoice Item` i join `tabSales Invoice` p on p.name=i.parent where i.sales_invoice_item=%s and p.docstatus=1 and p.name!=%s limit '+str(MAX_ROWS+1)+' for update nowait',(key,doc.name or ''),as_dict=True)
        if len(prior)>MAX_ROWS:frappe.throw('原收费退费来源超过在线完整核对范围，不能按部分记录提交。')
        for r in prior:
            if not _visible_link('Sales Invoice',r.parent):frappe.throw('不能完整读取原收费的既有退费记录。',frappe.PermissionError)
            oldq,olda=signed(r.qty),signed(r.amount)
            if r.docstatus!=1 or not r.is_return or r.return_against!=doc.return_against or r.currency!=doc.currency or oldq>=0 or olda>0:frappe.throw('既有退费的原始数量或来源关系矛盾，须先核对。')
            q-=oldq;a-=olda
        if q>decimal(source[0].qty) or a>decimal(source[0].amount):frappe.throw('累计康复退费超过原收费明细的数量或保障金额。')


def refresh_native_return_markers(doc,method=None):
    rows=therapy_rows(doc)
    if not rows or doc.docstatus not in (1,2):return
    if doc.docstatus==1:
        current=frappe.db.sql('select cast(outstanding_amount as char) from `tabSales Invoice` where name=%s',(doc.name,))
        if len(current)!=1:frappe.throw('贷项发票过账后的应收余额缺失。')
        doc.patient_payable_amount=current[0][0]
        frappe.db.set_value('Sales Invoice',doc.name,'patient_payable_amount',current[0][0],update_modified=False)
    for name in sorted({r.reference_dn for r in rows}):
        frappe.db.sql('select name from `tabTherapy Session` where name=%s for update nowait',(name,))
        active=frappe.db.sql("select i.name from `tabSales Invoice Item` i join `tabSales Invoice` p on p.name=i.parent where i.reference_dt='Therapy Session' and i.reference_dn=%s and i.docstatus=1 and p.docstatus=1 and coalesce(p.is_return,0)=0 limit 1",(name,))
        frappe.db.set_value('Therapy Session',name,'invoiced',int(bool(active)),update_modified=False)


@exact
def classify_native_insurance_credit(doc,method=None):
    if doc.get('voucher_type') not in (None,'','Journal Entry') or len(doc.get('accounts') or [])!=2:return
    refs=[r for r in doc.accounts if r.get('reference_type')=='Sales Invoice' and r.get('reference_name') and r.get('reference_detail_no') and _number(r.get('credit_in_account_currency'))<0]
    if len(refs)!=1:return
    invoice=_read('Sales Invoice',refs[0].reference_name)
    if not therapy_rows(invoice) or invoice.docstatus!=1:return
    validate_sales_invoice(invoice)
    line=next((r for r in therapy_rows(invoice) if r.name==refs[0].reference_detail_no),None)
    if not line or not line.get('insurance_coverage'):return
    value=_number(line.insurance_coverage_amount)
    if value>=0:frappe.throw('医保退费转账须沿用原单的负数保障金额。')
    original=_read('Sales Invoice',invoice.return_against);source=next(r for r in original.items if r.name==line.sales_invoice_item)
    if invoice.currency!=frappe.db.get_value('Company',invoice.company,'default_currency'):frappe.throw('外币医保退费转账尚无已核对的汇率来源，不能自动冲销。')
    fields={'name','company','docstatus','accounts'}
    child_fields={'parent','account','party_type','party','cost_center','debit_in_account_currency','credit_in_account_currency','reference_type','reference_name','reference_detail_no'}
    allowed=set(get_permitted_fields('Journal Entry Account',parenttype='Journal Entry',user=frappe.session.user,permission_type='read'))
    if not fields_allowed('Journal Entry',fields) or not child_fields.issubset(allowed):frappe.throw('医保退费须能完整核对原保险转账凭证。',frappe.PermissionError)
    found=frappe.db.sql('select a.parent from `tabJournal Entry Account` a join `tabJournal Entry` p on p.name=a.parent where p.docstatus=1 and p.company=%s and a.reference_type=%s and a.reference_name=%s and a.reference_detail_no=%s',(invoice.company,'Sales Invoice',original.name,source.name))
    if len(found)!=1 or not _visible_link('Journal Entry',found[0][0]):frappe.throw('原医保转账凭证缺失、不唯一或当前不可读，不能自动冲销。')
    accounts=frappe.db.sql('select account,party_type,party,cost_center,cast(debit_in_account_currency as char) as debit,cast(credit_in_account_currency as char) as credit from `tabJournal Entry Account` where parent=%s',(found[0][0],),as_dict=True)
    if len(accounts)!=2:frappe.throw('原医保转账凭证结构须先由财务核对。')
    keys=lambda r:(r.get('account'),r.get('party_type'),r.get('party'),r.get('cost_center') or '')
    patient=next((r for r in accounts if r.account==original.debit_to and r.party_type=='Customer' and r.party==original.customer),None)
    insurer=next((r for r in accounts if r is not patient),None);original_amount=_number(source.insurance_coverage_amount)
    if not patient or not insurer or decimal(patient.credit)!=original_amount or decimal(patient.debit)!=0 or decimal(insurer.debit)!=original_amount or decimal(insurer.credit)!=0:frappe.throw('原医保转账借贷金额或往来方不一致，不能自动冲销。')
    current_patient=next((r for r in doc.accounts if keys(r)==keys(patient)),None);current_insurer=next((r for r in doc.accounts if keys(r)==keys(insurer)),None)
    if not current_patient or not current_insurer or _number(current_patient.get('credit_in_account_currency'))!=value or _number(current_patient.get('debit_in_account_currency'))!=0 or _number(current_insurer.get('debit_in_account_currency'))!=value or _number(current_insurer.get('credit_in_account_currency'))!=0:frappe.throw('医保退费转账须冲回原凭证的同一科目、往来方及成本中心。')
    # Credit Note is ERPNext's explicit reversal voucher type. Its ordinary
    # journal validators and GL posting still run; no validation-ignore flag is set.
    doc.voucher_type='Credit Note'

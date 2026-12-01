"""Source-scoped posting evidence and atomic cancellation of owned insurance transfers."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.model import get_permitted_fields
from rehab.insurance_sources import require_staff,own_fields,deny
from rehab.assessment_api import _visible_link
from rehab.protocol_permissions import fields_allowed
from rehab.protocol_api import checked,actor_lock,version
from rehab.patient_portal_rules import text,page,consent,canonical,digest
from rehab.screening_api import atomic
from rehab.insurance_ledger_sources import PARENT,CHILD
from rehab.insurance_coverage_sources import read_native
from rehab.insurance_posting_rules import RECEIPT
from rehab.insurance_posting import facts,managed,insurance_transfer,cancel_reason
from rehab.permissions import is_manager

FIELDS={'name','invoice','coverage','company','patient','action','actor','posted_at','posting_key','payload_json','payload_digest'}


def read_invoice(name,lock=False):
    require_staff();name=checked(text,name,'实际发票编号')
    permitted=set(get_permitted_fields('Sales Invoice Item',parenttype='Sales Invoice',user=frappe.session.user,permission_type='read'))
    if not fields_allowed('Sales Invoice',PARENT) or not CHILD.issubset(permitted) or not _visible_link('Sales Invoice',name):deny('没有本次发票、原始明细及所需字段的读取权限。')
    return frappe.get_doc('Sales Invoice',name,for_update=lock)


@business_whitelist(methods=['POST'])
def get_receipts(invoice,page_number=1):
    d=read_invoice(invoice);p=checked(page,page_number)
    if not own_fields(RECEIPT,FIELDS):deny()
    rows=frappe.get_all(RECEIPT,filters={'invoice':d.name},fields=sorted(FIELDS),order_by='posted_at desc,name desc',limit_start=(p-1)*20,limit_page_length=21)
    header,items=facts(d.name,current=False);result=[]
    for r in rows[:20]:
        read_native('Patient Insurance Coverage',r.coverage)
        value=json.loads(r.payload_json)
        if canonical(value)!=r.payload_json or digest(value)!=r.payload_digest:frappe.throw('原始保障过账回执摘要不一致。')
        frozen={**header,'docstatus':value['invoice']['docstatus']}
        pool=next(x for x in value['pools'] if x['coverage']==r.coverage)
        transfers=[x['journal_entry'] for x in value['lines'] if x['coverage']==r.coverage]
        states=[]
        for name in transfers:
            if not fields_allowed('Journal Entry',{'name','docstatus'}) or not _visible_link('Journal Entry',name):deny('无法读取回执对应的实际保险转账凭证。')
            states.append(dict(name=name,docstatus=frappe.db.get_value('Journal Entry',name,'docstatus')))
        result.append(dict(name=r.name,invoice=r.invoice,coverage=r.coverage,action=r.action,actor=r.actor,posted_at=r.posted_at,pool=pool,invoice_source_current=digest([frozen,items])==value['invoice_facts_digest'],journal_entries=states,cancel_reason=value.get('cancel_reason')))
    return dict(receipts=result,has_more=len(rows)>20,page=p,invoice=dict(name=d.name,docstatus=d.docstatus,modified=d.modified),can_cancel=is_manager() and d.docstatus==1 and frappe.has_permission('Sales Invoice','cancel',doc=d),medical_policy_authorized=False,clinical_execution_authorized=False)


@business_whitelist(methods=['POST'])
@atomic
def cancel_invoice(invoice,expected_modified,reason,confirmed=False):
    actor_lock();d=read_invoice(invoice,True);checked(consent,confirmed);reason=checked(text,reason,'取消本笔原生收费或退费的真实依据',2000)
    if not is_manager():deny('仅具备原财务取消权限的康复管理岗位可操作本入口。')
    d.check_permission('cancel')
    if d.docstatus==2:
        if not own_fields(RECEIPT,FIELDS):deny()
        old=frappe.get_all(RECEIPT,filters={'invoice':d.name,'action':'Cancel'},fields=['coverage','payload_json','payload_digest'],limit_page_length=501)
        payloads=[json.loads(r.payload_json) for r in old]
        if not old or len(old)>500 or any(digest(v)!=r.payload_digest or canonical(v)!=r.payload_json or v.get('cancel_reason')!=reason for r,v in zip(old,payloads)):frappe.throw('该发票已取消，但本次依据与原取消回执不同，请查看实际原始记录。')
        # An idempotent retry still needs today's original source authority.
        # A prior successful operation does not grant permanent finance access.
        header,rows=facts(d.name);sources=[r for r in rows if r['insurance_coverage'] and managed(r['insurance_coverage'])]
        if {r.coverage for r in old}!={r['insurance_coverage'] for r in sources} or any(digest([header,rows])!=v['invoice_facts_digest'] for v in payloads):frappe.throw('已取消发票的当前实际来源与原回执不一致，不能确认重试结果。')
        for pool in sorted({r['insurance_coverage'] for r in sources}):read_native('Patient Insurance Coverage',pool,current=True)
        names=sorted({insurance_transfer(d.name,r['name'],header['company'],(2,)) for r in sources})
        if set(names)!={x['journal_entry'] for v in payloads for x in v['lines']}:frappe.throw('已取消的实际保险转账与原回执不一致。')
        for name in names:frappe.get_doc('Journal Entry',name,for_update=True).check_permission('cancel')
        return dict(invoice=d.name,docstatus=2,already_cancelled=True,insurance_journals_cancelled=names,posting_recorded=True,medical_policy_authorized=False,clinical_execution_authorized=False)
    version(d,expected_modified)
    if d.docstatus!=1:frappe.throw('仅已提交的实际发票或贷项发票可取消。')
    header,rows=facts(d.name);sources=[r for r in rows if r['insurance_coverage'] and managed(r['insurance_coverage'])]
    if not sources:frappe.throw('本入口仅处理康复共享保障池的实际保险过账。')
    names=sorted({insurance_transfer(d.name,r['name'],header['company'],(1,)) for r in sources})
    token=cancel_reason.set(reason)
    try:
        for name in names:
            j=frappe.get_doc('Journal Entry',name,for_update=True);j.check_permission('cancel');j.cancel()
        # Cancelling the transfers updates native outstanding/modified fields.
        d.reload();d.cancel()
    finally:cancel_reason.reset(token)
    return dict(invoice=d.name,docstatus=d.docstatus,already_cancelled=False,insurance_journals_cancelled=names,posting_recorded=True,medical_policy_authorized=False,clinical_execution_authorized=False)

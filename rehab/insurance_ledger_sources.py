"""Permission-complete native invoice and return graph for one shared coverage pool."""
import frappe
from frappe.model import get_permitted_fields
from rehab.assessment_api import _visible_link
from rehab.protocol_permissions import fields_allowed
from rehab.insurance_sources import deny
from rehab.insurance_coverage_sources import read_native,visible_current
from rehab.insurance_ledger_rules import MAX_ROWS,reconcile
from rehab.protocol_api import checked

PARENT={'name','patient','company','customer','currency','docstatus','is_return','return_against','posting_date','items'}
CHILD={'name','parent','parenttype','parentfield','docstatus','item_code','qty','stock_qty','uom','stock_uom','conversion_factor','net_amount','insurance_coverage','insurance_payor','insurance_coverage_amount','sales_invoice_item'}
NUMBERS={'qty','stock_qty','conversion_factor','net_amount','insurance_coverage_amount'}


def bounded(rows):
    if len(rows)>MAX_ROWS:frappe.throw('收费来源超过在线完整核对范围，须扩大完整来源处理能力，不能使用部分记录。')
    return rows


def ids_query(where,values,current=False):
    rows=bounded(frappe.db.sql('select name,parent from `tabSales Invoice Item` where '+where+' limit '+str(MAX_ROWS+1)+(' for update nowait' if current else ''),values,as_dict=True))
    if any(not r.name or not r.parent for r in rows):frappe.throw('收费明细缺少原始身份或父单据，不能确认来源完整。')
    return rows


def read_pool(value,user=None,current=False,invoice_state=None):
    user=user or frappe.session.user
    child=set(get_permitted_fields('Sales Invoice Item',parenttype='Sales Invoice',user=user,permission_type='read'))
    if not fields_allowed('Sales Invoice',PARENT,user) or not CHILD.issubset(child) or not fields_allowed('Patient',{'name','customer'},user):deny('须具备当前收费单据、明细及所需财务字段的完整读取权限。')
    if not (visible_current('Patient',value['patient'],user) if current else _visible_link('Patient',value['patient'],user)):deny()
    suffix=' for update nowait' if current else ''
    customer_rows=frappe.db.sql('select customer from tabPatient where name=%s'+(' lock in share mode' if current else ''),(value['patient'],))
    customer=customer_rows[0][0] if customer_rows else None
    if not customer:frappe.throw('患者尚无可核对的原生收费客户来源。')
    pool=value['coverage'];direct=ids_query('insurance_coverage=%s',(pool,),current);names={r.name for r in direct};parents={r.parent for r in direct}
    related=set()
    if parents:
        related.update(r.name for r in bounded(frappe.db.sql('select name from `tabSales Invoice` where return_against in %s limit '+str(MAX_ROWS+1)+suffix,(tuple(sorted(parents)),),as_dict=True)))
    if names:
        descendants=ids_query('sales_invoice_item in %s',(tuple(sorted(names)),),current);related.update(r.parent for r in descendants)
    candidates={r.name:r.parent for r in direct}
    if related:
        for r in ids_query('parent in %s',(tuple(sorted(related)),),current):candidates[r.name]=r.parent
    bounded(list(candidates));allparents=set(candidates.values())
    # Check all parent records, including invoices later found to contain only
    # unrelated return rows. A hidden row must not be counted as zero history.
    for name in sorted(allparents):
        if not (visible_current('Sales Invoice',name,user) if current else _visible_link('Sales Invoice',name,user)):deny('不能完整核对当前保障池的收费来源，请由具备全部原始财务来源权限的岗位处理。')
    select=','.join(('cast(`'+k+'` as char)' if k in NUMBERS else '`'+k+'`')+' as `'+k+'`' for k in sorted(CHILD))
    children=frappe.db.sql('select '+select+' from `tabSales Invoice Item` where name in %s'+suffix,(tuple(sorted(candidates)),),as_dict=True) if candidates else []
    if len(children)!=len(candidates):frappe.throw('收费来源在读取期间发生变化，请重新完整核对。')
    children={r.name:{k:str(v) if v is not None else None for k,v in r.items()} for r in children}
    origins={r['sales_invoice_item'] for r in children.values() if r['sales_invoice_item']}
    missing=origins-set(children)
    if missing:
        extra=bounded(frappe.db.sql('select '+select+' from `tabSales Invoice Item` where name in %s'+suffix,(tuple(sorted(missing)),),as_dict=True))
        for r in extra:
            if not (visible_current('Sales Invoice',r.parent,user) if current else _visible_link('Sales Invoice',r.parent,user)):deny('无法读取原退费明细所属的收费单据。')
            children[r.name]={k:str(v) if v is not None else None for k,v in r.items()};allparents.add(r.parent)
    bounded(list(children))
    parent_columns=','.join('`'+k+'`' for k in sorted(PARENT-{'items'}))
    headers=frappe.db.sql('select '+parent_columns+' from `tabSales Invoice` where name in %s'+suffix,(tuple(sorted(allparents)),),as_dict=True) if allparents else []
    headers={r.name:{k:str(v) if v is not None else None for k,v in r.items()} for r in headers}
    if len(headers)!=len(allparents):frappe.throw('原收费单据缺失，不能按部分历史核对。')
    for r in children.values():
        if (r['parenttype'],r['parentfield'])!=('Sales Invoice','items'):frappe.throw('原收费明细的父单据或明细表归属无效。')
    selected={n for n,r in children.items() if r['insurance_coverage']==pool}
    for n,r in children.items():
        if n not in candidates:continue
        h=headers[r['parent']]
        if r['parent'] in related:
            origin=children.get(r['sales_invoice_item'])
            if not origin or origin['parent']!=h['return_against'] or r['item_code']!=origin['item_code'] or str(h['is_return'])!='1':frappe.throw('关联原发票的退费明细不完整或原始项目引用矛盾。')
            if origin['insurance_coverage']==pool or r['insurance_coverage']==pool:selected.add(n);selected.add(origin['name'])
            elif r['insurance_coverage']!=origin['insurance_coverage']:frappe.throw('退费更换了原明细保障池，不能确认当前保障池的完整历史。')
    # Direct return references also need their originals, even if the original
    # coverage field was subsequently changed or removed.
    for n in list(selected):
        original=children[n]['sales_invoice_item']
        if original:
            if original not in children:frappe.throw('退费引用的原收费明细缺失。')
            selected.add(original)
    rows=[]
    for n in selected:
        r=children[n];h=headers[r['parent']]
        joined=dict(**{k:v for k,v in r.items() if k not in ('parent','parenttype','parentfield','docstatus')},invoice=r['parent'],item_docstatus=r['docstatus'],**{k:v for k,v in h.items() if k!='name'})
        if invoice_state and r['parent']==invoice_state[0]:joined.update(docstatus=str(invoice_state[1]),item_docstatus=str(invoice_state[1]))
        rows.append(joined)
    rows.sort(key=lambda r:(r['posting_date'],r['invoice'],r['name']))
    native=read_native('Patient Insurance Coverage',pool,user,current);uom=read_native('UOM',value['billing_uom'],user,current)
    context={k:value[k] for k in ('company','patient','billing_uom','currency')};context.update(coverage=pool,customer=customer,item_code=native['item_code'],payor=native['insurance_payor'],must_be_whole_number=uom['must_be_whole_number']=='1',counters={k:native[k] for k in ('status','qty','qty_invoiced','coverage_amount','coverage_amount_invoiced','coverage','discount','price_list_rate','amount','patient_payable')})
    if native['docstatus']!='1':frappe.throw('原生保障单未提交或已作废，不能作为已核对保障池。')
    report=checked(reconcile,context,rows)
    # Return only this pool's financial line evidence, not complete invoices or
    # unrelated return items, clinical references, or raw source snapshots.
    projection={'name','invoice','docstatus','is_return','return_against','sales_invoice_item','posting_date','qty','insurance_coverage_amount','uom','currency'}
    evidence=[{k:r[k] for k in sorted(projection)} for r in rows]
    return report,evidence

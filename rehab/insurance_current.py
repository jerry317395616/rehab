"""Transaction-local current source reads; never a client-controlled bypass."""
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal
import frappe

_current=ContextVar('rehab_insurance_current_sources',default=False)
_evidence=ContextVar('rehab_insurance_current_evidence',default=None)


@contextmanager
def current_sources():
    token=_current.set(True)
    evidence=_evidence.get();entry=None
    if evidence is None:
        evidence=dict(records={},selections={},completeness=[]);entry=_evidence.set(evidence)
    try:yield evidence
    finally:
        if entry is not None:_evidence.reset(entry)
        _current.reset(token)


def using_current():return _current.get()


def comparable(dt,value):
    meta=frappe.get_meta(dt);result={}
    for k,v in value.items():
        df=meta.get_field(k);numeric=k in ('docstatus','idx') or (df and df.fieldtype in ('Float','Currency','Percent','Int','Long Int','Check'))
        if v is not None and numeric:
            number=format(Decimal(str(v)),'f');v=number.rstrip('0').rstrip('.') if '.' in number else number
            if v in ('-0',''):v='0'
        result[k]=str(v) if v is not None else None
    return result


def remember(dt,value):
    evidence=_evidence.get()
    if evidence is None:return value
    item=comparable(dt,value)
    if dt=='Patient Insurance Coverage':
        for k in ('status','qty_invoiced','coverage_amount_invoiced','approved_amount','paid_amount'):item.pop(k,None)
    key=dt+'\0'+item['name'];entry=evidence['records'].setdefault(key,dict(doctype=dt,name=item['name'],fields={}))
    entry['fields'].update(item);return value


def remember_selection(dt,d):
    evidence=_evidence.get()
    if evidence is not None:evidence['selections'][dt+'\0'+d.family]=dict(doctype=dt,family=d.family,name=d.name)


def remember_policy_set(patient,names):
    evidence=_evidence.get()
    if evidence is None:return
    value=dict(patient=patient,names=sorted(names))
    rows=evidence.setdefault('completeness',[])
    if value not in rows:rows.append(value)


def source_visible(dt,name,user=None):
    from rehab.billing_v11_sources import clinical_visible
    scoped=clinical_visible(dt,name,user)
    if scoped is not None:return scoped
    if using_current():
        from rehab.insurance_coverage_sources import visible_current
        return visible_current(dt,name,user)
    from rehab.assessment_api import _visible_link
    return _visible_link(dt,name,user)


def read_doc(dt,name):
    if not using_current():return frappe.get_doc(dt,name)
    # DocType names originate only in private source collectors/meta, never a
    # caller-supplied SQL identifier. Rebuild children from the same current
    # read: loading a cached ORM document would reintroduce an RR snapshot.
    frappe.get_meta(dt)
    rows=frappe.db.sql('select * from `tab'+dt.replace('`','``')+'` where name=%s lock in share mode',(name,),as_dict=True)
    if len(rows)!=1:frappe.throw('实际医保来源已变化或缺失，请刷新后重新核对。')
    doc=frappe.get_doc(dict(doctype=dt,**rows[0]))
    for df in frappe.get_meta(dt).get_table_fields():
        children=frappe.db.sql('select * from `tab'+df.options.replace('`','``')+'` where parent=%s and parenttype=%s and parentfield=%s order by idx,name lock in share mode',(name,dt,df.fieldname),as_dict=True)
        doc.set(df.fieldname,children)
    if dt in ('Rehab Insurance Policy','Rehab Insurance Scope','Rehab Insurance Case','Rehab Insurance Coverage Link','Rehab Funding Binding','Rehab Funding Allocation'):remember(dt,{k:doc.get(k) for k in ('name','status','family','version','content_digest','source_digest') if k=='name' or frappe.get_meta(dt).has_field(k)})
    return doc


def query(reader,dt,**kwargs):
    if not using_current():return reader(dt,**kwargs)
    pluck=kwargs.pop('pluck',None)
    if pluck:kwargs['fields']=[pluck]
    q=reader(dt,run=False,**kwargs)
    rows=frappe.db.sql(q.get_sql()+' lock in share mode',as_dict=True)
    return [r[pluck] for r in rows] if pluck else rows


def read_all(dt,**kwargs):return query(frappe.get_all,dt,**kwargs)
def read_list(dt,**kwargs):
    from rehab.billing_v11_sources import clinical_list
    scoped=clinical_list(dt,lambda kind,**options:query(frappe.get_all,kind,**options),**kwargs)
    return scoped if scoped is not None else query(frappe.get_list,dt,**kwargs)


def verify_evidence(evidence,service_on):
    """Private boolean gate for an already authorized clinical task.

    This checks sealed finance evidence without projecting it or impersonating
    its creator. It neither executes medical rules nor grants finance access.
    """
    from rehab.insurance_case_rules import select_version
    from rehab.protocol_api import checked
    from frappe.utils import today
    for item in evidence.get('completeness',[]):
        rows=frappe.db.sql('select name from `tabPatient Insurance Policy` where patient=%s and docstatus=1 order by name limit 1001 lock in share mode',(item['patient'],))
        if len(rows)>1000 or sorted(r[0] for r in rows)!=item['names']:frappe.throw('原生患者保单集合已变化，须重新核对资费分类，不能沿用无医保记录的旧结论。')
    for item in evidence['records'].values():
        dt=item['doctype'];fields=item['fields'];columns=set(frappe.db.get_table_columns(dt))
        if not fields or not set(fields).issubset(columns):frappe.throw('预留依据的原生字段结构已变化，须重新核对。')
        sql='select '+','.join('`'+k.replace('`','``')+'`' for k in sorted(fields))+' from `tab'+dt.replace('`','``')+'` where name=%s lock in share mode'
        rows=frappe.db.sql(sql,(item['name'],),as_dict=True)
        actual=comparable(dt,rows[0]) if len(rows)==1 else None
        if actual!=fields:frappe.throw('治疗任务的医保预留来源已变化，须由核对岗位重新处理，不能沿用旧预留。')
    for item in evidence['selections'].values():
        dt=item['doctype'];review=dt in ('Rehab Insurance Policy','Rehab Insurance Scope')
        columns='name,version,status,valid_from,valid_to,reviewed_at'+(',review_due_on' if review else '')
        rows=frappe.db.sql('select '+columns+' from `tab'+dt+'` where family=%s limit 10001 lock in share mode',(item['family'],),as_dict=True)
        if len(rows)>10000:frappe.throw('适用版本超出完整在线核对范围。')
        selected=checked(select_version,rows,service_on,today(),accepted='Published' if review else 'Verified',require_review=review)
        if selected['name']!=item['name']:frappe.throw('该服务日期已有更新的已审核医保来源，须重新预留。')

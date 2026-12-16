"""Current native row/field authority for operational and financial analytics."""
from rehab.function_access import business_functions
import json
from datetime import datetime,timedelta
from decimal import Decimal
import frappe
from frappe.utils import get_datetime,getdate,get_time,now_datetime
from frappe.model import get_permitted_fields
from rehab.knowledge_permissions import staff
from rehab.permissions import is_manager
from rehab.protocol_permissions import fields_allowed
from rehab.insurance_current import read_all,read_list,read_doc,source_visible
from rehab.insurance_case_rules import select_version
from rehab.patient_portal_rules import canonical,digest
from rehab.assessment_api import _query_for
from rehab.economics_rules import POLICY,normalize_policy,number,n,exact_arithmetic

FIELDS={
 'Company':('name','default_currency'),
 'Medical Department':('name',),
 'Therapy Type':('name','item','disabled'),
 'Rehab Resource':('name','company','department','resource_type'),
 'Account':('name','company','root_type','is_group','disabled'),
 'Cost Center':('name','company','is_group','disabled'),
 'Rehab Treatment Task':('name','company','patient','rehab_order','department','therapy_type','assigned_to','equipment','area','therapy_team','status','starts_at','ends_at','therapy_session'),
 'Rehab Order':('name','company','patient','care_setting','clinical_department','therapy_type'),
 'Therapy Session':('name','company','patient','rehab_order','rehab_treatment_task','therapy_type','docstatus','start_date','start_time','duration'),
 'Sales Invoice':('name','company','patient','docstatus','posting_date','currency','conversion_rate','is_opening','is_return','return_against','items'),
 'Sales Invoice Item':('name','parent','parenttype','parentfield','docstatus','item_code','qty','uom','conversion_factor','base_net_amount','income_account','reference_dt','reference_dn','rehab_order','sales_invoice_item'),
 'GL Entry':('name','company','posting_date','account','cost_center','debit','credit','voucher_type','voucher_no','is_cancelled','is_opening'),
}


def deny(message='当前账号缺少运营核算所需的完整原生来源权限。'):frappe.throw(message,frappe.PermissionError)


def access(financial=False,manage=False):
    if not staff():deny('运营分析仅供当前已启用且获授权的医院系统人员使用。')
    if financial and frappe.session.user!='Administrator' and not {'Accounts User','Accounts Manager'}.intersection(business_functions()):deny('收费和成本分析须同时具备原生财务岗位权限。')
    if manage and (not is_manager() or frappe.session.user!='Administrator' and 'Accounts Manager' not in business_functions()):deny('核算口径和完整性核对须由同时获康复管理及原生财务管理权限的人员维护。')


class Native:
    def __init__(self):self.records={};self.docs={}
    def require(self,dt,fields=None):
        fields=set(fields or FIELDS[dt])
        if dt=='Sales Invoice Item':
            permitted=set(get_permitted_fields(dt,parenttype='Sales Invoice',user=frappe.session.user,permission_type='read'))
            if not fields<=permitted:deny()
        elif not fields_allowed(dt,fields):deny()
    def read(self,dt,name,fields=None):
        fields=tuple(fields or FIELDS[dt]);self.require(dt,fields)
        if not isinstance(name,str) or not name:frappe.throw('原生核算来源缺少明确编号。')
        key=(dt,name,fields)
        if key in self.docs:return self.docs[key]
        d=read_doc(dt,name)
        if dt=='Sales Invoice Item':
            if d.parenttype!='Sales Invoice' or d.parentfield!='items':frappe.throw('收费来源须为原生发票的实际明细。')
            self.read('Sales Invoice',d.parent)
        elif not source_visible(dt,name) or not d.has_permission('read'):deny()
        row={k:str(d.get(k)) if d.get(k) is not None else None for k in fields if k!='items'}
        self.records.setdefault(dt+'\0'+name,dict(doctype=dt,name=name,fields={}))['fields'].update(row);self.docs[key]=row
        return row
    def rows(self,dt,filters,fields=None,visible_only=False):
        fields=fields or FIELDS[dt];self.require(dt,fields)
        reader=read_list if visible_only else read_all
        values=reader(dt,filters=filters,fields=['name'],order_by='name',limit_page_length=10001)
        if len(values)>10000:frappe.throw('原生核算来源超过10000行完整在线范围，请缩小日期范围。')
        return [self.read(dt,r.name,fields) for r in values]


def policy_sources(v,reader=None):
    reader=reader or Native();company=reader.read('Company',v['company'])
    if not company['default_currency']:frappe.throw('机构未明确本位币。')
    for t in v['therapies']:reader.read('Therapy Type',t['therapy_type'])
    for cost in v['costs']:
        account=reader.read('Account',cost['account'])
        if account['company']!=v['company'] or account['root_type']!='Expense' or account['is_group']!='0':frappe.throw('费用口径须使用同机构的原生非汇总费用科目。')
        if cost['cost_center']:
            center=reader.read('Cost Center',cost['cost_center'])
            if center['company']!=v['company'] or center['is_group']!='0':frappe.throw('成本中心须属于同一机构且不是汇总节点。')
        for target in cost['allocations']:
            reader.read('Medical Department',target['department'])
            if target['equipment']:
                equipment=reader.read('Rehab Resource',target['equipment'])
                if (equipment['company'],equipment['department'],equipment['resource_type'])!=(v['company'],target['department'],'Equipment'):frappe.throw('费用归属设备、机构及临床科室不一致。')
            if target.get('therapist'):
                person=reader.read('User',target['therapist'],('name','enabled','user_type'))
                if person['user_type']!='System User':frappe.throw('费用归属人员须为可核对的原生医院系统人员。')
            if target.get('therapy_type'):reader.read('Therapy Type',target['therapy_type'])
    return dict(records=reader.records)


class Policies:
    def __init__(self,company):self.company=company;self.cache={};self.used={};self.errors=[]
    def at(self,on):
        if on in self.cache:return self.cache[on]
        rows=read_all(POLICY,filters={'company':self.company},fields=['name','version','status','valid_from','valid_to','review_due_on','reviewed_at'],order_by='version',limit_page_length=1001)
        if len(rows)>1000:frappe.throw('核算口径版本超过完整在线范围。')
        try:
            from rehab.insurance_sources import own_fields
            selected=select_version(rows,on,on,require_review=True);d=read_doc(POLICY,selected['name'])
            if not own_fields(POLICY,{f.fieldname for f in d.meta.fields}):deny()
            v=normalize_policy(json.loads(d.content_json));actual=policy_sources(v)
            if (v['company'],d.company)!=(self.company,self.company) or canonical(v)!=d.content_json or digest(v)!=d.content_digest or digest(actual)!=d.source_digest:raise ValueError('本版核算口径的原生项目、科目或设备归属已变化，须重新审核。')
            self.used[d.name]=dict(name=d.name,content_digest=d.content_digest,source_digest=d.source_digest,content=v,sources=actual);self.cache[on]=v
        except frappe.PermissionError:raise
        except (ValueError,frappe.ValidationError) as e:
            self.errors.append(dict(code='policy_unavailable',day=on,detail=str(e)));self.cache[on]=None
        return self.cache[on]
    def therapy(self,name,on):
        p=self.at(on);return next((r for r in p['therapies'] if r['therapy_type']==name),None) if p else None


@exact_arithmetic
def collect(query,financial=False):
    from rehab.role_scope import require_report
    access(financial)
    require_report(query['company'],(query.get("filters") or {}).get("department"),whole=financial)
    r=Native();company=r.read('Company',query['company'],None if financial else ('name',));start=get_datetime(query['starts_on']);end=get_datetime(query['ends_on'])+timedelta(days=1)
    frappe.db.sql('select name from tabCompany where name=%s lock in share mode nowait',(query['company'],))
    tasks={};sessions={};invoices={};items={};issues=[];policies=Policies(query['company']) if financial else None
    data=dict(reservations=[],services=[],charges=[],costs=[],issues=issues,currency=company.get('default_currency'),sources=[],policy_versions=[])
    if financial and not company.get('default_currency'):frappe.throw('本机构缺少明确的本位币，不能合并财务金额。')
    def issue(code,dt,name):issues.append(dict(code=code,source_type=dt,source_name=name))
    def task(name):
        if name not in tasks:tasks[name]=r.read('Rehab Treatment Task',name)
        return tasks[name]
    def session(name):
        if name not in sessions:sessions[name]=r.read('Therapy Session',name)
        return sessions[name]
    def invoice(name):
        if name not in invoices:
            header=r.read('Sales Invoice',name);invoices[name]=header
            rows=read_all('Sales Invoice Item',filters={'parent':name,'parenttype':'Sales Invoice','parentfield':'items'},fields=['name'],order_by='idx,name',limit_page_length=10001)
            if len(rows)>10000 or len(set(items)|{row.name for row in rows})>10000:frappe.throw('收费来源明细超过完整在线范围。')
            for row in rows:
                items[row.name]=r.read('Sales Invoice Item',row.name)
        return invoices[name]
    def scope(t):
        o=r.read('Rehab Order',t['rehab_order']);r.read('Medical Department',t['department']);r.read('Therapy Type',t['therapy_type'])
        if not t['assigned_to'] or o['company']!=query['company'] or (t['company'],t['patient'],t['therapy_type'],t['department'])!=(query['company'],o['patient'],o['therapy_type'],o['clinical_department']):raise ValueError('原生任务与原医嘱的机构、患者、项目、科室或实际人员不一致。')
        if t['equipment']:
            eq=r.read('Rehab Resource',t['equipment'])
            if (eq['company'],eq['department'],eq['resource_type'])!=(t['company'],t['department'],'Equipment'):raise ValueError('原生设备机构或科室不一致。')
        return dict(department=t['department'],therapist=t['assigned_to'],therapy_type=t['therapy_type'],equipment=t['equipment'] or '',care_setting=o['care_setting'],team=t['therapy_team'] or '',area=t['area'] or '')
    session_scope='' if financial else ' and s.name in ('+_query_for('Therapy Session',frappe.session.user)+')'
    names=frappe.db.sql('select distinct t.name from `tabRehab Treatment Task` t left join `tabTherapy Session` s on s.rehab_treatment_task=t.name and s.docstatus=1'+session_scope+' where t.company=%s and ((t.starts_at<%s and t.ends_at>%s) or (timestamp(s.start_date,s.start_time)>=%s and timestamp(s.start_date,s.start_time)<%s)) order by t.name limit 10001 lock in share mode',(query['company'],end,start,start,end))
    if len(names)>10000:frappe.throw('任务来源超过完整在线范围，请缩小期间。')
    # Operational views may cover the reader's current cohort. Finance and
    # certified closures require the complete company source, never hidden=0.
    r.require('Rehab Treatment Task')
    visible=set(read_list('Rehab Treatment Task',filters={'company':query['company'],'name':['in',[x[0] for x in names]]},pluck='name',limit_page_length=10001)) if names and not financial else (set() if not financial else None)
    for (name,) in names:
        if visible is None or name in visible:task(name)
    # Legacy native services without a Rehab task are explicit unresolved
    # sources. They cannot silently disappear from a completeness certificate.
    for s in r.rows('Therapy Session',{'company':query['company'],'docstatus':1,'start_date':['between',[query['starts_on'],query['ends_on']]],'rehab_treatment_task':['is','not set']},visible_only=not financial):
        sessions[s['name']]=s;issue('unpaired_native_service','Therapy Session',s['name'])
    if financial:
        r.require('Sales Invoice');r.require('Sales Invoice Item');r.require('GL Entry')
        headers=read_all('Sales Invoice',filters={'company':query['company'],'docstatus':1,'posting_date':['between',[query['starts_on'],query['ends_on']]]},fields=['name'],order_by='name',limit_page_length=10001)
        if len(headers)>10000:frappe.throw('发票来源超过完整在线范围。')
        for header in headers:invoice(header.name)
        current_names=set(invoices)
        unbound_items={x['item_code'] for x in items.values() if x['reference_dt']!='Therapy Session' or not x['reference_dn']}
        therapy_items={x['item'] for x in r.rows('Therapy Type',{'item':['in',sorted(unbound_items)]})} if unbound_items else set()
        # Traverse credit origins and all earlier posted reversals of those
        # original rows. Future reversals do not rewrite the queried period.
        originals=set()
        for line in list(items.values()):
            if line['reference_dt']=='Therapy Session' and line['reference_dn']:
                s=session(line['reference_dn'])
                if s['rehab_treatment_task']:task(s['rehab_treatment_task'])
                else:issue('unpaired_native_service','Therapy Session',s['name'])
                if invoices[line['parent']]['is_return']=='1' and line['sales_invoice_item']:
                    origin=r.read('Sales Invoice Item',line['sales_invoice_item']);invoice(origin['parent']);originals.add(origin['name'])
                elif invoices[line['parent']]['is_return']=='0':originals.add(line['name'])
            elif line.get('rehab_order') or line['item_code'] in therapy_items:issue('unbound_rehab_charge','Sales Invoice Item',line['name'])
        if originals:
            credit_ids=frappe.db.sql('select i.name,i.parent from `tabSales Invoice Item` i join `tabSales Invoice` p on p.name=i.parent where i.sales_invoice_item in %s and p.company=%s and p.docstatus=1 and p.posting_date<=%s order by i.name limit 10001',(tuple(sorted(originals)),query['company'],query['ends_on']))
            if len(credit_ids)>10000:frappe.throw('原始退费关系超过完整核对范围。')
            for _,parent in credit_ids:invoice(parent)
        for header in list(invoices.values()):
            if not any(x['parent']==header['name'] and (x['reference_dt']=='Therapy Session' or x.get('rehab_order') or x['item_code'] in therapy_items) for x in items.values()):continue
            if header['is_opening']=='Yes':continue
            if header['is_opening']!='No' or not header['currency'] or number(header['conversion_rate'])<=0:issue('invoice_currency_or_opening','Sales Invoice',header['name'])
            gl=r.rows('GL Entry',{'company':query['company'],'voucher_type':'Sales Invoice','voucher_no':header['name']})
            expected={};actual={}
            for line in [x for x in items.values() if x['parent']==header['name']]:
                account=r.read('Account',line['income_account'])
                if account['root_type']!='Income' or account['company']!=query['company']:issue('income_account_scope','Sales Invoice',header['name'])
                expected[line['income_account']]=expected.get(line['income_account'],Decimal(0))+number(line['base_net_amount'])
            for g in gl:
                if g['is_cancelled']=='1':continue
                if g['is_cancelled']!='0':issue('ledger_cancel_state','GL Entry',g['name']);continue
                account=r.read('Account',g['account'])
                if account['root_type']=='Income':actual[g['account']]=actual.get(g['account'],Decimal(0))+number(g['credit'])-number(g['debit'])
            if header['docstatus']!='1' or {k:v for k,v in expected.items() if v}!={k:v for k,v in actual.items() if v}:issue('invoice_GL_reconciliation','Sales Invoice',header['name'])
        used={}
        for line in list(items.values()):
            h=invoices[line['parent']]
            if h['is_opening']=='Yes':continue
            if line['reference_dt']!='Therapy Session' or not line['reference_dn']:continue
            s=session(line['reference_dn'])
            if not s['rehab_treatment_task']:
                issue('unpaired_native_service','Therapy Session',s['name']);continue
            t=task(s['rehab_treatment_task'])
            if h['company']!=query['company'] or h['patient']!=s['patient'] or line['docstatus']!='1' or (line['rehab_order'] or s['rehab_order'])!=s['rehab_order']:issue('charge_identity','Sales Invoice Item',line['name'])
            qty=number(line['qty']);amount=number(line['base_net_amount'])
            if h['is_return']=='1':
                original=items.get(line['sales_invoice_item']);oh=invoices.get(original['parent']) if original else None
                if not original or not oh or oh['is_return']!='0' or oh['docstatus']!='1' or h['return_against']!=oh['name'] or h['posting_date']<oh['posting_date'] or h['currency']!=oh['currency'] or number(h['conversion_rate'])!=number(oh['conversion_rate']) or qty>=0 or amount>0 or any(line.get(k)!=original.get(k) for k in ('reference_dt','reference_dn','rehab_order','item_code','uom','conversion_factor','income_account')):issue('credit_origin_mismatch','Sales Invoice Item',line['name'])
                else:
                    q,a=used.get(original['name'],(Decimal(0),Decimal(0)));used[original['name']]=(q-qty,a-amount)
                    if q-qty>number(original['qty']) or a-amount>number(original['base_net_amount']):issue('credit_exceeds_original','Sales Invoice Item',line['name'])
            elif qty<=0 or amount<0:issue('invalid_debit','Sales Invoice Item',line['name'])
            if h['name'] not in current_names:continue
            try:values=scope(t)
            except ValueError:issue('task_scope','Rehab Treatment Task',t['name']);continue
            therapy=r.read('Therapy Type',s['therapy_type'])
            if line['item_code']!=therapy['item']:issue('therapy_item_mapping','Sales Invoice Item',line['name'])
            rule=policies.therapy(s['therapy_type'],s['start_date'])
            if not rule:issue('therapy_allocation_missing','Sales Invoice Item',line['name'])
            data['charges'].append(dict(**values,id=line['name'],day=h['posting_date'],amount=n(amount),rule=rule))
        gl_rows=r.rows('GL Entry',{'company':query['company'],'posting_date':['between',[query['starts_on'],query['ends_on']]]})
        for g in gl_rows:
            if g['is_cancelled']=='1':continue
            if g['is_cancelled']!='0':issue('ledger_cancel_state','GL Entry',g['name']);continue
            account=r.read('Account',g['account'])
            if account['root_type']!='Expense' or g['voucher_type']=='Period Closing Voucher':continue
            if g['is_opening']=='Yes':continue
            if g['is_opening']!='No':issue('ledger_opening_state','GL Entry',g['name'])
            if account['company']!=query['company']:issue('cost_account_scope','GL Entry',g['name'])
            if g['cost_center'] and r.read('Cost Center',g['cost_center'])['company']!=query['company']:issue('cost_center_scope','GL Entry',g['name'])
            # Active native GL rows are the posted accounting source. Reading
            # their authorized amounts must not require or expose payroll or
            # stock-voucher contents; those documents retain native authority.
            p=policies.at(g['posting_date']);mapping=next((x for x in p['costs'] if (x['account'],x['cost_center'])==(g['account'],g['cost_center'] or '')),None) if p else None
            if not mapping:issue('unallocated_native_expense','GL Entry',g['name'])
            data['costs'].append(dict(id=g['name'],day=g['posting_date'],amount=n(number(g['debit'])-number(g['credit'])),cost_kind=mapping['cost_kind'] if mapping else 'Other',outside_rehab=mapping['outside_rehab'] if mapping else False,allocations=mapping['allocations'] if mapping else []))
    for t in tasks.values():
        try:values=scope(t)
        except ValueError:issue('task_scope','Rehab Treatment Task',t['name']);continue
        a,b=get_datetime(t['starts_at']),get_datetime(t['ends_at'])
        if a<end and b>start:
            delta=min(b,end)-max(a,start);minutes=Decimal(delta.days*86400000000+delta.seconds*1000000+delta.microseconds)/60000000;data['reservations'].append(dict(**values,id=t['name'],day=str(max(a,start).date()),status=t['status'],minutes=n(minutes)))
        submitted=r.rows('Therapy Session',{'rehab_treatment_task':t['name'],'docstatus':1})
        if not submitted and t['status']!='Completed':continue
        if len(submitted)!=1 or t['status']!='Completed' or submitted[0]['name']!=t['therapy_session']:issue('unreconciled_actual_service','Rehab Treatment Task',t['name']);continue
        s=submitted[0]
        try:
            if (s['company'],s['patient'],s['rehab_order'],s['therapy_type'])!=(t['company'],t['patient'],t['rehab_order'],t['therapy_type']) or s['start_time'] in (None,'') or not number(s['duration'])>0:raise ValueError()
            at=datetime.combine(getdate(s['start_date']),get_time(s['start_time']));micros=number(s['duration'])*60000000
            if micros!=micros.to_integral_value():raise ValueError()
            finish=at+timedelta(microseconds=int(micros))
            if finish>now_datetime() or at<get_datetime(t['starts_at']) or finish>get_datetime(t['ends_at']):raise ValueError()
        except (ValueError,TypeError):issue('invalid_actual_service','Therapy Session',s['name']);continue
        rule=policies.therapy(s['therapy_type'],s['start_date']) if financial else None
        if financial and not rule:issue('workload_rule_missing','Therapy Session',s['name'])
        data['services'].append(dict(**values,id=s['name'],patient=s['patient'],day=s['start_date'],minutes=n(number(s['duration'])),rule=rule))
    if financial:
        issues.extend(policies.errors);data['policy_versions']=list(policies.used.values())
    data['sources']=[dict(doctype=x['doctype'],name=x['name']) for _,x in sorted(r.records.items())]
    frozen=dict(schema='rehab-analytics-source-v1',company=query['company'],starts_on=query['starts_on'],ends_on=query['ends_on'],records=r.records,policy_versions=data['policy_versions'],dataset=data)
    if len(canonical(frozen).encode())>16*1024*1024:frappe.throw('完整核算来源超过16MiB在线范围，不能截断后核对。')
    return data,frozen

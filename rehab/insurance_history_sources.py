"""Current, permission-complete patient history and invoice/credit closure."""
import json
import frappe
from frappe.model import get_permitted_fields
from frappe.utils import now_datetime,get_system_timezone
from rehab.protocol_api import checked
from rehab.protocol_permissions import fields_allowed
from rehab.insurance_current import current_sources,read_all,read_list,source_visible,read_doc
from rehab.insurance_sources import deny
from rehab.patient_portal_rules import digest
from rehab.insurance_history_rules import KINDS,MAX_ROWS,source_kind,assemble,clinical_sources

FIELDS={
 'Patient':('name','customer'),
 'Rehab Order':('name','patient','company','therapy_type','care_setting','clinical_department','inpatient_record','requested_by','reviewed_by','status'),
 'Rehab Treatment Task':('name','patient','company','rehab_order','therapy_type','department','assigned_to','starts_at','ends_at','status','therapy_session','accepted_at','room','equipment','equipment_asset','execution_schema'),
 'Therapy Session':('name','patient','company','rehab_order','rehab_treatment_task','therapy_type','therapy_plan','practitioner','docstatus','start_date','start_time','duration'),
 'Therapy Type':('name','item','disabled'),
 'Medical Department':('name',),
 'Rehab Clinical Record':('name','patient','company','treatment_task','nursing_task','therapy_type','kind','status','docstatus','recorded_by','actual_start','actual_end','content_digest'),
 'Rehab Nursing Task':('name','patient','company','treatment_task','therapy_type','assigned_to','status','completed_by','completed_at'),
 'Sales Invoice':('name','patient','company','customer','currency','docstatus','is_return','return_against','posting_date'),
 'Sales Invoice Item':('name','parent','parenttype','parentfield','docstatus','item_code','qty','stock_qty','uom','stock_uom','conversion_factor','amount','net_amount','insurance_coverage_amount','insurance_coverage','insurance_payor','sales_invoice_item','reference_dt','reference_dn','rehab_order'),
 'Inpatient Record':('name','patient','company','admitted_datetime','discharge_datetime','status','docstatus'),
}
CLASSIFIERS=('name','parent','item_code','reference_dt','reference_dn','rehab_order','sales_invoice_item')
NUMERIC={'docstatus','disabled','is_return','duration','qty','stock_qty','conversion_factor','amount','net_amount','insurance_coverage_amount'}
GROUPS={'Rehab Order':'orders','Rehab Treatment Task':'tasks','Therapy Session':'sessions','Sales Invoice':'invoices','Sales Invoice Item':'items','Therapy Type':'therapies','Inpatient Record':'admissions','Medical Department':'departments','Rehab Clinical Record':'clinical_records','Rehab Nursing Task':'nursing_tasks'}


def require_fields(dt,fields,user):
    if dt=='Sales Invoice Item':
        allowed=set(get_permitted_fields(dt,parenttype='Sales Invoice',user=user,permission_type='read'))
        if not set(fields).issubset(allowed):deny('缺少完整历史采集所需的原始收费明细字段权限。')
    elif not fields_allowed(dt,set(fields),user):deny('缺少完整历史采集所需的原始记录字段权限。')


def bounded(values):
    if len(values)>MAX_ROWS:frappe.throw('同一患者的原始历史超过完整在线采集上限，须使用完整后台处理，不能截取后出具完整结论。')
    return values


class Reader:
    def __init__(self,user):self.user=user;self.membership={};self.raw={};self.parents={};self.namespace=''
    def require(self,dt,fields):require_fields(dt,fields,self.user)
    def visible(self,dt,filters,names):return {r.name for r in read_list(dt,filters=filters,fields=['name'],user=self.user,limit_page_length=MAX_ROWS+1)}
    def names(self,label,dt,filters):
        self.require(dt,FIELDS[dt])
        names=bounded(set(read_all(dt,filters=filters,pluck='name',limit_page_length=MAX_ROWS+1)))
        visible=self.visible(dt,filters,names)
        if names!=visible:deny('当前原始历史读取范围不完整；隐藏记录不能按零治疗或零费用处理。')
        self.membership[self.namespace+label]=dict(doctype=dt,names=sorted(names));return names
    def rows(self,dt,names,fields=None):
        names=bounded(set(names));fields=fields or FIELDS[dt];self.require(dt,fields)
        result=[];ordered=sorted(names)
        for start in range(0,len(ordered),500):
            select=','.join(('cast(`'+k+'` as char)' if k in NUMERIC else '`'+k+'`')+' as `'+k+'`' for k in fields)
            result.extend(frappe.db.sql('select '+select+' from `tab'+dt+'` where name in %s order by name lock in share mode',(tuple(ordered[start:start+500]),),as_dict=True))
        if len(result)!=len(names):frappe.throw('读取期间原始来源缺失，不能保存部分历史。')
        rows=[{k:str(v) if v is not None else None for k,v in r.items()} for r in result]
        self.raw.setdefault(dt,{})
        for r in rows:self.raw[dt].setdefault(r['name'],{}).update(r)
        return sorted(rows,key=lambda x:x['name'])
    def exact(self,dt,names):
        names=bounded(set(names))
        if not names:return []
        actual=self.names('exact:'+dt+':'+str(len(self.membership)),dt,{'name':['in',sorted(names)]})
        if names!=actual:frappe.throw('明确关联的原始来源缺失，不能按无记录处理。')
        return self.rows(dt,names)
    def invoice_headers(self,names):
        missing=set(names)-set(self.parents)
        for r in self.exact('Sales Invoice',missing):self.parents[r['name']]=r
    def child_ids(self,label,where,args):
        self.require('Sales Invoice Item',FIELDS['Sales Invoice Item'])
        rows=bounded(frappe.db.sql('select name,parent from `tabSales Invoice Item` where '+where+' order by name limit '+str(MAX_ROWS+1)+' lock in share mode',args,as_dict=True))
        if any(not r.name or not r.parent for r in rows):frappe.throw('原始收费明细缺少身份或父单据。')
        self.invoice_headers({r.parent for r in rows})
        self.membership[self.namespace+label]=dict(doctype='Sales Invoice Item',names=[r.name for r in rows]);return {r.name for r in rows}
    def evidence(self):return dict(schema='rehab-insurance-history-evidence-v1',membership=self.membership,records={dt:[records[n] for n in sorted(records)] for dt,records in sorted(self.raw.items())})


def collect(kind,name,user=None):
    user=user or frappe.session.user;kind=checked(source_kind,kind);dt=KINDS[kind]
    with current_sources():
        require_fields(dt,FIELDS[dt],user)
        if not source_visible(dt,name,user):deny()
        anchor=read_doc(dt,name);patient,company=anchor.patient,anchor.company
        if not patient or not company:frappe.throw('实际来源必须明确同一患者与机构。')
        for target,value,fields in [('Company',company,{'name'}),('Patient',patient,{'name','customer'})]:
            if not fields_allowed(target,fields,user) or not source_visible(target,value,user):deny()
        return _collect_scope(kind,name,anchor,Reader(user))


def _collect_scope(kind,name,anchor,reader):
    """A fixed source graph across the current independently approved MPI group."""
    from rehab.patient_history_scope import capture
    with current_sources():
        patient,company=anchor.patient,anchor.company
        if not patient or not company:frappe.throw('实际来源必须明确患者及机构。')
        identity=capture(patient);members=identity['patients']
        people=reader.exact('Patient',members)
        executions={}
        for member in members:
            reader.namespace='patient:'+member+':'
            # Invoice closure is patient-specific. Cross-patient references
            # remain inconsistencies, including within one MPI identity.
            reader.parents={}
            value=_collect_patient(kind,name,frappe._dict(patient=member,company=company),reader)
            for row in value['evidence']['execution_sources']:
                old=executions.get(row['name'])
                if old is not None and old!=row:frappe.throw('读取期间实际执行的原患者归属发生变化。')
                executions[row['name']]=row
        reader.namespace=''
        evidence=reader.evidence();evidence['execution_sources']=[executions[k] for k in sorted(executions)];evidence['identity_scope']=identity
        evidence['scope']=dict(patient=patient,patients=members,company=company,time_zone=value['history']['time_zone'],configured_time_zone=value['evidence']['scope']['configured_time_zone'])
        context=scope_context(dict(evidence=evidence,history=value['history']),patient,company,str(now_datetime()))
        records={group:evidence['records'].get(dt,[]) for dt,group in GROUPS.items()};records['executions']=evidence['execution_sources']
        history=checked(clinical_sources,checked(assemble,context,records),records)
        if len(json.dumps(evidence,ensure_ascii=False).encode())>8*1024*1024:frappe.throw('完整主索引历史超过在线封存大小，不能丢弃部分旧标识历史。')
        return dict(anchor=dict(kind=kind,name=name,patient=patient,company=company),history=history,evidence=evidence)


def scope_context(collected,patient,company,as_of):
    evidence=collected['evidence'];people={r['name']:r['customer'] for r in evidence['records']['Patient']}
    members=evidence['scope'].get('patients',[patient])
    if patient not in members or set(members)!=set(people):frappe.throw('原患者与已核对的完整身份范围不一致。')
    return dict(patient=patient,company=company,customer=people[patient],patient_members=members,patient_customers=people,as_of=as_of,
        time_zone=collected['history']['time_zone'],timezone_configured=collected['history']['timezone_configured'])


def _collect_patient(kind,name,anchor,reader):
    """Private source mechanism. The public collector always supplies Reader.

    A clinical gate may supply its own private, non-projecting scoped reader
    only after the native business action's actor and patient are authorized.
    No endpoint accepts a reader, permission flag or alternative user role.
    """
    patient,company=anchor.patient,anchor.company
    if not patient or not company:frappe.throw('实际来源必须明确同一患者及机构。')
    with current_sources():
        # Current patient lock defines one observation boundary for this capture;
        # row/gap shared reads keep all membership and return edges coherent.
        p=frappe.db.sql('select name,customer from tabPatient where name=%s lock in share mode nowait',(patient,),as_dict=True)
        if len(p)!=1:frappe.throw('原患者来源缺失。')
        reader.raw.setdefault('Patient',{})[patient]={k:str(v) if v is not None else None for k,v in p[0].items()}
        # Internal dictionary coverage predicate only. Hidden unrelated master
        # data is not projected or stored. Any type actually used by this
        # patient's records still requires full current record/field authority.
        mapping=bounded(frappe.db.sql('select name,item from `tabTherapy Type` order by name limit '+str(MAX_ROWS+1)+' lock in share mode',as_dict=True))
        reader.membership['therapy_classification']=dict(doctype='Therapy Type',digest=digest(mapping));therapy_items={r.item for r in mapping if r.item}
        orders=reader.names('orders_scope','Rehab Order',{'patient':patient,'company':company})
        tasks=reader.names('tasks_scope','Rehab Treatment Task',{'patient':patient,'company':company})
        if orders:tasks|=reader.names('tasks_order','Rehab Treatment Task',{'rehab_order':['in',sorted(orders)]})
        task_rows=reader.rows('Rehab Treatment Task',tasks)
        from rehab.insurance_execution_sources import discover,seal
        execution_rows=discover(reader,patient,company,tasks,orders)
        extra_execution_tasks={r['treatment_task'] for r in execution_rows if r.get('treatment_task')}-tasks
        task_rows+=reader.exact('Rehab Treatment Task',extra_execution_tasks);tasks|=extra_execution_tasks
        clinical_names=reader.names('clinical_scope','Rehab Clinical Record',{'patient':patient,'company':company})
        clinical_names|=reader.names('clinical_unattributed','Rehab Clinical Record',{'patient':['is','not set'],'company':company})
        if tasks:clinical_names|=reader.names('clinical_tasks','Rehab Clinical Record',{'treatment_task':['in',sorted(tasks)]})
        clinical_rows=reader.rows('Rehab Clinical Record',clinical_names)
        nursing_names=reader.names('nursing_scope','Rehab Nursing Task',{'patient':patient,'company':company})
        nursing_names|=reader.names('nursing_unattributed','Rehab Nursing Task',{'patient':['is','not set'],'company':company})
        if tasks:nursing_names|=reader.names('nursing_treatment','Rehab Nursing Task',{'treatment_task':['in',sorted(tasks)]})
        nursing_rows=reader.rows('Rehab Nursing Task',nursing_names)
        nursing_rows+=reader.exact('Rehab Nursing Task',{r['nursing_task'] for r in clinical_rows if r.get('nursing_task')}-nursing_names)
        extra_clinical_tasks={r['treatment_task'] for r in [*clinical_rows,*nursing_rows] if r.get('treatment_task')}-tasks
        task_rows+=reader.exact('Rehab Treatment Task',extra_clinical_tasks);tasks|=extra_clinical_tasks
        orders|={r['rehab_order'] for r in task_rows if r.get('rehab_order')};order_rows=reader.exact('Rehab Order',orders)
        session_names=reader.names('sessions_scope','Therapy Session',{'patient':patient,'company':company})
        session_names|=reader.names('sessions_unattributed','Therapy Session',{'patient':['is','not set'],'company':company})
        if orders:session_names|=reader.names('sessions_order','Therapy Session',{'rehab_order':['in',sorted(orders)]})
        if tasks:session_names|=reader.names('sessions_task','Therapy Session',{'rehab_treatment_task':['in',sorted(tasks)]})
        session_rows=reader.rows('Therapy Session',session_names)
        extra_tasks={r['rehab_treatment_task'] for r in session_rows if r.get('rehab_treatment_task')}-tasks
        task_rows+=reader.exact('Rehab Treatment Task',extra_tasks);tasks|=extra_tasks
        extra_orders={r['rehab_order'] for r in [*session_rows,*task_rows] if r.get('rehab_order')}-orders
        order_rows+=reader.exact('Rehab Order',extra_orders);orders|=extra_orders
        admission_rows=reader.exact('Inpatient Record',{r['inpatient_record'] for r in order_rows if r.get('inpatient_record')})
        invoice_names=reader.names('invoices_scope','Sales Invoice',{'patient':patient,'company':company})
        reader.invoice_headers(invoice_names)
        direct=set()
        unknown_where="parent in (select name from `tabSales Invoice` where company=%s and coalesce(patient,'')='') and (coalesce(rehab_order,'')<>'' or reference_dt in ('Therapy Session','Therapy Plan','Therapy Type','Therapy Plan Template')"
        args=[company]
        if therapy_items:unknown_where+=' or item_code in %s';args.append(tuple(sorted(therapy_items)))
        reader.child_ids('items_unattributed',unknown_where+')',tuple(args))
        if session_names:direct|=reader.child_ids('items_actual_session',"reference_dt='Therapy Session' and reference_dn in %s",(tuple(sorted(session_names)),))
        if orders:direct|=reader.child_ids('items_order','rehab_order in %s',(tuple(sorted(orders)),))
        selected=set(direct);classifiers={};full={};processed=set()
        for attempt in range(12):
            fresh=set(reader.parents)-processed
            if fresh:
                ids=reader.child_ids('items_parents:'+str(attempt),'parent in %s',(tuple(sorted(fresh)),));rows=reader.rows('Sales Invoice Item',ids,CLASSIFIERS);classifiers.update({r['name']:r for r in rows});processed|=fresh
            # Keep every patient-scoped invoice line. A legacy unmapped fee
            # cannot be proved non-rehabilitation merely from today's mapping.
            # The reconciler retains it as an unresolved source, not zero.
            selected|=set(classifiers);bounded(selected)
            new=selected-set(full)
            if new:full.update({r['name']:r for r in reader.rows('Sales Invoice Item',new)})
            origins={r['sales_invoice_item'] for r in full.values() if r.get('sales_invoice_item')}-set(full)
            if origins:
                found=reader.child_ids('items_origins:'+str(attempt),'name in %s',(tuple(sorted(origins)),))
                if origins!=found:frappe.throw('明确引用的原收费明细缺失，不能保存部分退费图。')
                selected|=found
            old_parents=set(reader.parents)
            if selected:reader.child_ids('items_credits:'+str(attempt),'sales_invoice_item in %s',(tuple(sorted(selected)),))
            if full:
                parents={r['parent'] for r in full.values()};returned=reader.names('invoice_returns:'+str(attempt),'Sales Invoice',{'return_against':['in',sorted(parents)]});reader.invoice_headers(returned)
            if set(reader.parents)==processed and selected==set(full) and not origins:break
            if old_parents==set(reader.parents) and not new and not origins:break
        else:frappe.throw('原收费退费关联图超出完整在线展开范围，不能截断后采集。')
        # Actual references from legacy/cross-bound invoices must also be read,
        # even when they were omitted from the patient header scope.
        extra_sessions={r['reference_dn'] for r in full.values() if r.get('reference_dt')=='Therapy Session' and r.get('reference_dn')}-session_names
        session_rows+=reader.exact('Therapy Session',extra_sessions)
        extra_tasks={r['rehab_treatment_task'] for r in session_rows if r.get('rehab_treatment_task')}-tasks
        task_rows+=reader.exact('Rehab Treatment Task',extra_tasks);tasks|=extra_tasks
        # Close late invoice/session references too. A malformed execution
        # header must not evade discovery through a legacy source reference.
        execution_rows=discover(reader,patient,company,tasks,orders)
        extra_tasks={r['treatment_task'] for r in execution_rows if r.get('treatment_task')}-tasks
        task_rows+=reader.exact('Rehab Treatment Task',extra_tasks);tasks|=extra_tasks
        for r in [*session_rows,*task_rows]:
            if r.get('rehab_order') and r['rehab_order'] not in orders:
                order_rows+=reader.exact('Rehab Order',{r['rehab_order']});orders.add(r['rehab_order'])
        extra_admissions={r['inpatient_record'] for r in order_rows if r.get('inpatient_record')}-{r['name'] for r in admission_rows}
        admission_rows+=reader.exact('Inpatient Record',extra_admissions)
        used_types={r['therapy_type'] for r in [*session_rows,*task_rows] if r.get('therapy_type')}
        used_items={r['item_code'] for r in full.values()};used_types|={r.name for r in mapping if r.item in used_items}
        therapies=reader.exact('Therapy Type',used_types)
        departments=reader.exact('Medical Department',{r['clinical_department'] for r in order_rows if r.get('clinical_department')})
        records=dict(orders=order_rows,tasks=task_rows,sessions=session_rows,invoices=list(reader.parents.values()),items=list(full.values()),therapies=therapies,admissions=admission_rows,departments=departments,clinical_records=clinical_rows,nursing_tasks=nursing_rows)
        timezone_rows=frappe.db.sql("select value from tabSingles where doctype='System Settings' and field='time_zone' lock in share mode")
        configured=timezone_rows[0][0] if timezone_rows else None;zone=get_system_timezone()
        if configured and configured!=zone:frappe.throw('当前医院时区与原生时钟缓存不一致，须刷新配置后重新采集。')
        context=dict(patient=patient,company=company,customer=p[0].customer,as_of=str(now_datetime()),time_zone=zone,timezone_configured=bool(configured))
        records['executions']=seal(execution_rows,task_rows,context['as_of'])
        value=checked(clinical_sources,checked(assemble,context,records),records);evidence=reader.evidence();evidence['scope']=dict(patient=patient,company=company,time_zone=zone,configured_time_zone=configured)
        evidence['execution_sources']=records['executions']
        if len(json.dumps(evidence,ensure_ascii=False).encode())>8*1024*1024:frappe.throw('完整原始来源超过本次在线封存大小，不能丢弃部分来源后保存。')
        return dict(anchor=dict(kind=kind,name=name,patient=patient,company=company),history=value,evidence=evidence)

"""Administrative collectors with current native authority and complete payer sets."""
import json
import frappe
from frappe.utils import today
from rehab.protocol_api import checked
from rehab.protocol_permissions import fields_allowed
from rehab.patient_portal_rules import digest
from rehab.assessment_api import _visible_link
from rehab.insurance_sources import native,own_fields,deny
from rehab.insurance_current import current_sources,read_doc,read_all,source_visible,remember,remember_selection
from rehab.insurance_case_sources import resolve_case
from rehab.insurance_case_rules import normalize_case
from rehab.funding_rules import TYPES,CONTROLS,ORDER_FIELDS,order_snapshot,compatible,in_period,selected

COMMON={'name','company','patient','rehab_order','treatment_task','insurance_case','coverage_link','mode','title','family','version','status','valid_from','valid_to','review_due_on','content_json','content_digest','source_json','source_digest','created_by','last_edited_by','reviewer','submitted_at','reviewed_by','reviewed_at','review_note','withdraw_reason','modified'}


def common_fields(k):return COMMON|({'history_scope'} if k=='enforcement' else set())


def price_authority(user=None):
    from frappe.model import get_permitted_fields
    from rehab.insurance_pricing import ROW
    user=user or frappe.session.user
    allowed=set(get_permitted_fields('Sales Invoice Item',parenttype='Sales Invoice',user=user,permission_type='read'))
    if not set(ROW).issubset(allowed) or not fields_allowed('Sales Invoice',{'name','patient','company','customer','currency','selling_price_list','items'},user):deny('缺少实际收费计价及金额字段权限。')


def order(name,user=None):
    user=user or frappe.session.user
    if not fields_allowed('Rehab Order',set(ORDER_FIELDS)|{'status','patient_encounter'},user) or not source_visible('Rehab Order',name,user):deny('缺少实际医嘱及其支付归属字段权限。')
    d=read_doc('Rehab Order',name)
    if d.status in ('Cancelled','Rejected'):frappe.throw('已关闭医嘱不能建立新的支付关联。')
    native('Company',d.company,user)
    from rehab.insurance_case_sources import read_native
    read_native('Patient',d.patient,user);remember('Rehab Order',order_snapshot(d));return d


def lookup(k,filters,on,optional=False,record=True):
    rows=read_all(TYPES[k],filters=filters,fields=['name','family','version','status','valid_from','valid_to','review_due_on','reviewed_at'],limit_page_length=10001)
    if len(rows)>10000:frappe.throw('支付管控版本超出完整在线核对范围。')
    row=checked(selected,rows,on,today(),k in CONTROLS,optional)
    if not row:return None
    d=read_doc(TYPES[k],row['name'])
    if digest(json.loads(d.content_json))!=d.content_digest or digest(json.loads(d.source_json))!=d.source_digest:frappe.throw('实际支付关联的冻结摘要不一致。')
    if record:remember_selection(TYPES[k],d)
    return d


def binding_source(v,user=None,active=False):
    user=user or frappe.session.user;d=order(v['rehab_order'],user);frame=order_snapshot(d)
    if (d.company,d.patient)!=(v['company'],v['patient']):frappe.throw('支付关联不是本次机构及患者的医嘱。')
    c=read_doc('Rehab Insurance Case',v['insurance_case']);cv=checked(normalize_case,c.content_json)
    actual,policy=resolve_case(v['company'],v['patient'],cv['episode_type'],cv['episode'],v['valid_from'],user)
    if actual.name!=c.name:frappe.throw('须关联实际服务日的最新已核对资费分类。')
    checked(compatible,frame,cv)
    if not d.start_date or not d.end_date or str(v['valid_from'])<str(d.start_date) or str(v['valid_to'])>str(d.end_date) or str(v['valid_from'])<cv['valid_from'] or str(v['valid_to'])>cv['valid_to']:frappe.throw('支付关联期间须同时处于医嘱和已核对资费分类期间内。')
    if active:
        prior=read_all(TYPES['binding'],filters={'rehab_order':d.name,'status':['in',['Verified','Withdrawn']],'reviewed_at':['is','set']},fields=['insurance_case'],limit_page_length=10001)
        if len(prior)>10000:frappe.throw('原支付关联超出完整核对范围。')
        if any(x.insurance_case!=c.name for x in prior):
            performed=frappe.db.sql("select t.name from `tabRehab Treatment Task` t where t.rehab_order=%s and date(t.starts_at) between %s and %s and (t.status='Completed' or exists(select 1 from `tabTherapy Session` s where s.rehab_treatment_task=t.name and s.docstatus!=2)) limit 1 lock in share mode",(d.name,v['valid_from'],v['valid_to']))
            if performed:frappe.throw('本期间已经发生治疗，不能通过新关联改换其原支付就诊或分类；须按正式历史业务更正处理。')
    # Frozen actual episode identity; no guessed outpatient visit from a patient.
    return dict(order=frame,mode=cv['mode'],case=c.name,case_content_digest=c.content_digest,episode={k:cv[k] for k in ('episode_type','episode')})


def collect(k,v,user=None,active=False):
    user=user or frappe.session.user
    with current_sources() as evidence:
        if k in CONTROLS:
            info=dict(company=native('Company',v['company'],user),mode=v['mode'])
            if k=='enforcement':
                info['history_scope']=v['history_scope']
                if active and (v['valid_to']<today() or v['review_due_on']<today()):frappe.throw('实时校验配置已经过期，须核对当前有效期间后再提交或审核。')
        elif k=='binding':info=binding_source(v,user,active)
        else:
            price_authority(user)
            from rehab.scheduling_api import task_permission
            from rehab.insurance_reservation_rules import TASK_FIELDS
            if not fields_allowed('Rehab Treatment Task',set(TASK_FIELDS)|{'status','therapy_session','closed_at'},user):deny()
            t=read_doc('Rehab Treatment Task',v['treatment_task'])
            if not task_permission(t,'read',user):deny()
            if (t.company,t.patient)!=(v['company'],v['patient']) or t.status!='Completed' or not t.therapy_session or str(t.starts_at)[:10]!=v['valid_from']:frappe.throw('已发生服务分配须绑定本患者本机构的真实已完成任务及实际服务日。')
            if not fields_allowed('Therapy Session',{'name','patient','company','therapy_type','rehab_order','rehab_treatment_task','docstatus','start_date','start_time'},user) or not _visible_link('Therapy Session',t.therapy_session,user):deny('须能读取原生实际治疗记录，不能补造执行。')
            s=read_doc('Therapy Session',t.therapy_session)
            if s.docstatus!=1 or s.get('rehab_treatment_task')!=t.name or any(s.get(x)!=t.get(x) for x in ('rehab_order','patient','company','therapy_type')):frappe.throw('已完成任务与原生已提交治疗来源不一致。')
            d=order(t.rehab_order,user);b=lookup('binding',{'rehab_order':d.name},v['valid_from'])
            if not own_fields(TYPES['binding'],COMMON,user):deny()
            bv=json.loads(b.content_json);bs=binding_source(bv,user,True)
            if digest(bs)!=json.loads(b.source_json)['info_digest']:frappe.throw('当前医嘱支付关联来源已变化，须重新核对。')
            if bs['mode']!='Insured':frappe.throw('自费分类不占用医保保障额度。')
            from rehab.insurance_reservation import resolve_link,raw_pool,by_task,holds,pool_budget,snapshot
            from rehab.insurance_ledger_sources import read_pool
            from rehab.insurance_pricing import native_quote
            from rehab.insurance_coverage_sources import collect as coverage_sources
            # resolve_link uses the actual actor's native financial authority;
            # reviewer authority is checked separately using the collector too.
            link=read_doc('Rehab Insurance Coverage Link',v['coverage_link']);value=json.loads(link.content_json)
            stable,_,_=coverage_sources(value,user,True,v['valid_from'])
            if link.status!='Verified' or digest(stable)!=link.source_digest or link.insurance_case!=b.insurance_case or (link.company,link.patient,link.therapy_type)!=(t.company,t.patient,t.therapy_type):frappe.throw('实际服务的支付分类、项目或保障关联不一致。')
            selected_link=lookup_link(link,v['valid_from'])
            if selected_link.name!=link.name:frappe.throw('须使用实际服务日当前已核对的项目关联。')
            if value['currency']!=native('Company',t.company,user)['default_currency']:frappe.throw('已发生服务分配尚无外币换算适配。')
            source=raw_pool(link.coverage);q=native_quote(source,link.billing_uom,link.currency)
            if active:
                if by_task(t.name):frappe.throw('本任务已有预留或分配历史，不能重复分配或覆盖原记录。')
                if frappe.db.sql("select p.name from `tabSales Invoice Item` i join `tabSales Invoice` p on p.name=i.parent where i.reference_dt='Therapy Session' and i.reference_dn=%s and p.docstatus!=2 and i.docstatus!=2 and coalesce(p.is_return,0)=0 limit 1 for update nowait",(s.name,)):frappe.throw('实际治疗已有收费草稿或收费记录，须先处理原单。')
                ledger,_=read_pool(value,user,current=True)
                if not ledger['reconciled']:frappe.throw('共享池实际收费台账不一致，不能分配。')
                pool_budget(source,[*holds(link.coverage),dict(name='__performed__'+t.name,task=t.name,qty='1',coverage_amount=q['row']['insurance_coverage_amount'])])
            remember('Rehab Treatment Task',{x:t.get(x) for x in (*TASK_FIELDS,'status','therapy_session','closed_at')});remember('Therapy Session',{x:s.get(x) for x in ('name','patient','company','therapy_type','rehab_order','rehab_treatment_task','docstatus','start_date','start_time')})
            info=dict(task=snapshot(t),session=s.name,mode='Insured',binding=b.name,case=b.insurance_case,coverage_link=link.name,coverage=link.coverage,stable=stable,pricing=q,episode=bs['episode'])
        return dict(schema='rehab-funding-source-v1',info=info,info_digest=digest(info),evidence=json.loads(json.dumps(evidence,default=str)))


def lookup_link(d,on):
    from rehab.insurance_case_rules import select_version
    rows=read_all(d.doctype,filters={'family':d.family},fields=['name','version','status','valid_from','valid_to','reviewed_at'],limit_page_length=10001)
    if len(rows)>10000:frappe.throw('项目关联版本超出完整核对范围。')
    selected=checked(select_version,rows,on,today(),accepted='Verified');result=read_doc(d.doctype,selected['name']);remember_selection(d.doctype,result);return result

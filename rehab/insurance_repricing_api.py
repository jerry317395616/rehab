"""Independent review of current native prices; no new credit or clinical authority."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.model import get_permitted_fields
from frappe.utils import now_datetime
from rehab.screening_api import atomic
from rehab.screening_rules import screening_operation
from rehab.protocol_api import actor_lock,checked,version,request_key
from rehab.protocol_permissions import fields_allowed
from rehab.patient_portal_rules import text,consent,canonical,digest,page
from rehab.permissions import is_manager
from rehab.insurance_sources import own_fields,deny,require_staff
from rehab.insurance_current import current_sources,verify_evidence,read_doc,read_all
from rehab.insurance_pricing_api import access_prices,existing_invoice
from rehab.insurance_pricing import native_quote,ROW
from rehab.insurance_reservation import by_task,raw_pool,resolve_link,snapshot,pool_budget,holds,persist
from rehab.insurance_reservation_api import task_read,project
from rehab.insurance_ledger_sources import read_pool
from rehab.insurance_repricing import REQUEST,applying

FIELDS={'name','task','reservation','company','patient','requester','reviewer','status','reason','review_note','reviewed_by','reviewed_at','request_key','content_json','content_digest','resolution_json','resolution_digest','modified'}


def manager():
    require_staff()
    if not is_manager():deny('重新核价须由具有实际财务来源权限的康复管理岗位处理。')


def read(name,lock=False):
    if not own_fields(REQUEST,FIELDS):deny()
    name=checked(text,name,'重新核价申请编号')
    if lock:d=frappe.get_doc(REQUEST,name,for_update=True)
    else:
        with current_sources():d=read_doc(REQUEST,name)
    if canonical(json.loads(d.content_json))!=d.content_json or digest(json.loads(d.content_json))!=d.content_digest:frappe.throw('重新核价申请的封存摘要已变化。')
    if d.status in ('Approved','Rejected'):
        result=json.loads(d.resolution_json)
        if canonical(result)!=d.resolution_json or digest(result)!=d.resolution_digest or result['request_digest']!=d.content_digest or result['decision']!=d.status or (result['reason'],result['reviewer'],result['reviewed_at'])!=(d.review_note,d.reviewed_by,str(d.reviewed_at)):frappe.throw('核价审核原始回执与当前记录不一致。')
    t,r=access_prices(d.task)
    if (d.reservation,d.company,d.patient)!=(r.name,t.company,t.patient):frappe.throw('重新核价申请所属的实际来源不一致。')
    return d,t,r


def project_request(d):
    return {k:d.get(k) for k in FIELDS-{'content_json','content_digest','resolution_json','resolution_digest','request_key'}}


def proposal(t,r):
    if r.status!='Held' or t.status not in ('Scheduled','Accepted','Completed'):frappe.throw('仅有效未结转、未关闭任务的预留可重新核价。')
    original=json.loads(r.content_json)
    if original['task']!=snapshot(t):frappe.throw('原任务时段或执行人已变化，不能用重新核价替代任务处理。')
    if existing_invoice(t,True):frappe.throw('本任务已有收费草稿或已过账收费，须先由财务处理原单，不能改写其预留价格。')
    with current_sources():
        verify_evidence(original['evidence'],str(t.starts_at)[:10]);link,value,stable,_=resolve_link(r.coverage_link,t)
        if digest(stable)!=digest(original['stable']):frappe.throw('原就诊或项目保障来源已变化，不能通过核价改换保障依据。')
        source=raw_pool(r.coverage);ledger,_=read_pool(value,current=True)
        if not ledger['reconciled']:frappe.throw('共享池实际收费台账不一致，不能重新核价。')
        pricing=native_quote(source,r.billing_uom,r.currency)
        if digest(pricing)==digest(original.get('pricing')):frappe.throw('当前原生计价与封存依据相同，无须重新核价。')
        if pricing['row']['qty']!=str(r.qty):frappe.throw('重新核价不能改变原任务计量。')
        budget=pool_budget(source,[x for x in holds(r.coverage) if x.name!=r.name]+[dict(name=r.name,task=r.task,qty=r.qty,coverage_amount=pricing['row']['insurance_coverage_amount'])])
        return dict(schema='rehab-insurance-repricing-proposal-v1',task=t.name,reservation=r.name,reservation_modified=str(r.modified),revision=int(r.revision),state_digest=r.state_digest,old_content_digest=r.content_digest,old_amount=str(r.coverage_amount),old_pricing=original.get('pricing'),pricing=pricing,budget=budget),value


def public_proposal(p):
    q=p['pricing'];return dict(proposal_digest=p.get('proposal_digest') or digest(p),reservation_modified=p['reservation_modified'],revision=p['revision'],previous_insurance_amount=p['old_amount'],row=q['row'],currency=q['currency'],billing_uom=q['billing_uom'],price_list=q['price_list'],money_precision=q['environment']['precisions']['insurance_coverage_amount'],rounding_method=q['environment']['settings']['effective_rounding_method'])


@business_whitelist(methods=['POST'])
@atomic
def preview(task):
    manager();t,r=access_prices(task);t=task_read(t.name,True);raw_pool(r.coverage);r=by_task(t.name,True);p,_=proposal(t,r)
    return dict(proposal=public_proposal(p),medical_policy_authorized=False,clinical_execution_authorized=False)


@business_whitelist(methods=['POST'])
@atomic
def request_reprice(task,expected_modified,proposal_digest,reviewer,reason,request_id,confirmed=False):
    actor_lock();manager();checked(consent,confirmed);reason=checked(text,reason,'本次重新核价的实际依据',2000);reviewer=checked(text,reviewer,'指定核价独立审核人');key=request_key('insurance-repricing',request_id)
    t,r=access_prices(task);t=task_read(t.name,True);raw_pool(r.coverage);r=by_task(t.name,True)
    if not own_fields(REQUEST,FIELDS):deny()
    prior=frappe.db.sql('select name from `tab'+REQUEST+'` where request_key=%s for update nowait',(key,))
    if prior:
        d,_,_=read(prior[0][0]);v=json.loads(d.content_json)
        if (d.task,d.requester,d.reviewer,d.reason,v['proposal_digest'])!=(t.name,frappe.session.user,reviewer,reason,proposal_digest):frappe.throw('同一核价请求标识不能改写原申请。')
        return dict(request=project_request(d),already_exists=True)
    version(r,expected_modified);p,value=proposal(t,r)
    if digest(p)!=proposal_digest:frappe.throw('当前报价、预留或共享额度已变化，请重新预览后再申请。')
    actor=frappe.db.sql('select enabled,user_type from tabUser where name=%s lock in share mode',(reviewer,))
    if reviewer==frappe.session.user or not actor or actor[0]!=(1,'System User') or not is_manager(reviewer):deny('须指定另一名有效管理岗位独立核对。')
    from rehab.scheduling_api import task_permission
    from rehab.insurance_coverage_sources import collect
    allowed=set(get_permitted_fields('Sales Invoice Item',parenttype='Sales Invoice',user=reviewer,permission_type='read'))
    if not own_fields(REQUEST,FIELDS,reviewer) or not task_permission(t,'read',reviewer) or not set(ROW).issubset(allowed):deny('指定审核人缺少实际任务或计价字段权限。')
    with current_sources():collect(value,reviewer,True,str(t.starts_at)[:10]);read_pool(value,reviewer,current=True)
    pending=frappe.db.sql("select name from `tab"+REQUEST+"` where reservation=%s and status='Pending Review' limit 1 for update nowait",(r.name,))
    if pending:frappe.throw('本预留已有待审核核价申请，请先处理原申请。')
    content=dict(**p,proposal_digest=proposal_digest,requester=frappe.session.user,reviewer=reviewer,reason=reason)
    d=frappe.get_doc(dict(doctype=REQUEST,task=t.name,reservation=r.name,company=t.company,patient=t.patient,requester=frappe.session.user,reviewer=reviewer,status='Pending Review',reason=reason,request_key=key,content_json=canonical(content),content_digest=digest(content)))
    with screening_operation('insurance-repricing'):d.insert(ignore_permissions=True)
    return dict(request=project_request(d),already_exists=False,medical_policy_authorized=False,clinical_execution_authorized=False)


@business_whitelist(methods=['POST'])
@atomic
def review(name,expected_modified,decision,reason,confirmed=False):
    actor_lock();manager();checked(consent,confirmed);reason=checked(text,reason,'本次独立核价审核依据',2000)
    if decision not in ('approve','reject'):frappe.throw('请选择批准或拒绝核价。')
    d,t,r=read(name);t=task_read(t.name,True);raw_pool(r.coverage);r=by_task(t.name,True);d,_,_=read(d.name,True);version(d,expected_modified)
    if d.status!='Pending Review' or d.reviewer!=frappe.session.user or d.requester==frappe.session.user:deny('仅指定的另一名审核人可处理待审核核价申请。')
    value=json.loads(d.content_json);before=r.state_digest
    if decision=='approve':
        p,_=proposal(t,r)
        if digest(p)!=value['proposal_digest']:frappe.throw('申请后的预留、价格或共享余额已变化，不能批准旧报价。')
        content=json.loads(r.content_json);content['pricing']=p['pricing'];amount=p['pricing']['row']['insurance_coverage_amount']
        with applying(d,r,content,amount):
            from rehab.insurance_reservation_models import state
            prior=state(r);r.coverage_amount=amount;persist(r,'Held','Reprice',reason,content=content,event_before=prior)
    d.status='Approved' if decision=='approve' else 'Rejected';d.review_note=reason;d.reviewed_by=frappe.session.user;d.reviewed_at=now_datetime()
    resolution=dict(schema='rehab-insurance-repricing-resolution-v1',request_digest=d.content_digest,decision=d.status,reason=reason,reviewer=frappe.session.user,reviewed_at=str(d.reviewed_at),reservation_before=before,reservation_after=r.state_digest)
    d.resolution_json=canonical(resolution);d.resolution_digest=digest(resolution)
    with screening_operation('insurance-repricing'):d.save(ignore_permissions=True)
    return dict(request=project_request(d),reservation=project(r),medical_policy_authorized=False,clinical_execution_authorized=False)


@business_whitelist(methods=['POST'])
def get_requests(task,page_number=1):
    t,r=access_prices(task);p=checked(page,page_number)
    if not own_fields(REQUEST,FIELDS):deny()
    with current_sources():rows=read_all(REQUEST,filters={'reservation':r.name},pluck='name',order_by='creation desc,name desc',limit_start=(p-1)*20,limit_page_length=21)
    result=[]
    for name in rows[:20]:
        d,_,_=read(name);v=json.loads(d.content_json);result.append(dict(request=project_request(d),proposal=public_proposal(v),can_review=bool(d.status=='Pending Review' and d.reviewer==frappe.session.user and d.requester!=frappe.session.user and is_manager())))
    pending=frappe.db.sql("select name from `tab"+REQUEST+"` where reservation=%s and status='Pending Review' limit 1 lock in share mode",(r.name,))
    return dict(requests=result,page=p,has_more=len(rows)>20,can_request=bool(is_manager() and r.status=='Held' and not pending),medical_policy_authorized=False,clinical_execution_authorized=False)

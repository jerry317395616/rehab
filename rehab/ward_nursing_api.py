"""Ward treatment schedule over native sources and fresh ward/assignment rights."""
from rehab.function_access import business_whitelist
from datetime import timedelta
import frappe
from frappe.utils import get_datetime
from rehab import treatment_v9_store as S,scheduling_api as T,nursing_api as N,workbench_v15_store as B,ward_nursing_scope as P
from rehab.protocol_permissions import fields_allowed

FIELDS={'patient','patient_name','company','department','therapy_type','rehab_order','assigned_to','starts_at','ends_at','status','modified'}
READ={'Rehab Manager','Rehab Nurse','Rehab Auditor'}


def access():
    S.access()
    if not B.roles()&READ:S.deny('当前岗位未获本科治疗安排查询授权。')
    if not fields_allowed(T.TASK,FIELDS) or not fields_allowed('Patient',{'patient_name'}):S.deny('治疗安排必要来源字段权限不完整。')


def permitted(doc,roles=None):
    roles=B.roles() if roles is None else roles
    if roles&{'Rehab Manager','Rehab Auditor'}:return True
    if 'Rehab Nurse' not in roles:return False
    return P.allows(doc.company,doc.department) or bool(frappe.db.exists(N.TASK,{'treatment_task':doc.name,'assigned_to':frappe.session.user}))


def source(name):
    access();doc=T._read(name)
    if not permitted(doc):S.deny('该治疗安排不属于当前病区或本人护理职责。')
    from rehab.treatment_hold_rules import order_encounter
    order=T._order(doc.rehab_order);encounter=order_encounter(order);S.context(doc.patient,encounter)
    return doc,order,encounter


def queue(args,page):
    with P.reads():return _queue(args,page)


def _queue(args,page):
    access();filters={k:args[k] for k in ('company','department','patient','therapy_type','care_setting') if args.get(k) and k!='care_setting'}
    for dt,key in (('Company','company'),('Medical Department','department')):
        if filters.get(key) and not B.in_scope(frappe.session.user,dt,filters[key],T.TASK):S.deny()
    filters.update(starts_at=['<',str(get_datetime(args['ends_on'])+timedelta(days=1))],ends_at=['>',args['starts_on']+' 00:00:00'])
    state=args.get('treatment_status') or ''
    if state and state not in (*T.ACTIVE,*T.CLOSED):frappe.throw('治疗任务状态无效。')
    if state:filters['status']=state
    q=frappe.get_list(T.TASK,filters=filters,fields=['name',*sorted(FIELDS)],order_by='starts_at,name',limit_page_length=2001,run=False)
    t=frappe.qb.DocType(T.TASK);roles=B.roles()
    n=frappe.qb.DocType(N.TASK);owned=frappe.qb.from_(n).select(n.treatment_task).where(n.assigned_to==frappe.session.user)
    if not roles&{'Rehab Manager','Rehab Auditor'}:
        where=t.name.isin(owned);scope=P.reading()
        if scope:where|=t.company.isin(sorted(scope['Company']))&t.department.isin(sorted(scope['Medical Department']))
        q=q.where(where)
    if args.get('scope')=='mine':q=q.where(t.name.isin(owned)|(t.assigned_to==frappe.session.user)|(t.scheduled_by==frappe.session.user))
    if args.get('assigned_to'):q=q.where(t.assigned_to==args['assigned_to'])
    if args.get('care_setting'):
        if args['care_setting'] not in ('Inpatient','Outpatient','Bedside'):frappe.throw('就诊场景无效。')
        if not fields_allowed('Rehab Order',{'care_setting'}):S.deny('就诊场景来源字段不可读。')
        orders=frappe.get_list('Rehab Order',filters={'care_setting':args['care_setting']},fields=['name'],run=False,limit_page_length=0,order_by=None)
        q=q.where(t.rehab_order.isin(orders))
    if args.get('search'):
        from rehab.patient_center_api import literal
        word=literal(args['search']);p=frappe.qb.DocType('Patient');patients=frappe.get_list('Patient',fields=['name'],run=False,limit_page_length=0,order_by=None)
        q=q.where(t.patient.isin(patients.where(p.patient_name.like(word)|p.name.like(word)))|t.name.like(word)|t.therapy_type.like(word))
    rows=q.run(as_dict=True)
    if len(rows)>2000:frappe.throw('治疗安排超过2000项，请限定科室、患者或日期。')
    rows=[r for r in rows if permitted(r,roles) and frappe.get_doc(T.TASK,r.name).has_permission('read')]
    if args.get('encounter') or args.get('patient_episode'):
        from rehab.treatment_v9_nursing import _episode_orders
        orders=_episode_orders(args)
        if orders is not None:rows=[r for r in rows if r.rehab_order in orders]
    people={};patients={};visible=[]
    from rehab.inpatient_context import readable_document
    for row in rows:
        if row.patient not in patients:patients[row.patient]=readable_document('Patient',row.patient)
        person=patients[row.patient]
        if not person:continue
        row['patient_name']=person.patient_name
        if row.assigned_to not in people:people[row.assigned_to]=frappe.db.get_value('User',row.assigned_to,'full_name') or '姓名未登记'
        row['assigned_name']=people[row.assigned_to]
        visible.append(row)
    return dict(rows=S.plain(visible[(page-1)*20:page*20]),total=len(visible),page=page,has_more=page*20<len(visible),patients=len({r.patient for r in visible}))


@business_whitelist(methods=['GET'])
def detail(name):
    doc,order,encounter=source(name)
    if not fields_allowed('Rehab Order',{'frequency','care_setting','inpatient_record'}):S.deny('治疗安排的医嘱频次及就诊字段不可完整读取。')
    from rehab.inpatient_context import readable_document,current_admission
    person=readable_document('Patient',doc.patient)
    if not person or not fields_allowed('Patient',{'patient_name'}):S.deny()
    from rehab.workbench_v15_tasks import episode
    current=frappe.get_list(N.TASK,filters={'treatment_task':doc.name},fields=['name','status','assigned_to'],order_by='creation desc',limit_page_length=101)
    if len(current)>100:frappe.throw('护理责任历史过多，请按原编号查询。')
    for row in current:row['assigned_name']=frappe.db.get_value('User',row.assigned_to,'full_name') or '姓名未登记'
    from urllib.parse import quote
    previous=S.records(['Output'],{'source_doctype':T.TASK,'source_name':doc.name,'author':frappe.session.user},limit=100)
    if previous['has_more']:frappe.throw('本人治疗单历史超过100份，请按原输出编号查询。')
    outputs=[dict(name=row['name'],created_at=row['creation'],status=row['status'],modified=row['modified'],purpose=row['content']['basis']['purpose'],copies=row['content']['basis']['copies'],reason=row['content']['basis']['reprint_reason'],download_url='/api/method/rehab.treatment_v9_records.download?name='+quote(row['name'])) for row in previous['rows'] if row['content'].get('mode')=='nursing_sheet_print']
    events=frappe.get_all(S.EVENT,filters={'record':['in',[row['name'] for row in outputs] or ['__none__']],'action':'Nursing Sheet Voided'},fields=['record','note','creation'],limit_page_length=101)
    if len(events)>100:frappe.throw('治疗单作废历史超过在线范围，请按原输出编号查询。')
    voided={row.record:row for row in events}
    for row in outputs:
        event=voided.get(row['name']);row.update(void_reason=event.note if event else '',voided_at=str(event.creation) if event else '')
    return dict(task=S.plain({**{k:doc.get(k) for k in FIELDS|{'name'}},'assigned_name':frappe.db.get_value('User',doc.assigned_to,'full_name') or '姓名未登记'}),patient_name=person.patient_name,encounter=encounter,
        episode=B.checked(episode,doc,encounter) or '',nursing=S.plain(current),outputs=outputs,admission=current_admission(doc.patient,doc.company,order.inpatient_record) if order.care_setting in ('Inpatient','Bedside') else None,
        can_print=bool(B.roles()&{'Rehab Manager','Rehab Nurse'}),frequency=order.frequency)

"""Frappe API for the three V15 workbench entries."""
from rehab.function_access import business_whitelist
import csv
from io import StringIO

import frappe
from frappe.utils import get_system_timezone, now_datetime

from rehab import workbench_v15_department as D, workbench_v15_messages as M
from rehab import workbench_v15_store as S, workbench_v15_tasks as T
from rehab.screening_api import atomic

DEFAULT_CARDS = ['tasks','unfinished','patients','workload']
ROLE_NAMES = {'Rehab Physician':'康复医师','Rehab Therapist':'治疗师','Rehab Nurse':'康复护士',
              'Rehab Manager':'科室管理者','Rehab Clinical Reviewer':'临床审核员'}
ACTION_MENU = dict(layout='01', nudge='01', transfer='01', receive='01', read='03', retry='03', report='02')


@business_whitelist(allow_guest=True,methods=['GET'])
def bootstrap():
    from rehab.specialty_v14_api import bootstrap as prior
    from rehab.admin_role_api import apply_visibility
    result = prior()
    result['capabilities']['workbench_modules'] = S.menus()
    # These entries still use the original Frappe Desk pages and Page roles.
    pages = ('rehab-followups', 'rehab-followup-bank', 'rehab-menu-guide', 'rehab-patient-services',
             'rehab-assessment-library', 'rehab-knowledge', 'rehab-assistant')
    result['capabilities']['desk_pages'] = [
        name for name in pages
        if frappe.db.exists('Page', name) and frappe.get_cached_doc('Page', name).is_permitted()
    ]
    return apply_visibility(result)


@business_whitelist(methods=['GET'])
def options(menu):
    S.require(menu)
    return dict(roles=[dict(value=r,label=label) for r,label in ROLE_NAMES.items() if r in S.roles()],
                companies=S.choices('Company'), departments=S.choices('Medical Department'),
                now=str(now_datetime()), timezone=get_system_timezone(), message_ops=S.authorized(S.OPS),
                manage_channels=frappe.session.user!='Administrator' and 'Rehab Manager' in S.roles())


def layout_name(role):
    return S.key('layout', frappe.session.user, role)


def default_layout():
    return dict(cards=DEFAULT_CARDS,hidden=['workload'],company='',department='',window='today',order='due')


@business_whitelist(methods=['GET'])
def personal(role, day, company='', department=''):
    S.require('01')
    D.window(day)
    if (company and not S.in_scope(frappe.session.user,'Company',company)) or (
        department and not S.in_scope(frappe.session.user,'Medical Department',department)):
        S.deny()
    rows, unavailable = T.mine(day,role)
    rows = [r for r in rows if (not company or r['company']==company) and (not department or r['department']==department)]
    user = frappe.session.user
    pending = []
    for row in S.rows('assessment_transfer',{'state':'Pending'},limit=301):
        if company and row.company!=company or department and row.department!=department:
            continue
        value = S.checked(T.transfer_view,row.name)
        if value:
            native = frappe.db.get_value(T.ASSESSMENT,row.source,'assigned_role')
            if native == role:
                pending.append(value)
    layout = S.find(layout_name(role),'layout')
    today = [r for r in rows if r['at'][:10]==day]
    unfinished = [r for r in rows if r['status'] in T.LIVE and r['at'][:10]<day]
    assigned = {}
    eligible_scopes={(r['company'],r['department']) for r in rows if r['status'] in T.LIVE}
    if company and department:
        eligible_scopes.add((company,department))
    for c,d in eligible_scopes:
        for patient in S.checked(D.patients,c,d,day,user) or []:
            assigned[patient['patient']]=patient
    for r in rows:
        if r['status'] not in T.LIVE or not r['encounter'] or r['patient'] in assigned:
            continue
        doc = S.checked(T.source,r['kind'],r['name'])
        if doc and S.checked(T.active_visit,doc):
            assigned[r['patient']]=r
    recent = S.checked(M.inbox,day) if '03' in S.menus() else []
    visible_names = {r['name'] for r in rows}
    recent = [r for r in recent or [] if r['task'] and r['task']['name'] in visible_names]
    native_handoffs = T.treatment_handoffs(company,department) if role in ('Rehab Therapist','Rehab Manager','Rehab Physician') else []
    return dict(rows=today,unfinished=unfinished,ledger=rows,patients=list(assigned.values()), transfers=pending, handoffs=native_handoffs,
                reminders=recent,unavailable=unavailable, layout=S.body(layout) if layout else default_layout(),
                layout_version=str(layout.modified) if layout else '')


@business_whitelist(methods=['GET'])
def task(kind, name):
    S.require('01')
    return T.serialize(T.source(kind,name),True)


@business_whitelist(methods=['GET'])
def verify(kind,name,version,bedside=0,confirmed=0):
    S.require('01')
    doc = T.source(kind,name)
    S.exact_version(doc.modified,version)
    is_bedside = str(bedside)=='1'
    if is_bedside and str(confirmed)!='1':
        frappe.throw('请核对患者身份、就诊、疗程及本人责任。')
    T.verify(doc,frappe.session.user,is_bedside)
    return T.serialize(doc)


@business_whitelist(methods=['GET'])
def candidates(name,version,receiver=None,search=''):
    S.require('01')
    value = T.transfer_preview(name,version,receiver,search=search)
    return dict(eligible=True) if receiver else value


@business_whitelist(methods=['GET'])
def transfer_detail(name):
    S.require('01')
    return T.transfer_view(name)


@business_whitelist(methods=['GET'])
def department(company,department,day,cutoff=None,snapshot=None):
    S.require('02')
    result = D.overview(company,department,day,cutoff)
    if snapshot:
        S.exact_version(result['snapshot'],snapshot)
    return result


@business_whitelist(methods=['GET'])
def inbox(day=None):
    S.require('03')
    return M.inbox(day)


@business_whitelist(methods=['GET'])
def message(name,sender=0):
    S.require('03')
    return M.message(name,str(sender)=='1')


@business_whitelist(methods=['GET'])
def failures(company,department):
    S.require('03')
    return M.failures(company,department)


@business_whitelist(methods=['GET'])
def channel(name):
    S.require('03')
    return M.external(name)


@business_whitelist(methods=['GET'])
def receipt(action,request_id):
    S.require(ACTION_MENU.get(action))
    if action=='retry' and not S.authorized(S.OPS):
        S.deny()
    return S.recover(action,request_id)


def write_layout(data):
    role = data.get('role')
    if role not in S.roles() & S.PERSONAL:
        S.deny()
    default = default_layout()
    name = layout_name(role)
    current = S.find(name,'layout',True)
    if current or data.get('version'):
        S.exact_version(current.modified if current else '',data.get('version'))
    settings = data.get('settings')
    if not isinstance(settings,dict) or not isinstance(settings.get('cards'),list) or not isinstance(settings.get('hidden'),list):
        frappe.throw('工作台卡片配置无效。')
    cards,hidden = settings['cards'],settings['hidden']
    if not all(isinstance(k,str) for k in cards+hidden) or sorted(cards)!=sorted(DEFAULT_CARDS) or not set(hidden)<={'patients','workload'}:
        frappe.throw('责任任务及未完成事项必须保留。')
    default.update({key:settings.get(key,default[key]) for key in default})
    if default['window'] not in ('today','yesterday') or default['order'] not in ('due','created'):
        frappe.throw('默认日期范围或任务排序无效。')
    for key,dt in (('company','Company'),('department','Medical Department')):
        if default[key] and not S.in_scope(frappe.session.user,dt,default[key]):
            S.deny()
    row = S.save('layout',name,principal=frappe.session.user,data=default)
    return dict(name=name,version=str(row.modified),settings=default)


def write_transfer(data):
    receiver = S.text(data.get('receiver'),'接收人')
    reason = S.text(data.get('reason'),'转交原因',1000)
    task = T.transfer_preview(data.get('name'),data.get('version'),receiver,True)
    actor = frappe.session.user
    name = S.key('assessment-transfer',task.name,str(task.modified),receiver)
    for old in S.rows('assessment_transfer',{'source':task.name,'state':'Pending'},limit=100):
        if S.body(old)['version']!=str(task.modified):
            S.save('assessment_transfer',old.name,principal=old.principal,company=old.company,
                   department=old.department,source=old.source,state='Superseded',data=S.body(old))
    row = S.save('assessment_transfer',name,principal=receiver,company=task.company,department=task.department,
                 source=task.name,state='Pending',data=dict(sender=actor,reason=reason,patient=task.patient,
                 version=str(task.modified),due=str(task.due_date),**{'from':task.assigned_to}))
    if data.get('notify') is not False:
        M.event(S.key('assessment-transfer-notice',name),receiver,'assessment',task.name,task.company,
                task.department,'评估转交通知',actor,transfer=name)
    return dict(name=row.name,state=row.state)


def apply(action,data,request_id):
    if action in ('nudge','transfer','receive','read','retry') and data.get('confirmed') is not True:
        frappe.throw('请本人核对并确认后再提交。')
    if action=='layout':
        return write_layout(data)
    if action=='nudge':
        doc = T.source(data.get('kind'),data.get('name'),True)
        S.exact_version(doc.modified,data.get('version'))
        if doc.status not in T.LIVE or not doc.assigned_to or (
            doc.assigned_to != frappe.session.user and not T.can_assign(doc)):
            S.deny()
        T.active_visit(doc,require_bound=False)
        if not S.scope(doc.company,doc.department,doc.assigned_to,doc.doctype):
            S.deny('接收人授权已失效，未发送。')
        return M.nudge(doc)
    if action=='transfer':
        return write_transfer(data)
    if action=='receive':
        return T.accept_transfer(data.get('name'),data.get('version'))
    if action=='read':
        ids=data.get('ids')
        if not isinstance(ids,list) or not 1<=len(ids)<=100 or not all(isinstance(n,str) and len(n)<=200 for n in ids):
            frappe.throw('每次请选择 1 至 100 条消息。')
        return M.read_many(list(dict.fromkeys(ids)))
    if action=='retry':
        return M.retry(data.get('name'),data.get('version'),S.text(data.get('reason'),'补发原因',1000))
    if action=='report':
        v=D.overview(data.get('company'),data.get('department'),data.get('day'),data.get('cutoff'),queue_projection=True)
        if not v['can_export']:
            S.deny()
        S.exact_version(v['snapshot'],data.get('snapshot'))
        name=S.key('report',frappe.session.user,request_id)
        S.save('report',name,principal=frappe.session.user,company=v['company'],department=v['department'],
                   state='Ready',data={k:v[k] for k in ('day','cutoff','refreshed','snapshot','unavailable','totals','definition','basis')})
        return dict(name=name,state='Ready')
    S.deny()


@business_whitelist(methods=['POST'])
@atomic
def command(action,request_id,data):
    S.require(ACTION_MENU.get(action))
    if action=='retry' and not S.authorized(S.OPS):
        S.deny()
    args=frappe.parse_json(data)
    if not isinstance(args,dict) or len(S.json_text(args))>40000:
        frappe.throw('请求内容无效。')
    return S.once(action,request_id,args,lambda:apply(action,args,request_id))


@business_whitelist(methods=['GET'])
def download(name):
    S.require('02')
    doc=S.find(name,'report')
    if not doc or doc.principal!=frappe.session.user or not S.scope(doc.company,doc.department) or not (
        S.roles() & {'Rehab Manager','Rehab Report Operator'}):
        S.deny()
    data=S.body(doc)
    out=StringIO()
    writer=csv.writer(out)
    writer.writerow(['统计日期','完成事实截止','生成时间','指标','值'])
    for metric,value in data['totals'].items():
        writer.writerow([data['day'],data['cutoff'],data['refreshed'],metric,value if value is not None else '不可用'])
    writer.writerow(['统计口径',data.get('definition','原保存版本'),data.get('basis','按原报表保存的指标及统计口径。')])
    frappe.response.update(type='download',filename='康复科室工作台-'+data['day']+'.csv',
                           filecontent=('\ufeff'+out.getvalue()).encode('utf-8'))

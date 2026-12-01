"""Native message inbox over original notices, read markers and channel receipts."""
from rehab.function_access import business_whitelist
import frappe

from rehab import workbench_v15_api as W,workbench_v15_store as S,workbench_v15_messages as M
from rehab.patient_portal_rules import page as page_rule

VIEWS=('inbox','records','failures')
CLOSED={'Completed','Cancelled','Withdrawn','Rejected','Authorized'}


def scope(company='',department='',ops=False):
    S.require('03')
    if company and not S.in_scope(frappe.session.user,'Company',company) or department and not S.in_scope(frappe.session.user,'Medical Department',department):S.deny()
    if ops and (not S.authorized(S.OPS) or not company or not department):S.deny('请使用消息运维岗位并选择有权访问的机构和科室。')


@business_whitelist(methods=['GET'])
def options():
    return W.options('03')


@business_whitelist(methods=['GET'])
def detail(name,kind='message',sender=0):
    S.require('03')
    if kind=='channel':return M.external(name)
    if kind!='message':S.deny()
    return M.message(name,str(sender)=='1')


@business_whitelist(methods=['GET'])
def queue(view='inbox',company='',department='',values=None,page=1):
    if view not in VIEWS:frappe.throw('请选择有效的消息清单。')
    scope(company,department,view=='failures')
    try:page=page_rule(page)
    except ValueError as error:frappe.throw(str(error))
    values=frappe.parse_json(values or {})
    if not isinstance(values,dict) or set(values)-{'search','day','type','reading','business','status'}:frappe.throw('消息筛选条件无效。')
    term=S.text(values.get('search',''),'检索词',100,False).casefold()
    day=values.get('day')
    if day:S.day(day)
    if values.get('reading') not in (None,'','Read','Unread'):frappe.throw('请选择有效的阅读状态。')
    if values.get('business') not in (None,'','Open','Closed'):frappe.throw('请选择有效的业务状态。')
    rows=M.failures(company,department) if view=='failures' else M.inbox(day,compact=True)
    if view=='failures' and day:rows=[r for r in rows if r.get('at','')[:10]==day]
    rows=[r for r in rows if (not company or r.get('company')==company) and (not department or r.get('department')==department)]
    if view=='records':
        rows=list({row['event']:row for row in reversed(rows)}.values())
    if values.get('type'):rows=[r for r in rows if r.get('type')==values['type']]
    if values.get('status'):rows=[r for r in rows if r.get('status')==values['status']]
    if values.get('reading'):rows=[r for r in rows if bool(r.get('read_at'))==(values['reading']=='Read')]
    if values.get('business'):rows=[r for r in rows if ((r.get('task') or {}).get('status',r.get('status')) in CLOSED)==(values['business']=='Closed')]
    if term:rows=[r for r in rows if any(term in str(r.get(k) or '').casefold() for k in ('name','event','source','subject','patient','patient_name','recipient','channel'))]
    rows=sorted(rows,key=lambda r:(r.get('at',''),r['name']),reverse=True)
    return dict(rows=rows[(page-1)*30:page*30],total=len(rows),page=page,page_size=30,
        period='指定日期' if day else '近30天',types=sorted({r['type'] for r in rows if r.get('type')}))


def current(action,result):
    S.require('03')
    if action=='read':
        return dict(items=[dict(item,message=S.checked(M.message,item['name'],compact=len(result['items'])>1)) for item in result['items']])
    if action=='retry':
        if not S.authorized(S.OPS):S.deny()
        attempt=S.find(result['name'],'attempt')
        if not attempt:S.deny()
        original=S.body(attempt).get('original')
        if not original:S.deny()
        return dict(channel=M.external(original),attempt=S.public_attempt(attempt))
    S.deny()


@business_whitelist(methods=['POST'])
@W.atomic
def command(action,request_id,data):
    if action not in ('read','retry'):S.deny()
    result=W.command(action,request_id,data)
    return dict(accepted=True,request_id=request_id,result=current(action,result))


@business_whitelist(methods=['POST'])
def receipt(action,request_id):
    if action not in ('read','retry'):S.deny()
    result=W.receipt(action,request_id)
    return dict(found=bool(result),accepted=bool(result),request_id=request_id,result=current(action,result) if result else None)

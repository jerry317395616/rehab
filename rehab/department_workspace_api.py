"""Department workbench over one actual, permission-scoped observation window."""
from datetime import timedelta
import frappe
from frappe.utils import getdate
from rehab import workbench_v15_api as W,workbench_v15_department as D,workbench_v15_store as S,workbench_v15_tasks as T
from rehab import operations_v13_metrics as M

PERIODS={'day':1,'week':7,'month':30}


def workload_digest(value,company,department,cutoff):
    return S.key(company,department,cutoff,value['start'],value['end'],[(r['name'],r['end'],r['modified'],r['allocations']) for r in value['runs']],
        value['assessment_facts'],value['nursing_facts'],[(r['name'],r['performance'],r['assessments'],r['nursing']) for r in value['summaries']])


@frappe.whitelist(methods=['GET'])
def options():return W.options('02')


@frappe.whitelist(methods=['GET'])
def overview(company,department,day,period='week',cutoff=None,snapshot=None):
    S.require('02');authority=S.roles()
    if period not in PERIODS:frappe.throw('请选择当日、近7天或近30天。')
    sources={};value=D.overview(company,department,day,cutoff,queue_projection=True,source_data=sources)
    if snapshot:S.exact_version(value['snapshot'],snapshot)
    start=str(getdate(day)-timedelta(days=PERIODS[period]-1))
    value.update(period=period,period_start=start,period_end=day,ranking=[],ranking_snapshot='',metric_available={},workload_rule='V13-绩效归属-1')
    if value['can_detail']:
        try:
            runs=sources['runs']
            if runs is None:raise frappe.ValidationError('实际治疗执行来源不可用。')
            if PERIODS[period]>7:runs=[*M.actual(company,department,start,str(getdate(day)-timedelta(days=7))),*runs]
            result=M.workload(company,department,dict(start=start,end=day,cutoff=value['cutoff']),_runs=runs)
            value['ranking_snapshot']=workload_digest(result,company,department,value['cutoff'])
            value['metric_available']=dict(performance=True,assessments=result['assessment_available'],nursing=result['nursing_available'])
            for row in result['summaries']:
                roles=S.roles(row['name']) if row['name']!='Administrator' else set()
                row['roles']=[W.ROLE_NAMES[r] for r in ('Rehab Physician','Rehab Therapist','Rehab Nurse') if r in roles]
                for key in ('assessments','nursing'):
                    if not value['metric_available'][key]:row[key]=None
            for key,label in [('assessments','评估工作量'),('nursing','护理工作量')]:
                if not value['metric_available'][key]:value['unavailable'][label]='当前岗位无完整来源读取权限，不以0代替。'
            value['ranking']=result['summaries'];value['workload_rule']=result['rule']
        except (frappe.PermissionError,frappe.ValidationError):
            frappe.clear_messages();value['unavailable']['人员工作量']='当前范围无法完整读取实际执行或提交来源，请核对权限后刷新。'
    S.require('02')
    if S.roles()!=authority or not S.scope(company,department):S.deny('当前统计授权已变化，请重新查询。')
    return value


@frappe.whitelist(methods=['GET'])
def facts(company,department,day,period='week',cutoff=None,actor='',metric='assessments',ranking_snapshot=None):
    S.require('02')
    if 'Rehab Workbench Summary' in S.roles() and not S.roles() & (S.DEPARTMENT-{'Rehab Workbench Summary'}):S.deny()
    if not S.scope(company,department):S.deny()
    if period not in PERIODS or metric not in ('assessments','performance','nursing'):frappe.throw('工作量明细条件无效。')
    _,_,at=D.window(day,cutoff);actor=S.text(actor,'人员',140,False)
    start=str(getdate(day)-timedelta(days=PERIODS[period]-1))
    value=M.workload(company,department,dict(start=start,end=day,cutoff=str(at)))
    if metric=='assessments' and not value['assessment_available'] or metric=='nursing' and not value['nursing_available']:S.deny('当前指标来源不可完整读取。')
    S.exact_version(workload_digest(value,company,department,str(at)),ranking_snapshot)
    rows=[]
    if metric=='performance':
        for run in value['runs']:
            if actor and actor not in run['allocations']:continue
            task=T.source('treatment',run['task']);row=T.serialize(task,queue_projection=True)
            rows.append(dict(row,name=run['name'],task=task.name,fact_at=run['end'],fact_actor=actor or run['actor'],fact_actor_name=T.username(actor or run['actor']),
                quantity=run['allocations'].get(actor,100) if actor else 100,unit='归属百分比',reference=run['name']))
    else:
        for fact in value['assessment_facts'] if metric=='assessments' else value['nursing_facts']:
            if actor and fact['actor']!=actor:continue
            task=T.source('assessment' if metric=='assessments' else 'nursing',fact['name']);row=T.serialize(task,queue_projection=True)
            rows.append(dict(row,task=task.name,fact_at=fact['at'],fact_actor=fact['actor'],fact_actor_name=T.username(fact['actor']),quantity=1,unit='份' if metric=='assessments' else '次',reference=task.name))
    return dict(rows=sorted(rows,key=lambda r:(r['fact_at'],r['name']),reverse=True),rule=value['rule'],start=start,end=day,cutoff=str(at))


@frappe.whitelist(methods=['GET'])
def detail(kind,name,version=None):
    S.require('02')
    if 'Rehab Workbench Summary' in S.roles() and not S.roles() & (S.DEPARTMENT-{'Rehab Workbench Summary'}):S.deny()
    doc=T.source(kind,name)
    if version:S.exact_version(doc.modified,version)
    return T.serialize(doc,True)


def current(result):
    doc=S.find(result['name'],'report')
    if not doc or doc.principal!=frappe.session.user or not S.scope(doc.company,doc.department) or not S.roles() & {'Rehab Manager','Rehab Report Operator'}:S.deny()
    return dict(report=dict(name=doc.name,state=doc.state,**S.body(doc)))


@frappe.whitelist(methods=['POST'])
@W.atomic
def command(action,request_id,data):
    if action!='report':S.deny()
    value=W.command(action,request_id,data)
    return dict(accepted=True,request_id=request_id,result=current(value))


@frappe.whitelist(methods=['POST'])
def receipt(action,request_id):
    if action!='report':S.deny()
    value=W.receipt(action,request_id)
    return dict(found=bool(value),accepted=bool(value),request_id=request_id,result=current(value) if value else None)

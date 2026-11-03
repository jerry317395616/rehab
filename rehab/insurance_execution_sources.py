"""Private current reads authorized through the original clinical source graph."""
import frappe
from frappe.utils import now_datetime
from rehab.execution_rules import RUN
from rehab.execution_history import RUN_FIELDS
from rehab.insurance_execution_rules import seal_source
from rehab.protocol_api import checked


def discover(reader,patient,company,tasks,orders):
    from rehab.insurance_history_sources import FIELDS,bounded
    # Both public and private readers enforce their existing fixed source
    # boundary. No generic permission is granted on the private execution table.
    reader.require('Rehab Treatment Task',FIELDS['Rehab Treatment Task'])
    reader.require('Therapy Session',FIELDS['Therapy Session'])
    predicates=['(patient=%s and company=%s)',"(company=%s and coalesce(patient,'')='')"]
    params=[patient,company,company]
    for field,names in (('treatment_task',tasks),('rehab_order',orders)):
        if names:predicates.append(field+' in %s');params.append(tuple(sorted(names)))
    from rehab.insurance_history_rules import MAX_ROWS
    rows=bounded(frappe.db.sql('select '+RUN_FIELDS+',modified from `tab'+RUN+'` where '+' or '.join(predicates)+' order by name limit '+str(MAX_ROWS+1)+' lock in share mode',params,as_dict=True))
    reader.membership[reader.namespace+'actual_execution_scope']=dict(doctype=RUN,names=[r.name for r in rows])
    return rows


def seal(rows,tasks,as_of):
    mapped={r['name']:r for r in tasks};result=[]
    for row in rows:
        task=mapped.get(row.get('treatment_task'))
        if not task:frappe.throw('实际执行缺少可完整读取的原治疗任务，不能按零历史放行。')
        result.append(checked(seal_source,task,row,as_of))
    return result


def authorize_frozen(evidence,patient,company,user):
    """Old frozen facts still require current source row and field authority."""
    from rehab.insurance_history_sources import Reader
    rows=evidence.get('execution_sources',[])
    if not rows:return
    reader=Reader(user);tasks=reader.exact('Rehab Treatment Task',{r['treatment_task'] for r in rows})
    mapped={t['name']:t for t in tasks}
    if any((mapped[r['treatment_task']]['patient'],mapped[r['treatment_task']]['company'])!=(r['patient'],company) for r in rows):frappe.throw('已封存实际执行的原任务患者或机构已变化，不能投影旧历史。')
    # Existing native history collection has already checked full Therapy
    # Session field authority, including actual time, duration and practitioner.
    names={r['name'] for r in rows}
    raw=frappe.db.sql('select '+RUN_FIELDS+',modified from `tab'+RUN+'` where name in %s order by name lock in share mode',(tuple(sorted(names)),),as_dict=True)
    if len(raw)!=len(names):frappe.throw('已封存实际执行来源缺失，不能投影部分历史。')
    seal(raw,tasks,now_datetime())

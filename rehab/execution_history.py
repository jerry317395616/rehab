"""Internal bounded/current-read projections; never expose private run snapshots."""
import frappe
from frappe.utils import now_datetime
from rehab.execution_rules import RUN
from rehab.execution_history_rules import HistoryError,run_period,native_interval,match_native,unique_runs

MAX=20000
RUN_FIELDS='name,treatment_task,patient,company,rehab_order,episode,encounter_key,actor,schema_version,status,actual_start,actual_end,identity_check,risk_check,context_digest,snapshot_json'
TASK_FIELDS='name,rehab_order,patient,company,therapy_type,assigned_to,accepted_at,status,starts_at,ends_at,room,equipment,equipment_asset,therapy_session,execution_schema'

def checked(fn,*args):
    try:return fn(*args)
    except HistoryError as error:frappe.throw(str(error))

def select(dt,fields,where,params,lock=False):
    rows=frappe.db.sql(f'select {fields} from `tab{dt}` where {where} order by name limit {MAX+1}'+(' for update nowait' if lock else ''),params,as_dict=True)
    if len(rows)>MAX:frappe.throw('实际执行及关联来源范围过大，不能截断历史后继续。')
    return rows

def task_rows(names,lock=False):
    if any(not isinstance(n,str) or not n for n in names):frappe.throw('实际执行缺少有效的任务标识，请核对来源。')
    return select('Rehab Treatment Task',TASK_FIELDS,'name in %s',(tuple(sorted(names)),),lock) if names else []

def by_tasks(names,lock=False):
    return select(RUN,RUN_FIELDS,'treatment_task in %s',(tuple(sorted(names)),),lock) if names else []

def periods(tasks,runs,as_of=None):
    result={};now=as_of or now_datetime()
    for name,run in checked(unique_runs,runs).items():
        if name not in tasks:frappe.throw('实际执行缺少原治疗任务，须先核对来源，不能按零历史放行。')
        result[name]=checked(run_period,tasks[name],run,now)
    return result

def _load_calendar_people(tasks):
    """Only the frozen practitioner requirement and collaborators matter to a staff search."""
    if not tasks:
        return
    names = tuple(sorted(tasks))
    snapshots = select('Rehab Treatment Task', 'name,rehab_resource_snapshot', 'name in %s', (names,))
    if len(snapshots) != len(tasks):
        frappe.throw('排班占用来源已变更，请刷新。')
    for row in snapshots:
        tasks[row.name].update(rehab_resource_snapshot=row.rehab_resource_snapshot, rehab_collaborators=[])
    for row in select('Rehab Task Collaborator', 'parent,therapist',
                      "parent in %s and parenttype='Rehab Treatment Task' and parentfield='rehab_collaborators'",
                      (names,)):
        tasks[row.parent].rehab_collaborators.append(row)


def occupancy(patients,users,resources,start,end,lock=False,exclude=(),company=None,*,people_projection=False,resource_projection=False):
    """Known clinical occupancy, with open ends clearly kept as reservations.

    Callers project only busy intervals/booleans, never other patients' details.
    Live start separately requires an explicit stop of competing actual runs.
    """
    from frappe.utils import get_datetime
    from rehab.execution_history_rules import fail
    from rehab.patient_history_scope import expanded
    if resource_projection and (people_projection or patients or users or not resources):
        raise ValueError("Resource projections require resources only")
    patients=expanded(patients)
    start=get_datetime(start);end=get_datetime(end);clauses=[];params=[]
    for field,values in (('patient',patients),('assigned_to',users),('room',resources),('equipment',resources)):
        values=sorted({v for v in values if v})
        if values:clauses.append('t.'+field+' in %s');params.append(tuple(values))
    from rehab.therapy_resources import installed
    if installed():
        for table, field, values in (('Rehab Task Collaborator','therapist',users),('Rehab Task Equipment','equipment',resources)):
            values=sorted({v for v in values if v})
            if values:
                clauses.append(f"exists(select 1 from `tab{table}` rc where rc.parent=t.name and rc.parenttype='Rehab Treatment Task' and rc.{field} in %s)")
                params.append(tuple(values))
    if not clauses:return []
    suffix=' for update nowait' if lock else '';scope='('+' or '.join(clauses)+')'
    fields=','.join('t.'+f for f in TASK_FIELDS.split(','))
    from datetime import timedelta
    tasks=frappe.db.sql(f"select {fields} from `tabRehab Treatment Task` t where t.status in ('Scheduled','Accepted','Completed') and (t.starts_at is null or t.ends_at is null or t.ends_at<=t.starts_at or t.starts_at<%s and t.ends_at>%s) and {scope} order by t.name limit {MAX+1}"+suffix,[end,start-timedelta(minutes=240),*params],as_dict=True)
    # Patient and actor predicates on the run catch orphaned task references.
    run_clauses=list(clauses);run_params=list(params)
    for field,values in (('patient',patients),('actor',users)):
        values=sorted({v for v in values if v})
        if values:run_clauses.append('r.'+field+' in %s');run_params.append(tuple(values))
    if company:run_clauses.append('(t.name is null and r.company=%s)');run_params.append(company)
    raw=frappe.db.sql('select '+','.join('r.'+f for f in RUN_FIELDS.split(','))+f" from `tab{RUN}` r left join `tabRehab Treatment Task` t on t.name=r.treatment_task where ("+' or '.join(run_clauses)+") and (r.status='Running' or r.status not in ('Ended','Interrupted') or r.actual_start is null or r.actual_end is null or r.actual_end<=r.actual_start or r.actual_start<%s and r.actual_end>%s) order by r.name limit "+str(MAX+1)+suffix,[*run_params,end,start-timedelta(minutes=240)],as_dict=True)
    if len(tasks)>MAX or len(raw)>MAX:frappe.throw('实际及计划占用范围过大，不能截断记录。')
    mapped={r.name:r for r in tasks};needed={r.treatment_task for r in raw}
    mapped.update({r.name:r for r in task_rows(needed-set(mapped),lock)})
    all_runs={r.name:r for r in raw};all_runs.update({r.name:r for r in by_tasks(mapped,lock)})
    if len(mapped)>MAX or len(all_runs)>MAX:frappe.throw('关联占用来源范围过大，请缩小范围。')
    actual=periods(mapped,list(all_runs.values()))
    excluded={exclude} if isinstance(exclude,str) else set(exclude or ());now=now_datetime();result=[]
    from rehab.booking_context import current, reference
    excluded.update(current().get('change_names') or [])
    group_reference = reference(exclude)
    if people_projection:
        if lock or resources or excluded or group_reference:
            raise ValueError("Staff calendar projections are only valid for unreserved read-only searches")
        if installed():
            _load_calendar_people(mapped)
    # Submitted native records are physical facts even before Task completion.
    names=set(mapped);pointed={r.therapy_session for r in mapped.values() if r.therapy_session}
    native=select('Therapy Session','name,rehab_treatment_task,rehab_order,patient,company,therapy_type,docstatus,start_date,start_time,duration',
        "docstatus!=2 and (rehab_treatment_task in %s or name in %s)",(tuple(sorted(names)) or ('__none__',),tuple(sorted(pointed)) or ('__none__',)),lock) if names else []
    grouped={}
    for session in native:
        task=mapped.get(session.rehab_treatment_task)
        if not task or any(session.get(k)!=task.get(k) for k in ('patient','company','therapy_type','rehab_order')):checked(fail)
        from rehab.execution_rules import SCHEMA
        if task.get('execution_schema')==SCHEMA and task.name not in actual:checked(fail)
        if task.name in grouped or (task.therapy_session and task.therapy_session!=session.name):checked(fail)
        if task.name in actual:checked(match_native,actual[task.name],session)
        grouped[task.name]=session
    for name,task in mapped.items():
        if name in excluded:continue
        period=actual.get(name);session=grouped.get(name)
        if task.status=='Completed' and (not session or session.docstatus!=1 or task.therapy_session!=session.name):checked(fail)
        if period:a,b=period['start'],period['end']
        elif session and session.docstatus==1:
            a,b=checked(native_interval,session)
            if b>now:checked(fail)
        elif task.status in ('Scheduled','Accepted','Completed'):
            from rehab.execution_history_rules import instant
            a,b=checked(instant,task.starts_at),checked(instant,task.ends_at)
        else:continue
        if not a or not b or b<=a:checked(fail)
        if people_projection and installed():
            from rehab.therapy_resources import people
            if a < end and b > start:
                if task.patient in patients:
                    result.append(frappe._dict(patient=task.patient, starts_at=a, ends_at=b))
                for user in set(people(task)).intersection(users):
                    result.append(frappe._dict(assigned_to=user, starts_at=a, ends_at=b))
        elif installed():
            from rehab.therapy_resources import occupancy_rows
            full=frappe.get_doc('Rehab Treatment Task',name)
            expanded_rows=occupancy_rows(full,a,b,start,end,patients,users,resources,group_reference,include_shared=resource_projection)
            for row in expanded_rows:
                if resource_projection:
                    row.task_key=name
                    row.treatment_end=b
                row.update(actual_end=period['actual_end'] if period else b if session and session.docstatus==1 else None,open=period['open'] if period else False)
            result.extend(expanded_rows)
        elif a<end and b>start:
            result.append(frappe._dict(patient=task.patient,assigned_to=task.assigned_to,room=task.room,equipment=task.equipment,
                starts_at=a,ends_at=b,actual_end=period['actual_end'] if period else b if session and session.docstatus==1 else None,
                open=period['open'] if period else False))
            if resource_projection:
                result[-1].update(task_key=name,treatment_end=b)
    return result

def assert_live_people(task):
    """Serialize physical starts across all approved original patient IDs."""
    from rehab.patient_history_scope import capture,lock_patients
    identity=capture(task.patient);lock_patients(identity)
    from rehab.therapy_resources import installed, assert_live
    if installed():assert_live(task)
    from rehab.therapy_resources import frozen
    actor=task.assigned_to if not installed() and frozen(task)['requires_therapist'] else '__none__'
    if frappe.db.sql(f"select name from `tab{RUN}` where status='Running' and (patient in %s or actor=%s) limit 1 for update",(tuple(identity['patients']),actor)):
        frappe.throw('患者或执行人尚有未结束的实际治疗，请先核对原执行及交接情况。')


def assert_live_resources(task):
    """Enforce physical capacity and exclusive device use, including overdue runs."""
    for name in sorted({task.get('room'),task.get('equipment')}-{None,''}):
        frappe.db.sql('select name from `tabRehab Resource` where name=%s for update nowait',(name,))
    asset=task.get('equipment_asset')
    if asset:frappe.db.sql('select name from tabAsset where name=%s for update nowait',(asset,))
    matches=frappe.db.sql(f"select r.name,r.treatment_task from `tab{RUN}` r join `tabRehab Treatment Task` t on t.name=r.treatment_task where r.status='Running' and r.treatment_task!=%s and ((%s!='' and t.room=%s) or (%s!='' and t.equipment=%s) or (%s!='' and t.equipment_asset=%s)) limit 20001 for update nowait",
        (task.name,task.get('room') or '',task.get('room') or '',task.get('equipment') or '',task.get('equipment') or '',asset or '',asset or ''))
    if len(matches)>20000:frappe.throw('实际场地占用范围过大，请缩小范围。')
    from rehab.booking_context import shares, shared_devices
    from rehab.room_policy import live_capacity
    parallel = live_capacity(task) if task.get("room") else False
    for row in matches:
        other=frappe.get_doc('Rehab Treatment Task',row[1])
        common=shares(other,task)
        equipment_conflict=(task.get('equipment') and task.equipment==other.get('equipment') or asset and asset==other.get('equipment_asset'))
        if (not common and not parallel) or (equipment_conflict and (not common or not shared_devices(task))):frappe.throw('所选场地、设备或其关联资产仍有未结束的实际治疗，请先核对原执行；不会以计划结束时间释放资源。')
